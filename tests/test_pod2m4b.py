"""Regression tests for the preserved pod2m4b implementation."""
import importlib.machinery
import importlib.util
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader("pod2m4b_under_test", str(ROOT / "pod2m4b"))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


class TimestampTests(unittest.TestCase):
    def test_ts_seconds_supports_mm_ss_and_hh_mm_ss(self):
        self.assertEqual(pod2m4b.ts_seconds("02:03.500"), 123.5)
        self.assertEqual(pod2m4b.ts_seconds("01:02:03"), 3723)

    def test_timestamp_items_keeps_valid_unique_in_range_markers(self):
        notes = """00:01.500 - Opening
[01:02] Second section
00:01.500 Duplicate timestamp
100:00 Beyond duration
not a timestamp
00:00 At zero
"""
        self.assertEqual(
            pod2m4b.timestamp_items(notes, 100),
            [(1500, "Opening"), (62000, "Second section")],
        )

    def test_timestamp_items_ignores_malformed_values(self):
        self.assertEqual(
            pod2m4b.timestamp_items("00:xx Broken\n01:00 Valid", 120),
            [(60000, "Valid")],
        )


class MetadataTests(unittest.TestCase):
    def test_extract_notes_and_links_deduplicates_values(self):
        notes, links = pod2m4b.extract_notes({
            "description": "Show notes",
            "summary": "Show notes",
            "comment": "Episode details",
            "url": "https://example.test/episode",
            "website": "https://example.test/episode",
        })
        self.assertEqual(notes, [
            ("description", "Show notes"),
            ("comment", "Episode details"),
        ])
        self.assertEqual(links, ["https://example.test/episode"])

    def test_ffmeta_text_builds_episode_and_subchapter_boundaries(self):
        episodes = [
            {"title": "Episode One", "duration_ms": 10000,
             "subchapters": [(2000, "First segment")]},
            {"title": "Episode Two", "duration_ms": 8000,
             "subchapters": [(3000, "Second segment")]},
        ]
        meta, chapters, total_ms = pod2m4b.ffmeta_text("A Show", episodes, 2000)
        self.assertIn("title=A Show", meta)
        self.assertEqual(total_ms, 22000)
        self.assertEqual(
            [(start, title) for start, _end, title in chapters],
            [(0, "Episode One"), (2000, "First segment"),
             (12000, "Episode Two"), (15000, "Second segment")],
        )
        self.assertEqual(chapters[-1][1], total_ms)

    def test_ffmeta_escapes_ffmetadata_reserved_characters(self):
        self.assertEqual(
            pod2m4b.esc(r"A\\B=C;D#E"),
            r"A\\\\B\\=C\\;D\\#E",
        )


class SidecarTests(unittest.TestCase):
    def write_sidecar(self, directory, text):
        path = Path(directory) / "chapters.ffmeta"
        path.write_text(text, encoding="utf-8")
        return path

    def test_reads_valid_chapter_sidecar_and_normalizes_final_end(self):
        source = """;FFMETADATA1
[CHAPTER]
TIMEBASE=1/1000
START=0
END=5000
title=Opening
[CHAPTER]
TIMEBASE=1/1000
START=5000
END=9800
title=Main\\; Topic
"""
        with tempfile.TemporaryDirectory() as directory:
            sidecar = self.write_sidecar(directory, source)
            parsed = pod2m4b._pod2m4b_read_sidecar(sidecar, 10000)
        self.assertEqual(parsed, [
            (0, 5000, "Opening"),
            (5000, 10000, "Main; Topic"),
        ])

    def test_rejects_overlapping_chapters(self):
        source = """[CHAPTER]
TIMEBASE=1/1000
START=0
END=6000
title=One
[CHAPTER]
TIMEBASE=1/1000
START=5000
END=10000
title=Two
"""
        with tempfile.TemporaryDirectory() as directory:
            sidecar = self.write_sidecar(directory, source)
            with self.assertRaisesRegex(RuntimeError, "overlap"):
                pod2m4b._pod2m4b_read_sidecar(sidecar, 10000)

    def test_rejects_sidecar_duration_mismatch_over_five_seconds(self):
        source = """[CHAPTER]
TIMEBASE=1/1000
START=0
END=10000
title=One
"""
        with tempfile.TemporaryDirectory() as directory:
            sidecar = self.write_sidecar(directory, source)
            with self.assertRaisesRegex(RuntimeError, "differs"):
                pod2m4b._pod2m4b_read_sidecar(sidecar, 20000)

    def test_rejects_empty_sidecar(self):
        with tempfile.TemporaryDirectory() as directory:
            sidecar = self.write_sidecar(directory, ";FFMETADATA1\n")
            with self.assertRaisesRegex(RuntimeError, "No chapters"):
                pod2m4b._pod2m4b_read_sidecar(sidecar, 10000)


class HtmlNotesTests(unittest.TestCase):
    def test_appends_text_and_unique_links_from_html_sidecar(self):
        with tempfile.TemporaryDirectory() as directory:
            html = Path(directory) / "show.html"
            html.write_text(
                '<h2>Show notes</h2><p>Details here.</p>'
                '<a href="https://example.test/a">A</a>'
                '<a href="https://example.test/a">Duplicate</a>',
                encoding="utf-8",
            )
            result = pod2m4b._pod2m4b_append_html_notes("Existing notes\n", html)
        self.assertIn("[HTML SHOW NOTES]", result)
        self.assertIn("Show notes", result)
        self.assertIn("Details here.", result)
        self.assertEqual(result.count("https://example.test/a"), 1)

    def test_missing_html_sidecar_leaves_notes_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.html"
            self.assertEqual(
                pod2m4b._pod2m4b_append_html_notes("Existing notes", missing),
                "Existing notes",
            )


if __name__ == "__main__":
    unittest.main()
