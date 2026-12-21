"""Tests for read-only RSS chapter recovery preview."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import rss_chapter_preview as preview


class RssChapterPreviewTests(unittest.TestCase):
    def test_feed_mapping_requires_http_url_and_unique_show(self):
        self.assertEqual(
            preview.parse_feed_mapping(["Sample=https://example.test/feed.xml"]),
            {"Sample": "https://example.test/feed.xml"},
        )
        with self.assertRaises(ValueError):
            preview.parse_feed_mapping(["Sample=file:///tmp/feed.xml"])
        with self.assertRaises(ValueError):
            preview.parse_feed_mapping([
                "Sample=https://one.test/feed.xml",
                "Sample=https://two.test/feed.xml",
            ])

    def test_exact_notes_are_parsed_and_checked_against_audit_duration(self):
        episode = {
            "show": "Sample", "title": "Exact Episode",
            "duration_seconds": 600.0, "status": "NO_SHOW_NOTES",
        }
        notes = "00:00 Intro\n01:15 First topic\n08:30 Second topic"
        with patch.object(
            preview.pod2m4b, "_pod2m4b_fetch_rss_notes", return_value=notes
        ):
            result = preview.inspect_episode(episode, "https://example.test/feed.xml")
        self.assertEqual(result["status"], "TIMESTAMPS_VALIDATED_AGAINST_AUDIT_DURATION")
        self.assertEqual(result["accepted_timestamp_count"], 3)
        self.assertEqual(result["chapters"][1]["time_seconds"], 75.0)

    def test_out_of_range_timestamp_requires_review(self):
        episode = {
            "show": "Sample", "title": "Exact Episode",
            "duration_seconds": 100.0, "status": "NO_SHOW_NOTES",
        }
        with patch.object(
            preview.pod2m4b, "_pod2m4b_fetch_rss_notes",
            return_value="00:00 Intro\n02:00 Beyond duration",
        ):
            result = preview.inspect_episode(episode, "https://example.test/feed.xml")
        self.assertEqual(result["status"], "REVIEW_REQUIRED")
        self.assertIn("out_of_range_timestamp", result["issues"])

    def test_ambiguous_and_unmatched_titles_are_not_fetched(self):
        with tempfile.TemporaryDirectory() as directory:
            audit = Path(directory) / "audit.json"
            audit.write_text(json.dumps({"episodes": [{
                "show": "Sample", "title": "Episode A",
                "duration_seconds": 60, "status": "NO_SHOW_NOTES",
            }]}), encoding="utf-8")
            preview_result = {
                "complete": True, "matched": [],
                "unmatched": ["Episode A"],
                "ambiguous": [{"episode_title": "Episode A"}],
            }
            with patch.object(
                preview.pod2m4b, "_pod2m4b_preview_rss_matches",
                return_value=preview_result,
            ), patch.object(
                preview.pod2m4b, "_pod2m4b_fetch_rss_notes"
            ) as fetch_notes:
                result = preview.build_preview(
                    audit, {"Sample": "https://example.test/feed.xml"}
                )
            fetch_notes.assert_not_called()
            self.assertEqual(result["episodes"][0]["status"], "UNMATCHED_OR_AMBIGUOUS")
            self.assertFalse(result["media_modified"])
            self.assertFalse(result["notes_applied"])

    def test_preview_reads_audit_duration_and_never_writes_media(self):
        with tempfile.TemporaryDirectory() as directory:
            audit = Path(directory) / "audit.json"
            audit.write_text(json.dumps({"episodes": [{
                "show": "Sample", "title": "Exact Episode",
                "duration_seconds": 300, "status": "NO_SHOW_NOTES",
            }]}), encoding="utf-8")
            feed_result = {
                "complete": True,
                "matched": [{"episode_title": "Exact Episode", "has_notes": True}],
                "unmatched": [], "ambiguous": [],
            }
            with patch.object(
                preview.pod2m4b, "_pod2m4b_preview_rss_matches",
                return_value=feed_result,
            ), patch.object(
                preview.pod2m4b, "_pod2m4b_fetch_rss_notes",
                return_value="00:00 Intro\n01:00 Segment",
            ):
                result = preview.build_preview(
                    audit, {"Sample": "https://example.test/feed.xml"}
                )
            self.assertEqual(result["counts"]["TIMESTAMPS_VALIDATED_AGAINST_AUDIT_DURATION"], 1)
            self.assertFalse(result["media_modified"])
            self.assertFalse(result["notes_applied"])


if __name__ == "__main__":
    unittest.main()
