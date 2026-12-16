"""Single-consumer, outbound-only worker for public Letterboxd film lists."""

import asyncio
from contextlib import redirect_stderr, redirect_stdout
import os
from pathlib import Path
import re
import time

import requests

with redirect_stdout(None), redirect_stderr(None):
    from scraper import get_user_film_list


BASE = "https://obscuriboxd.onrender.com/worker"
TOKEN_FILE = Path(__file__).with_name(".worker-token")
FIELDS = ("title", "year", "slug", "user_rating")


async def profile(username):
    if not isinstance(username, str) or not re.fullmatch(r"[a-z0-9_]{1,40}", username):
        return []
    try:
        # This process runs one job at a time. Suppress the scraper's verbose
        # output, which otherwise includes profile URLs and RSS contents.
        with redirect_stdout(None), redirect_stderr(None):
            films, source = await asyncio.wait_for(
                get_user_film_list(username, interactive=True), timeout=78
            )
        if source == "full_scrape":
            return [{key: film.get(key) for key in FIELDS} for film in films]
    except Exception:
        # Never send upstream errors or a partial history to the caller.
        pass
    return []


def process_one(session):
    claim = session.post(f"{BASE}/claim", timeout=35, allow_redirects=False)
    if claim.status_code == 204:
        return
    if claim.status_code != 200:
        raise RuntimeError("Claim rejected")
    job = claim.json()
    job_id = job["id"]
    if not isinstance(job_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", job_id):
        raise ValueError("Invalid job ID")
    films = asyncio.run(profile(job.get("username")))
    response = session.post(
        f"{BASE}/result", json={"id": job_id, "films": films},
        timeout=15, allow_redirects=False,
    )
    if response.status_code not in (200, 204):
        raise RuntimeError("Result rejected")


def main():
    # Keep managed provider credentials out of the interactive fetch path.
    for key in ("SCRAPINGBEE_API_KEY", "ZENROWS_API_KEY"):
        os.environ.pop(key, None)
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
