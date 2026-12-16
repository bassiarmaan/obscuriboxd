import unittest
from unittest.mock import AsyncMock, patch

import scraper


def page(slug, more=False):
    link = ('<a class="next" href="/member/films/page/2/">Older</a>' if more else
            '<div class="paginate-disabled"><span class="next">Older</span></div>')
    return (f'<html><body><div data-target-link="/film/{slug}/" data-item-name="Movie (1990)"></div>'
            f'<div class="pagination">{link}</div></body></html>')


class InteractivePagination(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = AsyncMock()
        self.client.__aenter__.return_value = self.client
        self.client.__aexit__.return_value = False
        for name, value in [('LetterboxdClient', lambda **kwargs: self.client),
                            ('PAGE_DELAY_SECONDS', 0), ('PAGE_DELAY_JITTER', 0)]:
            p = patch.object(scraper, name, value)
            p.start()
            self.addCleanup(p.stop)

    async def test_last_page_ends_the_run(self):
        self.client.fetch.side_effect = [page('one', True), page('two')]
        films, source = await scraper.get_user_film_list('member', interactive=True)
        self.assertEqual(source, 'full_scrape')
        self.assertEqual([film['slug'] for film in films], ['one', 'two'])
        self.assertEqual(self.client.fetch.await_count, 2)

    async def test_no_retries_on_block(self):
        self.client.fetch.side_effect = Exception('CLOUDFLARE_BLOCKED')
        with patch.object(scraper, 'get_user_films_from_rss', return_value=[{'slug': 'one'}]):
            films, source = await scraper.get_user_film_list('member', interactive=True)
        self.assertEqual(source, 'rss_fallback')
        self.client.fetch.assert_awaited_once()
        self.client.rewarm.assert_not_awaited()

    async def test_missing_or_repeated_page_never_counts_as_full(self):
        for second in [page('one', True), 'x' * 120, '', Exception('403 Forbidden'), TimeoutError()]:
            with self.subTest(second=second):
                self.client.fetch.side_effect = [page('one', True), second]
                films, source = await scraper.get_user_film_list('member', interactive=True)
                self.assertEqual(source, 'partial_scrape')
                self.assertEqual(len(films), 1)

    async def test_missing_user_never_falls_back(self):
        self.client.fetch.side_effect = Exception('404 Not Found')
        with patch.object(scraper, 'get_user_films_from_rss') as rss:
            with self.assertRaisesRegex(Exception, 'not found'):
                await scraper.get_user_film_list('member', interactive=True)
            rss.assert_not_awaited()

    async def test_mixed_posters_keep_ratings_local(self):
        self.client.fetch.return_value = """
        <ul class="poster-list">
          <li><div data-target-link="/film/one/" data-item-name="One (1991)"></div></li>
          <li data-film-slug="two">
            <p class="poster-viewingdata"><span class="rating rated-7"></span></p>
          </li>
          <li><a href="/film/three/"><img alt="Poster for Three (1993)"></a><p>★★½</p></li>
        </ul>
        <div class="pagination"><div class="paginate-disabled"><span class="next">Older</span></div></div>
        <aside><a href="/film/unrelated/">Other</a></aside>"""
        films, source = await scraper.get_user_film_list("member", interactive=True)
        self.assertEqual(source, "full_scrape")
        self.assertEqual([f["slug"] for f in films], ["one", "two", "three"])
        self.assertEqual([f["user_rating"] for f in films], [None, 3.5, 2.5])
        self.assertEqual(films[-1]["year"], 1993)
        self.assertEqual(self.client.fetch.await_count, 1)

    async def test_missing_or_duplicate_poster_is_partial_even_on_last_page(self):
        for extra in ["", '<div data-film-slug="one"></div>']:
            with self.subTest(extra=extra):
                self.client.fetch.return_value = f"""
                <ul class="grid">
                  <li class="griditem"><div data-target-link="/film/one/"></div></li>
                  <li class="griditem">{extra}</li>
                </ul>
                <div class="pagination">
                  <div class="paginate-disabled"><span class="next">Older</span></div>
                </div>"""
                films, source = await scraper.get_user_film_list("member", interactive=True)
                self.assertEqual(source, "partial_scrape")
                self.assertEqual([f["slug"] for f in films], ["one"])

    def test_navigation_links_are_not_watched_films(self):
        html = '<title>Letterboxd films</title><nav><a href="/film/other/">Other</a></nav>'
        self.assertEqual(scraper.parse_films_page(html), [])
