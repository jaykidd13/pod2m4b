"""Tests for read-only batch chapter coverage scanning."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import chapter_batch_coverage as batch


def episode(title, status="NO_SHOW_NOTES", timestamps=0, show="Sample", duration=600):
    return {
        "show": show, "title": title, "source": f"/audio/{show}/{title}.mp3",
        "duration_seconds": duration, "status": status,
        "chapter_timestamps": timestamps, "issues": [],
    }


class ChapterBatchCoverageTests(unittest.TestCase):
    def test_exact_m4b_match_with_chapters_is_already_chaptered(self):
        row = episode("Nate Bargatze", status="READY", timestamps=9)
        outputs = [{
            "path": "/out/Sample/nate.m4b", "title": "Nate Bargatze",
            "show": "Sample", "duration_seconds": 600.2, "chapter_count": 9,
        }]
        result = batch.classify(row, outputs, 5)
        self.assertEqual(result["status"], "ALREADY_CHAPTERED")
        self.assertEqual(result["existing_m4b"]["chapter_count"], 9)

    def test_embedded_source_chapters_are_detected_without_show_notes(self):
        row = episode("Embedded")
        row["source_chapters"] = [
            {"start_ms": 0, "title": "Intro"},
            {"start_ms": 120000, "title": "Segment"},
        ]
        result = batch.classify(row, [], 5)
        self.assertEqual(result["status"], "SOURCE_CHAPTERS_AVAILABLE")
        self.assertEqual(result["source_chapter_count"], 2)
        self.assertEqual(result["source_chapter_titles"], ["Intro", "Segment"])

    def test_title_only_single_chapter_m4b_is_not_complete(self):
        row = episode("Sam Tallent")
        outputs = [{
            "path": "/out/Sample/sam.m4b", "title": "Sam Tallent",
            "show": "Sample", "duration_seconds": 600, "chapter_count": 1,
        }]
        self.assertEqual(batch.classify(row, outputs, 5)["status"], "NEEDS_PUBLIC_DISCOVERY")

    def test_coverage_preserves_verified_publication_date_provenance(self):
        source = episode("Dated episode")
        source["date"] = "2026-12-01"
        source["date_source"] = "apple_discovered_rss"
        result = batch.classify(source, [], 5)
        self.assertEqual(result["publication_date"], "2026-12-01")
        self.assertEqual(result["publication_date_source"], "apple_discovered_rss")

    def test_source_timestamps_are_available_when_no_m4b_exists(self):
        result = batch.classify(episode("Timestamped", "READY", 4), [], 5)
        self.assertEqual(result["status"], "SOURCE_CHAPTERS_AVAILABLE")

    def test_missing_chapters_are_queued_for_public_discovery(self):
        result = batch.classify(episode("Sam Tallent"), [], 5)
        self.assertEqual(result["status"], "NEEDS_PUBLIC_DISCOVERY")

    def test_ambiguous_duplicate_output_matches_require_review(self):
        row = episode("Duplicate")
        outputs = [
            {"title": "Duplicate", "show": "Sample", "duration_seconds": 600, "chapter_count": 0},
            {"title": "Duplicate", "show": "Sample", "duration_seconds": 600.1, "chapter_count": 0},
        ]
        self.assertEqual(batch.classify(row, outputs, 5)["status"], "NEEDS_REVIEW")

    def test_mismatched_show_or_duration_is_not_matched(self):
        row = episode("Same title", show="Sample")
        outputs = [
            {"title": "Same title", "show": "Other", "duration_seconds": 600, "chapter_count": 8},
            {"title": "Same title", "show": "Sample", "duration_seconds": 700, "chapter_count": 8},
        ]
        self.assertEqual(batch.classify(row, outputs, 5)["status"], "NEEDS_PUBLIC_DISCOVERY")

    def test_invalid_and_incomplete_audit_rows_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "audit.json"
            path.write_text(json.dumps({"episodes": [episode("Bad", duration="unknown")]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "invalid duration"):
                batch.load_audit(path)

    def test_report_is_read_only_and_counts_each_source_audio_row(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            audit = root / "audit.json"
            audit.write_text(json.dumps({"episodes": [
                episode("Sam Tallent"),
                episode("Nate Bargatze", "READY", 9),
                episode("Part Two", "READY", 3),
            ]}), encoding="utf-8")
            report = batch.build_report(audit)
            self.assertEqual(report["episodes_scanned"], 3)
            self.assertEqual(report["counts"]["NEEDS_PUBLIC_DISCOVERY"], 1)
            self.assertEqual(report["counts"]["SOURCE_CHAPTERS_AVAILABLE"], 2)
            self.assertTrue(report["read_only"])
            self.assertFalse(report["media_modified"])
            self.assertFalse(report["sidecars_written"])
            self.assertEqual(list(root.iterdir()), [audit])

    def test_m4b_inventory_uses_ffprobe_and_does_not_touch_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "Show"
            output.mkdir()
            m4b = output / "Episode.m4b"
            m4b.write_bytes(b"placeholder")
            completed = type("Result", (), {"stdout": json.dumps({
                "format": {"duration": "600", "tags": {"title": "Episode", "album": "Show"}},
                "chapters": [{"id": 0}, {"id": 1}],
            })})()
            with patch.object(batch.subprocess, "run", return_value=completed):
                found, errors = batch.inventory_m4b(root, "ffprobe", 10)
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["chapter_count"], 2)
            self.assertEqual(errors, [])
            self.assertEqual(m4b.read_bytes(), b"placeholder")


if __name__ == "__main__":
    unittest.main()
