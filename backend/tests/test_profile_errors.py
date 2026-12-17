import unittest
from unittest.mock import AsyncMock, patch, Mock

import scraper


class ProfileErrors(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = AsyncMock()
        self.client.__aenter__.return_value = self.client
        self.client.__aexit__.return_value = False
        self.rss = AsyncMock(return_value=[])
        for name, value in [
            ("LetterboxdClient", lambda **kwargs: self.client),
            ("get_user_films_from_rss", self.rss),
            ("PAGE_DELAY_SECONDS", 0),
            ("PAGE_DELAY_JITTER", 0),
        ]:
            p = patch.object(scraper, name, value)
            p.start()
            self.addCleanup(p.stop)

    async def lookup(self, username="member"):
        return await scraper.get_user_film_list(username, interactive=True)

    async def test_unreliable_network_text(self):
        for username in ["user404", "privateuser", "user403"]:
            with self.subTest(username=username):
                self.client.fetch.side_effect = ConnectionError(
                    f"Host not found at https://letterboxd.com/{username}/films/page/1/"
                )
                self.rss.side_effect = OSError("Address not found")
                with self.assertRaises(scraper.ProfileUnavailable):
                    await self.lookup(username)
        self.assertEqual(self.rss.await_count, 3)

    async def test_upstream_403_is_not_private(self):
        self.client.fetch.side_effect = Exception("CLOUDFLARE_BLOCKED: 403 Forbidden")
        self.rss.side_effect = scraper.ProfileUnavailable("RSS feed not found")
        with self.assertRaises(scraper.ProfileUnavailable):
            await self.lookup("privateuser")

    async def test_explicit_messages(self):
        self.client.fetch.return_value = "<p>This person’s profile is private.</p>"
        with self.assertRaises(scraper.PrivateProfile):
            await self.lookup("user404")
        self.client.fetch.return_value = "<p>Member hasn’t watched any films yet.</p>"
        with self.assertRaises(scraper.ProfileNotFound):
            await self.lookup()
        self.rss.assert_not_awaited()

    async def test_unrecognized_empty_output(self):
        for html in ["", "<h1>Oops</h1>", "<script>This profile is private</script>" + " " * 120]:
            self.client.fetch.return_value = html
            with self.assertRaises(scraper.ProfileUnavailable):
                await self.lookup()

    async def test_confirmed_http_404_on_first_and_later_page(self):
        missing = scraper._PageNotFound("404 Not Found: User or page does not exist")
        self.client.fetch.side_effect = missing
        with self.assertRaises(scraper.ProfileNotFound):
            await self.lookup()
        self.client.fetch.side_effect = [
            '<div data-target-link="/film/one/" data-item-name="One (1991)"></div>'
            '<div class="pagination"><a class="next" href="/member/films/page/2/">Older</a></div>',
            missing,
        ]
        rows, source = await self.lookup()
        self.assertEqual([r["slug"] for r in rows], ["one"])
        self.assertEqual(source, "partial_scrape")
        self.rss.assert_not_awaited()


class TransportStatus(unittest.IsolatedAsyncioTestCase):
    async def test_status_from_response_not_url(self):
        client = scraper.LetterboxdClient(warm=False)
        client._session = AsyncMock()
        client._session.get.return_value = Mock(status_code=404)
        with self.assertRaises(scraper._PageNotFound):
            await client._fetch_once("https://letterboxd.com/user404/films/page/1/")
