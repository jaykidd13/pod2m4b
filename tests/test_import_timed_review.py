import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import import_timed_review as imp


def stamp(t):
    return f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d},000"


class ImportTimedReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.audio = self.root / "a.mp3"
        self.audio.write_bytes(b"audio")
        self.srt = self.root / "a.srt"
        self.srt.write_text("\n\n".join(
            f"{i}\n{stamp(i * 10)} --> {stamp(i * 10 + 9)}\nline {i}" for i in range(60)))
        self.chapters = self.root / "c.txt"
        self.chapters.write_text("0:00 One*\n2:00 Two*\n4:00 Three*\n6:00 Four*\n")

    def prepare(self):
        with patch.object(imp, "probe_duration", return_value=600.0):
            return imp.prepare(self.audio, self.srt, self.chapters, cache=self.root)

    def test_prepare_does_not_approve(self):
        pending = self.prepare()
        self.assertEqual(json.loads(pending.read_text())["status"], "REVIEW_REQUIRED")
        self.assertFalse((self.root / "reviewed-chapters").exists())

    def test_any_no_answer_approves_nothing(self):
        self.prepare()
        with self.assertRaises(ValueError):
            imp.approve(self.audio, "Listener", cache=self.root, ask=lambda _: "")
        self.assertFalse((self.root / "reviewed-chapters").exists())

    def test_all_yes_passes_the_production_validator_once(self):
        self.prepare()
        target = imp.approve(self.audio, "Listener", cache=self.root, ask=lambda _: "y")
        result = imp.reviewed.load_approved_review(
            target, source_path=self.audio,
            source_sha256=imp.reviewed.sha256_file(self.audio), duration_ms=600000)
        self.assertEqual(result["chapter_count"], 4)
        with self.assertRaises(ValueError):
            imp.approve(self.audio, "Listener", cache=self.root, ask=lambda _: "y")

    def test_rejects_unmarked_titles_and_short_srt(self):
        with self.assertRaises(ValueError):
            imp.parse_chapters("0:00 One\n2:00 Two*\n4:00 Three*\n6:00 Four*")
        with self.assertRaises(ValueError):
            imp.parse_srt(self.srt.read_text(), 6000.0)


if __name__ == "__main__":
    unittest.main()
