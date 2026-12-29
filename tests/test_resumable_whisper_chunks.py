import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import resumable_whisper_chunks


class ResumableWhisperChunkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "episode.mp3"
        self.source.write_bytes(b"immutable-source-audio")
        self.model = self.root / "model.bin"
        self.model.write_bytes(b"model-v1")
        self.executable = self.root / "whisper-cli"
        self.executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.executable.chmod(0o700)
        self.cache = self.root / "cache"
        self.output = self.root / "out"
        self.ffmpeg_calls = []
        self.whisper_calls = []
        self.fail_start = None

    def tearDown(self):
        self.temp.cleanup()

    def runner(self, command, **kwargs):
        if Path(command[0]).name == "ffmpeg":
            start = int(float(command[command.index("-ss") + 1]))
            length = float(command[command.index("-t") + 1])
            self.ffmpeg_calls.append(start)
            Path(command[-1]).write_bytes(
                b"RIFF" + f"{start}:{length}".encode("ascii") + b"\0" * 64
            )
            return SimpleNamespace(returncode=0, stderr="", stdout="")
        if Path(command[0]).name == "whisper-cli":
            wav = Path(command[command.index("-f") + 1])
            start_text = wav.read_bytes()[4:].split(b"\0", 1)[0].decode("ascii")
            start = int(start_text.split(":", 1)[0])
            length = float(start_text.split(":", 1)[1])
            self.whisper_calls.append(start)
            if self.fail_start == start:
                self.fail_start = None
                return SimpleNamespace(returncode=2, stderr="injected interruption", stdout="")
            prefix = Path(command[command.index("-of") + 1])
            end = min(2.0, length)
            prefix.with_suffix(".srt").write_text(
                "1\n00:00:00,000 --> " + self._stamp(end) + "\n"
                + f"Chunk starting {start}.\n",
                encoding="utf-8",
            )
            prefix.with_suffix(".txt").write_text(
                f"Chunk starting {start}.\n", encoding="utf-8"
            )
            return SimpleNamespace(returncode=0, stderr="", stdout="")
        raise AssertionError(f"unexpected command: {command}")

    @staticmethod
    def _stamp(seconds):
        millis = round(seconds * 1000)
        sec, ms = divmod(millis, 1000)
        return f"00:00:{sec:02d},{ms:03d}"

    def run_transcribe(self, duration=661):
        return resumable_whisper_chunks.transcribe(
            self.source, executable=self.executable, model=self.model,
            cache_dir=self.cache, output_dir=self.output,
            duration_seconds=duration, chunk_seconds=300,
            runner=self.runner,
        )

    def test_completed_chunks_are_reused_without_retranscription(self):
        first = self.run_transcribe()
        self.assertEqual(first["chunk_count"], 3)
        self.assertEqual(first["cache_hits"], 0)
        self.assertEqual(first["cache_misses"], 3)
        self.assertEqual(self.whisper_calls, [0, 300, 600])
        for item in first["chunks"]:
            self.assertFalse(
                (Path(item["cache_dir"]) / "audio.wav").exists(),
                "committed chunk caches must not retain large PCM WAV files",
            )
        first_srt = Path(first["srt_path"]).read_text(encoding="utf-8")
        self.assertIn("00:05:00,000", first_srt)
        self.assertIn("00:10:00,000", first_srt)

        second = self.run_transcribe()
        self.assertEqual(second["cache_hits"], 3)
        self.assertEqual(second["cache_misses"], 0)
        self.assertEqual(self.whisper_calls, [0, 300, 600])
        self.assertEqual(
            Path(second["srt_path"]).read_text(encoding="utf-8"), first_srt
        )

    def test_interruption_retries_only_incomplete_chunk(self):
        self.fail_start = 300
        with self.assertRaisesRegex(RuntimeError, "chunk 1 exited 2"):
            self.run_transcribe()
        self.assertEqual(self.whisper_calls, [0, 300])

        result = self.run_transcribe()
        self.assertEqual(result["cache_hits"], 1)
        self.assertEqual(result["cache_misses"], 2)
        self.assertEqual(self.whisper_calls, [0, 300, 300, 600])

    def test_tampered_cached_artifact_is_recomputed(self):
        first = self.run_transcribe()
        chunk = Path(first["chunks"][1]["cache_dir"])
        (chunk / "transcript.srt").write_text("tampered", encoding="utf-8")

        second = self.run_transcribe()
        self.assertEqual(second["cache_hits"], 2)
        self.assertEqual(second["cache_misses"], 1)
        self.assertEqual(self.whisper_calls, [0, 300, 600, 300])

    def test_model_change_uses_distinct_cache_identity(self):
        self.run_transcribe()
        self.model.write_bytes(b"model-v2")
        second = self.run_transcribe()
        self.assertEqual(second["cache_hits"], 0)
        self.assertEqual(second["cache_misses"], 3)
        self.assertEqual(self.whisper_calls, [0, 300, 600, 0, 300, 600])

    def test_source_is_never_modified(self):
        original = self.source.read_bytes()
        self.run_transcribe()
        self.assertEqual(self.source.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
