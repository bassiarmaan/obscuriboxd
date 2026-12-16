from fastapi import FastAPI, HTTPException, Response
from hosted_films import hosted_films
from film_import import ImportRequest, analyze_export
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from scraper import enrich_from_catalogue, get_user_films
from profile_queue import router as profile_router, request_films
import re
from calculator import calculate_obscurity_stats
from database import init_database, get_stats
import os

app = FastAPI(title="Obscuriboxd API", version="1.0.0")
app.include_router(profile_router)
DATA_SOURCE_MARKER = "_obscuriboxd_data_source"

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

# Initialize database on startup
@app.on_event("startup")
async def startup_event():
    # Try to download database from GitHub if it doesn't exist (BEFORE init)
    from download_db import download_database_from_github
    download_database_from_github()
    
    # Initialize database (will create schema if needed, or use existing)
    init_database()
    stats = get_stats()
    print(f"💾 Database initialized. Total films: {stats['total_films']}")
    if stats['total_films'] > 0:
        print(f"   ✅ Database is ready - films will be pulled from DB when available")
    else:
        print(f"   ⚠️  Database is empty - films will be scraped and saved")


class AnalyzeRequest(BaseModel):
    username: str


class FilmStats(BaseModel):
    title: str
    year: int | None
    rating: float | None
    popularity: float | None
    genres: list[str]


class AnalyzeResponse(BaseModel):
    username: str
    obscurity_score: float | None
    watch_count_coverage: int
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
async def database_stats():
    """Get database statistics."""
    return get_stats()


@app.get("/debug/fetch")
async def debug_fetch(url: str, token: str = ""):
    """
    Sanity-check the live fetch layer (e.g. from Render's datacenter IP).
    Gated behind the DEBUG_TOKEN env var. Only letterboxd.com URLs are allowed.

    Example: /debug/fetch?url=https://letterboxd.com/films/popular/page/1/&token=...
    """
    import time
    from scraper import fetch_with_cloudflare_bypass

    expected = os.getenv("DEBUG_TOKEN")
    if not expected or token != expected:
        raise HTTPException(status_code=403, detail="Forbidden")
    if not url.startswith("https://letterboxd.com/"):
        raise HTTPException(status_code=400, detail="Only letterboxd.com URLs are allowed")

    start = time.time()
    try:
        html = await fetch_with_cloudflare_bypass(url)
        return {
            "ok": True,
            "url": url,
            "length": len(html),
            "elapsed_s": round(time.time() - start, 2),
            "preview": html[:200],
        }
    except Exception as e:
        return {
            "ok": False,
            "url": url,
            "error": str(e),
            "elapsed_s": round(time.time() - start, 2),
        }


@app.get("/films")
async def list_films(limit: int = 50, offset: int = 0):
    """List films in the database."""
    from database import get_db_connection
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
                    film['genres'] = json.loads(row['genres'])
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


@app.post("/analyze", response_model=AnalyzeResponse)
async def analyze_user(request: AnalyzeRequest):
    """
    Analyze a Letterboxd user's film taste and calculate obscurity score.
    """
    username = request.username.strip().lower()
    
    if not username:
        raise HTTPException(status_code=400, detail="Username is required")
    
    if not re.fullmatch(r"[a-z0-9_]{1,40}", username):
        raise HTTPException(status_code=400, detail="Please enter a Letterboxd username.")

    try:
        # Prefer complete hosted data when configured. Discard incomplete
        # responses and retain the existing helper and direct fallback paths.
        raw = await hosted_films(username)
        if not raw:
            raw = await request_films(username)
        if raw:
            films = enrich_from_catalogue(raw, "full_scrape")
        else:
            films = await get_user_films(username)

        if not films:
            raise HTTPException(
                status_code=404, 
                detail=f"No films found for user '{username}'. Make sure the profile is public."
            )
        
        # Step 2: Calculate obscurity score and stats (all data comes from Letterboxd)
        print(f"📊 Calculating stats for {len(films)} films...")
        try:
            stats = calculate_obscurity_stats(films, username)
            print(f"✅ Stats calculated successfully")
        except Exception as calc_error:
            print(f"❌ Calculator error: {calc_error}")
            import traceback
            print(f"Calculator traceback:\n{traceback.format_exc()}")
            raise
        
        # Determine the data source from markers set by the scraper.
        data_source = "full_scrape"
        for f in films:
            marker = f.get(DATA_SOURCE_MARKER)
            if marker:
                data_source = marker
                break

        data_notes = {
            "rss_fallback": "The full profile was unavailable, so only recent RSS films were analyzed.",
            "partial_scrape": "Only part of your Letterboxd profile loaded. This score uses the films we could retrieve.",
        }
        stats["data_source"] = data_source
        stats["is_partial_data"] = data_source != "full_scrape"
        stats["data_note"] = data_notes.get(data_source)

        print(f"📤 Returning stats: obscurity_score={stats.get('obscurity_score')}, total_films={stats.get('total_films')}")
        return stats
        
    except HTTPException:
        raise
    except Exception as e:
        # Log the error with traceback for debugging
        import traceback
        error_msg = str(e)
        error_traceback = traceback.format_exc()
        print(f"Error analyzing user {username}: {error_msg}")
        print(f"Traceback:\n{error_traceback}")
        
        error_lower = error_msg.lower()
        if "not found" in error_lower:
            raise HTTPException(status_code=404, detail=f"User '{username}' not found. Check the username and that the profile is public.")
        if "private" in error_lower:
            raise HTTPException(status_code=403, detail=f"User '{username}' has a private profile. Make it public to analyze it.")
        if "cloudflare" in error_lower or "blocked" in error_lower or "403" in error_msg:
            raise HTTPException(
                status_code=503,
                detail="Letterboxd is currently blocking requests from our server. Please try again in a little while."
            )
        # For other errors, return generic message
        raise HTTPException(
            status_code=500, 
            detail="Error analyzing user. Please try again later."
        )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

