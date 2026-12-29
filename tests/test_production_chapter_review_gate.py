"""Production-path regression coverage for chapter review decisions."""
import importlib.machinery
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader(
    "pod2m4b_production_gate_test", str(ROOT / "pod2m4b")
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


class ProductionChapterReviewGateTests(unittest.TestCase):
    def test_full_length_episode_with_one_chapter_and_no_publisher_timestamps_is_held(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "episode.mp3"
            source.write_bytes(b"source-fixture")
            duration_ms = 3_600_000
            one_chapter = [(0, duration_ms, "Episode")]
            args = SimpleNamespace(
                output=root / "outputs",
                dry_run=False,
                no_txt=True,
                rebuild_completed=False,
            )
            episode = {
                "path": source,
                "title": "One chapter long episode",
                "duration_ms": duration_ms,
                "publication_date": "2026-12-28",
                "publication_date_source": "test",
                "tags": {},
            }
            with patch.object(
                pod2m4b, "_pod2m4b_episode_meta",
                return_value=(";FFMETADATA1", one_chapter, duration_ms, "", 0),
            ), patch.object(
                pod2m4b.orphan_cleanup, "sha256_file", return_value="source-hash"
            ), patch.object(
                pod2m4b.completion_ledger, "get_record", return_value=None
            ), patch.object(pod2m4b.subprocess, "run") as ffmpeg:
                result = pod2m4b._pod2m4b_build_episode(
                    args, "Test Show", episode, root / "Podcast-Notes"
                )
            self.assertEqual(result, "review")
            ffmpeg.assert_not_called()
            self.assertFalse(list((root / "outputs").rglob("*.m4b")))


    def test_ten_generated_looking_chapters_without_timestamp_provenance_are_held(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "episode.mp3"
            source.write_bytes(b"source-fixture")
            duration_ms = 3_600_000
            chapters = [
                (index * 360_000, (index + 1) * 360_000, f"Topic {index}*")
                for index in range(10)
            ]
            args = SimpleNamespace(
                output=root / "outputs",
                dry_run=False,
                no_txt=True,
                rebuild_completed=False,
            )
            episode = {
                "path": source,
                "title": "Ten unattested chapters",
                "duration_ms": duration_ms,
                "publication_date": "2026-12-28",
                "publication_date_source": "test",
                "tags": {},
            }
            with patch.object(
                pod2m4b, "_pod2m4b_episode_meta",
                return_value=(";FFMETADATA1", chapters, duration_ms, "", 0),
            ), patch.object(
                pod2m4b.orphan_cleanup, "sha256_file",
                return_value="a" * 64,
            ), patch.object(
                pod2m4b.completion_ledger, "get_record", return_value=None
            ), patch.object(pod2m4b.subprocess, "run") as ffmpeg:
                result = pod2m4b._pod2m4b_build_episode(
                    args, "Test Show", episode, root / "Podcast-Notes"
                )
            self.assertEqual(result, "review")
            ffmpeg.assert_not_called()
            self.assertFalse(list((root / "outputs").rglob("*.m4b")))


    def test_source_audio_ending_75_seconds_early_is_rejected_before_conversion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "episode.mp3"
            source.write_bytes(b"source-fixture")
            duration_ms = 3_600_000
            one_chapter = [(0, duration_ms, "Episode")]
            args = SimpleNamespace(
                output=root / "outputs",
                dry_run=False,
                no_txt=True,
                rebuild_completed=False,
            )
            episode = {
                "path": source,
                "title": "Truncated source audio",
                "duration_ms": duration_ms,
                "publication_date": "2026-12-28",
                "publication_date_source": "test",
                "tags": {},
                "info": {
                    "format": {"duration": "3600.0"},
                    "streams": [{
                        "codec_type": "audio",
                        "duration": "3525.0",
                    }],
                },
            }
            with patch.object(
                pod2m4b, "_pod2m4b_episode_meta",
                return_value=(";FFMETADATA1", one_chapter, duration_ms, "", 0),
            ), patch.object(
                pod2m4b.orphan_cleanup, "sha256_file", return_value="source-hash"
            ), patch.object(
                pod2m4b.completion_ledger, "get_record", return_value=None
            ), patch.object(pod2m4b.subprocess, "run") as ffmpeg:
                with self.assertRaisesRegex(
                    RuntimeError, "source audio stream endpoint mismatch"
                ):
                    pod2m4b._pod2m4b_build_episode(
                        args, "Test Show", episode, root / "Podcast-Notes"
                    )
            ffmpeg.assert_not_called()
            self.assertFalse(list((root / "outputs").rglob("*.m4b")))


if __name__ == "__main__":
    unittest.main()
