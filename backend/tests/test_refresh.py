import gzip
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import refresh_db as refresh


class WeeklyRefresh(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "films.db"
        self.archive = self.path.with_suffix(".db.gz")
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript("""
          CREATE TABLE films(id INTEGER PRIMARY KEY, letterboxd_slug TEXT UNIQUE NOT NULL,
             title TEXT NOT NULL, year INTEGER, letterboxd_watches INTEGER, director TEXT,
             genres TEXT, production_countries TEXT, poster_path TEXT,
             updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
          INSERT INTO films(letterboxd_slug, title, year, director, genres, letterboxd_watches)
          VALUES ('a','Old title',2025,'Director','["Drama"]',1200);
        """)
        self.original = self.path.read_bytes()
        self.archive.write_bytes(gzip.compress(self.original))
        for name in ["enrich_with_letterboxd_stats", "get_popular_film_slugs"]:
            p = patch.object(refresh, name)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)

    async def test_verified_changes_preserve_metadata(self):
        self.enrich_with_letterboxd_stats.return_value = [
            {"slug": "a", "letterboxd_watches": 1234, "genres": [], "director": None}
        ]
        await refresh.run(self.path, 100, 0)
        self.assertEqual(gzip.decompress(self.archive.read_bytes()), self.path.read_bytes())
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT title, director, genres, letterboxd_watches FROM films").fetchone(),
                             ("Old title", "Director", '["Drama"]', 1234))
        db.close()

    async def test_blocked_stats_leave_both_files_intact(self):
        self.enrich_with_letterboxd_stats.return_value = [{"slug": "a"}]
        with self.assertRaisesRegex(RuntimeError, "blocked"):
            await refresh.run(self.path, 100, 0)
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(gzip.decompress(self.archive.read_bytes()), self.original)

    async def test_incomplete_popular_list(self):
        self.get_popular_film_slugs.return_value = ["a"] * 72
        with self.assertRaisesRegex(RuntimeError, "Incomplete"):
            await refresh.run(self.path, 100, 1)
        self.enrich_with_letterboxd_stats.assert_not_called()

    def test_new_films_require_title_year_and_positive_counts(self):
        film = {"slug": "b", "title": "B", "year": 2025, "letterboxd_watches": 1234}
        for key in ["title", "year", "letterboxd_watches"]:
            self.assertFalse(refresh.save_verified(self.db, {**film, key: None}, True))
        self.assertTrue(refresh.save_verified(self.db, film, True))

    def test_rotates_older_titles_without_more_requests(self):
        self.db.executemany("""
            INSERT INTO films(letterboxd_slug, title, year, updated_at) VALUES (?,?,?,?)
        """, [(str(i), str(i), 2025, '2025-02-01') for i in range(4)]
            + [('old','Old',1980,'2001-01-01')])
        selected = refresh.select_updates(self.db, 2025, limit=5)
        self.assertEqual(len(selected), 5)
        self.assertIn("old", selected)

    async def test_stale_local_copy_rejected(self):
        self.db.execute("UPDATE films SET letterboxd_watches=NULL")
        self.db.commit()
        with self.assertRaisesRegex(RuntimeError, "production"):
            await refresh.run(self.path, 100, 0)
        self.enrich_with_letterboxd_stats.assert_not_called()

    def test_small_recent_cohort_after_year_rollover(self):
        self.db.execute("UPDATE films SET updated_at='2001-01-01'")
        self.db.execute("INSERT INTO films(letterboxd_slug, title, year) VALUES ('b','New',2026)")
        self.assertEqual(refresh.select_updates(self.db, 2026), ["b", "a"])
        self.assertEqual(refresh.select_updates(self.db, 2027), ["a"])
        self.db.execute("UPDATE films SET updated_at=CURRENT_TIMESTAMP")
        self.assertEqual(refresh.select_updates(self.db, 2026), ["b"])
        self.assertEqual(refresh.select_updates(self.db, 2027), [])

    def test_weekly_rotation_covers_both_cohorts_within_a_fixed_budget(self):
        self.db.execute("DELETE FROM films")
        self.db.executemany("""
            INSERT INTO films(letterboxd_slug, title, year, updated_at)
            VALUES (?, 'Example', ?, '2001-01-01')
        """, [(str(i), 2026 if i < 6 else 1980) for i in range(18)])
        seen = set()
        for week in range(3):
            selected = refresh.select_updates(self.db, 2026, limit=6)
            self.assertEqual(len(set(selected)), 6)
            self.assertFalse(seen.intersection(selected))
            self.db.executemany("UPDATE films SET updated_at=CURRENT_TIMESTAMP WHERE letterboxd_slug=?",
                                [(slug,) for slug in selected])
            seen.update(selected)
        self.assertEqual(len(seen), 18)

    async def test_tail_failure_does_not_block_healthy_refresh(self):
        self.db.executemany("""
            INSERT INTO films(letterboxd_slug, title, year) VALUES (?, 'Film', 2025)
        """, [(str(i),) for i in range(200)])

        async def enrich(batch):
            return [film if film["slug"] == "199" else {**film, "letterboxd_watches": 100}
                    for film in batch]

        self.enrich_with_letterboxd_stats.side_effect = enrich
        await refresh.refresh(self.db, 2025, 0)
        self.assertEqual(self.enrich_with_letterboxd_stats.await_count, 2)
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM films WHERE letterboxd_watches=100"
        ).fetchone()[0], 200)

    async def test_popular_overlap_vs_missing_page(self):
        # All 510 pages in 17 completed historical refreshes had 72 films.
        # Totals varied from 2,158 to 2,160 after cross-page deduplication.
        slugs = [str(i) for i in range(2160)]
        self.get_popular_film_slugs.return_value = slugs[:-72]
        with self.assertRaisesRegex(RuntimeError, "Incomplete"):
            await refresh.refresh(self.db, 2025, 30)
        self.enrich_with_letterboxd_stats.assert_not_called()

        async def enrich(batch):
            return [{**film, "title": "Film", "year": 2026, "letterboxd_watches": 100}
                    for film in batch]

        self.get_popular_film_slugs.return_value = slugs[:-2]
        self.enrich_with_letterboxd_stats.side_effect = enrich
        await refresh.refresh(self.db, 2025, 30)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM films").fetchone()[0], 2159)
