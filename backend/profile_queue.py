"""One-process, one-worker rendezvous. State lives only on the API event loop."""
import asyncio
import hashlib
import hmac
from pathlib import Path
import re
import secrets
from dataclasses import dataclass
from typing import Literal

from scraper import PrivateProfile, ProfileNotFound

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

DIGEST_FILE = Path(__file__).with_name("worker.sha256")
CLAIM_SECONDS = 22
ACK_SECONDS = 4
LEASE_SECONDS = 15
JOB_SECONDS = 85
MAX_JOBS = 5
RECONNECT_SECONDS = 4


def _authorize(request: Request):
    # Render terminates TLS before forwarding to this process.
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    try:
        expected = DIGEST_FILE.read_bytes().strip()
    except OSError:
        expected = b""
    if (
        scheme.lower() != "bearer"
        or not token
        or not hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest().encode(), expected)
    ):
        raise HTTPException(401, "Unauthorized")


router = APIRouter(prefix="/worker", dependencies=[Depends(_authorize)], include_in_schema=False)


class WorkerFilm(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    title: str = Field(max_length=1000)
    year: int | None = Field(ge=1800, le=2200)
    slug: str = Field(min_length=1, max_length=512, pattern=r"^[^/?#\s]+$")
    user_rating: float | None = Field(ge=0.5, le=5, multiple_of=0.5)
    letterboxd_watches: int | None = Field(default=None, ge=0, le=10_000_000_000)


class JobID(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^[a-f0-9]{32}$")


class WorkerProfileStatus(JobID):
    status: Literal["private", "not_found"]


class WorkerResult(JobID):
    films: list[WorkerFilm] = Field(max_length=30_000)

    @model_validator(mode="after")
    def unique(self):
        if len({f.slug for f in self.films}) != len(self.films):
            raise ValueError("Duplicate film slug")
        return self


@dataclass
class _Job:
    id: str
    deadline: float
    result: asyncio.Future
    waiters: int = 0
    claimed: bool = False
    ack_timer: asyncio.TimerHandle | None = None
    use_lease: bool = False
    lease_timer: asyncio.TimerHandle | None = None

    def renew(self):
        if self.lease_timer:
            self.lease_timer.cancel()
        self.lease_timer = asyncio.get_running_loop().call_later(
            LEASE_SECONDS, _worker_lost, self.id
        )


_jobs: dict[str, _Job] = {}
_listener: asyncio.Future | None = None
_last_contact = float("-inf")
_reconnecting: asyncio.Future | None = None


def worker_waiting() -> bool:
    """Resume requests may only use an open claim. Never build an offline backlog."""
    return _listener is not None and not _listener.done() and not _jobs


async def request_films(username: str) -> list[dict] | None:
    global _reconnecting
    if not re.fullmatch(r"[a-z0-9_]{1,40}", username):
        return None
    loop = asyncio.get_running_loop()
    deadline = loop.time() + JOB_SECONDS
    if username not in _jobs and _listener is None and not any(j.claimed for j in _jobs.values()):
        # Allow a short gap between worker polls. No queued usernames are
        # retained if the worker goes offline instead of reconnecting.
        remaining = min(deadline, _last_contact + RECONNECT_SECONDS) - loop.time()
        if remaining <= 0:
            return None
        if _reconnecting is None or _reconnecting.done():
            _reconnecting = loop.create_future()
        try:
            await asyncio.wait_for(asyncio.shield(_reconnecting), remaining)
        except asyncio.TimeoutError:
            return None

    job = _jobs.get(username)
    if job is None:
        if len(_jobs) >= MAX_JOBS:
            return None
        job = _Job(secrets.token_hex(16), deadline, loop.create_future())
        _jobs[username] = job
        if _listener is not None and not _listener.done():
            _listener.set_result(None)
    job.waiters += 1
    try:
        # One cancelled caller must not cancel a shared job.
        films = await asyncio.wait_for(asyncio.shield(job.result), job.deadline - loop.time())
        # Each waiter raises its own exception, without a remote traceback or message.
        if films == "private":
            raise PrivateProfile()
        if films == "not_found":
            raise ProfileNotFound()
        return [film.copy() for film in films] if films else None
    except asyncio.TimeoutError:
        return None
    finally:
        job.waiters -= 1
        if not job.waiters and _jobs.get(username) is job:
            if job.claimed:
                _worker_lost(job.id)
            else:
                del _jobs[username]


def _worker_lost(job_id: str):
    # A single worker consumes the queue. Release all waiters if it disappears.
    global _last_contact
    if not any(job.id == job_id and job.claimed for job in _jobs.values()):
        return
    _last_contact = float("-inf")
    for job in _jobs.values():
        if job.ack_timer:
            job.ack_timer.cancel()
        if job.lease_timer:
            job.lease_timer.cancel()
        job.result.set_result(None)
    _jobs.clear()


@router.post("/claim")
async def claim(response: Response, x_worker_ack: str = Header(default=""),
                x_worker_lease: str = Header(default="")):
    global _listener, _last_contact, _reconnecting
    if _listener is not None or any(job.claimed for job in _jobs.values()):
        raise HTTPException(409, "Worker already active")
    loop = asyncio.get_running_loop()
    if _reconnecting is not None:
        _reconnecting.set_result(None)
        _reconnecting = None
    if not _jobs:
        _listener = loop.create_future()
        try:
            await asyncio.wait_for(_listener, CLAIM_SECONDS)
        except asyncio.TimeoutError:
            _last_contact = loop.time()
            return Response(status_code=204)
        finally:
            _listener = None

    for username, job in _jobs.items():
        if job.deadline > loop.time():
            job.claimed = True
            response.headers["Cache-Control"] = "no-store"
            payload = {"id": job.id, "username": username, "accepts_profile_status": True}
            # During rollout, older workers can still submit results directly.
            if x_worker_ack == "1":
                job.ack_timer = loop.call_later(ACK_SECONDS, _worker_lost, job.id)
                payload["ack_required"] = True
                if x_worker_lease == "1":
                    job.use_lease = True
                    payload["lease_required"] = True
            return payload
    return Response(status_code=204)


@router.post("/ack")
async def acknowledge(payload: JobID):
    now = asyncio.get_running_loop().time()
    for job in _jobs.values():
        if job.id == payload.id and job.ack_timer and job.deadline > now:
            job.ack_timer.cancel()
            job.ack_timer = None
            if job.use_lease:
                job.renew()
            return Response(status_code=204)
    raise HTTPException(409, "Expired or unknown acknowledgement")


@router.post("/renew")
async def renew(payload: JobID):
    now = asyncio.get_running_loop().time()
    for job in _jobs.values():
        if job.id == payload.id and job.lease_timer and job.deadline > now:
            job.renew()
            return Response(status_code=204)
    raise HTTPException(409, "Expired or unknown lease")


@router.post("/result")
async def result(payload: WorkerResult | WorkerProfileStatus):
    global _last_contact
    now = asyncio.get_running_loop().time()
    for username, job in _jobs.items():
        if job.claimed and job.ack_timer is None and job.id == payload.id and job.deadline > now:
            if job.lease_timer:
                job.lease_timer.cancel()
            _last_contact = now
            del _jobs[username]
            job.result.set_result(payload.status if isinstance(payload, WorkerProfileStatus) else [
                film.model_dump(exclude_unset=True) | {"title": film.title or film.slug.replace("-", " ")}
                for film in payload.films
            ])
            return {"ok": True}
    raise HTTPException(409, "Expired or unknown job")
