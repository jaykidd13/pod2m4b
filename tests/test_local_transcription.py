import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import local_transcription


class LocalWhisperTranscriptionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "episode.mp3"
        self.source.write_bytes(b"read-only audio fixture")
        self.model = self.root / "ggml-base.en.bin"
        self.model.write_bytes(b"model fixture")
        self.executable = self.root / "whisper-cli"
        self.executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.executable.chmod(0o700)
        self.output = self.root / "cache" / "transcripts"

    def tearDown(self):
        self.temp.cleanup()

    def fake_chunk_transcribe(self, source, **kwargs):
        output = Path(kwargs["output_dir"])
        output.mkdir(parents=True, exist_ok=True)
        srt = output / "transcript.srt"
        txt = output / "transcript.txt"
        srt.write_text(
            "1\n00:00:00,000 --> 00:00:02,000\nOpening words.\n\n"
            "2\n00:00:02,000 --> 00:00:05,000\nSecond topic.\n",
            encoding="utf-8",
        )
        txt.write_text("Opening words.\nSecond topic.\n", encoding="utf-8")
        return {
            "srt_path": str(srt), "txt_path": str(txt),
            "chunk_count": 1, "cache_hits": 0, "cache_misses": 1,
            "chunk_cache_root": str(output / "chunk-cache"),
            "chunk_config_sha256": "c" * 64,
            "ffmpeg_sha256": "e" * 64,
            "elapsed_seconds": 12.3,
        }

    def test_transcription_preserves_outputs_and_marks_alignment_unverified(self):
        before = hashlib.sha256(self.source.read_bytes()).hexdigest()
        with patch("resumable_whisper_chunks.transcribe", side_effect=self.fake_chunk_transcribe):
            result = local_transcription.run_transcription(
                self.source, executable=str(self.executable), model=self.model,
                output_dir=self.output, duration_seconds=10.0,
            )
        after = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.assertEqual(before, after)
        self.assertEqual(result["alignment_status"], "UNVERIFIED")
        self.assertFalse(result["chapter_generation_eligible"])
        self.assertEqual(result["segment_count"], 2)
        self.assertEqual(result["timecoded_segment_count"], 2)
        self.assertTrue(Path(result["srt_path"]).is_file())
        self.assertTrue(Path(result["txt_path"]).is_file())
        self.assertTrue(Path(result["json_path"]).is_file())
        self.assertTrue(Path(result["manifest_path"]).is_file())
        manifest = json.loads(Path(result["manifest_path"]).read_text())
        self.assertEqual(manifest["audio_sha256"], before)
        self.assertEqual(manifest["source_path"], str(self.source.resolve()))
        self.assertFalse(manifest["media_modified"])
        self.assertFalse(manifest["network_used"])

    def test_nonzero_whisper_exit_preserves_run_logs(self):
        with patch(
            "resumable_whisper_chunks.transcribe",
            side_effect=RuntimeError("whisper-cli chunk 0 exited 2: model failure"),
        ):
            with self.assertRaisesRegex(RuntimeError, "chunk 0 exited 2"):
                local_transcription.run_transcription(
                    self.source, executable=str(self.executable), model=self.model,
                    output_dir=self.output, duration_seconds=10.0,
                )
        self.assertTrue(self.output.is_dir())

    def test_missing_model_fails_before_creating_output(self):
        with self.assertRaisesRegex(FileNotFoundError, "model not found"):
            local_transcription.run_transcription(
                self.source, executable=str(self.executable),
                model=self.root / "missing.bin", output_dir=self.output,
                duration_seconds=10.0,
            )
        self.assertFalse(self.output.exists())

    def test_empty_or_invalid_srt_is_rejected_and_retained(self):
        def empty_transcript(source, **kwargs):
            output = Path(kwargs["output_dir"])
            output.mkdir(parents=True, exist_ok=True)
            srt = output / "transcript.srt"
            txt = output / "transcript.txt"
            srt.write_text("not a caption file", encoding="utf-8")
            txt.write_text("text", encoding="utf-8")
            return {
                "srt_path": str(srt), "txt_path": str(txt),
                "chunk_count": 1, "cache_hits": 0, "cache_misses": 1,
                "chunk_cache_root": str(output),
                "chunk_config_sha256": "d" * 64,
            }
        with patch("resumable_whisper_chunks.transcribe", side_effect=empty_transcript):
            with self.assertRaisesRegex(RuntimeError, "no usable timed segments"):
                local_transcription.run_transcription(
                    self.source, executable=str(self.executable), model=self.model,
                    output_dir=self.output, duration_seconds=10.0,
                )
        self.assertEqual(len(list(self.output.iterdir())), 1)


if __name__ == "__main__":
    unittest.main()
