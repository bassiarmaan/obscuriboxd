import unittest

from scraper import parse_film_page


class GenreParserTests(unittest.TestCase):
    def test_mixed_genres_and_themes(self):
        html = """
        <a href="/films/genre/history/">History</a>
        <div id="tab-genres">
          <a class="text-slug" href="/films/theme/epic-heroes/">Epic heroes</a>
          <a href="/films/genre/action/">Action</a>
          <a class="text-slug" href="/films/genre/action/">Action</a>
          <a class="text-slug" href="/films/mini-theme/one/">Relationship comedy</a>
          <a class="text-slug" href="/films/genre/">Show all</a>
          <a href="https://letterboxd.com/films/genre/science-fiction/"><span>Science Fiction</span></a>
        </div>"""
        self.assertEqual(parse_film_page(html)["genres"], ["Action", "Science Fiction"])

    def test_unstyled_link_without_tab(self):
        html = '<a href="/films/genre/tv-movie/">TV Movie</a>'
        self.assertEqual(parse_film_page(html)["genres"], ["TV Movie"])

    def test_structured_genres(self):
        html = """
        <script type="application/ld+json">broken</script>
        <script type="application/ld+json">
          /* <![CDATA[ */
          {"@type":"Movie","genre":["Drama", "Crime", "Drama", null]}
          /* ]]> */
        </script>"""
        self.assertEqual(parse_film_page(html)["genres"], ["Drama", "Crime"])

    def test_graph_string(self):
        html = '''<script type="application/ld+json">
        {"@graph":[{"@type":"ItemList","genre":"Comedy"},{"@type":"Movie","genre":"Music, Drama"}]}
        </script>'''
        self.assertEqual(parse_film_page(html)["genres"], ["Music", "Drama"])

    def test_no_genres_does_not_overwrite_old_values(self):
        html = '<div id="tab-genres"><a class="text-slug" href="/films/theme/war/">War</a></div>'
        self.assertNotIn("genres", parse_film_page(html))

    def test_mixed_catalogue_values(self):
        from genres import clean_genres
        self.assertEqual(clean_genres(["Sci-Fi", "Song and dance", "Science Fiction",
                                       "WAR", "TV Movie", "Westerns", "Moving relationship stories"]),
                         ["Science Fiction", "War", "TV Movie"])
        self.assertEqual(clean_genres("Action"), [])
