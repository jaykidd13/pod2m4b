import json
import tempfile
import unittest
from pathlib import Path

import chapter_priority_plan as planner


class ChapterPriorityPlanTests(unittest.TestCase):
    def test_four_tiers_and_limit_after_ranking(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            recent = root / "recent.mp3"
            old = root / "old.mp3"
            recent.write_bytes(b"a")
            old.write_bytes(b"b")
            import os
            os.utime(recent, (200, 200))
            os.utime(old, (100, 100))
            rows = [
                {"show": "Other", "episode_title": "other timestamped", "duration_seconds": 100,
                 "source_chapter_count": 3, "source": str(old)},
                {"show": "Priority", "episode_title": "priority missing", "duration_seconds": 100,
                 "source": str(recent)},
                {"show": "Priority", "episode_title": "priority timestamped", "duration_seconds": 100,
                 "note_timestamp_count": 4, "source": str(old)},
                {"show": "Other", "episode_title": "other missing", "duration_seconds": 100,
                 "source": str(recent)},
            ]
            result = planner.plan(rows, {"priority"})
            self.assertEqual([r["priority_tier"] for r in result["episodes"]], [1, 2, 3, 4])
            self.assertEqual([r["episode_title"] for r in result["episodes"]],
                             ["priority timestamped", "other timestamped", "priority missing", "other missing"])
            limited = planner.plan(rows, {"priority"}, limit=2)
            self.assertEqual(limited["episodes_selected"], 2)
            self.assertEqual(limited["deferred_after_limit"], 2)
            self.assertTrue(limited["limit_applied_after_ranking"])
            self.assertTrue(all(r["download_time_is_publication_date"] is False for r in result["episodes"]))

    def test_publication_date_orders_priority_tiers_not_download_mtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            newer_pub_old_download = root / "newer-publication.mp3"
            older_pub_recent_download = root / "older-publication.mp3"
            newer_pub_old_download.write_bytes(b"a")
            older_pub_recent_download.write_bytes(b"b")
            import os
            # Deliberately make download times contradict publication dates.
            os.utime(newer_pub_old_download, (100, 100))
            os.utime(older_pub_recent_download, (200, 200))
            rows = [
                {"show": "Priority", "episode_title": "Tier 3 older publication",
                 "duration_seconds": 100, "publication_date": "2026-01-01",
                 "source": str(older_pub_recent_download)},
                {"show": "Priority", "episode_title": "Tier 3 newer publication",
                 "duration_seconds": 100, "publication_date": "2026-02-01",
                 "source": str(newer_pub_old_download)},
                {"show": "Priority", "episode_title": "Tier 1 older publication",
                 "duration_seconds": 100, "publication_date": "2026-01-01",
                 "source_chapter_count": 3, "source": str(older_pub_recent_download)},
                {"show": "Priority", "episode_title": "Tier 1 newer publication",
                 "duration_seconds": 100, "publication_date": "2026-02-01",
                 "source_chapter_count": 3, "source": str(newer_pub_old_download)},
            ]
            result = planner.plan(rows, {"priority"})
            self.assertEqual(
                [(row["priority_tier"], row["episode_title"]) for row in result["episodes"]],
                [
                    (1, "Tier 1 newer publication"),
                    (1, "Tier 1 older publication"),
                    (3, "Tier 3 newer publication"),
                    (3, "Tier 3 older publication"),
                ],
            )
            self.assertNotEqual(
                result["episodes"][0]["download_mtime_ns"],
                result["episodes"][1]["download_mtime_ns"],
            )

    def test_existing_chaptered_output_is_skipped(self):
        row = {"show": "Priority", "episode_title": "Done", "duration_seconds": 60,
               "source_chapter_count": 4, "existing_m4b": {"chapter_count": 12}}
        result = planner.plan([row], {"priority"})
        self.assertEqual(result["episodes"][0]["next_action"], "SKIP_ALREADY_CHAPTERED")

    def test_exact_cache_identity_is_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cache.jsonl"
            path.write_text(json.dumps({
                "cache_version": 1,
                "result": {"status": "CHAPTERS_FOUND", "show": "Priority",
                           "episode_title": "Episode", "duration_seconds": 120}
            }) + "\n")
            cache = planner.load_cache(path)
            result = planner.plan([{"show": "Priority", "episode_title": "Episode",
                                    "duration_seconds": 120}], {"priority"}, cache)
            self.assertEqual(result["episodes"][0]["discovery_cache_status"], "HIT")
            self.assertEqual(result["episodes"][0]["next_action"], "REUSE_DISCOVERY_CACHE")

    def test_invalid_priority_config_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "priority.json"
            path.write_text('{"priority_shows": "not-a-list"}')
            with self.assertRaises(ValueError):
                planner.load_priority_shows([], path)


if __name__ == "__main__":
    unittest.main()
