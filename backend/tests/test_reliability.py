import asyncio
from contextlib import closing
import sqlite3
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import main


class LiveBudgetTests(unittest.IsolatedAsyncioTestCase):
    async def test_direct_lookups_coalesce_and_release_slots(self):
        arrived, release = asyncio.Event(), asyncio.Event()

        async def load(username):
            arrived.set()
            await release.wait()
            return [{"title": "Film"}]

        with patch.object(main, "MAX_ACTIVE_PROFILES", 1), \
             patch.object(main, "request_films", return_value=None) as worker, \
             patch.object(main, "get_user_films", new=load):
            first = asyncio.create_task(main.shared_lookup("viewer"))
            await asyncio.wait_for(arrived.wait(), 1)
            second = asyncio.create_task(main.shared_lookup("viewer"))
            await asyncio.sleep(0)
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            with self.assertRaises(main.HTTPException) as error:
                await main.shared_lookup("other")
            self.assertEqual(error.exception.status_code, 503)
            release.set()
            self.assertEqual(await second, [{"title": "Film"}])
            worker.assert_awaited_once()
            self.assertFalse(main._pending)
            await main.shared_lookup("other")

    async def test_timeout_covers_worker_and_direct_lookup(self):
        async def stalled(username):
            await asyncio.Event().wait()

        for step in ("request_films", "get_user_films"):
            with patch.object(main, "LOOKUP_SECONDS", .03), \
                 patch.object(main, "request_films", return_value=None), \
                 patch.object(main, step, new=stalled):
                with self.assertRaises(asyncio.TimeoutError):
                    await asyncio.wait_for(main.shared_lookup("viewer"), 1)
                self.assertFalse(main._pending)


class ReadinessTests(unittest.TestCase):
    def test_reports_missing_stale_and_healthy_catalogue(self):
        with closing(sqlite3.connect(":memory:", check_same_thread=False)) as db:
            db.row_factory = sqlite3.Row
            client = TestClient(main.app)
            with patch.object(main, "get_db_connection", return_value=db), \
                 patch.object(main, "MIN_FILMS_WITH_WATCHES", 1):
                self.assertEqual(client.get("/ready").status_code, 503)
                db.execute("CREATE TABLE films(letterboxd_watches, updated_at)")
                db.execute("INSERT INTO films VALUES ('unknown', CURRENT_TIMESTAMP)")
                self.assertEqual(client.get("/ready").status_code, 503)
                db.execute("INSERT INTO films VALUES (15, datetime('now', '-15 days'))")
                stale = client.get("/ready")
                self.assertTrue(stale.json()["refresh_overdue"])
                self.assertEqual(stale.headers["cache-control"], "no-store")
                db.execute("UPDATE films SET updated_at=CURRENT_TIMESTAMP")
                fresh = client.get("/ready").json()
                self.assertFalse(fresh["refresh_overdue"])
                self.assertEqual(fresh["catalogue"]["measured"], 1)


class WaitForProfileTests(unittest.TestCase):
    def test_unavailable_or_saturated_only_signals_wait(self):
        client = TestClient(main.app)
        with patch.object(main, "request_films") as worker, patch.object(main, "get_user_films") as direct:
            for waiting, capacity in [(False, 8), (True, 0)]:
                with patch.object(main, "worker_waiting", return_value=waiting), \
                     patch.object(main, "MAX_ACTIVE_PROFILES", capacity):
                    r = client.post("/analyze", json={"username": "viewer", "resume": True})
                    self.assertEqual(r.status_code, 202)
                    self.assertEqual(r.headers["cache-control"], "no-store")
                    self.assertEqual(r.headers["retry-after"], "15")
            self.assertEqual(client.post("/analyze", json={"username":"../invalid","resume":True}).status_code, 400)
            worker.assert_not_awaited()
            direct.assert_not_awaited()

    def test_wait_stops_after_one_unsuccessful_attempt(self):
        with patch.object(main, "worker_waiting", return_value=True), \
             patch.object(main, "request_films", return_value=None) as worker, \
             patch.object(main, "get_user_films") as direct:
            r = TestClient(main.app).post("/analyze", json={"username": "viewer", "resume": True})
        self.assertEqual(r.status_code, 503)
        worker.assert_awaited_once_with("viewer")
        direct.assert_not_awaited()

    def test_successful_resume_returns_regular_profile(self):
        film = {"slug": "one", "title": "First", "year": 2020, "letterboxd_watches": 1748}
        with patch.object(main, "worker_waiting", return_value=True), \
             patch.object(main, "request_films", return_value=[film]) as worker, \
             patch("scraper.get_films_by_slugs", return_value={}), \
             patch.object(main, "get_user_films") as direct:
            r = TestClient(main.app).post("/analyze", json={"username": "viewer", "resume": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["total_films"], 1)
        self.assertFalse(r.json()["is_partial_data"])
        self.assertEqual(r.json()["median_watches"], 1748)
        worker.assert_awaited_once_with("viewer")
        direct.assert_not_awaited()
