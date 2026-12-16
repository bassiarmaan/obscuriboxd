import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import database
import main


class FilmImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db_path = patch.object(database, "DB_PATH", os.path.join(temp.name, "test.db"))
        db_path.start()
        self.addCleanup(db_path.stop)
        database.init_database()
        with database.get_db_connection() as db:
            db.executemany(
                "INSERT INTO films(title, year, letterboxd_slug, letterboxd_watches) VALUES(?,?,?,?)",
                [("The Thing", 1982, "the-thing", 900000),
                 ("The Thing", 2011, "the-thing-2011", 550000),
                 ("Twin", 2001, "twin", 70000),
                 ("Twin", 2001, "twin-2", 80000)],
            )
        self.client = TestClient(main.app)

    def test_import_matches_and_does_not_scrape(self):
        films = [
            {"title": "THE THING", "year": 1982, "slug": None, "user_rating": 4.5},
            {"title": "Twin", "year": 2001, "slug": "twin-2", "user_rating": 3.5},
            {"title": "Twin", "year": 2001},
            {"title": "The Thing", "year": None},
            {"title": "Missing", "year": 2020},
        ]
        with patch.object(main, "get_user_films") as get_user_films:
            response = self.client.post("/analyze/import", json={"username": " Viewer ", "films": films})
            get_user_films.assert_not_called()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        result = response.json()
        self.assertEqual(result["username"], "viewer")
        self.assertEqual(result["data_source"], "export")
        self.assertFalse(result["is_partial_data"])
        self.assertIn("2 of 5", result["data_note"])
        self.assertEqual(result["average_rating"], 4)
        self.assertEqual(result["median_watches"], 490000)
        self.assertEqual(result["watch_count_coverage"], 2)
        self.assertEqual(result["score_range"], [5, 100])
        self.assertEqual(len(result["most_obscure_films"]), 2)
        self.assertEqual([f["watches"] for f in result["most_mainstream_films"]][:2], [900000, 80000])

    def test_invalid_inputs(self):
        for films in [[], [{"title": "   "}], [{"title": "Film", "user_rating": 6}]]:
            response = self.client.post("/analyze/import", json={"films": films})
            self.assertEqual(response.status_code, 422)
