from fastapi import FastAPI, HTTPException, Response, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from contextlib import asynccontextmanager
import asyncio
import logging
import sqlite3
from film_import import ImportRequest, analyze_export
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from profile_health import ProfileHealth
from scraper import (
    PrivateProfile, ProfileNotFound, ProfileUnavailable, enrich_from_catalogue, get_user_films,
)
from profile_queue import router as profile_router, request_films, worker_waiting
import re
from genres import clean_genres
from calculator import calculate_obscurity_stats
from pathlib import Path
from catalogue_export import catalogue_digest
from database import get_db_path, init_database, get_stats, get_db_connection
from download_db import ensure_catalogue, MIN_FILMS_WITH_WATCHES
import os

@asynccontextmanager
async def lifespan(app: FastAPI):
    await run_in_threadpool(ensure_catalogue)
    await run_in_threadpool(init_database)
    # Render reads one immutable scoring snapshot per deployment. Hash it once,
    # not on each readiness check. A reporting failure must not disable scoring.
    try:
        app.state.catalogue_digest = await run_in_threadpool(catalogue_digest, Path(get_db_path()))
    except (sqlite3.Error, ValueError, OSError, TypeError, KeyError):
        app.state.catalogue_digest = None
        logging.getLogger(__name__).warning("Unable to verify the browser catalogue digest")
    yield


app = FastAPI(title="Obscuriboxd API", version="1.0.0", lifespan=lifespan)
app.include_router(profile_router)
DATA_SOURCE_MARKER = "_obscuriboxd_data_source"
profile_health = ProfileHealth()

# CORS for frontend
# In production, set FRONTEND_URL environment variable to your Vercel domain
frontend_origins = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "https://www.obscuriboxd.com",
    "https://obscuriboxd.com",
]

# Add production frontend URL if set
frontend_url = os.getenv("FRONTEND_URL")
if frontend_url:
    frontend_origins.append(frontend_url)
    # Also allow the base domain without path
    frontend_origins.append(frontend_url.rstrip("/"))

# Allow all Vercel preview URLs
frontend_origins.append("https://*.vercel.app")

app.add_middleware(
    CORSMiddleware,
    allow_origins=frontend_origins,
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class AnalyzeRequest(BaseModel):
    username: str
    resume: bool = False


class AnalyzeResponse(BaseModel):
    username: str
    obscurity_score: float | None
    watch_count_coverage: int
    oldest_catalogue_entry: str | None = None
    score_range: list[float] | None = None
    total_films: int
    average_rating: float | None
    median_watches: int | float | None
    top_genres: dict[str, int]
    decade_breakdown: dict[str, int]
    country_breakdown: dict[str, int]
    most_obscure_films: list[dict]
    most_mainstream_films: list[dict]
    director_counts: dict[str, int]
    rating_distribution: dict[str, int]
    mood_analysis: dict[str, float]
    films_by_decade: dict[str, list[dict]]
    data_source: str = "full_scrape"
    is_partial_data: bool = False
    data_note: str | None = None


@app.get("/")
async def root():
    return {"message": "Obscuriboxd API", "version": "1.0.0"}


@app.get("/health")
async def health():
    return {"status": "healthy"}


@app.get("/stats")
def database_stats():
    """Get database statistics."""
    return get_stats()


@app.get("/ready")
def readiness(response: Response):
    """Check the actual scoring data, not just the HTTP process."""
    response.headers["Cache-Control"] = "no-store"
    try:
        with get_db_connection() as db:
            row = db.execute("""
                SELECT count(*) AS measured, max(updated_at) AS newest,
                       count(CASE WHEN julianday(updated_at) BETWEEN julianday('now') - 14
                                   AND julianday('now') THEN 1 END) AS measured_in_14_days,
                       count(CASE WHEN julianday(updated_at) < julianday('now') - 90
                                   OR julianday(updated_at) IS NULL THEN 1 END) AS older_than_90_days,
                       round(julianday('now') - julianday(max(updated_at)), 1) AS age_days
                FROM films WHERE typeof(letterboxd_watches) = 'integer' AND letterboxd_watches > 0
            """).fetchone()
    except sqlite3.Error:
        raise HTTPException(503, "Catalogue unavailable")
    if row["measured"] < MIN_FILMS_WITH_WATCHES:
        raise HTTPException(503, "Insufficient catalogue data")
    # A few hand-updated films cannot prove that the weekly run is healthy.
    # A healthy run verifies at least 80% of its usual 896-film rotation.
    recent_floor = min(500, row["measured"])
    return {"status": "ready", "catalogue": dict(row),
            "catalogue_sha256": getattr(app.state, "catalogue_digest", None),
            "profile_lookups": profile_health.status(),
            "refresh_overdue": row["measured_in_14_days"] < recent_floor}


@app.get("/films")
def list_films(limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)):
    """List films in the database."""
    import json
    
    with get_db_connection() as conn:
        cursor = conn.cursor()
        
        # Get total count
        cursor.execute("SELECT COUNT(*) as total FROM films")
        total = cursor.fetchone()['total']
        
        # Get films
        cursor.execute("""
            SELECT 
                title, year, letterboxd_slug, letterboxd_watches,
                director, genres, production_countries
            FROM films 
            ORDER BY letterboxd_watches DESC
            LIMIT ? OFFSET ?
        """, (limit, offset))
        
        rows = cursor.fetchall()
        films = []
        for row in rows:
            film = {
                'title': row['title'],
                'year': row['year'],
                'slug': row['letterboxd_slug'],
                'watches': row['letterboxd_watches'],
                'director': row['director'],
            }
            if row['genres']:
                try:
                    film['genres'] = clean_genres(json.loads(row['genres']))
                except:
                    film['genres'] = []
            if row['production_countries']:
                try:
                    film['countries'] = json.loads(row['production_countries'])
                except:
                    film['countries'] = []
            films.append(film)
        
        return {
            'total': total,
            'limit': limit,
            'offset': offset,
            'films': films
        }


