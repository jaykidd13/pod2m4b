import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import chapter_batch_coverage as coverage
import listening_priority_planner as planner


class ListeningPriorityPlannerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source_recent = self.root / "recent.mp3"
        self.source_old = self.root / "old.mp3"
        self.source_recent.write_bytes(b"audio")
        self.source_old.write_bytes(b"audio")
        self.source_recent.touch()
        self.source_old.touch()
        self.config = self.root / "priority.json"
        self.config.write_text(json.dumps({"version": 1, "shows": [
            {"name": "KSR", "listening_seconds": 3628800, "aliases": ["KSR", "Kentucky Sports Radio"]},
            {"name": "Cinephobe", "listening_seconds": 414000, "aliases": ["Cinephobe"]}
        ]}), encoding="utf-8")
        self.coverage = self.root / "coverage.json"

    def tearDown(self):
        self.temp.cleanup()

    def row(self, show, title, source, notes=0, status="NEEDS_PUBLIC_DISCOVERY", existing=None):
        if status == "NEEDS_PUBLIC_DISCOVERY" and notes >= 2:
            status = "SOURCE_CHAPTERS_AVAILABLE"
        return {"show": show, "episode_title": title, "source": str(source),
                "duration_seconds": 600, "note_timestamp_count": notes,
                "source_chapter_count": 0, "status": status,
                "existing_m4b": existing}

    def write_rows(self, rows):
        self.coverage.write_text(json.dumps({"episodes": rows}), encoding="utf-8")

    def test_all_four_priority_tiers_and_existing_output(self):
        rows = [
            self.row("Other Show", "General", self.source_old),
            self.row("KSR", "Priority no notes", self.source_recent),
            self.row("Other Show", "Timestamped", self.source_old, notes=4),
            self.row("KSR", "KSR timestamped", self.source_recent, notes=3),
            self.row("Already", "Done", self.source_old, status="ALREADY_CHAPTERED",
                     existing={"chapter_count": 8}),
        ]
        self.write_rows(rows)
        report = planner.plan(self.coverage, self.config)
        self.assertEqual([r["tier_name"] for r in report["episodes"]], [
            "ALREADY_COMPLETE", "PRIORITY_SHOW_TIMESTAMPED", "OTHER_TIMESTAMPED",
            "PRIORITY_SHOW_RECOVERY", "GENERAL_RECOVERY"])
        self.assertTrue(report["read_only"])
        self.assertFalse(report["media_modified"])
        self.assertFalse(report["sidecars_written"])

    def test_actual_coverage_classifier_output_flows_into_planner(self):
        audit_row = {
            "show": "Kentucky Sports Radio",
            "title": "Real-shape episode",
            "source": str(self.source_recent),
            "duration_seconds": 600,
            "date": "2026-12-25",
            "date_source": "verified_feed",
            "status": "READY",
            "chapter_timestamps": 3,
            "source_chapters": [],
            "issues": [],
        }
        coverage_row = coverage.classify(audit_row, [], 5.0)
        self.assertEqual(coverage_row["status"], "SOURCE_CHAPTERS_AVAILABLE")
        self.write_rows([coverage_row])
        row = planner.plan(self.coverage, self.config)["episodes"][0]
        self.assertEqual(row["tier_name"], "PRIORITY_SHOW_TIMESTAMPED")
        self.assertEqual(row["publication_date"], "2026-12-25")
        self.assertEqual(row["publication_date_source"], "verified_feed")

    def test_production_config_includes_kentucky_sports_radio_alias(self):
        production_config = Path(__file__).resolve().parents[1] / "listening_priority.json"
        loaded = planner.load_priority_config(production_config)
        self.assertEqual(loaded["aliases"][planner.normalize_show("Kentucky Sports Radio")]["name"], "KSR")
        self.assertEqual(loaded["aliases"][planner.normalize_show("Kentucky Sports Radio")]["listening_seconds"], 3628800)

    def test_review_status_blocks_unverified_timestamp_counts(self):
        self.write_rows([self.row("KSR", "Rejected notes", self.source_recent,
                                  notes=8, status="NEEDS_REVIEW")])
        row = planner.plan(self.coverage, self.config)["episodes"][0]
        self.assertEqual(row["tier_name"], "SOURCE_REVIEW_HOLD")
        self.assertEqual(row["next_action"], "HOLD_FOR_REVIEW")
        self.assertFalse(row["cached_chapters"])

    def test_existing_unchaptered_output_is_held_not_rebuilt(self):
        self.write_rows([self.row("KSR", "Existing incomplete", self.source_recent,
                                  notes=4, existing={"chapter_count": 1})])
        row = planner.plan(self.coverage, self.config)["episodes"][0]
        self.assertEqual(row["tier_name"], "OUTPUT_REVIEW_HOLD")
        self.assertEqual(row["next_action"], "HOLD_FOR_REVIEW")
        self.assertEqual(planner.plan(self.coverage, self.config)["counts"]["OUTPUT_REVIEW_HOLD"], 1)

    def test_review_holds_are_ranked_after_all_actionable_work(self):
        rows = [
            self.row("KSR", "Output hold", self.source_recent,
                     existing={"chapter_count": 1}),
            self.row("Other", "Source hold", self.source_old,
                     status="NEEDS_REVIEW"),
            self.row("Other", "General recovery", self.source_old),
            self.row("Other", "Timestamped", self.source_old, notes=3),
            self.row("KSR", "Priority recovery", self.source_recent),
            self.row("KSR", "Priority timestamped", self.source_recent, notes=3),
        ]
        self.write_rows(rows)
        planned = planner.plan(self.coverage, self.config)["episodes"]
        names = [row["tier_name"] for row in planned]
        self.assertEqual(names, [
            "PRIORITY_SHOW_TIMESTAMPED",
            "OTHER_TIMESTAMPED",
            "PRIORITY_SHOW_RECOVERY",
            "GENERAL_RECOVERY",
            "OUTPUT_REVIEW_HOLD",
            "SOURCE_REVIEW_HOLD",
        ])
        self.assertEqual([row["tier"] for row in planned], [1, 2, 3, 4, 5, 6])
        self.assertTrue(all(row["next_action"] == "HOLD_FOR_REVIEW"
                            for row in planned[-2:]))

    def test_priority_alias_and_kSR_listening_rank(self):
        self.write_rows([
            self.row("Kentucky Sports Radio", "KSR Ep", self.source_recent),
            self.row("Cinephobe", "Cinephobe Ep", self.source_recent),
        ])
        rows = planner.plan(self.coverage, self.config)["episodes"]
        self.assertEqual(rows[0]["show"], "Kentucky Sports Radio")
        self.assertEqual(rows[0]["listening_priority_seconds"], 3628800)

    def test_missing_download_mtime_does_not_promote_to_tier_one(self):
        self.write_rows([self.row("KSR", "No path", self.root / "missing.mp3", notes=3)])
        row = planner.plan(self.coverage, self.config)["episodes"][0]
        self.assertEqual(row["tier"], 2)
        self.assertEqual(row["download_timestamp"], None)
        self.assertEqual(row["download_timestamp_source"], "source_path_unavailable")


    def test_old_priority_download_does_not_enter_recent_timestamp_tier(self):
        now = datetime(2026, 12, 26, tzinfo=timezone.utc)
        old = now - timedelta(days=45)
        os.utime(self.source_old, (old.timestamp(), old.timestamp()))
        self.write_rows([self.row("KSR", "Old but timestamped", self.source_old, notes=2)])
        row = planner.plan(self.coverage, self.config, now=now)["episodes"][0]
        self.assertEqual(row["tier"], 2)
        self.assertEqual(row["tier_name"], "OTHER_TIMESTAMPED")

    def test_download_mtime_is_separate_from_publication_date(self):
        self.write_rows([self.row("KSR", "Date", self.source_recent, notes=2)])
        row = planner.plan(self.coverage, self.config)["episodes"][0]
        self.assertIsNone(row["publication_date"])
        self.assertIn("source_file_mtime_download_provenance", row["download_timestamp_source"])

    def test_cached_chapters_are_reused_by_exact_identity_and_duration(self):
        cache = self.root / "cache.jsonl"
        cache.write_text(json.dumps({"cache_version": 1, "key": "x", "result": {
            "status": "CHAPTERS_FOUND", "show": "KSR", "episode_title": "Cached episode",
            "duration_seconds": 600, "chapters": [{"start_seconds": 0}, {"start_seconds": 20}]
        }}) + "\n", encoding="utf-8")
        self.write_rows([self.row("KSR", "Cached episode", self.source_recent)])
        row = planner.plan(self.coverage, self.config, cache)["episodes"][0]
        self.assertTrue(row["cached_chapters"])
        self.assertEqual(row["tier"], 1)

    def test_cache_ambiguity_is_not_accepted(self):
        cache = self.root / "cache.jsonl"
        record = {"cache_version": 1, "result": {"status": "CHAPTERS_FOUND",
                  "show": "KSR", "episode_title": "Same", "duration_seconds": 600,
                  "chapters": [{"start_seconds": 0}, {"start_seconds": 10}]}}
        cache.write_text(json.dumps(record) + "\n" + json.dumps(record) + "\n", encoding="utf-8")
        self.write_rows([self.row("KSR", "Same", self.source_recent)])
        row = planner.plan(self.coverage, self.config, cache)["episodes"][0]
        self.assertFalse(row["cached_chapters"])
        self.assertEqual(row["tier"], 3)

    def test_limit_is_applied_after_ranking(self):
        self.write_rows([
            self.row("Other", "first input but general", self.source_old),
            self.row("KSR", "priority input last", self.source_recent),
        ])
        report = planner.plan(self.coverage, self.config, limit=1)
        self.assertEqual(report["episodes"][0]["episode_title"], "priority input last")
        self.assertEqual(report["deferred"], 1)

    def test_invalid_priority_config_rejects_alias_collision(self):
        self.config.write_text(json.dumps({"version": 1, "shows": [
            {"name": "One", "listening_seconds": 10, "aliases": ["Same"]},
            {"name": "Two", "listening_seconds": 20, "aliases": ["Same"]}
        ]}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "ambiguous priority alias"):
            planner.plan(self.coverage, self.config)


if __name__ == "__main__":
    unittest.main()
