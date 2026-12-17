"""Single-consumer, outbound-only worker for public Letterboxd film lists."""

import asyncio
from contextlib import closing, redirect_stderr, redirect_stdout
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import re
import sqlite3
import time

import requests

from recent_counts import RecentCounts

with redirect_stdout(None), redirect_stderr(None):
    from database import get_db_path
    from scraper import (get_user_film_list, LetterboxdClient, parse_stats_html,
                         PrivateProfile, ProfileNotFound)


BASE = "https://obscuriboxd.onrender.com/worker"
TOKEN_FILE = Path(__file__).with_name(".worker-token")
FIELDS = ("title", "year", "slug", "user_rating")


# Public film metadata only. The polling loop processes one job at a time.
_counts = RecentCounts(Path(__file__).with_name("logs") / "recent-counts.json")
MAX_LOOKUPS = 24
RENEW_INTERVAL = 6


_log = logging.getLogger("profile-worker")
_log.propagate = False
_log.addHandler(logging.NullHandler())


def configure_failure_log():
    path = Path(__file__).with_name("logs") / "profile-worker.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(path, maxBytes=128 * 1024, backupCount=1)
    except OSError:
        return
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    _log.addHandler(handler)


def failure(event, status=None):
    # The event is always a fixed label. Never log a URL, error string,
    # traceback, request, payload, credential or server response body.
    if type(status) is int and 100 <= status <= 599:
        _log.warning("%s HTTP %d", event, status)
    else:
        _log.warning("%s", event)


def known_slugs(slugs):
    uri = Path(get_db_path()).resolve().as_uri() + "?mode=ro"
    known = set()
    with closing(sqlite3.connect(uri, uri=True, timeout=0.25)) as db:
        for i in range(0, len(slugs), 900):
            batch = slugs[i:i + 900]
            placeholders = ",".join("?" * len(batch))
            rows = db.execute(
                f"SELECT letterboxd_slug FROM films WHERE letterboxd_watches IS NOT NULL AND letterboxd_slug IN ({placeholders})",
                batch,
            )
            known.update(row[0] for row in rows)
    return known


async def fill_missing_counts(films):
    candidates = {
        film["slug"]: film for film in films
        if re.fullmatch(r"[a-z0-9_-]{1,250}", film.get("slug") or "")
    }
    known = known_slugs(list(candidates))
    pending = []
    for slug, film in candidates.items():
        if slug in known:
            continue
        cached = _counts.get(slug)
        if cached is not None:
            film["letterboxd_watches"] = cached
        elif len(pending) < MAX_LOOKUPS:
            pending.append(slug)

    if not pending:
        return
    async with LetterboxdClient(warm=False, interactive=True) as client:
        for i, slug in enumerate(pending):
            if i:
                await asyncio.sleep(0.75)
            url = f"https://letterboxd.com/csi/film/{slug}/stats/"
            try:
                # Use the same client and single-request policy as the profile.
                with redirect_stdout(None), redirect_stderr(None):
                    html = await asyncio.wait_for(client.fetch(url, single_attempt=True), timeout=4)
            except Exception as exc:
                if "404 Not Found" in str(exc):
                    continue
                failure("counts-unavailable")
                return
            count = parse_stats_html(html).get("letterboxd_watches")
            if type(count) is not int or not 0 <= count <= 10_000_000_000:
                continue
            candidates[slug]["letterboxd_watches"] = count
            _counts.record(slug, count)


