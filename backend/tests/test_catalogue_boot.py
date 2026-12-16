from contextlib import closing
import gzip
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import requests

import download_db as boot


def catalogue(path, date="2026-04-01", count=101):
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE films(letterboxd_slug, title, updated_at, letterboxd_watches)")
        db.executemany("INSERT INTO films VALUES(?, 'Film', ?, ?)",
                       ((str(i), date, i + 1) for i in range(count)))
        db.commit()
    return path.read_bytes()


class CatalogueBootTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.target = root / "custom #1" / "film.db"
        self.target.parent.mkdir()
        self.bundle = root / "films_complete.db.gz"
        self.source = root / "data"
        for p in (patch.object(boot, "BUNDLE", self.bundle),
                  patch.object(boot, "get_db_path", return_value=str(self.target))):
            p.start()
            self.addCleanup(p.stop)
        network = patch.object(boot.requests, "get")
        self.get = network.start()
        self.addCleanup(network.stop)
        self.get.side_effect = requests.ConnectionError("Offline")

    def test_offline_first_boot_in_custom_directory(self):
        raw = catalogue(self.source)
        self.bundle.write_bytes(gzip.compress(raw))
        boot.ensure_catalogue()
        self.assertEqual(self.target.read_bytes(), raw)
        self.assertTrue(boot.check_database_valid(str(self.target)))
        self.assertEqual(gzip.decompress(self.bundle.read_bytes()), raw)
        self.get.assert_not_called()

    def test_upgrade_newer_bundle_only(self):
        catalogue(self.target, "2026-02-01")
        fresh = catalogue(self.source)
        self.bundle.write_bytes(gzip.compress(fresh))
        boot.ensure_catalogue()
        self.assertEqual(self.target.read_bytes(), fresh)
        self.bundle.write_bytes(gzip.compress(catalogue(self.source.with_name("old"), "2025-01-01")))
        boot.ensure_catalogue()
        self.assertEqual(self.target.read_bytes(), fresh)
        self.get.assert_not_called()

    def test_corrupt_truncated_and_sparse_bundles_preserve_current(self):
        original = catalogue(self.target)
        for invalid in [gzip.compress(b"bad sqlite"), gzip.compress(original)[:-10],
                        gzip.compress(catalogue(self.source, count=2))]:
            self.bundle.write_bytes(invalid)
            boot.ensure_catalogue()
            self.assertEqual(self.target.read_bytes(), original)
        self.get.assert_not_called()

    def test_download_if_local_and_bundle_unusable(self):
        self.target.write_bytes(b"broken")
        raw = catalogue(self.source)
        self.get.side_effect = None
        response = self.get.return_value.__enter__.return_value
        response.iter_content.return_value = [gzip.compress(raw)]
        boot.ensure_catalogue()
        self.assertEqual(self.target.read_bytes(), raw)
        self.assertFalse(self.bundle.exists())

    def test_invalid_download_fails_without_deleting_original(self):
        self.target.write_bytes(b"broken")
        self.get.side_effect = None
        self.get.return_value.__enter__.return_value.iter_content.return_value = [gzip.compress(b"bad")]
        with self.assertRaises(RuntimeError):
            boot.ensure_catalogue()
        self.assertEqual(self.target.read_bytes(), b"broken")
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])

    def test_no_sources_does_not_initialize_empty_catalogue(self):
        with self.assertRaises(RuntimeError):
            boot.ensure_catalogue()
        self.assertFalse(self.target.exists())

    def test_atomic_failure_keeps_previous_file(self):
        previous = catalogue(self.target, "2025-01-01")
        self.bundle.write_bytes(gzip.compress(catalogue(self.source)))
        with patch.object(boot.os, "replace", side_effect=PermissionError()):
            boot.ensure_catalogue()
        self.assertEqual(self.target.read_bytes(), previous)
        self.get.assert_not_called()
