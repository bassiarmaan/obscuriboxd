import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from recent_counts import RecentCounts


class RecentCountsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "private/snapshot.json"
        self.counts = RecentCounts(self.path, limit=2)
        clock = patch("recent_counts.time.time", return_value=3601)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def restart(self):
        c = RecentCounts(self.path, limit=2)
        c.load()
        return c

    def test_restart_preserves_zero_and_exact_count_until_expiry(self):
        self.counts.record("film-first", 0)
        self.counts.record("film-other", 6593)
        self.counts.flush()
        self.assertNotIn("film-", self.path.read_text())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        replay = self.restart()
        self.assertEqual(replay.get("film-first"), 0)
        self.assertEqual(replay.get("film-other"), 6593)
        self.clock.return_value += 86400
        self.assertIsNone(replay.get("film-first"))
        replay.flush()
        self.assertEqual(json.loads(self.path.read_text()), {})

    def test_rejects_invalid_and_evicts_oldest_bucket(self):
        self.counts.record("one", 1)
        self.clock.return_value += 3600
        self.counts.record("two", 2)
        self.counts.record("three", 3)
        for invalid in (-1, None, 1.2, True, 10_000_000_001):
            self.counts.record("other", invalid)
        self.counts.flush()
        self.assertEqual(len(self.restart().rows), 2)
        self.assertIsNone(self.counts.get("one"))
        self.assertEqual(self.counts.get("three"), 3)

    def test_write_error_preserves_previous_snapshot_and_allows_retry(self):
        self.counts.record("film", 42)
        self.counts.flush()
        self.counts.record("film", 43)
        with patch.object(Path, "replace", side_effect=OSError), self.assertRaises(OSError):
            self.counts.flush()
        self.assertEqual(self.restart().get("film"), 42)
        self.counts.flush()
        self.assertEqual(self.restart().get("film"), 43)

    def test_invalid_records_and_future_timestamps_ignored(self):
        self.path.parent.mkdir()
        self.path.write_text(json.dumps({"a"*64: [9999999, 20], "b"*64:[4000, True]}))
        self.assertFalse(self.restart().rows)
        self.path.write_bytes(b"invalid")
        with self.assertRaises(ValueError):
            self.restart()
