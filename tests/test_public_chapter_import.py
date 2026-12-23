"""Tests for public chapter import and safe FFmetadata generation."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO

import public_chapter_import as importer


def sample_payload():
    return {
        "show": "We Might Be Drunk",
        "episode_title": "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril",
        "duration_seconds": 6338.768878,
        "source": {
            "type": "PodArticle",
            "url": "https://podarticle.com/index.html",
            "retrieved_at": "2026-12-23T06:00:00-05:00",
            "match_method": "exact_show_and_episode_title",
        },
        "chapters": [
            {"start": "00:00", "title": "Sam Tallent on Brut and writing novels"},
            {"start": "11:41", "title": "Road comedy's rough rooms and club economics"},
            {"start": "52:35", "title": "Mike Tyson documentary and Russell Brand news"},
            {"start": "1:34:36", "title": "Pregnancy news and closing plugs"},
        ],
    }


class PublicChapterImportTests(unittest.TestCase):
    def validate(self, payload=None):
        return importer.validate_payload(
            payload or sample_payload(),
            "We Might Be Drunk",
            "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril",
            6338.768878,
        )

    def test_normalizes_timestamps_and_sets_final_end_to_audio_duration(self):
        result = self.validate()
        self.assertEqual(result["chapters"][1]["start_ms"], 701000)
        self.assertEqual(result["chapters"][2]["start_ms"], 3155000)
        self.assertEqual(result["chapters"][-1]["end_ms"], 6338769)

    def test_requires_exact_show_and_episode_identity(self):
        payload = sample_payload()
        payload["episode_title"] = "A different episode"
        with self.assertRaisesRegex(ValueError, "episode title"):
            self.validate(payload)

    def test_requires_valid_source_url(self):
        payload = sample_payload()
        payload["source"]["url"] = "file:///private/feed"
        with self.assertRaisesRegex(ValueError, "HTTP"):
            self.validate(payload)

    def test_rejects_duration_mismatch(self):
        with self.assertRaisesRegex(ValueError, "duration differs"):
            importer.validate_payload(
                sample_payload(), "We Might Be Drunk",
                "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril", 6000,
            )

    def test_allows_separate_video_duration_only_with_explicit_tolerance(self):
        payload = sample_payload()
        payload["source"]["duration_seconds"] = 6311
        result = importer.validate_payload(
            payload, "We Might Be Drunk",
            "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril",
            6338.768878, 90,
        )
        self.assertEqual(result["duration_ms"], 6338769)
        self.assertEqual(result["source"]["duration_seconds"], 6311.0)
        self.assertEqual(result["source"]["duration_delta_seconds"], 27.769)
        with self.assertRaisesRegex(ValueError, "allowed"):
            importer.validate_payload(
                payload, "We Might Be Drunk",
                "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril",
                6338.768878, 10,
            )

    def test_rejects_duplicate_and_out_of_order_timestamps(self):
        payload = sample_payload()
        payload["chapters"][2]["start"] = "11:41"
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.validate(payload)
        payload = sample_payload()
        payload["chapters"][2]["start"] = "10:00"
        with self.assertRaisesRegex(ValueError, "increasing"):
            self.validate(payload)

    def test_requires_zero_start_and_in_range_timestamps(self):
        payload = sample_payload()
        payload["chapters"][0]["start"] = "00:01"
        with self.assertRaisesRegex(ValueError, "start at 00:00"):
            self.validate(payload)
        payload = sample_payload()
        payload["chapters"][-1]["start"] = "2:00:00"
        with self.assertRaisesRegex(ValueError, "beyond audio duration"):
            self.validate(payload)

    def test_escapes_ffmetadata_values_and_keeps_source_provenance(self):
        payload = sample_payload()
        payload["chapters"][1]["title"] = "Topic = A; #B"
        result = importer.ffmetadata_text(self.validate(payload))
        self.assertIn("; Source type: PodArticle", result)
        self.assertIn("; Source URL: https://podarticle.com/index.html", result)
        self.assertIn("title=Topic \\= A\\; \\#B", result)

    def test_cli_defaults_to_read_only_preview(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.json"
            output = root / "episode.ffmeta"
            source.write_text(json.dumps(sample_payload()), encoding="utf-8")
            stdout = StringIO()
            with redirect_stdout(stdout):
                code = importer.main([
                    str(source), "--show", "We Might Be Drunk",
                    "--title", "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril",
                    "--duration", "6338.768878", "--output", str(output),
                ])
            self.assertEqual(code, 0)
            self.assertFalse(output.exists())
            self.assertIn("DRY_RUN_VALIDATED", stdout.getvalue())
            self.assertIn("[CHAPTER]", stdout.getvalue())

    def test_cli_apply_creates_exclusively_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.json"
            output = root / "episode.ffmeta"
            source.write_text(json.dumps(sample_payload()), encoding="utf-8")
            args = [
                str(source), "--show", "We Might Be Drunk",
                "--title", "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril",
                "--duration", "6338.768878", "--output", str(output), "--apply",
            ]
            with redirect_stdout(StringIO()):
                self.assertEqual(importer.main(args), 0)
            original = output.read_text(encoding="utf-8")
            self.assertIn("; Source type: PodArticle", original)
            output.write_text("preserve me", encoding="utf-8")
            errors = StringIO()
            with redirect_stderr(errors):
                self.assertEqual(importer.main(args), 1)
            self.assertEqual(output.read_text(encoding="utf-8"), "preserve me")
            self.assertIn("refusing to overwrite", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
