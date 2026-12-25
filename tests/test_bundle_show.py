"""End-to-end bundle tests on generated audio (needs ffmpeg)."""
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import bundle_show

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg required")
class BundleShowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.source, self.output = base / "source", base / "out"
        (self.source / "Sample").mkdir(parents=True)
        self.engine = bundle_show.load_engine(ROOT)
        self.engine.STATE = base / "state"
        self.bundle = self.output / "Sample - Complete.m4b"

    def add(self, name, title, seconds, date=None):
        command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                   f"sine=frequency=440:duration={seconds}",
                   "-metadata", f"title={title}"]
        if date:
            command += ["-metadata", f"date={date}"]
        subprocess.run(command + [str(self.source / "Sample" / name)], check=True)

    def run_bundle(self, *extra):
        return bundle_show.main(
            ["Sample", "--source", str(self.source), "--output", str(self.output), *extra],
            engine=self.engine)

    def test_one_chapter_per_episode_oldest_first(self):
        self.add("a.mp3", "Second", 3, "2026-02-01")
        self.add("b.mp3", "First", 2, "2026-01-01")
        before = {p.name: p.read_bytes() for p in (self.source / "Sample").iterdir()}
        self.assertEqual(self.run_bundle(), 0)
        chapters = self.engine.probe(self.bundle)["chapters"]
        self.assertEqual([c["tags"]["title"] for c in chapters], ["First", "Second"])
        self.assertAlmostEqual(float(chapters[1]["start_time"]), 2.0, delta=0.2)
        self.assertEqual([p.name for p in self.output.iterdir()], [self.bundle.name])
        self.assertEqual(
            before, {p.name: p.read_bytes() for p in (self.source / "Sample").iterdir()})
        self.assertFalse((self.engine.STATE / "lock").exists())

    def test_existing_output_is_never_overwritten(self):
        self.add("a.mp3", "Only", 2, "2026-01-01")
        self.output.mkdir()
        self.bundle.write_bytes(b"keep")
        self.assertEqual(self.run_bundle(), 1)
        self.assertEqual(self.bundle.read_bytes(), b"keep")


    def test_output_created_during_build_is_never_overwritten(self):
        self.add("a.mp3", "Only", 2, "2026-01-01")
        self.output.mkdir()
        original_encode = bundle_show.encode

        def encode_then_race(episodes, target, bitrate, log_dir):
            sizes = original_encode(episodes, target, bitrate, log_dir)
            self.bundle.write_bytes(b"created concurrently")
            return sizes

        with mock.patch.object(bundle_show, "encode", side_effect=encode_then_race):
            self.assertEqual(self.run_bundle(), 1)
        self.assertEqual(self.bundle.read_bytes(), b"created concurrently")
        self.assertEqual([p.name for p in self.output.iterdir()], [self.bundle.name])

    def test_failed_publication_removes_our_reservation(self):
        self.add("a.mp3", "Only", 2, "2026-01-01")
        self.output.mkdir()
        with mock.patch.object(bundle_show.os, "replace", side_effect=OSError("simulated")):
            self.assertEqual(self.run_bundle(), 1)
        self.assertFalse(self.bundle.exists())
        self.assertEqual(list(self.output.iterdir()), [])

    def test_undated_episode_stops_the_run(self):
        self.add("a.mp3", "Dated", 2, "2026-01-01")
        self.add("b.mp3", "Undated", 2)
        self.engine.publication_dates.resolve_publication_date = (
            lambda **kw: {"date": kw["tags"].get("date", ""),
                          "status": "VERIFIED" if kw["tags"].get("date") else "HOLD"})
        original = self.engine.publication_dates
        self.addCleanup(__import__("importlib").reload, original)
        self.assertEqual(self.run_bundle(), 1)
        self.assertFalse(self.output.exists())

    def test_dry_run_writes_nothing(self):
        self.add("a.mp3", "Only", 2, "2026-01-01")
        self.assertEqual(self.run_bundle("--dry-run"), 0)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
