#!/usr/bin/env python3
"""Weekly catalogue refresh. Validate each batch before publishing a SQLite snapshot."""

import argparse
import asyncio
from contextlib import closing
import datetime
import gzip
import json
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory

from database import get_db_path
from scraper import enrich_with_letterboxd_stats, get_popular_film_slugs


# The last production runs refreshed 896 existing films weekly. Keep that
# ceiling across the January rollover when the recent cohort gets much smaller.
WEEKLY_LIMIT = 896


def _has_failures(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='_refresh_failures'"
    ).fetchone() is not None


def select_updates(db, min_year, limit=WEEKLY_LIMIT):
    """Spread recent releases across three weeks, then prioritize older counts."""
    # Older databases and public snapshots do not have the private retry table.
    source = "films"
    attempted = "updated_at"
    if _has_failures(db):
        source += " LEFT JOIN _refresh_failures ON slug = films.letterboxd_slug"
        attempted = "CASE WHEN attempted_at > coalesce(updated_at,'') THEN attempted_at ELSE updated_at END"
    recent = [row[0] for row in db.execute(
        f"""SELECT letterboxd_slug FROM {source} WHERE year >= ?
            ORDER BY {attempted}, id LIMIT ?""",
        (min_year, limit),
    )]
    # After January's year boundary, avoid spending a third of the budget
    # refreshing the same small set of releases nearly every week.
    reserve = min((len(recent) + 2) // 3, limit // 3)
    stale = [row[0] for row in db.execute(
        f"""SELECT letterboxd_slug FROM {source} WHERE (year < ? OR year IS NULL)
            AND (updated_at IS NULL OR updated_at < datetime('now', '-30 days'))
            ORDER BY {attempted}, id LIMIT ?""",
        (min_year, limit - reserve),
    )]
    return recent[:limit - len(stale)] + stale


def _rotate_failures(db, attempted, failed):
    """Advance failed existing slugs without changing any verified metadata."""
    if not failed and not _has_failures(db):
        return
    db.execute("""CREATE TABLE IF NOT EXISTS _refresh_failures(
        slug TEXT PRIMARY KEY, attempted_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    db.executemany("DELETE FROM _refresh_failures WHERE slug=?", [(s,) for s in attempted])
    db.executemany("INSERT INTO _refresh_failures(slug) VALUES (?)", [(s,) for s in failed])


def save_verified(db, film, new):
    """Existing records retain curated fields. Never write empty fetches or default counts."""
    watches = film.get("letterboxd_watches")
    if type(watches) is not int or watches <= 0:
        return False
    title = (film.get("title") or "").strip()
    year = film.get("year")
    if type(year) is not int or not 1800 <= year <= 2200:
        year = None
    if new and (not title or not year):
        return False

    def array(key):
        items = film.get(key)
        if isinstance(items, list) and items and all(isinstance(x, str) and x.strip() for x in items):
            return json.dumps(items)
        return None

    db.execute("""
        INSERT INTO films(letterboxd_slug, title, year, letterboxd_watches, director,
                          poster_path, genres, production_countries)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(letterboxd_slug) DO UPDATE SET
            letterboxd_watches = excluded.letterboxd_watches, updated_at = CURRENT_TIMESTAMP,
            year = coalesce(films.year, excluded.year),
            director = coalesce(nullif(films.director,''), excluded.director),
            poster_path = coalesce(nullif(films.poster_path,''), excluded.poster_path),
            genres = coalesce(nullif(films.genres,'[]'), excluded.genres, films.genres),
            production_countries = coalesce(nullif(films.production_countries,'[]'),
                                            excluded.production_countries, films.production_countries)
    """, (film["slug"], title, year, watches, film.get("director") or None,
          film.get("poster_path") or None, array("genres"), array("production_countries")))
    return True


async def refresh(db, min_year, pages):
    known = {row[0] for row in db.execute("SELECT letterboxd_slug FROM films")}
    if not known:
        raise RuntimeError("Cannot refresh an empty catalogue")
    popular = await get_popular_film_slugs(pages) if pages else []
    # The site serves 72 films per page. Allow minor overlaps as popularity changes.
    if len(set(popular)) < pages * 72 - min(10, pages):
        raise RuntimeError(f"Incomplete popular list ({len(popular)} films from {pages} pages)")
    new = [slug for slug in dict.fromkeys(popular) if slug not in known]
    slugs = new + select_updates(db, min_year)
    if not slugs:
        raise RuntimeError("No films eligible for refresh")

    saved = added = 0
    failed = []
    # Spread clusters of stale, renamed or deleted films across balanced
    # batches. Keep the previous request budget and per-batch quality gate.
    batches = (len(slugs) + 199) // 200
    for i in range(batches):
        batch = slugs[i::batches]
        films = await enrich_with_letterboxd_stats([{"slug": slug} for slug in batch])
        if [film.get("slug") for film in films] != batch:
            raise RuntimeError("Enrichment returned the wrong films")
        valid = 0
        for film in films:
            is_new = film["slug"] not in known
            if save_verified(db, film, is_new):
                valid += 1
                added += int(is_new)
            elif not is_new:
                failed.append(film["slug"])
        saved += valid
        print(f"Verified {valid}/{len(batch)} watch counts, skipped {len(batch)-valid}.")
        if valid < len(batch) * 0.8:
            raise RuntimeError("Too few valid watch counts. Refresh may be blocked or broken.")
    _rotate_failures(db, slugs, failed)
    print(f"Added {added}/{len(new)} films, refreshed {saved-added} existing films.")


def validate(db):
    if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise RuntimeError("SQLite integrity check failed")
    return {slug for slug, in db.execute(
        "SELECT letterboxd_slug FROM films WHERE letterboxd_watches > 0"
    )}


async def run(path, recent_years, pages, publish=True):
    # Work off a consistent snapshot. A failed download, validation or compression
    # never truncates the previous catalogue or its tracked production archive.
    archive = path.with_suffix(path.suffix + ".gz")
    with TemporaryDirectory(dir=path.parent) as directory:
        staged = Path(directory) / path.name
        output = Path(directory) / archive.name
        publication = staged
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src:
            version = src.execute("PRAGMA data_version").fetchone()
            with closing(sqlite3.connect(staged)) as db:
                src.backup(db)
                if publish and archive.exists():
                    baseline = Path(directory) / "baseline.sqlite"
                    with gzip.open(archive, "rb") as compressed, baseline.open("wb") as dest:
                        shutil.copyfileobj(compressed, dest)
                    with closing(sqlite3.connect(baseline)) as prior:
                        if validate(prior) - validate(db):
                            raise RuntimeError("Local catalogue lacks production watch counts")
                with db:
                    await refresh(db, datetime.date.today().year - recent_years, pages)
                verified = validate(db)
                print(f"Validated {len(verified)} films with counts.")
                if publish and _has_failures(db):
                    # Keep scheduling state local. Compact a copy to remove
                    # dropped pages as well as the table from the public DB.
                    publication = Path(directory) / "public.sqlite"
                    with closing(sqlite3.connect(publication)) as public:
                        db.backup(public)
                        public.execute("DROP TABLE _refresh_failures")
                        public.execute("VACUUM")
                        if validate(public) != verified:
                            raise RuntimeError("Published catalogue differs from verified counts")
            if publish:
                with publication.open("rb") as source, gzip.GzipFile(str(output), "wb", mtime=0) as dest:
                    shutil.copyfileobj(source, dest)
            if version != src.execute("PRAGMA data_version").fetchone():
                raise RuntimeError("Local catalogue changed during refresh")
        os.replace(staged, path)
        if publish:
            os.replace(output, archive)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recent-years", type=int, default=1)
    parser.add_argument("--popular-pages", type=int, default=30, help="0 to skip popular list")
    parser.add_argument("--no-gzip", action="store_true")
    args = parser.parse_args()
    if args.recent_years < 0 or args.popular_pages < 0:
        parser.error("Years and pages must be non-negative")
    asyncio.run(run(Path(get_db_path()).resolve(), args.recent_years,
                    args.popular_pages, not args.no_gzip))
