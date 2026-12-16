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


def select_updates(db, min_year):
    """Reserve 20% of the existing recent-film budget for the oldest stale films."""
    recent = [r[0] for r in db.execute(
        "SELECT letterboxd_slug FROM films WHERE year >= ? ORDER BY updated_at, id",
        (min_year,),
    )]
    # At a year boundary a very small recent cohort can leave no room for
    # rotation. Give the oldest eligible film one slot, even with no releases.
    if len(recent) < 2:
        return [row[0] for row in db.execute("""
            SELECT letterboxd_slug FROM films
            WHERE year >= ? OR updated_at IS NULL OR updated_at < datetime('now', '-30 days')
            ORDER BY updated_at, id LIMIT 1
        """, (min_year,))]
    stale = [r[0] for r in db.execute(
        """SELECT letterboxd_slug FROM films WHERE (year < ? OR year IS NULL)
           AND (updated_at IS NULL OR updated_at < datetime('now', '-30 days'))
           ORDER BY updated_at, id LIMIT ?""",
        (min_year, max(1, len(recent) // 5)),
    )]
    print(f"Refreshing {len(recent) - len(stale)} recent and {len(stale)} older films.")
    return recent[:len(recent) - len(stale)] + stale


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
    # Balance the requests across the same number of batches. Otherwise a
    # single missing count in a final batch of one aborts hundreds of updates.
    batches = (len(slugs) + 199) // 200
    for i in range(batches):
        batch = slugs[i * len(slugs) // batches:(i + 1) * len(slugs) // batches]
        films = await enrich_with_letterboxd_stats([{"slug": slug} for slug in batch])
        if [film.get("slug") for film in films] != batch:
            raise RuntimeError("Enrichment returned the wrong films")
        valid = 0
        for film in films:
            is_new = film["slug"] not in known
            if save_verified(db, film, is_new):
                valid += 1
                added += int(is_new)
        saved += valid
        print(f"Verified {valid}/{len(batch)} watch counts, skipped {len(batch)-valid}.")
        if valid < len(batch) * 0.8:
            raise RuntimeError("Too few valid watch counts. Refresh may be blocked or broken.")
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
                print(f"Validated {len(validate(db))} films with counts.")
            if publish:
                with staged.open("rb") as source, gzip.GzipFile(str(output), "wb", mtime=0) as dest:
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
