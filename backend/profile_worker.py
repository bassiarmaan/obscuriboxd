"""Single-consumer, outbound-only worker for public Letterboxd film lists."""

import asyncio
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
import re
import sqlite3
import time

import requests

with redirect_stdout(None), redirect_stderr(None):
    from database import get_db_path
    from scraper import get_user_film_list, LetterboxdClient, parse_stats_html


BASE = "https://obscuriboxd.onrender.com/worker"
TOKEN_FILE = Path(__file__).with_name(".worker-token")
FIELDS = ("title", "year", "slug", "user_rating")


# Public film metadata only. The polling loop processes one job at a time.
_counts: dict[str, tuple[float, int]] = {}
MAX_LOOKUPS = 24
CACHE_LIMIT = 4096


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
        if cached and cached[0] > time.monotonic():
            film["letterboxd_watches"] = cached[1]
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
                return
            count = parse_stats_html(html).get("letterboxd_watches")
            if count is None:
                continue
            candidates[slug]["letterboxd_watches"] = count
            _counts.pop(slug, None)
            if len(_counts) >= CACHE_LIMIT:
                _counts.pop(next(iter(_counts)))
            _counts[slug] = (time.monotonic() + 86400, count)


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
                    # Stats are optional. Keep completed lookups and the entire film list.
                    pass
            return result
    except Exception:
        # Never send upstream errors or a partial history to the caller.
        pass
    return []


def process_one(session):
    claim = session.post(
        f"{BASE}/claim", headers={"X-Worker-Ack": "1"}, timeout=35, allow_redirects=False
    )
    if claim.status_code == 204:
        return
    if claim.status_code != 200:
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
            raise RuntimeError("Acknowledgement rejected")
    films = asyncio.run(profile(job.get("username")))
    response = session.post(
        f"{BASE}/result", json={"id": job_id, "films": films},
        timeout=15, allow_redirects=False,
    )
    if response.status_code not in (200, 204):
        raise RuntimeError("Result rejected")


def main():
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
                delay = min(60, delay * 2)
            time.sleep(delay)


if __name__ == "__main__":
    main()
