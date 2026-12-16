"""Analyze a parsed Letterboxd export without fetching URLs or saving user data."""
import unicodedata

from pydantic import BaseModel, ConfigDict, Field

from calculator import calculate_obscurity_stats
from database import get_db_connection, get_films_by_slugs


class ExportFilm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=1000)
    year: int | None = Field(default=None, ge=1800, le=2200)
    slug: str | None = Field(default=None, max_length=512)
    user_rating: float | None = Field(default=None, ge=0.5, le=5, multiple_of=0.5)


class ImportRequest(BaseModel):
    username: str = Field(default="export", max_length=100)
    films: list[ExportFilm] = Field(min_length=1, max_length=30_000)


def title_key(title: str, year: int | None):
    name = unicodedata.normalize("NFKC", title).casefold().replace("’", "'")
    return " ".join(name.split()), year


def resolve_slugs(films: list[ExportFilm]) -> list[str | None]:
    # Short boxd.it links don't include a slug. Only match unambiguous names
    # from the same year. Scan three columns once, not per exported row.
    wanted = {title_key(f.title, f.year) for f in films if not f.slug and f.year}
    matches = {}
    if wanted:
        with get_db_connection() as db:
            for title, year, slug in db.execute("SELECT title, year, letterboxd_slug FROM films"):
                key = title_key(title, year)
                if key in wanted:
                    matches[key] = None if key in matches else slug
    return [f.slug or matches.get(title_key(f.title, f.year)) for f in films]


def analyze_export(request: ImportRequest) -> dict:
    slugs = resolve_slugs(request.films)
    unique = list({slug for slug in slugs if slug})
    metadata = {}
    for i in range(0, len(unique), 900):
        metadata.update(get_films_by_slugs(unique[i:i + 900]))

    films = []
    for raw, slug in zip(request.films, slugs):
        film = {"title": raw.title, "year": raw.year, **metadata.get(slug, {})}
        film["user_rating"] = raw.user_rating
        films.append(film)

    stats = calculate_obscurity_stats(films, request.username.strip().lower() or "export")
    matched = stats["watch_count_coverage"]
    note = f"Letterboxd export · Matched watch counts for {matched:,} of {len(films):,} films."
    if matched < len(films):
        note += " Films without watch counts are excluded from the score and rankings."
    return {**stats, "data_source": "export", "is_partial_data": False, "data_note": note}
