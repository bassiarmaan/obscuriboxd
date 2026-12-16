"""Verify and install a complete film catalogue before opening it for writes."""

from contextlib import closing
import gzip
import logging
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zlib

import requests

from database import get_db_path

BUNDLE = Path(__file__).resolve().with_name("films_complete.db.gz")
GITHUB_URL = "https://raw.githubusercontent.com/bassiarmaan/obscuriboxd/main/backend/films_complete.db.gz"
MIN_FILMS_WITH_WATCHES = 100
log = logging.getLogger(__name__)


def _inspect(path: Path) -> tuple[int, float | None]:
    """Check real DB content. Git checkout times are not catalogue versions."""
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("Failed SQLite integrity check")
        count, newest = db.execute("""
            SELECT COUNT(DISTINCT letterboxd_slug), MAX(julianday(updated_at))
            FROM films
            WHERE typeof(letterboxd_watches) = 'integer' AND letterboxd_watches > 0
              AND length(trim(letterboxd_slug)) > 0 AND length(trim(title)) > 0
        """).fetchone()
        if count < MIN_FILMS_WITH_WATCHES:
            raise ValueError(f"Only {count} films have valid watch counts")
        return count, newest


def check_database_valid(db_path: str) -> bool:
    try:
        _inspect(Path(db_path).resolve())
        return True
    except (OSError, sqlite3.Error, ValueError):
        return False


def _restore(archive: Path, destination: Path, current=None):
    # On the destination filesystem so publication is a single atomic rename.
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        candidate = Path(temp) / "candidate.db"
        with gzip.open(archive, "rb") as source, candidate.open("wb") as out:
            shutil.copyfileobj(source, out)
            out.flush()
            os.fsync(out.fileno())

        count, newest = _inspect(candidate)
        if current:
            old_count, old_newest = current
            if newest is None or old_newest is None or newest <= old_newest:
                return
            if count < old_count:
                log.warning("Keeping existing catalogue with more measured films")
                return
        # A WAL or journal belonging to the previous database cannot be safely
        # paired with another file, even after a successful atomic rename.
        if any(Path(str(destination) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
            raise OSError("Refusing to replace a catalogue with SQLite sidecar files")
        os.replace(candidate, destination)
        log.info("Installed catalogue with %d measured films", count)


def ensure_catalogue():
    """Prefer the shipped archive, keep a good local copy, fail closed otherwise."""
    destination = Path(get_db_path()).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    current = None
    if destination.exists():
        try:
            current = _inspect(destination)
        except (OSError, sqlite3.Error, ValueError) as exc:
            log.warning("Existing catalogue is unusable: %s", exc)

    try:
        _restore(BUNDLE, destination, current)
        return
    except (OSError, EOFError, zlib.error, sqlite3.Error, ValueError) as exc:
        log.warning("Could not install bundled catalogue: %s", exc)
        if current:
            return

    try:
        with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
            archive = Path(temp) / "download.db.gz"
            with requests.get(GITHUB_URL, stream=True, timeout=(5, 30)) as response:
                response.raise_for_status()
                with archive.open("wb") as out:
                    for chunk in response.iter_content(chunk_size=65536):
                        out.write(chunk)
            _restore(archive, destination)
    except (OSError, EOFError, zlib.error, sqlite3.Error, ValueError, requests.RequestException) as exc:
        raise RuntimeError("No usable film catalogue. Cannot start with an empty database.") from exc


def download_database_from_github():
    """Compatibility entry point for existing bootstrap scripts."""
    ensure_catalogue()


if __name__ == "__main__":
    ensure_catalogue()
