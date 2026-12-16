import unittest
from unittest.mock import patch
import httpx

import hosted_films
import main
from fastapi.testclient import TestClient


def fixture(page=1, pages=9):
    start = (page - 1) * 72
    films = [dict(slug=f"item-{n}", name=f"Film {n}", year=2001, rating=4.5)
             for n in range(start, min(start + 72, 620))]
    return dict(username="viewer", view="films", page=page, pages=pages,
                films=films, count=len(films), next_page=page + 1 if page < pages else None)


class HostedTests(unittest.IsolatedAsyncioTestCase):
    async def test_nine_pages(self):
        def handle(request):
            return httpx.Response(200, json=fixture(int(request.url.params["page"])))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            result = await hosted_films._pages(client, "viewer")
        self.assertEqual(len(result), 620)
        self.assertEqual(result[-1]["user_rating"], 4.5)

    async def test_reject_truncation_or_unrelated_data(self):
        for changes in (dict(next_page=None), dict(count=3), dict(pages=1000),
                        dict(username="other"), dict(page=2), dict(next_page=1)):
            def handle(request):
                return httpx.Response(200, json={**fixture(), **changes})
            async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
                self.assertIsNone(await hosted_films._pages(client, "viewer"))

    async def test_no_key_no_traffic(self):
        with patch.dict("os.environ", {"APISH_KEY": ""}), patch("hosted_films.httpx.AsyncClient") as client:
            self.assertIsNone(await hosted_films.hosted_films("viewer"))
            client.assert_not_called()


class HostedLookup(unittest.TestCase):
    def test_no_mac_required(self):
        rows = [dict(title="Film", slug="example", year=1999, user_rating=4)]
        with patch.object(main, "hosted_films", return_value=rows), \
                patch.object(main, "request_films") as worker, \
                patch.object(main, "get_user_films") as direct, \
                patch("scraper.get_films_by_slugs", return_value={}):
            r = TestClient(main.app).post("/analyze", json={"username":"viewer"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["is_partial_data"])
        worker.assert_not_called()
        direct.assert_not_called()
