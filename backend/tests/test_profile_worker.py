from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import profile_worker as worker


class WorkerTest(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.claim = Mock(status_code=200)
        self.claim.json.return_value = {"id": "abc-123", "username": "film_fan"}
        self.session.post.side_effect = [self.claim, Mock(status_code=204)]
        p = patch.object(worker, "get_user_film_list")
        self.fetch = p.start()
        self.addCleanup(p.stop)
        p = patch.object(worker, "known_slugs", return_value={"a"})
        self.known = p.start()
        self.addCleanup(p.stop)

    def result(self):
        worker.process_one(self.session)
        call = self.session.post.call_args
        self.assertEqual(call.args, (worker.BASE + "/result",))
        self.assertFalse(call.kwargs["allow_redirects"])
        return call.kwargs["json"]

    def test_public_fields_only(self):
        async def fake(*args, **kwargs):
            print("private")
            return [{"title": "A", "slug": "a", "year": 2001, "debug": "private"}], "full_scrape"

        self.fetch.side_effect = fake
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            self.assertEqual(self.result(), {"id": "abc-123", "films": [
                {"title": "A", "slug": "a", "year": 2001, "user_rating": None}
            ]})
        self.assertEqual(out.getvalue(), "")
        self.fetch.assert_awaited_once_with("film_fan", interactive=True)

    def test_confirmed_private_with_lease(self):
        self.claim.json.return_value.update(ack_required=True, lease_required=True, accepts_profile_status=True)
        self.session.post.side_effect = [self.claim, Mock(status_code=204), Mock(status_code=200)]
        self.fetch.side_effect = worker.PrivateProfile("film_fan should be omitted")
        self.assertEqual(self.result(), {"id": "abc-123", "status": "private"})

    def test_confirmed_missing(self):
        self.claim.json.return_value["accepts_profile_status"] = True
        self.fetch.side_effect = worker.ProfileNotFound("sensitive message")
        self.assertEqual(self.result(), {"id": "abc-123", "status": "not_found"})

    def test_old_server_receives_generic_release(self):
        self.fetch.side_effect = worker.PrivateProfile("sensitive message")
        self.assertEqual(self.result(), {"id": "abc-123", "films": []})

    def test_network_error_is_not_a_status(self):
        self.claim.json.return_value["accepts_profile_status"] = True
        self.fetch.side_effect = ConnectionError("private user not found")
        self.assertEqual(self.result(), {"id": "abc-123", "films": []})

    def test_bad_username(self):
        self.claim.json.return_value["username"] = "https://example.com"
        self.assertEqual(self.result()["films"], [])
        self.fetch.assert_not_awaited()

    def test_partial(self):
        self.fetch.return_value = ([{"slug": "a"}], "rss_fallback")
        self.assertEqual(self.result()["films"], [])

    def test_timeout(self):
        self.fetch.side_effect = TimeoutError()
        self.assertEqual(self.result()["films"], [])
        self.assertEqual(self.fetch.await_count, 1)

    def test_idle(self):
        self.claim.status_code = 204
        worker.process_one(self.session)
        self.session.post.assert_called_once_with(
            worker.BASE + "/claim", headers={"X-Worker-Ack": "1", "X-Worker-Lease": "1"}, timeout=35, allow_redirects=False
        )

    def test_acknowledge_before_fetch(self):
        self.claim.json.return_value["ack_required"] = True
        self.session.post.side_effect = [self.claim, Mock(status_code=204), Mock(status_code=200)]
        self.fetch.return_value = ([], "full_scrape")
        self.result()
        self.assertEqual(self.session.post.call_args_list[1].args, (worker.BASE + "/ack",))
        self.assertEqual(self.session.post.call_args_list[1].kwargs, {
            "json": {"id": "abc-123"}, "timeout": 4, "allow_redirects": False
        })
        self.fetch.assert_awaited_once()

    def test_expired_ack_does_not_fetch(self):
        self.claim.json.return_value["ack_required"] = True
        self.session.post.side_effect = [self.claim, Mock(status_code=409)]
        with self.assertRaises(RuntimeError):
            worker.process_one(self.session)
        self.fetch.assert_not_awaited()

    def test_no_redirect(self):
        self.claim.status_code = 307
        with self.assertRaises(RuntimeError):
            worker.process_one(self.session)
        self.fetch.assert_not_awaited()


    def test_stale_claim_is_idle(self):
        self.claim.status_code = 409
        worker.process_one(self.session)
        self.fetch.assert_not_awaited()

    def test_bad_payload_releases_job(self):
        self.session.post.side_effect = [self.claim, Mock(status_code=422), Mock(status_code=200)]
        self.fetch.return_value = ([{"slug": "a"}], "full_scrape")
        self.assertEqual(self.result(), {"id": "abc-123", "films": []})
        self.fetch.assert_awaited_once()

    def test_expired_lease_cancels_scrape(self):
        import asyncio
        cancelled = []

        async def waiting(*args, **kwargs):
            try:
                await asyncio.sleep(5)
            finally:
                cancelled.append(True)

        self.fetch.side_effect = waiting
        self.claim.json.return_value.update(ack_required=True, lease_required=True)
        self.session.post.side_effect = [
            self.claim, Mock(status_code=204), Mock(status_code=409), Mock(status_code=409)
        ]
        with patch.object(worker, "RENEW_INTERVAL", .01):
            self.assertEqual(self.result()["films"], [])
        self.assertEqual(self.session.post.call_args_list[2].args, (worker.BASE + "/renew",))
        self.assertEqual(cancelled, [True])


    def test_failure_log_omits_sensitive_data(self):
        self.fetch.side_effect = ValueError("abc-123 film_fan private-token")
        with self.assertLogs(worker._log, level="WARNING") as logs:
            self.result()
            worker.failure("result-rejected", 422)
        self.assertEqual([r.getMessage() for r in logs.records],
                         ["profile-error", "result-rejected HTTP 422"])

    def test_failure_log_is_optional(self):
        with patch.object(worker.Path, "mkdir", side_effect=OSError):
            worker.configure_failure_log()


class CountsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.films = [{"slug": s} for s in ("known", "unknown", "other", "../bad")]
        for target, name, value in [
            (worker, "known_slugs", Mock(return_value={"known"})),
            (worker, "_counts", worker.RecentCounts()),
            (worker, "LetterboxdClient", Mock()),
        ]:
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        from unittest.mock import AsyncMock, MagicMock
        self.client = MagicMock()
        worker.LetterboxdClient.return_value.__aenter__ = AsyncMock(return_value=self.client)
        worker.LetterboxdClient.return_value.__aexit__ = AsyncMock(return_value=False)
        self.client.fetch = AsyncMock()
        self.client.fetch.return_value = (
            '<div class="production-statistic -watches" aria-label="Watched by 1,234 members"></div>'
        )

    async def test_only_unknown_and_cached_by_slug(self):
        with patch.object(worker, "MAX_LOOKUPS", 1):
            await worker.fill_missing_counts(self.films)
        self.assertEqual(self.films[1]["letterboxd_watches"], 1234)
        self.assertNotIn("letterboxd_watches", self.films[0])
        replay = [{"slug": "unknown"}]
        await worker.fill_missing_counts(replay)
        self.assertEqual(replay[0]["letterboxd_watches"], 1234)
        self.client.fetch.assert_awaited_once_with(
            "https://letterboxd.com/csi/film/unknown/stats/", single_attempt=True
        )

    async def test_restart_reuses_verified_counts_without_any_network(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot.json"
            worker._counts = worker.RecentCounts(path)
            await worker.fill_missing_counts([{"slug": "replay", "user_rating": 4.0}])
            worker._counts.flush()
            worker._counts = worker.RecentCounts(path)
            worker._counts.load()
            self.client.fetch.reset_mock()
            sample = [{"slug": "replay", "user_rating": 2.0}]
            await worker.fill_missing_counts(sample)
            self.client.fetch.assert_not_awaited()
            self.assertEqual(sample, [{"slug": "replay", "user_rating": 2.0, "letterboxd_watches": 1234}])

    async def test_denial_stops_all_followup(self):
        self.client.fetch.side_effect = Exception("HTTP 429 error")
        await worker.fill_missing_counts(self.films)
        self.client.fetch.assert_awaited_once()
        self.assertFalse(worker._counts.rows)

    async def test_expired_cache_and_bad_slug(self):
        with patch("recent_counts.time.time", return_value=0):
            worker._counts.record("unknown", 3)
        await worker.fill_missing_counts([self.films[1], self.films[3]])
        self.client.fetch.assert_awaited_once()
        self.assertEqual(self.films[1]["letterboxd_watches"], 1234)
