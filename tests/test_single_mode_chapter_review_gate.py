"""Single-episode conversion must honor the chapter review gate."""
import importlib.machinery
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader(
    "pod2m4b_single_gate_test", str(ROOT / "pod2m4b")
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


class SingleModeChapterReviewGateTests(unittest.TestCase):
    def test_full_length_single_episode_without_publisher_chapters_is_held(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "episode.mp3"
            source.write_bytes(b"source-fixture")
            output = root / "output"
            state = root / "state"
            duration_ms = 3_600_000
            info = {
                "format": {"duration": "3600.0", "tags": {}},
                "streams": [{"codec_type": "audio"}],
                "chapters": [],
            }
            args = SimpleNamespace(
                single_source=source,
                single_title="One chapter long episode",
                single_output_name="episode.m4b",
                output=output,
                dry_run=False,
            )
            with patch.object(pod2m4b, "STATE", state), patch.object(
                pod2m4b, "probe", return_value=info
            ), patch.object(pod2m4b, "tagmap", return_value={}), patch.object(
                pod2m4b, "duration_ms", return_value=duration_ms
            ), patch.object(
                pod2m4b, "extract_notes", return_value=([], [])
            ), patch.object(
                pod2m4b, "_pod2m4b_embedded_chapter_items", return_value=[]
            ), patch.object(
                pod2m4b, "ffmeta_text",
                return_value=(";FFMETADATA1", [(0, duration_ms, "Episode")], duration_ms),
            ), patch.object(pod2m4b, "run") as ffmpeg:
                result = pod2m4b._pod2m4b_single(args)
            self.assertEqual(result, 2)
            ffmpeg.assert_not_called()
            self.assertFalse((output / "episode.m4b").exists())
            self.assertFalse((state / "lock").exists())


    def test_ten_chapters_without_timestamp_provenance_are_held(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "episode.mp3"
            source.write_bytes(b"source-fixture")
            output = root / "output"
            state = root / "state"
            duration_ms = 3_600_000
            info = {
                "format": {"duration": "3600.0", "tags": {}},
                "streams": [{"codec_type": "audio"}],
                "chapters": [],
            }
            chapters = [
                (index * 360_000, (index + 1) * 360_000, f"Topic {index}*")
                for index in range(10)
            ]
            args = SimpleNamespace(
                single_source=source,
                single_title="Ten unattested chapters",
                single_output_name="episode.m4b",
                output=output,
                dry_run=False,
            )
            with patch.object(pod2m4b, "STATE", state), patch.object(
                pod2m4b, "probe", return_value=info
            ), patch.object(pod2m4b, "tagmap", return_value={}), patch.object(
                pod2m4b, "duration_ms", return_value=duration_ms
            ), patch.object(
                pod2m4b, "extract_notes", return_value=([], [])
            ), patch.object(
                pod2m4b, "_pod2m4b_embedded_chapter_items", return_value=[]
            ), patch.object(
                pod2m4b, "ffmeta_text",
                return_value=(";FFMETADATA1", chapters, duration_ms),
            ), patch.object(pod2m4b, "run") as ffmpeg:
                result = pod2m4b._pod2m4b_single(args)
            self.assertEqual(result, 2)
            ffmpeg.assert_not_called()
            self.assertFalse((output / "episode.m4b").exists())
            self.assertFalse((state / "lock").exists())


if __name__ == "__main__":
    unittest.main()