async def profile(username):
    if not isinstance(username, str) or not re.fullmatch(r"[a-z0-9_]{1,40}", username):
        return []
    deadline = time.monotonic() + 78
    try:
        # This process runs one job at a time. Suppress the scraper's verbose
        # output, which otherwise includes profile URLs and RSS contents.
        with redirect_stdout(None), redirect_stderr(None):
            films, source = await asyncio.wait_for(
                get_user_film_list(username, interactive=True), timeout=78
            )
        if source == "full_scrape":
            result = [{key: film.get(key) for key in FIELDS} for film in films]
            budget = min(23, deadline - time.monotonic())
            if budget > 0:
                try:
                    await asyncio.wait_for(fill_missing_counts(result), timeout=budget)
                except (asyncio.TimeoutError, sqlite3.Error, ValueError):
                    failure("counts-incomplete")
            return result
        failure("profile-partial")
    except PrivateProfile:
        return "private"
    except ProfileNotFound:
        return "not_found"
    except asyncio.TimeoutError:
        failure("profile-timeout")
    except Exception:
        failure("profile-error")
    return []


async def leased_profile(session, job):
    # Only this coroutine uses the authenticated session during the scrape.
    # Joining each short POST before returning avoids concurrent session use.
    task = asyncio.create_task(profile(job.get("username")))
    try:
        while not task.done():
            done, _ = await asyncio.wait({task}, timeout=RENEW_INTERVAL)
            if done:
                break
            response = await asyncio.to_thread(
                session.post, f"{BASE}/renew", json={"id": job["id"]},
                timeout=3, allow_redirects=False,
            )
            if response.status_code != 204:
                failure("renew-rejected", response.status_code)
                return []
        return await task
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


def process_one(session):
    claim = session.post(
        f"{BASE}/claim", headers={"X-Worker-Ack": "1", "X-Worker-Lease": "1"}, timeout=35, allow_redirects=False
    )
    # A stale in-flight claim is temporary. Poll normally after 409.
    if claim.status_code in (204, 409):
        return
    if claim.status_code != 200:
        failure("claim-rejected", claim.status_code)
        raise RuntimeError("Claim rejected")
    job = claim.json()
    job_id = job["id"]
    if not isinstance(job_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", job_id):
        raise ValueError("Invalid job ID")
    if job.get("ack_required"):
        ack = session.post(
            f"{BASE}/ack", json={"id": job_id}, timeout=4, allow_redirects=False
        )
        if ack.status_code != 204:
            failure("ack-rejected", ack.status_code)
            raise RuntimeError("Acknowledgement rejected")
    try:
        if job.get("lease_required"):
            films = asyncio.run(leased_profile(session, job))
        else:
            films = asyncio.run(profile(job.get("username")))
        # Older servers understand only film lists and generic empty releases.
        if isinstance(films, str):
            payload = None
            if job.get("accepts_profile_status") and films in ("private", "not_found"):
                payload = {"status": films}
        else:
            payload = {"films": films} if films else None
        if payload:
            response = session.post(
                f"{BASE}/result", json={"id": job_id, **payload},
                timeout=8, allow_redirects=False,
            )
            if response.status_code in (200, 204):
                return
            failure("result-rejected", response.status_code)
            if response.status_code == 409:
                return
    except (requests.RequestException, ValueError, TypeError):
        failure("result-or-renew-error")

    # Release an unusable payload immediately. A lost successful response
    # cannot be overwritten: the API rejects all replayed results.
    response = session.post(
        f"{BASE}/result", json={"id": job_id, "films": []},
        timeout=4, allow_redirects=False,
    )
    if response.status_code not in (200, 204, 409):
        failure("release-rejected", response.status_code)
        raise RuntimeError("Result rejected")


def main():
    configure_failure_log()
    try:
        _counts.load()
    except (OSError, ValueError, RecursionError):
        failure("count-cache-unavailable")
    with requests.Session() as session:
        session.trust_env = False
        delay = 1
        while True:
            try:
                token = TOKEN_FILE.read_text(encoding="ascii").strip()
                if not token:
                    raise ValueError("Missing token")
                session.headers["Authorization"] = f"Bearer {token}"
                process_one(session)
                delay = 1
            except Exception:
                failure("poll-error")
                delay = min(60, delay * 2)
            # The cache is optional. Persist outside the active job deadline.
            try:
                _counts.flush()
            except OSError:
                failure("count-cache-write")
            time.sleep(delay)


if __name__ == "__main__":
    main()
