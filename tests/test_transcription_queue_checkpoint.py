from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import transcribe_priority_queue as queue


class QueueCheckpointTests(unittest.TestCase):
    def make_item(self, source: Path, title: str) -> dict:
        source.write_bytes(b"source-audio-placeholder")
        return {
            "show": "Test Show",
            "episode_title": title,
            "duration_seconds": 120.0,
            "discovery_status": "NEEDS_REVIEW",
            "source": str(source),
        }

    def test_checkpoint_is_valid_json_and_atomic(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "queue.json"
            queue.write_checkpoint(path, {"processed": 2})
            self.assertEqual(json.loads(path.read_text()), {"processed": 2})
            self.assertFalse(path.with_name(path.name + ".tmp").exists())

    def test_interruption_leaves_active_episode_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            item = self.make_item(root / "episode.mp3", "Episode One")
            checkpoint = root / "state" / "queue.json"
            with patch.object(queue, "sha256", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    queue.run_queue(
                        [item], output_dir=root / "transcripts",
                        executable="whisper-cli", model=root / "model.bin",
                        execute=True, checkpoint_path=checkpoint,
                    )
            saved = json.loads(checkpoint.read_text(encoding="utf-8"))
            self.assertEqual(saved["processed"], 0)
            self.assertEqual(saved["next_index"], 1)
            self.assertEqual(saved["current_episode"]["status"], "IN_PROGRESS")
            self.assertEqual(saved["current_episode"]["episode_title"], "Episode One")

    def test_queue_records_failure_then_continues_and_checkpoints(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            items = [
                self.make_item(root / "one.mp3", "Episode One"),
                self.make_item(root / "two.mp3", "Episode Two"),
            ]
            checkpoint = root / "queue.checkpoint.json"
            success = {
                "run_dir": str(root / "run"),
                "json_path": str(root / "run" / "transcript.json"),
                "srt_path": str(root / "run" / "transcript.srt"),
                "txt_path": str(root / "run" / "transcript.txt"),
                "manifest_path": str(root / "run" / "manifest.json"),
            }
            with (
                patch.object(queue, "sha256", return_value="a" * 64),
                patch.object(
                    queue.local_transcription, "run_transcription",
                    side_effect=[RuntimeError("simulated Whisper crash"), success],
                ),
            ):
                report = queue.run_queue(
                    items, output_dir=root / "transcripts",
                    executable="whisper-cli", model=root / "model.bin",
                    execute=True, checkpoint_path=checkpoint,
                )
            self.assertEqual(report["counts"], {"FAILED": 1, "TRANSCRIBED": 1})
            saved = json.loads(checkpoint.read_text(encoding="utf-8"))
            self.assertEqual(saved["processed"], 2)
            self.assertIsNone(saved["current_episode"])
            self.assertEqual(
                [row["status"] for row in saved["episodes"]],
                ["FAILED", "TRANSCRIBED"],
            )


if __name__ == "__main__":
    unittest.main()
