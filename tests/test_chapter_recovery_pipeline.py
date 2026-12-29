"""Tests for the ranked read-only recovery pipeline."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import chapter_recovery_pipeline as pipeline
import chapter_discovery_run as runner


class RankedRecoveryTests(unittest.TestCase):
    def test_nested_review_inherits_show_and_marks_zero_timestamp(self):
        payload = {
            "feeds": [{
                "show": "Sample",
                "feed_url": "https://example.com/feed",
                "episodes": [{
                    "episode_title": "Episode A",
                    "status": "CONTENT_EXTRACTED_REQUIRES_REVIEW",
                    "timestamps": [],
                }],
            }]
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "review.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            index = pipeline.load_review_index(path)
        record = index[pipeline.episode_id("Sample", "Episode A")]
        self.assertEqual(record["timestamp_count"], 0)
        self.assertEqual(record["feed_url"], "https://example.com/feed")

    def test_flat_rss_preview_timestamp_evidence_enters_episode_ranking(self):
        preview = {
            "episodes": [
                {"show": "Sample", "episode_title": "Good",
                 "status": "TIMESTAMPS_VALIDATED_AGAINST_AUDIT_DURATION",
                 "accepted_timestamp_count": 4, "feed_url": "https://example.com/feed"},
                {"show": "Sample", "episode_title": "Empty",
                 "status": "EXACT_NOTES_FOUND_NO_USABLE_TIMESTAMPS",
                 "accepted_timestamp_count": 0, "feed_url": "https://example.com/feed"},
            ]
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "preview.json"
            path.write_text(json.dumps(preview), encoding="utf-8")
            index = pipeline.load_review_index(None, path)
        good = index[pipeline.episode_id("Sample", "Good")]
        empty = index[pipeline.episode_id("Sample", "Empty")]
        self.assertEqual(good["timestamp_count"], 4)
        self.assertEqual(empty["timestamp_count"], 0)
        self.assertEqual(good["feed_url"], "https://example.com/feed")
        good_rank = pipeline.rank_episode(
            {"show": "Sample", "episode_title": "Good"}, set(), index, {}, False
        )
        empty_rank = pipeline.rank_episode(
            {"show": "Sample", "episode_title": "Empty"}, set(), index, {}, False
        )
        self.assertEqual(good_rank[1], "TIMESTAMPED_RSS_NOTES")
        self.assertGreater(good_rank[0], empty_rank[0])

    def test_timestamp_bearing_sources_rank_above_known_empty_rss_notes(self):
        candidates = {"shows": [{"show": "Sample", "candidates": [{"feed_url": "https://example.com/feed"}]}]}
        reviewed = {
            pipeline.episode_id("Sample", "Empty"): {"timestamp_count": 0},
            pipeline.episode_id("Sample", "Good"): {"timestamp_count": 4},
        }
        empty = {"show": "Sample", "episode_title": "Empty"}
        good = {"show": "Sample", "episode_title": "Good"}
        empty_rank = pipeline.rank_episode(empty, pipeline.feed_shows(candidates), reviewed, {}, False)
        good_rank = pipeline.rank_episode(good, pipeline.feed_shows(candidates), reviewed, {}, False)
        self.assertGreater(good_rank[0], empty_rank[0])
        self.assertEqual(empty_rank[1], "RSS_DESCRIPTION_EXHAUSTED")
        self.assertEqual(good_rank[1], "TIMESTAMPED_RSS_NOTES")

    def test_structured_rss_chapters_are_top_priority(self):
        key = pipeline.episode_id("Sample", "Episode")
        rank = pipeline.rank_episode(
            {"show": "Sample", "episode_title": "Episode"},
            set(), {}, {key: True}, False,
        )
        self.assertEqual(rank[0], 120)
        self.assertEqual(rank[1], "STRUCTURED_RSS_CHAPTERS")

    def test_ranked_coverage_orders_high_yield_rows_first(self):
        payload = {"episodes": [
            {"show": "Sample", "episode_title": "Empty", "status": "NEEDS_PUBLIC_DISCOVERY"},
            {"show": "Sample", "episode_title": "Good", "status": "NEEDS_PUBLIC_DISCOVERY"},
            {"show": "Sample", "episode_title": "Done", "status": "ALREADY_CHAPTERED"},
        ]}
        candidates = {"shows": [{"show": "Sample", "candidates": [{"feed_url": "https://example.com/feed"}]}]}
        reviewed = {
            pipeline.episode_id("Sample", "Empty"): {"timestamp_count": 0},
            pipeline.episode_id("Sample", "Good"): {"timestamp_count": 3},
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "coverage.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            ranked, priorities = pipeline.build_ranked_coverage(
                path, candidates, reviewed, {}, False
            )
        self.assertEqual([row["episode_title"] for row in ranked["episodes"]],
                         ["Good", "Empty", "Done"])
        self.assertEqual(priorities[0]["tier"], "TIMESTAMPED_RSS_NOTES")

    def test_listening_priority_breaks_ties_after_source_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            coverage = root / "coverage.json"
            coverage.write_text(json.dumps({"episodes": [
                {"show": "Other Show", "episode_title": "Same evidence B",
                 "status": "NEEDS_PUBLIC_DISCOVERY"},
                {"show": "KSR", "episode_title": "Same evidence A",
                 "status": "NEEDS_PUBLIC_DISCOVERY"},
            ]}), encoding="utf-8")
            config = root / "priority.json"
            config.write_text(json.dumps({"version": 1, "shows": [
                {"name": "KSR", "listening_seconds": 3600, "aliases": ["KSR"]}
            ]}), encoding="utf-8")
            ranked, priorities = pipeline.build_ranked_coverage(
                coverage, {}, {}, {}, False, config
            )
        self.assertEqual(ranked["episodes"][0]["show"], "KSR")
        self.assertEqual(priorities[0]["listening_priority_seconds"], 3600)
        self.assertTrue(priorities[0]["priority_show"])

    def test_summary_reports_terminal_states_and_prior_reuse_unambiguously(self):
        report = {
            "queued_for_discovery": 259,
            "processed": 264,
            "prior_report_reused": 5,
            "deferred_for_resume": 0,
            "priority_tiers": {"AUTOMATIC_YOUTUBE_METADATA_SEARCH": 102},
            "episodes_without_verified_feed": 113,
            "source_registry": {
                "show_count": 61, "feed_count": 170,
                "priority_counts": {"HIGH": 2, "MEDIUM": 59},
            },
            "final_state_counts": {"CHAPTERS_FOUND": 5, "REVIEW_REQUIRED": 33,
                                   "SOURCE_DISCOVERY_INCOMPLETE": 226},
            "counts": {"CHAPTERS_FOUND": 5, "NEEDS_REVIEW": 33,
                       "NO_PUBLIC_CHAPTERS_FOUND": 226},
            "episodes": [{
                "status": "NEEDS_REVIEW",
                "final_state": "REVIEW_REQUIRED",
                "recovery_priority": {"priority": 85},
                "show": "Sample", "episode_title": "Episode A",
            }],
        }
        output = pipeline.summarize(report)
        self.assertIn("NEW_QUEUE=259", output)
        self.assertIn("PRIOR_REPORT_REUSED=5", output)
        self.assertIn("TOTAL_PROCESSED_INCLUDING_REUSED=264", output)
        self.assertIn('"REVIEW_REQUIRED": 33', output)
        self.assertIn("REVIEW_REQUIRED [NEEDS_REVIEW]: P85 Sample / Episode A", output)
        self.assertIn("SOURCE_REGISTRY_FEEDS=170", output)


    def test_pipeline_skips_reparsing_known_empty_rss_but_restores_global_state(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            coverage = root / "coverage.json"
            coverage.write_text(json.dumps({"episodes": [
                {"show": "Sample", "episode_title": "Empty",
                 "duration_seconds": 600, "status": "NEEDS_PUBLIC_DISCOVERY"},
                {"show": "Sample", "episode_title": "Fresh",
                 "duration_seconds": 600, "status": "NEEDS_PUBLIC_DISCOVERY"},
            ]}), encoding="utf-8")
            review = root / "review.json"
            review.write_text(json.dumps({"feeds": [{
                "show": "Sample", "episodes": [{
                    "episode_title": "Empty", "timestamp_count": 0,
                    "status": "CONTENT_EXTRACTED_REQUIRES_REVIEW",
                }]
            }]}), encoding="utf-8")
            candidates = root / "candidates.json"
            candidates.write_text(json.dumps({"shows": [{
                "show": "Sample", "candidates": [{"feed_url": "https://example.com/feed"}]
            }]}), encoding="utf-8")
            rss_preview = root / "rss-preview.json"
            rss_preview.write_text(json.dumps({"shows": [{
                "show": "Sample", "candidate_previews": [{
                    "feed_url": "https://example.com/feed",
                    "matched": [{"episode_title": "Empty", "has_chapters": False}]
                }]
            }]}), encoding="utf-8")
            cache = root / "cache.jsonl"
            report_path = root / "report.json"
            old = set(runner.KNOWN_NO_RSS_TIMESTAMPS)
            observed = {}

            def fake_run(ranked_path, explicit, candidate_data, accepted,
                         cache_path, limit, timeout, save_cache=False):
                ranked_data = json.loads(Path(ranked_path).read_text(encoding="utf-8"))
                observed["titles"] = [row["episode_title"] for row in ranked_data["episodes"]]
                observed["skip"] = set(runner.KNOWN_NO_RSS_TIMESTAMPS)
                return {
                    "queued_for_discovery": 2, "processed": 2,
                    "deferred_for_resume": 0, "episodes_without_verified_feed": 0,
                    "counts": {"NEEDS_REVIEW": 2}, "episodes": [],
                }

            with patch.object(runner, "run", side_effect=fake_run):
                report = pipeline.run_pipeline(
                    coverage, candidates, rss_preview, review, cache, report_path, 10, 5
                )
            self.assertIn(pipeline.episode_id("Sample", "Empty"), observed["skip"])
            self.assertEqual(observed["titles"], ["Fresh", "Empty"])
            self.assertEqual(runner.KNOWN_NO_RSS_TIMESTAMPS, old)
            self.assertFalse(report["cache_written"])
            self.assertFalse(report["media_modified"])
            self.assertTrue(report_path.is_file())
            self.assertEqual(json.loads(report_path.read_text(encoding="utf-8"))["pipeline"],
                             "RANKED_READ_ONLY_CHAPTER_RECOVERY")


if __name__ == "__main__":
    unittest.main()
