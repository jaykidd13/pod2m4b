"""Tests for reviewed public discovery import into conversion sidecars."""
import tempfile
import unittest
from pathlib import Path

import chapter_batch_import as bridge


def result():
    return {
        "status": "CHAPTERS_FOUND",
        "show": "We Might Be Drunk",
        "episode_title": "Sam Tallent & Adam Ray",
        "duration_seconds": 600.0,
        "local_duration_seconds": 600.0,
        "source": {
            "type": "Public mirrored description chapters",
            "url": "https://mirror.example/watch?id=abc",
            "duration_seconds": 590.0,
            "retrieved_at": "2026-12-24T00:00:00Z",
            "match_method": "exact_episode_mapping",
        },
        "chapters": [
            {"start_seconds": 0, "title": "Opening"},
            {"start_seconds": 120, "title": "Main topic"},
            {"start_seconds": 500, "title": "Closing"},
        ],
        "chapter_count": 3,
        "review_required": True,
        "sidecar_written": False,
    }


class ChapterBatchImportTests(unittest.TestCase):
    def test_dry_run_validates_without_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            output = bridge.conversion_sidecar_path(Path(temp), "We Might Be Drunk", Path("/podcast/episode.mp3"))
            report = bridge.import_result(
                result(), "We Might Be Drunk", "Sam Tallent & Adam Ray",
                600.0, output, 15.0,
            )
            self.assertEqual(report["status"], "DRY_RUN_VALIDATED")
            self.assertTrue(report["read_only"])
            self.assertEqual(report["chapter_count"], 3)
            self.assertFalse(output.exists())

    def test_apply_requires_explicit_approval(self):
        with tempfile.TemporaryDirectory() as temp:
            output = bridge.conversion_sidecar_path(Path(temp), "We Might Be Drunk", Path("/podcast/episode.mp3"))
            with self.assertRaisesRegex(ValueError, "--approve"):
                bridge.import_result(
                    result(), "We Might Be Drunk", "Sam Tallent & Adam Ray",
                    600.0, output, 15.0, apply=True,
                )
            self.assertFalse(output.exists())

    def test_approved_apply_creates_conversion_sidecar(self):
        with tempfile.TemporaryDirectory() as temp:
            output = bridge.conversion_sidecar_path(Path(temp), "We Might Be Drunk", Path("/podcast/episode.mp3"))
            report = bridge.import_result(
                result(), "We Might Be Drunk", "Sam Tallent & Adam Ray",
                600.0, output, 15.0, apply=True, approve=True,
            )
            content = output.read_text(encoding="utf-8")
            self.assertEqual(report["status"], "CREATED")
            self.assertIn("[CHAPTER]", content)
            self.assertIn("START=120000", content)
            self.assertIn("; Source URL: https://mirror.example/watch?id\\=abc", content)
            self.assertFalse(report["media_modified"])

    def test_never_overwrites_existing_sidecar(self):
        with tempfile.TemporaryDirectory() as temp:
            output = bridge.conversion_sidecar_path(Path(temp), "We Might Be Drunk", Path("/podcast/episode.mp3"))
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text("keep this", encoding="utf-8")
            with self.assertRaisesRegex(FileExistsError, "refusing to overwrite"):
                bridge.import_result(
                    result(), "We Might Be Drunk", "Sam Tallent & Adam Ray",
                    600.0, output, 15.0, apply=True, approve=True,
                )
            self.assertEqual(output.read_text(encoding="utf-8"), "keep this")

    def test_rejects_identity_mismatch_and_unreviewed_result(self):
        with self.assertRaisesRegex(ValueError, "episode title"):
            bridge.import_result(
                result(), "We Might Be Drunk", "Different episode",
                600.0, Path("episode.ffmeta"),
            )
        bad = result()
        bad["review_required"] = False
        with self.assertRaisesRegex(ValueError, "review-required"):
            bridge.import_result(
                bad, "We Might Be Drunk", "Sam Tallent & Adam Ray",
                600.0, Path("episode.ffmeta"),
            )

    def test_sidecar_path_matches_conversion_lookup(self):
        expected = Path("/output/Podcast-Notes/We Might Be Drunk/episode.ffmeta")
        self.assertEqual(
            bridge.conversion_sidecar_path(
                Path("/output"), "We Might Be Drunk", Path("/podcast/episode.mp3")
            ),
            expected,
        )

    def test_rejects_duration_mismatch(self):
        with self.assertRaisesRegex(ValueError, "duration differs"):
            bridge.import_result(
                result(), "We Might Be Drunk", "Sam Tallent & Adam Ray",
                600.0, Path("episode.ffmeta"), 5.0,
            )


if __name__ == "__main__":
    unittest.main()
