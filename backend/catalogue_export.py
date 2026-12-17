"""Build the browser's read-only, film-only catalogue from the shipped snapshot."""

import argparse
from contextlib import closing
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile

from download_db import BUNDLE, _inspect
from genres import clean_genres

OUTPUT = Path(__file__).resolve().parents[1] / "frontend" / "public" / "catalogue.json.gz"


def _films(path: Path):
    _inspect(path)
    seen = set()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        # Keep the published schema explicit, independent of any future private columns.
        for row in db.execute("""
            SELECT letterboxd_slug AS slug, title, year, letterboxd_watches,
                   director, genres, production_countries, poster_path, date(updated_at) AS catalogue_date
            FROM films ORDER BY rowid
        """):
            film = dict(row)
            for key in ("slug", "title"):
                if not isinstance(film[key], str) or not film[key].strip():
                    raise ValueError(f"Missing film {key}")
            if film["slug"] in seen:
                raise ValueError("Duplicate film slug")
            seen.add(film["slug"])
            for key in ("genres", "production_countries"):
                try:
                    values = json.loads(film[key] or "[]")
                except json.JSONDecodeError:
                    values = []
                film[key] = [v for v in values if isinstance(v, str)] if isinstance(values, list) else []
            film["genres"] = clean_genres(film["genres"])
            for key in ("year", "letterboxd_watches"):
                if type(film[key]) is not int or film[key] < 0:
                    film[key] = None
            for key in ("director", "poster_path"):
                if film[key] is not None and not isinstance(film[key], str):
                    raise ValueError(f"Invalid film {key}")
            yield film


def _encode(films):
    return json.dumps(films, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def catalogue_digest(path: Path) -> str:
    """Hash exactly the JSON the browser should receive for this SQLite snapshot."""
    return hashlib.sha256(_encode(list(_films(path.resolve())))).hexdigest()


def export_catalogue(bundle: Path = BUNDLE, output: Path = OUTPUT) -> int:
    """Validate the complete archive first, then atomically publish compact JSON."""
    bundle, output = Path(bundle).resolve(), Path(output).resolve()
    if bundle == output:
        raise ValueError("Source and destination must differ")
    with tempfile.TemporaryDirectory() as scratch:
        db = Path(scratch) / "films.db"
        with gzip.open(bundle, "rb") as source, db.open("wb") as target:
            shutil.copyfileobj(source, target)
        films = list(_films(db))

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        asset = Path(temp) / "catalogue.gz"
        with asset.open("wb") as raw:
            with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0, compresslevel=9) as out:
                out.write(_encode(films))
        with gzip.open(asset, "rt", encoding="utf-8") as check:
            if json.load(check) != films:
                raise ValueError("Catalogue did not round-trip")
        os.replace(asset, output)
    return len(films)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=BUNDLE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    total = export_catalogue(args.bundle, args.output)
    print(f"Published {total:,} films to {args.output} ({args.output.stat().st_size:,} bytes)")
