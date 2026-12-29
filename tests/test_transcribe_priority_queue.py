import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import transcribe_priority_queue as queue


class PriorityTranscriptionQueueTests(unittest.TestCase):
    def test_selects_only_unresolved_exact_show_title_duration_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_a = root / "mixue-a.mp3"
            source_b = root / "mixue-b.mp3"
            source_a.write_bytes(b"a")
            source_b.write_bytes(b"b")
            discovery = root / "discovery.json"
            coverage = root / "coverage.json"
            discovery.write_text(json.dumps({"episodes": [
                {"show": "Doughboys", "episode_title": "Mixue", "duration_seconds": 600,
                 "status": "NEEDS_REVIEW"},
                {"show": "Doughboys", "episode_title": "Mixue", "duration_seconds": 610,
                 "status": "NO_PUBLIC_CHAPTERS_FOUND"},
                {"show": "Doughboys", "episode_title": "Other", "duration_seconds": 600,
                 "status": "CHAPTERS_FOUND"},
            ]}))
            coverage.write_text(json.dumps({"episodes": [
                {"show": "Doughboys", "episode_title": "Mixue", "duration_seconds": 600,
                 "source": str(source_a)},
                {"show": "Doughboys", "episode_title": "Mixue", "duration_seconds": 610,
                 "source": str(source_b)},
            ]}))
            rows = queue.load_inputs(discovery, coverage)
        self.assertEqual(len(rows), 2)
        self.assertEqual([row["source"] for row in rows], [str(source_a), str(source_b)])

    def test_ambiguous_or_missing_coverage_match_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            discovery = root / "discovery.json"
            coverage = root / "coverage.json"
            discovery.write_text(json.dumps({"episodes": [{
                "show": "Show", "episode_title": "Episode",
                "duration_seconds": 600, "status": "NEEDS_REVIEW",
            }]}))
            coverage.write_text(json.dumps({"episodes": []}))
            with self.assertRaisesRegex(ValueError, "found 0"):
                queue.load_inputs(discovery, coverage)

    def test_preflight_does_not_invoke_whisper(self):
        item = {"show": "Show", "episode_title": "Episode",
                "duration_seconds": 600, "source": "/not/read"}
        with patch.object(queue.local_transcription, "run_transcription",
                          side_effect=AssertionError("must not run")):
            report = queue.run_queue([item], output_dir=Path("/cache"),
                                     executable="whisper-cli", model=Path("/model"))
        self.assertEqual(report["counts"], {"PLANNED": 1})
        self.assertFalse(report["chapter_generation_eligible"])
        self.assertEqual(report["alignment_status"], "UNVERIFIED")

    def test_run_uses_local_transcriber_and_keeps_alignment_unverified(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "episode.mp3"
            source.write_bytes(b"audio fixture")
            item = {"show": "Show", "episode_title": "Episode",
                    "duration_seconds": 600, "source": str(source)}
            fake = {"source_filename": "episode.mp3", "alignment_status": "UNVERIFIED",
                    "chapter_generation_eligible": False, "manifest_path": "/cache/run/manifest.json"}
            with (
                patch.object(queue, "sha256", return_value="a" * 64),
                patch.object(queue, "existing_transcript", return_value=None),
                patch.object(queue.local_transcription, "run_transcription",
                             return_value=fake) as transcribe,
            ):
                report = queue.run_queue([item], output_dir=Path(directory) / "cache",
                                         executable="whisper-cli", model=Path("/model"),
                                         execute=True)
            transcribe.assert_called_once()
            self.assertEqual(report["counts"], {"TRANSCRIBED": 1})
            self.assertFalse(report["chapter_generation_eligible"])
            self.assertEqual(report["episodes"][0]["alignment_status"], "UNVERIFIED")


if __name__ == "__main__":
    unittest.main()
