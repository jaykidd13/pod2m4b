"""Tests for reviewed public discovery import into conversion sidecars."""
import importlib.machinery
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

import chapter_batch_import as bridge

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader(
    "pod2m4b_sidecar_manifest_test", str(ROOT / "pod2m4b")
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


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
    def source_audio(self, directory):
        path = Path(directory) / "episode.mp3"
        path.write_bytes(b"exact-source-audio-fixture")
        return path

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
            self.assertFalse(Path(str(output) + ".json").exists())

    def test_apply_requires_explicit_approval(self):
        with tempfile.TemporaryDirectory() as temp:
            output = bridge.conversion_sidecar_path(Path(temp), "We Might Be Drunk", Path("/podcast/episode.mp3"))
            with self.assertRaisesRegex(ValueError, "--approve"):
                bridge.import_result(
                    result(), "We Might Be Drunk", "Sam Tallent & Adam Ray",
                    600.0, output, 15.0, apply=True,
                )
            self.assertFalse(output.exists())

    def test_approved_apply_creates_source_bound_conversion_artifact(self):
        with tempfile.TemporaryDirectory() as temp:
            output = bridge.conversion_sidecar_path(Path(temp), "We Might Be Drunk", Path("/podcast/episode.mp3"))
            source_audio = self.source_audio(temp)
            report = bridge.import_result(
                result(), "We Might Be Drunk", "Sam Tallent & Adam Ray",
                600.0, output, 15.0, apply=True, approve=True,
                source_audio=source_audio,
            )
            content = output.read_text(encoding="utf-8")
            self.assertEqual(report["status"], "CREATED")
            self.assertIn("[CHAPTER]", content)
            self.assertIn("START=120000", content)
            self.assertIn("; Source URL: https://mirror.example/watch?id\\=abc", content)
            manifest_path = Path(report["artifact_manifest"])
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["status"], "VALIDATED")
            self.assertEqual(manifest["review_status"], "APPROVED")
            self.assertEqual(manifest["source_audio_sha256"], report["source_audio_sha256"])
            self.assertFalse(report["media_modified"])
            episode = {
                "path": source_audio,
                "show": "We Might Be Drunk",
                "title": "Sam Tallent & Adam Ray",
                "duration_ms": 600_000,
            }
            parsed = pod2m4b._pod2m4b_read_sidecar(output, 600_000)
            self.assertEqual(
                pod2m4b._pod2m4b_validate_imported_sidecar_artifact(
                    output, episode, parsed
                ),
                3,
            )
            source_audio.write_bytes(b"changed-source-audio")
            with self.assertRaisesRegex(RuntimeError, "source SHA-256 mismatch"):
                pod2m4b._pod2m4b_validate_imported_sidecar_artifact(
                    output, episode, parsed
                )

    def test_never_overwrites_existing_sidecar(self):
        with tempfile.TemporaryDirectory() as temp:
            output = bridge.conversion_sidecar_path(Path(temp), "We Might Be Drunk", Path("/podcast/episode.mp3"))
            source_audio = self.source_audio(temp)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text("keep this", encoding="utf-8")
            with self.assertRaisesRegex(FileExistsError, "refusing to overwrite"):
                bridge.import_result(
                    result(), "We Might Be Drunk", "Sam Tallent & Adam Ray",
                    600.0, output, 15.0, apply=True, approve=True,
                    source_audio=source_audio,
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
