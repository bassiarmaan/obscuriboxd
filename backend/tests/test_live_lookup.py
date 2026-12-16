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
