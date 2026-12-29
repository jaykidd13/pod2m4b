import shutil, subprocess, tempfile, unittest
from pathlib import Path

import m4b_rechapter as r


class ParseTests(unittest.TestCase):
    def test_parses_both_time_forms(self):
        self.assertEqual(r.parse("0:00 A*\n1:02:03 B*", 4000), [(0, "A*"), (3723, "B*")])

    def test_rejects_bad_lists(self):
        for text in ("0:00 Only", "0:05 A\n1:00 B", "0:00 A\n0:00 B", "0:00 A\n99:00 B", "x\ny"):
            with self.assertRaises(ValueError):
                r.parse(text, 600)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
class BuildTests(unittest.TestCase):
    def test_dry_run_apply_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            book, listing = Path(d, "b.m4b"), Path(d, "c.txt")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                            "-t", "1200", "-c:a", "aac", "-b:a", "32k", str(book)], check=True)
            listing.write_text("0:00 One*\n10:00 Two = two*\n")
            original = book.read_bytes()
            self.assertIn("DRY_RUN", r.rechapter(book, listing))
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["b.m4b", "c.txt"])
            self.assertIn("PUBLISHED", r.rechapter(book, listing, True))
            self.assertEqual(book.read_bytes(), original)
            with self.assertRaises(ValueError):
                r.rechapter(book, listing, True)


if __name__ == "__main__":
    unittest.main()
