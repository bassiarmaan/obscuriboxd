import unittest
from itertools import product
from statistics import median

from calculator import calculate_obscurity_stats, calculate_obscurity_score, get_film_obscurity


def stats(*counts):
    return calculate_obscurity_stats(
        [{"letterboxd_watches": c, "year": 2021} for c in counts], "viewer"
    )


class MeasuredScores(unittest.TestCase):
    def test_country_count_includes_the_long_tail(self):
        films = [{"production_countries": [str(i)]} for i in range(15)]
        self.assertEqual(len(calculate_obscurity_stats(films, "viewer")["country_breakdown"]), 15)

    def test_only_dated_measured_records_contribute_to_snapshot_age(self):
        films = [{"letterboxd_watches": 374, "catalogue_date": "2026-04-30"},
                 {"letterboxd_watches": 501, "catalogue_date": "2025-08-10"},
                 {"letterboxd_watches": 77}, {"catalogue_date": "2024-01-01"}]
        self.assertEqual(calculate_obscurity_stats(films, "viewer")["oldest_catalogue_entry"], "2025-08-10")

    def test_no_data(self):
        self.assertIsNone(stats()["score_range"])
        self.assertEqual(get_film_obscurity({}), (None, "missing_data"))
        for result in (stats(), stats(None), stats(None, -1, False)):
            self.assertIsNone(result["median_watches"])
            self.assertIsNone(result["obscurity_score"])
            self.assertEqual(result["watch_count_coverage"], 0)
            self.assertEqual(result["most_obscure_films"], [])
            self.assertEqual(result["films_by_decade"], {})
        self.assertEqual(stats(None)["score_range"], [5, 100])

    def test_small_samples_and_zero(self):
        self.assertEqual(stats(0)["obscurity_score"], 100)
        self.assertEqual(stats(0, 2_000_000)["obscurity_score"], 45)
        self.assertEqual(stats(1, 2)["median_watches"], 1.5)
        self.assertIsNone(stats(0, 100)["score_range"])
        self.assertEqual(stats(0, None)["score_range"], [5, 100])

    def test_rank_raw_counts_even_on_curve_plateaus(self):
        r = stats(6_000_000, 9, None, 7, 3, 2, 0, 8_000_000)
        for picks in (r["most_obscure_films"], r["films_by_decade"]["2020s"]):
            self.assertEqual([f["watches"] for f in picks], [0, 2, 3, 7, 9])
        self.assertEqual([f["watches"] for f in r["most_mainstream_films"]],
                         [8_000_000, 6_000_000, 9, 7, 3])

    def test_preserve_metadata_and_use_same_bonus(self):
        films = [{"letterboxd_watches": 1_000_000},
                 {"year": 1955, "production_countries": ["Italy"],
                  "user_rating": 4, "genres": ["Drama"]}]
        result = calculate_obscurity_stats(films, "viewer")
        self.assertEqual(calculate_obscurity_score(films), (48, 1_000_000))
        self.assertEqual(result["obscurity_score"], 48)
        self.assertEqual(result["score_range"], [8, 62.3])
        self.assertEqual(result["total_films"], 2)
        self.assertEqual(result["average_rating"], 4)
        self.assertEqual(result["top_genres"], {"Drama": 1})
        self.assertEqual(result["decade_breakdown"], {"1950s": 1})

    def test_bounds_cover_all_completions_for_small_profiles(self):
        for counts in ([], [0], [13, 26], [0, 100000, 12000000], [999999, 3000000, 5, 20]):
            for missing in range(1, 4):
                result = stats(*counts, *([None] * missing))
                scores = [stats(*counts, *extra)["obscurity_score"] for extra in
                          product((0, 15000, 2000000, 99000000), repeat=missing)]
                self.assertEqual(result["score_range"], [min(scores), max(scores)])
                if counts:
                    self.assertEqual(result["median_watches"], median(counts))