@app.post("/analyze/import", response_model=AnalyzeResponse)
def import_films(request: ImportRequest, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return analyze_export(request)


# The upstream function times out after 110 seconds. Include queue time and
# any direct retry in the same budget, with room to score and return the result.
LOOKUP_SECONDS = 100
MAX_ACTIVE_PROFILES = 8
_pending: dict[str, asyncio.Task] = {}


async def _collect(username: str, resume: bool):
    raw = await request_films(username)
    if raw:
        return await run_in_threadpool(enrich_from_catalogue, raw, "full_scrape")
    if resume:
        # Once a worker has actually attempted the profile, stop this wait.
        # Do not repeat the lookup or fetch another recent-activity feed.
        raise HTTPException(503, "The full profile is still unavailable. Try again later or use an export.")
    return await get_user_films(username)


async def shared_lookup(username: str, *, resume: bool = False):
    """Bound concurrent work, including direct lookups while the worker is offline."""
    task = _pending.get(username)
    if task is None:
        if len(_pending) >= MAX_ACTIVE_PROFILES:
            raise HTTPException(503, "Too many profiles are loading. Try again in a moment.")
        task = asyncio.create_task(asyncio.wait_for(_collect(username, resume), LOOKUP_SECONDS))
        _pending[username] = task

        def finished(done):
            _pending.pop(username, None)
            if done.cancelled():
                return
            error = done.exception()  # Consume failures even if the last caller disconnected.
            # Count each initial lookup once, regardless of how many callers share it.
            if resume or isinstance(error, (ProfileNotFound, PrivateProfile)):
                return
            if error is not None:
                profile_health.record(complete=False)
            elif films := done.result():
                profile_health.record(complete=all(
                    f.get(DATA_SOURCE_MARKER, "full_scrape") == "full_scrape" for f in films
                ))

        task.add_done_callback(finished)
    # The calculator only reads the shared rows. No history is retained after completion.
    return await asyncio.shield(task)


@app.post("/analyze", response_model=AnalyzeResponse)
async def analyze_user(request: AnalyzeRequest, response: Response):
    """
    Analyze a Letterboxd user's film taste and calculate obscurity score.
    """
    response.headers["Cache-Control"] = "no-store"
    username = request.username.strip().lower()
    
    if not username:
        raise HTTPException(status_code=400, detail="Username is required")
    
    if not re.fullmatch(r"[a-z0-9_]{1,40}", username):
        raise HTTPException(status_code=400, detail="Please enter a Letterboxd username.")

    try:
        if request.resume and username not in _pending:
            if not worker_waiting() or len(_pending) >= MAX_ACTIVE_PROFILES:
                return JSONResponse(
                    status_code=202, content={"detail": "Waiting for a full profile."},
                    headers={"Cache-Control": "no-store", "Retry-After": "15"},
                )
        films = await shared_lookup(username, resume=request.resume)

        if not films:
            raise HTTPException(
                status_code=404, 
                detail=f"No films found for user '{username}'. Make sure the profile is public."
            )
        
        stats = await run_in_threadpool(calculate_obscurity_stats, films, username)

        # Determine the data source from markers set by the scraper.
        data_source = "full_scrape"
        for f in films:
            marker = f.get(DATA_SOURCE_MARKER)
            if marker:
                data_source = marker
                break

        data_notes = {
            "rss_fallback": "The full profile was unavailable, so only recent RSS films were analyzed.",
            "partial_scrape": "Only part of your Letterboxd profile loaded. A score requires the full history.",
        }
        stats["data_source"] = data_source
        stats["is_partial_data"] = data_source != "full_scrape"
        stats["data_note"] = data_notes.get(data_source)

        if stats["is_partial_data"]:
            stats.update(obscurity_score=None, score_range=None)
        return stats

    except HTTPException:
        raise
    except asyncio.TimeoutError:
        raise HTTPException(504, "Profile lookup timed out. Try again or use your export.")
    except ProfileNotFound:
        raise HTTPException(404, "Profile or watched films not found. Check the username and that the profile is public.")
    except PrivateProfile:
        raise HTTPException(403, "This profile is private.")
    except ProfileUnavailable:
        raise HTTPException(503, "The full profile is temporarily unavailable. Try again later or use an export.")
    except Exception as e:
        logging.getLogger(__name__).warning("Profile analysis failed (%s)", type(e).__name__)
        raise HTTPException(
            status_code=500, 
            detail="Error analyzing user. Please try again later."
        )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

