from contextlib import redirect_stderr, redirect_stdout
import io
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
        self.session.post.assert_called_once_with(worker.BASE + "/claim", timeout=35, allow_redirects=False)
        self.fetch.assert_not_awaited()

    def test_no_redirect(self):
        self.claim.status_code = 307
        with self.assertRaises(RuntimeError):
            worker.process_one(self.session)
        self.fetch.assert_not_awaited()
