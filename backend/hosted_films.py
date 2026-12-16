"""Optional hosted film-list source. Never forward credentials to the client."""
import asyncio
import os

import httpx

from profile_queue import WorkerFilm

URL = "https://api.api.sh/letterboxd/v1/user/films"
MAX_PAGES = 50  # Bound credit use for a single request.
_slots = asyncio.Semaphore(2)


async def _pages(client: httpx.AsyncClient, username: str) -> list[dict] | None:
    films = {}
    page = 1
    pages = None
    while page <= MAX_PAGES:
        response = await client.get(URL, params={"username": username, "view": "films", "page": page})
        response.raise_for_status()
        data = response.json()
        if (not isinstance(data, dict) or data.get("view") != "films"
                or str(data.get("username")).lower() != username or data.get("page") != page):
            return None
        total = data.get("pages")
        if type(total) is not int or not page <= total <= MAX_PAGES:
            return None
        if pages is not None and total != pages:
            return None
        pages = total
        rows = data.get("films")
        if not isinstance(rows, list) or not rows or len(rows) != data.get("count"):
            return None
        for row in rows:
            if not isinstance(row, dict):
                return None
            film = WorkerFilm(title=row.get("name"), year=row.get("year"),
                              slug=row.get("slug"), user_rating=row.get("rating"))
            if film.slug in films:
                return None
            films[film.slug] = film.model_dump()
        if page == pages:
            return list(films.values()) if data.get("next_page") is None else None
        if data.get("next_page") != page + 1:
            return None
        page += 1
    return None


async def hosted_films(username: str) -> list[dict] | None:
    key = os.environ.get("APISH_KEY", "").strip()
    if not key or _slots.locked():
        return None
    try:
        async with _slots, httpx.AsyncClient(
            headers={"x-api-key": key}, timeout=15, follow_redirects=False, trust_env=False
        ) as client:
            return await asyncio.wait_for(_pages(client, username), timeout=50)
    except (asyncio.TimeoutError, httpx.HTTPError, ValueError):
        return None
