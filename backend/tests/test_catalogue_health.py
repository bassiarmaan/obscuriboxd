from contextlib import closing
import gzip
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import catalogue_export
import database
import main


class CatalogueHealth(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "local.db"
        db_path = patch.object(database, "DB_PATH", str(self.path))
        db_path.start()
        self.addCleanup(db_path.stop)
        database.init_database()

    def test_only_real_measurements_advance_watch_dates(self):
        database.save_film({"slug": "test", "title": "Film", "letterboxd_watches": 50})
        with database.get_db_connection() as db:
            db.execute("UPDATE films SET updated_at='2020-01-01'")
        database.save_film({"slug": "test", "director": "New Director"})
        for invalid in [None, True, -3, "50"]:
            database.save_film({"slug": "test", "letterboxd_watches": invalid})
        row = database.get_film_by_slug("test")
        self.assertEqual(row["director"], "New Director")
        self.assertEqual(row["letterboxd_watches"], 50)
        self.assertEqual(row["catalogue_date"], "2020-01-01")
        database.save_film({"slug": "test", "letterboxd_watches": 55})
        row = database.get_film_by_slug("test")
        self.assertEqual(row["letterboxd_watches"], 55)
        self.assertGreater(row["catalogue_date"], "2020-01-01")

    def test_single_touched_row_does_not_mask_a_missed_refresh(self):
        with database.get_db_connection() as db:
            db.executemany("""
                INSERT INTO films(letterboxd_slug,title,letterboxd_watches,updated_at)
                VALUES (?, 'Film', 100, '2020-01-01')
            """, [(str(i),) for i in range(550)])
            db.execute("UPDATE films SET updated_at=CURRENT_TIMESTAMP WHERE id=1")
        client = TestClient(main.app)
        stale = client.get("/ready")
        self.assertEqual(stale.status_code, 200)
        self.assertEqual(stale.json()["catalogue"]["measured_in_14_days"], 1)
        self.assertTrue(stale.json()["refresh_overdue"])
        with database.get_db_connection() as db:
            db.execute("UPDATE films SET updated_at=CURRENT_TIMESTAMP WHERE id<=500")
        self.assertFalse(client.get("/ready").json()["refresh_overdue"])

    def test_startup_digest_compares_actual_rows_even_when_totals_match(self):
        with database.get_db_connection() as db:
            db.executemany("""
                INSERT INTO films(letterboxd_slug,title,letterboxd_watches)
                VALUES (?, 'Léon', 300)
            """, [(str(i),) for i in range(101)])
        archive = self.path.with_suffix(".db.gz")
        archive.write_bytes(gzip.compress(self.path.read_bytes()))
        output = self.path.with_suffix(".json.gz")
        catalogue_export.export_catalogue(archive, output)
        unpacked = gzip.decompress(output.read_bytes())
        self.assertEqual(len(json.loads(unpacked)), 101)
        with patch.object(main, "ensure_catalogue"), TestClient(main.app) as client:
            digest = client.get("/ready").json()["catalogue_sha256"]
        self.assertEqual(digest, hashlib.sha256(unpacked).hexdigest())
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE films SET letterboxd_watches=301 WHERE id=4")
            db.commit()
        self.assertNotEqual(digest, catalogue_export.catalogue_digest(self.path))
