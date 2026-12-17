import asyncio
import unittest
from unittest.mock import patch, call

from fastapi.testclient import TestClient

import main
from profile_health import ProfileHealth


class PassiveSignal(unittest.TestCase):
    def test_minimum_sample_time_span_recovery_and_expiry(self):
        hour = 0
        health = ProfileHealth(clock=lambda: hour * 3600)
        self.assertEqual(health.status(), "insufficient_data")
        for _ in range(9):
            health.record(complete=False)
        hour = 2
        self.assertEqual(health.status(), "insufficient_data")
        health.record(complete=False)
        self.assertEqual(health.status(), "degraded")
        health.record(complete=True)
        self.assertEqual(health.status(), "full_observed")
        hour = 24
        self.assertEqual(health.status(), "insufficient_data")
        hour = 26
        self.assertEqual(health.status(), "insufficient_data")
        self.assertFalse(health._hours)

    def test_burst_is_not_a_sustained_problem(self):
        health = ProfileHealth(clock=lambda: 100)
        for _ in range(100):
            health.record(complete=False)
        self.assertEqual(health.status(), "insufficient_data")

    def test_confirmed_outcomes_only_and_no_network_error_text(self):
        client = TestClient(main.app)
        for origin in ["request_films", "get_user_films"]:
            with self.subTest(origin=origin), patch.object(main, "profile_health") as health, \
                 patch.object(main, "request_films", return_value=None) as worker, \
                 patch.object(main, "get_user_films") as direct:
                lookup = worker if origin == "request_films" else direct
                for exception, code in [
                    (main.PrivateProfile, 403), (main.ProfileNotFound, 404),
                    (main.ProfileUnavailable, 503), (ConnectionError, 500),
                    (asyncio.TimeoutError, 504),
                ]:
                    lookup.side_effect = exception("privateuser404 host not found: example.invalid")
                    response = client.post("/analyze", json={"username": "privateuser404"})
                    self.assertEqual(response.status_code, code)
                    self.assertNotIn("example.invalid", response.text)
                if origin == "request_films":
                    direct.assert_not_awaited()
                self.assertEqual(health.record.call_args_list, [call(complete=False)] * 3)


class LookupSampling(unittest.IsolatedAsyncioTestCase):
    async def test_count_each_shared_attempt_once_and_ignore_resume(self):
        with patch.object(main, "profile_health") as health, \
             patch.object(main, "request_films", return_value=None), \
             patch.object(main, "get_user_films") as direct:
            for source in ("full_scrape", "rss_fallback", "partial_scrape"):
                direct.return_value = [{main.DATA_SOURCE_MARKER: source}]
                await asyncio.gather(main.shared_lookup("member"), main.shared_lookup("member"))
            direct.return_value = []
            await main.shared_lookup("empty")
            with self.assertRaises(main.HTTPException):
                await main.shared_lookup("member", resume=True)
            self.assertEqual(health.record.call_args_list, [
                call(complete=True), call(complete=False), call(complete=False)
            ])
