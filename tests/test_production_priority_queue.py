"""Production queue ordering follows listening priority and verified dates."""
import importlib.machinery
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch
import sys

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader(
    "pod2m4b_priority_queue_test", str(ROOT / "pod2m4b")
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


class ProductionPriorityQueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = pod2m4b.listening_priority_planner.load_priority_config(
            ROOT / "listening_priority.json"
        )
        cls.now = 1_798_560_000.0

    def episode(self, show, title, date, download_age_days, timestamp_count):
        return {
            "show": show,
            "title": title,
            "publication_date": date,
            "duration_ms": 3_600_000,
            "download_mtime": self.now - download_age_days * 86400,
            "subchapters": [(0, "Opening")] * timestamp_count,
            "info": {},
            "path": Path("/fixture") / (title + ".mp3"),
        }

    def key(self, episode):
        return pod2m4b._pod2m4b_listening_priority_sort_key(
            episode, self.config, self.now
        )

    def test_four_tiers_precede_publication_date(self):
        rows = [
            self.episode("Other Show", "general recovery", "2026-12-29", 1, 0),
            self.episode("KSR", "priority recovery", "2026-12-01", 1, 0),
            self.episode("Other Show", "timestamped", "2026-12-20", 60, 2),
            self.episode("KSR", "priority recent timestamped", "2026-12-01", 1, 2),
        ]
        ordered = sorted(rows, key=self.key)
        self.assertEqual(
            [self.key(row)[0] for row in ordered], [1, 2, 3, 4]
        )
        self.assertEqual(
            [row["title"] for row in ordered],
            ["priority recent timestamped", "timestamped",
             "priority recovery", "general recovery"],
        )

    def test_cumulative_listening_priority_precedes_date_within_priority_tier(self):
        rows = [
            self.episode("Cinephobe", "Cinephobe newer", "2026-12-29", 1, 2),
            self.episode("KSR", "KSR older", "2026-12-01", 1, 2),
        ]
        self.assertEqual(
            [row["show"] for row in sorted(rows, key=self.key)],
            ["KSR", "Cinephobe"],
        )

    def test_publication_date_not_download_mtime_orders_episodes_within_show(self):
        rows = [
            self.episode("KSR", "older pub but newest download", "2026-12-01", 1, 2),
            self.episode("KSR", "newer pub", "2026-12-20", 20, 2),
        ]
        self.assertEqual(
            [row["title"] for row in sorted(rows, key=self.key)],
            ["newer pub", "older pub but newest download"],
        )

    def test_nonpriority_timestamped_episode_precedes_priority_recovery(self):
        priority_missing = self.episode("KSR", "missing", "2026-12-28", 1, 0)
        other_timestamped = self.episode("Other", "timestamped", "2026-12-01", 60, 2)
        self.assertLess(self.key(other_timestamped), self.key(priority_missing))

    def test_batch_limit_rejects_more_than_ten(self):
        with patch.object(sys, "argv", ["pod2m4b", "--limit", "11"]):
            with self.assertRaises(SystemExit) as raised:
                pod2m4b.main()
        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
