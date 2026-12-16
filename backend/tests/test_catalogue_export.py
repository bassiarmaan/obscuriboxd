from contextlib import closing
import gzip
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from catalogue_export import export_catalogue


class CatalogueExport(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.bundle = self.root / "films.db.gz"
        self.asset = self.root / "public/catalogue.json.gz"
        limit = patch("download_db.MIN_FILMS_WITH_WATCHES", 1)
        limit.start()
        self.addCleanup(limit.stop)

    def snapshot(self, last_slug="second", count=300):
        db = self.root / "films.db"
        with closing(sqlite3.connect(db)) as conn:
            conn.execute("""CREATE TABLE films(letterboxd_slug, title, year, letterboxd_watches,
                         director, genres, production_countries, poster_path, updated_at, user_rating)""")
            conn.executemany("INSERT INTO films VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, 'SECRET')", [
                ("z", "Léon", 1994, count, "Name", '["Drama"]', '["France"]', None),
                ("a", "Léon", 1994, 0, None, "null", None, "/p.jpg"),
                (last_slug, "新", None, None, None, '["Comedy", 4]', "{bad", None),
            ])
            conn.commit()
        self.bundle.write_bytes(gzip.compress(db.read_bytes()))

    def test_contract_and_reproducibility(self):
        self.snapshot()
        self.assertEqual(export_catalogue(self.bundle, self.asset), 3)
        data = self.asset.read_bytes()
        self.assertEqual(data[4:8], bytes(4))
        decoded = gzip.decompress(data)
        self.assertNotIn(b"SECRET", decoded)
        rows = json.loads(decoded)
        self.assertRegex(rows[0]["catalogue_date"], r"^\d{4}-\d\d-\d\d$")
        self.assertEqual(rows[0], dict(slug="z", title="Léon", year=1994, letterboxd_watches=300,
                                       catalogue_date=rows[0]["catalogue_date"], director="Name", genres=["Drama"], production_countries=["France"],
                                       poster_path=None))
        self.assertEqual([f["slug"] for f in rows], ["z", "a", "second"])
        self.assertEqual([f["genres"] for f in rows], [["Drama"], [], ["Comedy"]])
        self.assertEqual([f["letterboxd_watches"] for f in rows], [300, 0, None])
        other = self.root / "other.gz"
        export_catalogue(self.bundle, other)
        self.assertEqual(data, other.read_bytes())

    def test_bad_input_preserves_public_asset(self):
        self.snapshot()
        export_catalogue(self.bundle, self.asset)
        original = self.asset.read_bytes()
        self.bundle.write_bytes(self.bundle.read_bytes()[:-5])
        with self.assertRaises(EOFError):
            export_catalogue(self.bundle, self.asset)
        self.assertEqual(original, self.asset.read_bytes())

    def test_ambiguous_slug_fails(self):
        self.snapshot(last_slug="a")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            export_catalogue(self.bundle, self.asset)
        self.assertFalse(self.asset.exists())

    def test_inadequate_coverage_fails(self):
        self.snapshot(count=None)
        with self.assertRaisesRegex(ValueError, "valid watch counts"):
            export_catalogue(self.bundle, self.asset)
        self.assertFalse(self.asset.exists())
