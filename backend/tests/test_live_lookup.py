from unittest import TestCase
from unittest.mock import patch
from fastapi.testclient import TestClient
import main


class LookupTests(TestCase):
    def test_complete_profile_uses_same_catalogue(self):
        raw = [{'slug': 'one', 'title': 'One', 'year': 2021, 'user_rating': 4.5}]
        with patch.object(main, 'request_films', return_value=raw), \
                patch.object(main, 'get_user_films') as direct, \
                patch('scraper.get_films_by_slugs', return_value={
                    'one': {'letterboxd_watches': 1500000, 'user_rating': 1}
                }):
            result = TestClient(main.app).post('/analyze', json={'username': 'viewer'}).json()
        direct.assert_not_called()
        self.assertEqual(result['total_films'], 1)
        self.assertFalse(result['is_partial_data'])
        self.assertEqual(result['average_rating'], 4.5)
        self.assertEqual(result['most_mainstream_films'][0]['watches'], 1500000)

    def test_reject_path_before_dispatch(self):
        with patch.object(main, 'request_films') as worker, patch.object(main, 'get_user_films') as direct:
            r = TestClient(main.app).post('/analyze', json={'username': '../bad'})
        self.assertEqual(r.status_code, 400)
        worker.assert_not_called()
        direct.assert_not_called()

    def test_live_counts_survive_missing_catalogue_rows(self):
        raw = [
            dict(slug='one', title='One', year=2020, letterboxd_watches=124827),
            dict(slug='two', title='Two', year=2000),
            dict(slug='three', title='Three', year=2024, letterboxd_watches=1808),
        ]
        with patch.object(main, 'hosted_films', return_value=None), \
                patch.object(main, 'request_films', return_value=raw), \
                patch('scraper.get_films_by_slugs', return_value={}):
            result = TestClient(main.app).post('/analyze', json={'username': 'viewer'}).json()
        self.assertEqual(result['total_films'], 3)
        self.assertEqual(result['watch_count_coverage'], 2)
        self.assertEqual(result['median_watches'], 63317.5)
        self.assertEqual([f['watches'] for f in result['most_obscure_films']], [1808, 124827])
        self.assertIsNotNone(result['score_range'])
