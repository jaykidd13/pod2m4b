"""Regression tests for the preserved pod2m4b implementation."""
import json
import datetime as dt
import importlib.machinery
import os
import io
import contextlib
import sys
import importlib.util
import tempfile
import unittest
from contextlib import redirect_stdout
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader("pod2m4b_under_test", str(ROOT / "pod2m4b"))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


class NoOverwritePolicyTests(unittest.TestCase):
    def test_force_override_is_not_a_supported_cli_option(self):
        with patch.object(sys, "argv", ["pod2m4b", "--force"]):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    pod2m4b.main()
        self.assertEqual(raised.exception.code, 2)


class SourceLifecycleIntegrationTests(unittest.TestCase):
    def test_dry_run_previews_orphans_without_deleting(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sources = root / "sources"
            outputs = root / "outputs"
            sources.mkdir()
            outputs.mkdir()
            source = sources / "episode.mp3"
            source.write_bytes(b"source")
            output = outputs / "episode.m4b"
            output.write_bytes(b"m4b")
            import hashlib
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            output_digest = hashlib.sha256(output.read_bytes()).hexdigest()
            (outputs / "episode.source.json").write_text(json.dumps({
                "source_path": str(source.resolve()),
                "source_sha256": digest,
                "output_sha256": output_digest,
                "output_path": str(output.resolve()),
            }), encoding="utf-8")
            source.unlink()
            args = SimpleNamespace(
                show=None, episode_source=None, dry_run=True,
                source=sources, output=outputs,
            )
            pod2m4b._pod2m4b_reconcile_source_lifecycle(args)
            self.assertTrue(output.exists())

    def test_full_conversion_run_previews_orphans_without_deleting(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sources = root / "sources"
            outputs = root / "outputs"
            sources.mkdir()
            outputs.mkdir()
            source = sources / "episode.mp3"
            source.write_bytes(b"source")
            output = outputs / "episode.m4b"
            output.write_bytes(b"m4b")
            import hashlib
            (outputs / "episode.source.json").write_text(json.dumps({
                "source_path": str(source.resolve()),
                "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                "output_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
                "output_path": str(output.resolve()),
            }), encoding="utf-8")
            source.unlink()
            args = SimpleNamespace(
                show=None, episode_source=None, dry_run=False,
                source=sources, output=outputs,
            )
            pod2m4b._pod2m4b_reconcile_source_lifecycle(args)
            self.assertTrue(output.exists())
            self.assertTrue((outputs / "episode.source.json").exists())

    def test_vanished_show_folder_is_skipped(self):
        with tempfile.TemporaryDirectory() as directory:
            vanished = Path(directory) / "show-that-disappeared"
            log = io.StringIO()
            with redirect_stdout(log):
                self.assertEqual(pod2m4b._pod2m4b_list_show_items(vanished), [])
            self.assertIn("SKIP_VANISHED_SHOW_FOLDER:", log.getvalue())

    def test_show_folder_permission_error_is_not_silently_skipped(self):
        with tempfile.TemporaryDirectory() as directory:
            existing = Path(directory) / "unreadable"
            existing.mkdir()
            with patch.object(Path, "iterdir", side_effect=PermissionError("denied")):
                with self.assertRaises(PermissionError):
                    pod2m4b._pod2m4b_list_show_items(existing)

    def test_targeted_run_never_prunes_unrelated_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sources = root / "sources"
            outputs = root / "outputs"
            sources.mkdir()
            outputs.mkdir()
            output = outputs / "unrelated.m4b"
            output.write_bytes(b"keep")
            args = SimpleNamespace(
                show="Example", episode_source=None, dry_run=False,
                source=sources, output=outputs,
            )
            pod2m4b._pod2m4b_reconcile_source_lifecycle(args)
            self.assertTrue(output.exists())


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
            [(0, "At zero"), (1500, "Opening"), (62000, "Second section")],
        )

    def test_timestamp_items_parses_parenthesized_html_description_markers(self):
        notes = """<p>(00:00) Intro</p>
<p>(23:08) This week’s song</p>
<p>(27:41) Andy Samberg and Co.’s early internet videos</p>
<p>(31:52) Lazy Sunday</p>
<p>(46:37) Three steps</p>
<p>(54:07) Interview</p>
<p>(01:23:40) Outro</p>"""
        self.assertEqual(
            pod2m4b.timestamp_items(notes, 5326.8),
            [(0, "Intro"),
             (1388000, "This week’s song"),
             (1661000, "Andy Samberg and Co.’s early internet videos"),
             (1912000, "Lazy Sunday"),
             (2797000, "Three steps"),
             (3247000, "Interview"),
             (5020000, "Outro")],
        )

    def test_timestamp_items_parses_br_separated_cinephobe_html(self):
        notes = (
            "<p>0:00 - Ep 106: American Ninja<br>"
            "4:25 - Ep 65: Jiu Jitsu<br>"
            "7:31 - Ep 45: Catwoman<br>"
            "10:41 - Ep 121: The Five Heartbeats</p>"
        )
        self.assertEqual(
            pod2m4b.timestamp_items(notes, 5893.9),
            [(0, "Ep 106: American Ninja"),
             (265000, "Ep 65: Jiu Jitsu"),
             (451000, "Ep 45: Catwoman"),
             (641000, "Ep 121: The Five Heartbeats")],
        )

    def test_timestamp_items_ignores_malformed_values(self):
        self.assertEqual(
            pod2m4b.timestamp_items("00:xx Broken\n01:00 Valid", 120),
            [(60000, "Valid")],
        )

    def test_repeated_show_notes_block_is_removed_before_chapter_parsing(self):
        notes = """(0:00) Opening
(2:00) First matchup
(5:00) Second matchup
(0:00) Opening
(2:00) First matchup
(5:00) Second matchup"""
        cleaned = pod2m4b._pod2m4b_dedupe_repeated_note_blocks(notes)
        self.assertEqual(cleaned.count("(0:00) Opening"), 1)
        self.assertEqual(
            pod2m4b.timestamp_items(cleaned, 600),
            [(0, "Opening"), (120000, "First matchup"),
             (300000, "Second matchup")],
        )


    def test_timestamp_items_ignores_backwards_chapter_marker(self):
        notes = """(0:00) Intro
(1:43) Spoilers ahead
(5:47) Main reaction
(2:17:25) Midnight Meter
(2:39) Outro"""
        self.assertEqual(
            pod2m4b.timestamp_items(notes, 9984.888),
            [(0, "Intro"), (103000, "Spoilers ahead"),
             (347000, "Main reaction"), (8245000, "Midnight Meter")],
        )

    def test_timestamp_items_keeps_valid_mm_ss_chronology(self):
        notes = """0:00 Intro
2:39 Short segment
5:47 Main segment"""
        self.assertEqual(
            pod2m4b.timestamp_items(notes, 600),
            [(0, "Intro"), (159000, "Short segment"),
             (347000, "Main segment")],
        )

    def test_split_timestamped_notes_preserves_chapter_markers_in_description(self):
        notes = """[DESCRIPTION]
A short episode introduction.
00:00 Intro
04:25 First topic
07:31 Second topic
More descriptive context after the chapter list."""
        chapters, description = pod2m4b._pod2m4b_split_timestamped_notes(
            notes, 600
        )
        self.assertEqual(chapters, [
            (0, "Intro"), (265000, "First topic"), (451000, "Second topic")
        ])
        self.assertEqual(description, notes)

    def test_timestamped_notes_only_remain_available_as_show_notes(self):
        notes = "[DESCRIPTION]\n0:00 Intro\n1:30 Main topic"
        chapters, description = pod2m4b._pod2m4b_split_timestamped_notes(
            notes, 180
        )
        self.assertEqual(chapters, [(0, "Intro"), (90000, "Main topic")])
        self.assertEqual(description, notes)

    def test_descriptive_notes_without_timestamps_are_unchanged(self):
        notes = "[DESCRIPTION]\nA normal episode description."
        chapters, description = pod2m4b._pod2m4b_split_timestamped_notes(
            notes, 180
        )
        self.assertEqual(chapters, [])
        self.assertEqual(description, notes)

    def test_existing_embedded_chapters_are_preserved_and_timestamp_notes_fill_gaps(self):
        info = {"chapters": [
            {"start_time": "0.000", "tags": {"title": "Embedded intro"}},
            {"start_time": "60.000", "tags": {"title": "Embedded segment"}},
        ]}
        embedded = pod2m4b._pod2m4b_embedded_chapter_items(info, 180)
        note_chapters, description = pod2m4b._pod2m4b_split_timestamped_notes(
            "0:00 Note intro\n1:30 New segment\nDescription text", 180
        )
        by_start = {start: title for start, title in embedded}
        for start, title in note_chapters:
            by_start.setdefault(start, title)
        self.assertEqual(sorted(by_start.items()), [
            (0, "Embedded intro"), (60000, "Embedded segment"),
            (90000, "New segment")
        ])
        self.assertEqual(
            description,
            """0:00 Note intro
1:30 New segment
Description text""",
        )


    def test_ringer_fantasy_episode_seven_publisher_timestamps_are_retained(self):
        notes = """00:00 Intro
2:00 MNF Recap: Patriots 23, Chiefs 20
08:52 Most Underrated Players of the Week
32:22 Power Ranking the Best and Worst Waddle Model Players
01:20:11 Fantasy Court
01:23:58 Stupid Court
02:01:37 Thank you, Lorne!"""
        chapters, description = pod2m4b._pod2m4b_split_timestamped_notes(
            notes, 7722.553
        )
        self.assertEqual(chapters, [
            (0, "Intro"),
            (120000, "MNF Recap: Patriots 23, Chiefs 20"),
            (532000, "Most Underrated Players of the Week"),
            (1942000, "Power Ranking the Best and Worst Waddle Model Players"),
            (4811000, "Fantasy Court"),
            (5038000, "Stupid Court"),
            (7297000, "Thank you, Lorne!"),
        ])
        self.assertEqual(description, notes)


class TimestampSuffixTests(unittest.TestCase):
    def test_timestamped_summary_is_ignored_in_favor_of_clean_chapter_list(self):
        notes = """Stefon Diggs is a Commander (02:32)! Updates (10:25), strategy (19:41), and Bill Simmons joins (01:03:11).
Intro (00:00)
Stefon Diggs (02:32)
SF substation (10:25)
XX rules to win your league (19:41)
Bill Simmons throws grenades (01:03:11)
Another Millennial Banger (01:35:54)
"""
        self.assertEqual(
            pod2m4b.timestamp_items(notes, 6210),
            [
                (0, "Intro"),
                (152000, "Stefon Diggs"),
                (625000, "SF substation"),
                (1181000, "XX rules to win your league"),
                (3791000, "Bill Simmons throws grenades"),
                (5754000, "Another Millennial Banger"),
            ],
        )

    def test_trailing_parenthesized_publisher_timestamps_are_recognized(self):
        notes = """Intro (00:00)
Stefon Diggs (02:32)
SF substation (10:25)
Bill Simmons throws grenades (01:03:11)
"""
        self.assertEqual(
            pod2m4b.timestamp_items(notes, 6210),
            [
                (0, "Intro"),
                (152000, "Stefon Diggs"),
                (625000, "SF substation"),
                (3791000, "Bill Simmons throws grenades"),
            ],
        )

class RssStructuredChapterTests(unittest.TestCase):
    def test_inline_podlove_chapters_use_the_shared_strict_parser(self):
        payload = b"""<rss xmlns:psc="http://podlove.org/simple-chapters">
          <channel>
            <item><title>Other episode</title>
              <psc:chapters>
                <psc:chapter start="0" title="Wrong intro"/>
                <psc:chapter start="1:00" title="Wrong topic"/>
              </psc:chapters>
            </item>
            <item><title>Exact episode</title>
              <psc:chapters>
                <psc:chapter start="0" title="Publisher intro"/>
                <psc:chapter start="1:30.250" title="Publisher topic"/>
                <psc:chapter start="5:00" title="Final segment"/>
              </psc:chapters>
            </item>
          </channel>
        </rss>"""
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit): return payload

        with patch.object(
            pod2m4b.urllib.request, "urlopen", return_value=Response()
        ):
            notes = pod2m4b._pod2m4b_fetch_rss_chapter_text(
                "https://example.test/feed.xml", "Exact episode", 600
            )
        self.assertEqual(
            pod2m4b.timestamp_items(notes, 600),
            [(0, "Publisher intro"), (90250, "Publisher topic"),
             (300000, "Final segment")],
        )

    def test_public_transcript_mirrored_publisher_notes_fill_missing_rss_notes(self):
        xml = b"""<rss><channel><title>Sample Show</title>
          <item><title>Exact episode</title>
            <enclosure url="https://cdn.example.test/exact.mp3" type="audio/mpeg"/>
          </item>
        </channel></rss>"""
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit): return xml

        description = "(00:00) Intro\n(01:30) Main topic"
        with patch.object(pod2m4b.urllib.request, "urlopen", return_value=Response()), \
             patch("podcast_transcript_sources.search_candidate", return_value={
                 "description": description,
                 "source_url": "https://podcasttranscript.ai/library/exact-episode",
             }) as search:
            notes = pod2m4b._pod2m4b_fetch_rss_chapter_text(
                "https://example.test/feed.xml", "Exact episode", 600,
                show_name="Sample Show",
            )
        self.assertTrue(notes.endswith(description))
        self.assertIn("https://podcasttranscript.ai/library/exact-episode", notes)
        self.assertEqual(
            pod2m4b.timestamp_items(notes, 600),
            [(0, "Intro"), (90000, "Main topic")],
        )
        self.assertEqual(
            search.call_args.kwargs["rss_enclosure_url"],
            "https://cdn.example.test/exact.mp3",
        )

    def test_inline_podlove_duplicate_exact_titles_fail_closed(self):
        payload = b"""<rss xmlns:psc="http://podlove.org/simple-chapters">
          <channel>
            <item><title>Exact episode</title>
              <psc:chapters>
                <psc:chapter start="0" title="Intro"/>
                <psc:chapter start="1:00" title="Topic"/>
              </psc:chapters>
            </item>
            <item><title>Exact episode</title></item>
          </channel>
        </rss>"""
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit): return payload

        with patch.object(
            pod2m4b.urllib.request, "urlopen", return_value=Response()
        ):
            with self.assertRaisesRegex(ValueError, "duplicate"):
                pod2m4b._pod2m4b_fetch_rss_chapter_text(
                    "https://example.test/feed.xml", "Exact episode", 600
                )


class RssNotesTests(unittest.TestCase):
    def test_fetches_notes_from_exact_rss_item(self):
        xml = b"""<rss><channel>
          <item><title>Other episode</title><description>Wrong notes</description></item>
          <item><title>Exact episode</title><description><![CDATA[<p>(0:00) Intro</p><p>(1:30) Main</p>]]></description></item>
        </channel></rss>"""
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit): return xml
        with patch.object(pod2m4b.urllib.request, "urlopen", return_value=Response()):
            notes = pod2m4b._pod2m4b_fetch_rss_notes("https://example.test/feed.xml", "Exact episode")
        self.assertIn("(1:30) Main", notes)
        self.assertEqual(pod2m4b.timestamp_items(notes, 120), [(0, "Intro"), (90000, "Main")])

    def test_rss_matching_fails_closed_for_missing_title(self):
        with self.assertRaisesRegex(RuntimeError, "required"):
            pod2m4b._pod2m4b_fetch_rss_notes("https://example.test/feed.xml", "")

    def test_rss_recovers_complete_item_when_trailing_cdata_is_malformed(self):
        payload = b"""<rss><channel>
          <item><title>Exact episode</title><description><![CDATA[(0:00) Intro
(1:30) Main]]></description></item>
          <item><title>Broken trailing episode</title><description><![CDATA[unfinished"""
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit): return payload
        with patch.object(pod2m4b.urllib.request, "urlopen", return_value=Response()):
            notes = pod2m4b._pod2m4b_fetch_rss_notes(
                "https://example.test/feed.xml", "Exact episode"
            )
        self.assertIn("(1:30) Main", notes)



    def test_large_feed_returns_exact_item_without_reading_the_whole_feed(self):
        prefix = (b"<rss><channel><item><title>Exact episode</title>"
                  b"<description>Useful notes</description></item>")
        tail = b"<!--" + (b"x" * (9 * 1024 * 1024)) + b"--></channel></rss>"
        class Response:
            def __init__(self): self.read_bytes = 0
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, limit):
                if self.read_bytes >= len(prefix):
                    return b""
                chunk = prefix[self.read_bytes:self.read_bytes + limit]
                self.read_bytes += len(chunk)
                return chunk
        response = Response()
        with patch.object(pod2m4b.urllib.request, "urlopen", return_value=response):
            notes = pod2m4b._pod2m4b_fetch_rss_notes(
                "https://example.test/feed.xml", "Exact episode",
                max_bytes=8 * 1024 * 1024,
            )
        self.assertEqual(notes, "Useful notes")
        self.assertLess(response.read_bytes, 8 * 1024 * 1024)

    def test_large_feed_target_beyond_scan_limit_fails_closed(self):
        payload = b"<rss><channel>" + (b"<!-- padding -->" * 900000) + (
            b"<item><title>Exact episode</title><description>Late</description></item>"
            b"</channel></rss>"
        )
        class Response:
            def __init__(self): self.offset = 0
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, limit):
                chunk = payload[self.offset:self.offset + limit]
                self.offset += len(chunk)
                return chunk
        with patch.object(pod2m4b.urllib.request, "urlopen", return_value=Response()):
            with self.assertRaisesRegex(RuntimeError, "scan safety limit"):
                pod2m4b._pod2m4b_fetch_rss_notes(
                    "https://example.test/feed.xml", "Exact episode",
                    max_bytes=1024 * 1024, chunk_size=64 * 1024,
                )

    def test_duplicate_exact_titles_in_same_chunk_fail_closed(self):
        payload = b"""<rss><channel>
          <item><title>Exact episode</title><description>First</description></item>
          <item><title>Exact episode</title><description>Second</description></item>
        </channel></rss>"""
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, limit): return payload
        with patch.object(pod2m4b.urllib.request, "urlopen", return_value=Response()):
            with self.assertRaisesRegex(RuntimeError, "more than one"):
                pod2m4b._pod2m4b_fetch_rss_notes(
                    "https://example.test/feed.xml", "Exact episode"
                )

    def test_timestamp_items_recovers_small_local_inversion_but_rejects_bad_outro(self):
        notes = """(0:00) Intro
(1:30) Ohio State storyline
(10:30) Kentucky and North Carolina
(21:20) Tommy Lloyd
(43:15) Kansas vs. Ohio State
(40:04) Kentucky vs. North Carolina
(53:30) Michigan State vs. Gonzaga
(58:27) Virginia vs. UConn
(1:00:35) High Point and LSU
(1:06:30) College Football Playoff Picks"""
        chapters = pod2m4b.timestamp_items(notes, 4399.333)
        self.assertEqual(len(chapters), 10)
        self.assertEqual(chapters[4], (2404000, "Kentucky vs. North Carolina"))
        self.assertEqual(chapters[5], (2595000, "Kansas vs. Ohio State"))
        self.assertEqual(chapters[-1], (3990000, "College Football Playoff Picks"))


class MetadataTests(unittest.TestCase):
    def test_attached_cover_tags_never_become_episode_title(self):
        tags = pod2m4b.tagmap({
            "format": {"tags": {"artist": "Eye On College Basketball"}},
            "streams": [
                {"codec_type": "audio", "tags": {"title": "Real episode title"}},
                {"codec_type": "video", "disposition": {"attached_pic": 1},
                 "tags": {"title": "Cover (front)"}},
            ],
        })
        self.assertEqual(tags.get("title"), "Real episode title")

    def test_extract_notes_deduplicates_same_description_across_metadata_fields(self):
        repeated = "(0:00) Intro\n(2:00) First topic\n(5:00) Final topic"
        notes, _links = pod2m4b.extract_notes({
            "description": repeated,
            "lyrics-eng": repeated,
        })
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0][1], repeated)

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

    def test_extract_notes_reads_podcast_addict_lyrics_eng(self):
        notes, links = pod2m4b.extract_notes({
            "lyrics-eng": "(00:00) Intro\n(01:15) Main discussion"
        })
        self.assertEqual(
            notes,
            [("lyrics-eng", "(00:00) Intro\n(01:15) Main discussion")],
        )
        self.assertEqual(links, [])
        self.assertEqual(
            pod2m4b.timestamp_items(notes[0][1], 120),
            [(0, "Intro"), (75000, "Main discussion")],
        )

    def test_real_60_songs_lyrics_eng_html_yields_six_subchapters(self):
        notes, links = pod2m4b.extract_notes({
            "lyrics-eng": (
                "<p>Show description.</p>\n"
                "<p>(00:00) Intro: Watching ‘SNL’ in the middle of the night</p>\n"
                "<p>(23:08) This week’s song: “Dick in a Box” by The Lonely Island and Justin Timberlake</p>\n"
                "<p>(27:41) Andy Samberg and Co.’s early internet videos</p>\n"
                "<p>(31:52) “Lazy Sunday” and the dawn of the SNL digital short</p>\n"
                "<p>(46:37) The three steps of “Dick In A Box”</p>\n"
                "<p>(54:07) Interview with Josh Gondelman</p>\n"
                "<p>(01:23:40) Outro</p>"
            )
        })
        self.assertEqual(links, [])
        self.assertEqual(len(notes), 1)
        chapters = pod2m4b.timestamp_items(notes[0][1], 5326.785)
        self.assertEqual(len(chapters), 7)
        self.assertEqual(chapters[0], (
            0, "Intro: Watching ‘SNL’ in the middle of the night",
        ))
        self.assertEqual(chapters[1], (
            1388000,
            "This week’s song: “Dick in a Box” by The Lonely Island and Justin Timberlake",
        ))
        self.assertEqual(chapters[-1], (5020000, "Outro"))

    def test_real_cinephobe_lyrics_eng_br_html_yields_28_subchapters(self):
        labels = [
            "Ep 106: American Ninja", "Ep 65: Jiu Jitsu", "Ep 45: Catwoman",
            "Ep 121: The Five Heartbeats", "Ep 171: Waterboy",
            "Ep 26: 6 Underground", "Ep 117: Cobra", "Ep 189: MIB 2",
            "Ep 185: Hard Rain", "Ep 107: Eddie", "Ep 2: Next",
            "Ep 40: Along Came Polly", "Ep 88: Nick Fury: Agent of Shield",
            "Ep 155: Supertroopers", "Ep 110: Sister Act 2: Back in the Habit",
            "Ep 126: White Man's Burden", "Ep 104: Bloodsport",
            "Ep 165: Taken 2", "Ep 89: Blankman", "Ep 48: After Earth",
            "Ep 177: Bringing Down the House", "Ep 103: Road House",
            "Ep 6: Never Back Down", "Ep 27: Wild Wild West",
            "Halloween Special: Leprechaun in the Hood",
            "Ep 154: The Slammin' Salmon", "Ep 190: Congo",
            "Ep 97: Cocktail", "Ep 133: Taxi",
        ]
        times = [
            "0:00", "4:25", "7:31", "10:41", "13:32", "14:41", "15:07",
            "17:17", "18:28", "19:48", "20:38", "30:43", "35:26", "37:47",
            "40:23", "44:25", "45:49", "55:01", "58:00", "63:34", "65:21",
            "70:14", "71:17", "74:06", "76:06", "79:23", "80:50", "91:29",
            "92:57",
        ]
        html = "<p>" + "<br>".join(
            f"{stamp} - {label}" for stamp, label in zip(times, labels)
        ) + "</p>"
        notes, links = pod2m4b.extract_notes({"lyrics-eng": html})
        self.assertEqual(links, [])
        chapters = pod2m4b.timestamp_items(notes[0][1], 6000)
        self.assertEqual(len(chapters), 29)
        self.assertEqual(chapters[0], (0, "Ep 106: American Ninja"))
        self.assertEqual(chapters[1], (265000, "Ep 65: Jiu Jitsu"))
        self.assertEqual(chapters[-1], (5577000, "Ep 133: Taxi"))

    def test_ffmeta_text_builds_episode_and_subchapter_boundaries(self):
        episodes = [
            {"title": "Episode One", "duration_ms": 10000, "publication_date": "2026-12-21",
             "subchapters": [(0, "Opening intro"), (2000, "First segment")]},
            {"title": "Episode Two", "duration_ms": 8000,
             "subchapters": [(3000, "Second segment")]},
        ]
        meta, chapters, total_ms = pod2m4b.ffmeta_text("A Show", episodes, 2000)
        self.assertIn("title=A Show", meta)
        self.assertEqual(total_ms, 20000)
        self.assertEqual(
            [(start, title) for start, _end, title in chapters],
            [(0, "Opening intro"), (2000, "First segment"),
             (12000, "Episode Two"), (15000, "Second segment")],
        )
        self.assertEqual(chapters[-1][1], total_ms)

    def test_ffmeta_text_embeds_global_show_notes_metadata(self):
        episode = {"title": "Episode", "duration_ms": 10000, "publication_date": "2026-12-21",
                   "subchapters": []}
        meta, _chapters, _total = pod2m4b.ffmeta_text(
            "Show", [episode], 0,
            global_tags={"description": "Full show notes",
                         "comment": "Full show notes",
                         "artist": "Test Artist"},
        )
        self.assertIn("description=Full show notes", meta)
        self.assertIn("comment=Full show notes", meta)
        self.assertIn("artist=Test Artist", meta)

    def test_ffmeta_escapes_ffmetadata_reserved_characters(self):
        self.assertEqual(
            pod2m4b.esc(r"A\\B=C;D#E"),
            r"A\\\\B\=C\;D\#E",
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



class SingleModeExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.source = root / "episode.mp3"
        self.source.write_bytes(b"source-fixture")
        self.output = root / "output"
        self.state = root / "state"
        self.args = SimpleNamespace(
            single_source=self.source,
            single_title=None,
            single_output_name=None,
            single_show="Test Show",
            output=self.output,
            dry_run=False,
        )
        self.info = {
            "format": {"duration": "10.0", "tags": {
                "title": "Episode", "date": "2026-12-21",
                "description": "00:00 Opening\n00:01 Main topic",
            }},
            "streams": [{"codec_type": "audio", "tags": {}}],
            "chapters": [],
        }
        self.valid_output_info = {
            "format": {"duration": "10.0", "tags": {
                "title": "episode", "album": "Test Show", "date": "2026-12-21",
                "description": "[DESCRIPTION]\n00:00 Opening\n00:01 Main topic",
                "comment": "[DESCRIPTION]\n00:00 Opening\n00:01 Main topic",
            }},
            "streams": [{"codec_type": "audio", "tags": {}}],
            "chapters": [
                {"start_time": "0", "end_time": "1"},
                {"start_time": "1", "end_time": "10"},
            ],
        }

    def tearDown(self):
        self.temp.cleanup()

    def _fake_ffmpeg(self, commands):
        def run(command):
            commands.append([str(part) for part in command])
            Path(command[-1]).write_bytes(b"mock-m4b-output")
        return run

    def test_single_mode_publishes_only_after_structure_and_decode_validation(self):
        commands = []
        with patch.object(pod2m4b, "STATE", self.state), \
             patch.object(pod2m4b, "probe", side_effect=[self.info, self.valid_output_info]), \
             patch.object(pod2m4b, "run", side_effect=self._fake_ffmpeg(commands)), \
             patch.object(pod2m4b.subprocess, "run",
                          return_value=subprocess.CompletedProcess(["ffmpeg"], 0, "", "")) as decode:
            result = pod2m4b._pod2m4b_single(self.args)

        final = self.output / "episode.m4b"
        self.assertEqual(result, 0)
        self.assertEqual(final.read_bytes(), b"mock-m4b-output")
        self.assertEqual(len(commands), 1)
        self.assertIn("-map_chapters", commands[0])
        self.assertIn("1", commands[0])
        self.assertTrue(any(part.endswith(".partial.m4b") for part in commands[0]))
        self.assertEqual(decode.call_count, 1)
        self.assertFalse((self.state / "lock").exists())
        self.assertFalse(list(self.output.glob("*.partial.m4b")))

    def test_single_mode_removes_partial_output_when_full_decode_fails(self):
        commands = []
        failed_decode = subprocess.CompletedProcess(
            ["ffmpeg"], 1, "", "synthetic decode failure"
        )
        with patch.object(pod2m4b, "STATE", self.state), \
             patch.object(pod2m4b, "probe", side_effect=[self.info, self.valid_output_info]), \
             patch.object(pod2m4b, "run", side_effect=self._fake_ffmpeg(commands)), \
             patch.object(pod2m4b.subprocess, "run", return_value=failed_decode):
            with self.assertRaisesRegex(RuntimeError, "full audio decode failed"):
                pod2m4b._pod2m4b_single(self.args)

        self.assertFalse((self.output / "episode.m4b").exists())
        self.assertFalse(list(self.output.glob("*.partial.m4b")))
        self.assertFalse((self.state / "lock").exists())

    def test_single_mode_rejects_invalid_structure_before_decode_or_publish(self):
        commands = []
        invalid_output = {
            "format": {"duration": "10.0", "tags": {"date": "2026-12-21"}},
            "streams": [{"codec_type": "audio", "tags": {}}],
            "chapters": [],
        }
        with patch.object(pod2m4b, "STATE", self.state), \
             patch.object(pod2m4b, "probe", side_effect=[self.info, invalid_output]), \
             patch.object(pod2m4b, "run", side_effect=self._fake_ffmpeg(commands)), \
             patch.object(pod2m4b.subprocess, "run") as decode:
            with self.assertRaisesRegex(RuntimeError, "structure validation failed"):
                pod2m4b._pod2m4b_single(self.args)

        decode.assert_not_called()
        self.assertFalse((self.output / "episode.m4b").exists())
        self.assertFalse(list(self.output.glob("*.partial.m4b")))
        self.assertFalse((self.state / "lock").exists())

    def test_single_mode_dry_run_does_not_invoke_ffmpeg_or_publish(self):
        self.args.dry_run = True
        with patch.object(pod2m4b, "STATE", self.state), \
             patch.object(pod2m4b, "probe", return_value=self.info), \
             patch.object(pod2m4b, "run") as ffmpeg, \
             patch.object(pod2m4b.subprocess, "run") as decode:
            result = pod2m4b._pod2m4b_single(self.args)

        self.assertEqual(result, 0)
        ffmpeg.assert_not_called()
        decode.assert_not_called()
        self.assertFalse((self.output / "episode.m4b").exists())
        self.assertFalse(list(self.output.glob("*.partial.m4b")))
        self.assertFalse((self.state / "lock").exists())

    def test_single_mode_replaces_invalid_legacy_output_after_verified_build(self):
        self.output.mkdir(parents=True)
        final = self.output / "episode.m4b"
        final.write_bytes(b"legacy-output-without-chapter-manifest")
        commands = []
        with patch.object(pod2m4b, "STATE", self.state), \
             patch.object(Path, "home", return_value=self.source.parent / "home"), \
             patch.object(pod2m4b, "probe", side_effect=[self.info, self.valid_output_info]), \
             patch.object(pod2m4b, "run", side_effect=self._fake_ffmpeg(commands)), \
             patch.object(
                 pod2m4b.subprocess, "run",
                 return_value=subprocess.CompletedProcess(["ffmpeg"], 0, "", ""),
             ):
            result = pod2m4b._pod2m4b_single(self.args)

        self.assertEqual(result, 0)
        self.assertEqual(final.read_bytes(), b"mock-m4b-output")
        backups = list((self.source.parent / "home" / ".local" / "backups"
                        / "pod2m4b" / "legacy-m4b").rglob("episode.m4b"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), b"legacy-output-without-chapter-manifest")
        manifest = json.loads((self.output / "episode.source.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["status"], "VALID_SUCCESS")
        self.assertEqual(manifest["show"], "Test Show")
        self.assertFalse((self.state / "lock").exists())

    def test_single_mode_cleans_partial_output_when_conversion_command_fails(self):
        with patch.object(pod2m4b, "STATE", self.state), \
             patch.object(pod2m4b, "probe", return_value=self.info), \
             patch.object(pod2m4b, "run",
                          side_effect=subprocess.CalledProcessError(1, ["ffmpeg"])):
            with self.assertRaises(subprocess.CalledProcessError):
                pod2m4b._pod2m4b_single(self.args)

        self.assertFalse((self.output / "episode.m4b").exists())
        self.assertFalse(list(self.output.glob("*.partial.m4b")))
        self.assertFalse((self.state / "lock").exists())


class RecoveryOverrideTests(unittest.TestCase):
    def test_expecting_better_exact_identity_override_has_fourteen_verified_chapters(self):
        override = pod2m4b._pod2m4b_recovery_override(
            "If Books Could Kill", "Expecting Better", 4528.0
        )
        self.assertIsNotNone(override)
        self.assertEqual(len(override["chapter_items"]), 14)
        self.assertEqual(
            [start // 1000 for start, _title in override["chapter_items"]],
            [0, 157, 342, 836, 1236, 1451, 1670, 1980, 2260, 2750, 3182, 3525, 3955, 4232],
        )
        self.assertEqual(
            [title for _start, title in override["chapter_items"]],
            ["Why they’re covering Expecting Better*",
             "Oster’s background and the “missing women” retraction*",
             "The book and pregnancy advice overload*",
             "Caffeine and the nausea problem*",
             "Sushi, deli meats and listeria*",
             "History of alcohol guidance*",
             "Oster’s case for light drinking*",
             "How alcohol reaches the fetus*",
             "Astley Hemingway’s rebuttal*",
             "Problems with Oster’s favorite studies*",
             "Other research on light drinking*",
             "FASD rates in Europe and the US*",
             "Paternalism and the verdict*",
             "Oster’s husband*"],
        )
        self.assertTrue(all(title.endswith("*") for _start, title in override["chapter_items"]))

    def test_expecting_better_override_rejects_wrong_identity_and_short_duration(self):
        self.assertIsNone(pod2m4b._pod2m4b_recovery_override(
            "If Books Could Kill", "Different episode", 4528.0
        ))
        self.assertIsNone(pod2m4b._pod2m4b_recovery_override(
            "If Books Could Kill", "Expecting Better", 4200.0
        ))

    def test_scarface_exact_identity_override_has_eight_chronological_chapters(self):
        override = pod2m4b._pod2m4b_recovery_override(
            "The Rewatchables",
            "‘Scarface’ With Bill Simmons, Chris Ryan, Sean Fennessey, and Van Lathan",
            10817.0,
        )
        self.assertIsNotNone(override)
        self.assertEqual(len(override["chapter_items"]), 8)
        self.assertEqual(override["chapter_items"][0], (0, override["chapter_items"][0][1]))
        self.assertEqual(override["chapter_items"][1][0], 20 * 60 * 1000 + 4 * 1000)
        self.assertTrue(all(title.endswith("*") for _start, title in override["chapter_items"]))

    def test_recovery_override_rejects_wrong_identity_and_short_duration(self):
        self.assertIsNone(pod2m4b._pod2m4b_recovery_override(
            "The Rewatchables", "Different episode", 10817.0
        ))
        self.assertIsNone(pod2m4b._pod2m4b_recovery_override(
            "The Rewatchables",
            "‘Scarface’ With Bill Simmons, Chris Ryan, Sean Fennessey, and Van Lathan",
            7000.0,
        ))


class ProbePerformanceTests(unittest.TestCase):
    def test_probe_reports_elapsed_time_without_changing_result(self):
        class Result:
            stdout = '{"format":{"duration":"10.0"},"streams":[],"chapters":[]}'

        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            patch.object(pod2m4b.subprocess, "run", return_value=Result()),
            patch.object(pod2m4b.time, "perf_counter", side_effect=[1.0, 1.025]),
            redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            result = pod2m4b.probe(Path("/source/episode.mp3"))
        self.assertEqual(result["format"]["duration"], "10.0")
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(
            json.loads(Result.stdout)["format"]["duration"], "10.0"
        )
        self.assertIn(
            "FFPROBE_TIMING: episode.mp3 | elapsed_ms=25.0",
            stderr.getvalue(),
        )


class EpisodeFirstChapterTests(unittest.TestCase):
    def test_mirrored_publisher_notes_preserve_source_provenance(self):
        notes = (
            "[PUBLIC TRANSCRIPT INDEX MIRRORED PUBLISHER NOTES]\n"
            "Source: https://podcasttranscript.ai/library/exact-episode\n"
            "Intro (00:00)\n"
            "Main topic (00:30)"
        )
        episode = {
            "show": "Sample Show",
            "title": "Episode A",
            "duration_ms": 120000,
            "notes": notes,
        }
        with tempfile.TemporaryDirectory() as directory:
            _meta, chapters, _total, parsed_notes, count = (
                pod2m4b._pod2m4b_episode_meta(
                    episode, [], Path(directory) / "missing.ffmeta"
                )
            )
        self.assertEqual(count, 2)
        self.assertEqual(
            episode["_chapter_artifact_provenance"],
            "public_mirrored_publisher_notes",
        )
        self.assertIn("https://podcasttranscript.ai/library/exact-episode", parsed_notes)
        artifact = pod2m4b._pod2m4b_validate_chapter_artifact(
            chapters, count, 120000, "a" * 64,
            "public_mirrored_publisher_notes",
        )
        self.assertEqual(
            artifact["artifact_provenance"], "public_mirrored_publisher_notes"
        )

    def test_html_show_notes_timestamps_become_episode_local_chapters(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            html = root / "episode.html"
            html.write_text(
                "<h2>Segments</h2><p>00:12 Intro</p>"
                "<p>01:05 Main discussion</p>"
                "<a href='https://example.test'>Source</a>",
                encoding="utf-8",
            )
            episode = {
                "title": "Episode A",
                "duration_ms": 120000,
                "notes": "[DESCRIPTION]\nEmbedded details",
            }
            meta, chapters, total, notes, count = (
                pod2m4b._pod2m4b_episode_meta(
                    episode, [html], root / "missing.ffmeta"
                )
            )
        self.assertEqual(total, 120000)
        self.assertEqual(
            [(start, title) for start, _end, title in chapters],
            [(0, "Episode A"), (12000, "Intro"), (65000, "Main discussion")],
        )
        self.assertEqual(count, 2)
        self.assertIn("Embedded details", notes)
        self.assertIn("https://example.test", notes)

    def test_episode_sidecar_and_show_note_timestamps_are_both_retained(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            html = root / "episode.html"
            html.write_text("<p>00:20 From show notes</p>", encoding="utf-8")
            sidecar = root / "episode.ffmeta"
            sidecar.write_text(
                ";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\n"
                "START=0\nEND=30000\ntitle=Sidecar opening\n"
                "[CHAPTER]\nTIMEBASE=1/1000\nSTART=30000\n"
                "END=120000\ntitle=Sidecar section\n",
                encoding="utf-8",
            )
            episode = {
                "title": "Episode B",
                "duration_ms": 120000,
                "notes": "",
            }
            _meta, chapters, _total, _notes, count = (
                pod2m4b._pod2m4b_episode_meta(
                    episode, [html], sidecar
                )
            )
        self.assertEqual(count, 1)  # Only one marker came from show notes.
        self.assertIn("00:20 From show notes", _notes)
        self.assertEqual(
            [(start, title) for start, _end, title in chapters],
            [(0, "Sidecar opening"), (20000, "From show notes"),
             (30000, "Sidecar section")],
        )

    def test_publisher_timestamps_skip_transcript_override_lookup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            episode = {
                "show": "Sample Show",
                "title": "Episode C",
                "duration_ms": 120000,
                "notes": "00:00 Publisher intro\n00:30 Publisher topic",
            }
            with patch.object(
                pod2m4b, "_pod2m4b_recovery_override",
                return_value={
                    "source_type": "user_verified_transcript_chapter_index",
                    "chapter_items": [(0, "Transcript intro*"),
                                      (30000, "Transcript topic*")],
                    "source_url": "https://example.test/transcript",
                },
            ) as recovery:
                _meta, chapters, _total, notes, count = (
                    pod2m4b._pod2m4b_episode_meta(
                        episode, [], root / "missing.ffmeta"
                    )
                )
        recovery.assert_not_called()
        self.assertEqual(count, 2)
        self.assertEqual(
            [(start, title) for start, _end, title in chapters],
            [(0, "Publisher intro"), (30000, "Publisher topic")],
        )
        self.assertEqual(
            episode["_chapter_artifact_provenance"],
            "publisher_timestamped_source",
        )
        self.assertNotIn("[RECOVERED TIMESTAMPED TRANSCRIPT]", notes)

    def test_publisher_titles_win_when_approved_sidecar_fills_timeline(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "episode.mp3"
            source.write_bytes(b"fixture")
            sidecar = root / "episode.ffmeta"
            sidecar.write_text(";FFMETADATA1\n", encoding="utf-8")
            episode = {
                "show": "Sample Show",
                "title": "Episode D",
                "path": source,
                "duration_ms": 120000,
                "notes": "00:00 Publisher intro\n00:30 Publisher topic",
            }
            imported = [
                (0, 30000, "Imported intro"),
                (30000, 60000, "Imported topic"),
                (60000, 120000, "Imported extra"),
            ]
            with patch.object(
                pod2m4b, "_pod2m4b_read_sidecar", return_value=imported
            ), patch.object(
                pod2m4b, "_pod2m4b_validate_imported_sidecar_artifact",
                return_value=3,
            ):
                _meta, chapters, _total, _notes, count = (
                    pod2m4b._pod2m4b_episode_meta(
                        episode, [], sidecar
                    )
                )
        self.assertEqual(count, 3)
        self.assertEqual(
            [(start, title) for start, _end, title in chapters],
            [(0, "Publisher intro"), (30000, "Publisher topic"),
             (60000, "Imported extra")],
        )
        self.assertEqual(
            episode["_chapter_artifact_provenance"],
            "publisher_timestamped_source",
        )

    def test_adjacent_timestamp_links_are_split_into_distinct_lines(self):
        with tempfile.TemporaryDirectory() as directory:
            html = Path(directory) / "episode.html"
            html.write_text(
                '<a href="https://example.test/one">00:10 First</a>'
                '<a href="https://example.test/two">00:20 Second</a>',
                encoding="utf-8",
            )
            body, links = pod2m4b._pod2m4b_html_content(html)
        self.assertEqual(
            pod2m4b.timestamp_items(body, 60),
            [(10000, "First"), (20000, "Second")],
        )
        self.assertEqual(len(links), 2)

    def test_episode_dry_run_does_not_create_output_directories(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "episode.mp3"
            source.write_bytes(b"source-fixture")
            output = root / "not-created"
            episode = {
                "path": source,
                "title": "Episode",
                "duration_ms": 10000, "publication_date": "2026-12-21",
                "notes": "00:02 Intro",
            }
            args = SimpleNamespace(output=output, force=False, dry_run=True)
            result = pod2m4b._pod2m4b_build_episode(
                args, "Show", episode, root / "Podcast-Notes"
            )
        self.assertEqual(result, "dry-run")
        self.assertFalse(output.exists())

    def test_safe_stem_respects_utf8_filename_byte_limit(self):
        stem = pod2m4b._pod2m4b_safe_stem("é" * 200, max_bytes=220)
        self.assertLessEqual(len(stem.encode("utf-8")), 220)
        self.assertTrue(stem)
        self.assertFalse(stem.endswith("\ufffd"))

    def test_show_output_name_only_adds_suffix_for_sanitization_collisions(self):
        self.assertEqual(
            pod2m4b._pod2m4b_show_output_name("Normal Show", False),
            "Normal Show",
        )
        left = pod2m4b._pod2m4b_show_output_name("A:B", True)
        right = pod2m4b._pod2m4b_show_output_name("A_B", True)
        self.assertNotEqual(left, right)
        self.assertTrue(left.startswith("A_B - "))
        self.assertTrue(right.startswith("A_B - "))
        self.assertLessEqual(len(left.encode("utf-8")), 220)
        self.assertLessEqual(len(right.encode("utf-8")), 220)

    def test_duplicate_episode_titles_include_source_extension(self):
        mp3 = pod2m4b._pod2m4b_episode_output_stem(
            "Same title", Path("episode.mp3"), True
        )
        m4a = pod2m4b._pod2m4b_episode_output_stem(
            "Same title", Path("episode.m4a"), True
        )
        self.assertNotEqual(mp3, m4a)
        self.assertRegex(mp3, r" - [0-9a-f]{10}$")
        self.assertRegex(m4a, r" - [0-9a-f]{10}$")

    def test_duplicate_episode_suffix_survives_long_title_truncation(self):
        mp3 = pod2m4b._pod2m4b_episode_output_stem(
            "Very long title " * 40, Path("episode.mp3"), True
        )
        m4a = pod2m4b._pod2m4b_episode_output_stem(
            "Very long title " * 40, Path("episode.m4a"), True
        )
        self.assertNotEqual(mp3, m4a)
        self.assertRegex(mp3, r" - [0-9a-f]{10}$")
        self.assertRegex(m4a, r" - [0-9a-f]{10}$")
        self.assertLessEqual(len(mp3.encode("utf-8")), 220)
        self.assertLessEqual(len(m4a.encode("utf-8")), 220)

    def test_safe_stem_removes_path_and_platform_reserved_characters(self):
        self.assertEqual(
            pod2m4b._pod2m4b_safe_stem("../A:B? Episode"),
            "_A_B_ Episode",
        )



class MultiShowPipelineTests(unittest.TestCase):
    def test_default_builds_one_episode_file_per_source_and_preserves_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output_root = root / "output"
            state_root = root / "state"
            originals = {}
            for show in ("Show Alpha", "Show Beta"):
                folder = source_root / show
                folder.mkdir(parents=True)
                for index in (1, 2):
                    episode = folder / f"episode-{index:02d}.mp3"
                    payload = f"fixture:{show}:{index}".encode()
                    episode.write_bytes(payload)
                    originals[episode] = payload

            source_info = {
                "format": {"duration": "10.0", "tags": {"title": "Episode", "date": "2026-12-21"}},
                "streams": [{"codec_type": "audio", "tags": {}}],
                "chapters": [],
            }
            valid_output_info = {
                "format": {"duration": "10.0", "tags": {
                    "description": "Useful episode notes",
                    "comment": "Useful episode notes",
                }},
                "streams": [{"codec_type": "audio", "tags": {}}],
                "chapters": [{"start_time": "0", "end_time": "10"}],
            }

            output_info = {
                "format": {"duration": "10.0", "tags": {"date": "2026-12-21"}},
                "streams": [{"codec_type": "audio", "tags": {}}],
                "chapters": [
                    {"start_time": "0", "end_time": "1"},
                    {"start_time": "1", "end_time": "10"},
                ],
            }

            def fake_probe(path):
                if str(path).endswith(".partial.m4b"):
                    return output_info
                info = dict(source_info)
                info["format"] = {
                    "duration": "10.0",
                    "tags": {
                        "title": Path(path).stem,
                        "date": "2026-12-21",
                        "lyrics-eng": "00:00 Opening\n00:01 Main topic",
                    },
                }
                return info

            def fake_ffmpeg(command):
                # Model FFmpeg's metadata mux: the output probe must report the
                # metadata actually supplied for this episode, not a fixed
                # fixture that can silently diverge as notes are normalized.
                tags = {}
                for argument in command:
                    argument = str(argument)
                    for key in ("description", "comment"):
                        prefix = f"{key}="
                        if argument.startswith(prefix):
                            tags[key] = argument[len(prefix):]
                output_info["format"]["tags"] = tags
                Path(command[-1]).write_bytes(b"mock-conversion-output")

            stdout = io.StringIO()
            argv = [
                "pod2m4b", "--source", str(source_root),
                "--output", str(output_root),
            ]
            with (
                patch.object(pod2m4b, "STATE", state_root),
                patch.object(pod2m4b, "probe", side_effect=fake_probe),
                patch.object(pod2m4b, "run", side_effect=fake_ffmpeg),
                patch.object(pod2m4b, "run_with_progress", side_effect=lambda cmd, **kwargs: pod2m4b.run(cmd)),
                patch.object(
                    pod2m4b.subprocess, "run",
                    return_value=subprocess.CompletedProcess(
                        ["ffmpeg"], 0, "", ""
                    ),
                ),
                patch.object(pod2m4b.shutil, "which", return_value="/usr/bin/ffmpeg"),
                patch.object(sys, "argv", argv),
                patch.object(sys, "stdin", SimpleNamespace(isatty=lambda: True)),
                patch("builtins.input", return_value="CONVERT"),
                redirect_stdout(stdout),
            ):
                result = pod2m4b.main()

            self.assertEqual(result, 0)
            self.assertIn(
                "SUMMARY: shows=2 built=4 would_build=0 skipped=0 failed=0",
                stdout.getvalue(),
            )
            for show in ("Show Alpha", "Show Beta"):
                for index in (1, 2):
                    episode_path = source_root / show / f"episode-{index:02d}.mp3"
                    stem = pod2m4b._pod2m4b_episode_output_stem(
                        f"episode-{index:02d}",
                        episode_path,
                        False,
                        show=show,
                        publication_date="2026-12-21",
                    )
                    self.assertTrue(
                        (output_root / show / f"{stem}.m4b").is_file(),
                        msg=f"missing expected M4B {output_root / show / f'{stem}.m4b'}\\nstdout:\\n{stdout.getvalue()}",
                    )
                    self.assertTrue(
                        (output_root / show / f"{stem}.txt").is_file()
                    )
            self.assertFalse((state_root / "lock").exists())
            for episode, payload in originals.items():
                self.assertEqual(episode.read_bytes(), payload)


class NoCombinedModeTests(unittest.TestCase):
    def test_combine_show_flag_is_rejected(self):
        with patch.object(sys, "argv", ["pod2m4b", "--combine-show"]):
            with self.assertRaises(SystemExit):
                pod2m4b.main()


class MuxedChapterTimingTests(unittest.TestCase):
    def test_validator_rejects_collapsed_chapter_boundaries(self):
        expected = [
            (0, 1388000, "Episode"),
            (1388000, 1661000, "Chapter two"),
            (1661000, 1912000, "Chapter three"),
            (1912000, 2797000, "Chapter four"),
        ]
        actual = [
            {"start_time": "0", "end_time": "0.000001", "tags": {"title": "Episode"}},
            {"start_time": "0.000001", "end_time": "0.000002", "tags": {"title": "Chapter two"}},
            {"start_time": "0.000002", "end_time": "0.000003", "tags": {"title": "Chapter three"}},
            {"start_time": "0.000003", "end_time": "2.797", "tags": {"title": "Chapter four"}},
        ]
        with self.assertRaisesRegex(RuntimeError, "chapter 1 timing mismatch"):
            pod2m4b._pod2m4b_validate_chapters(actual, expected)

    def test_validator_accepts_boundaries_within_one_second(self):
        expected = [
            (0, 5000, "Episode"),
            (5000, 12000, "Second section"),
        ]
        actual = [
            {"start_time": "0.000", "end_time": "5.250"},
            {"start_time": "5.250", "end_time": "12.000"},
        ]
        pod2m4b._pod2m4b_validate_chapters(actual, expected)

    @unittest.skipUnless(
        __import__("shutil").which("ffmpeg") and __import__("shutil").which("ffprobe"),
        "FFmpeg and ffprobe are required for the muxer integration test",
    )
    def test_real_ffmpeg_m4b_mux_preserves_multiple_chapter_boundaries(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_audio = root / "source-audio.mp3"
            cover = root / "cover.jpg"
            source = root / "source-with-art.mp3"
            metadata = root / "chapters.ffmeta"
            output = root / "output.m4b"
            subprocess.run(
                ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=12",
                 "-c:a", "libmp3lame", "-q:a", "5", str(source_audio)],
                check=True, capture_output=True, text=True,
            )
            subprocess.run(
                ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                 "-f", "lavfi", "-i", "color=c=red:s=64x64",
                 "-frames:v", "1", str(cover)],
                check=True, capture_output=True, text=True,
            )
            subprocess.run(
                ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                 "-i", str(source_audio), "-i", str(cover),
                 "-map", "0:a:0", "-map", "1:v:0", "-c:a", "copy",
                 "-c:v", "copy", "-disposition:v:0", "attached_pic",
                 "-id3v2_version", "3", str(source)],
                check=True, capture_output=True, text=True,
            )
            source_info = pod2m4b.probe(source)
            source_duration_ms = pod2m4b.duration_ms(source_info)
            episode = {
                "title": "Fixture episode",
                "duration_ms": source_duration_ms,
                "subchapters": [
                    (1388, "Chapter two"),
                    (1661, "Chapter three"),
                    (1912, "Chapter four"),
                    (2797, "Chapter five"),
                    (3247, "Chapter six"),
                    (5020, "Outro"),
                ],
            }
            meta, expected, total_ms = pod2m4b.ffmeta_text(
                "Fixture show", [episode], 0
            )
            metadata.write_text(meta, encoding="utf-8")
            work = root / "work"
            work.mkdir()
            extracted_cover = pod2m4b._pod2m4b_extract_attached_cover(
                source, source_info, work
            )
            self.assertIsNotNone(extracted_cover)
            extracted_info = pod2m4b.probe(extracted_cover)
            extracted_stream = next(
                stream for stream in extracted_info.get("streams", [])
                if stream.get("codec_type") == "video"
            )
            self.assertEqual(extracted_stream.get("codec_name"), "mjpeg")
            self.assertLessEqual(extracted_stream.get("width", 10**9), 500)
            self.assertLessEqual(extracted_stream.get("height", 10**9), 500)
            subprocess.run(
                ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                 "-i", str(source), "-f", "ffmetadata", "-i", str(metadata),
                 "-i", str(extracted_cover), "-map", "0:a:0", "-map", "2:v:0",
                 "-map_metadata", "0", "-map_chapters", "1",
                 "-metadata", "title=Fixture episode",
                 "-metadata", "date=2026-12-21",
                 "-metadata", "comment=[PUBLICATION DATE PROVENANCE] Source: rss",
                 "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
                 "-c:v", "copy", "-disposition:v:0", "attached_pic",
                 "-movflags", "+faststart", "-f", "ipod", str(output)],
                check=True, capture_output=True, text=True,
            )
            actual = pod2m4b.probe(output)
            self.assertLessEqual(
                abs(pod2m4b.duration_ms(actual) - total_ms), 5000
            )
            output_tags = actual.get("format", {}).get("tags", {})
            self.assertEqual(output_tags.get("date"), "2026-12-21")
            self.assertIn(
                "[PUBLICATION DATE PROVENANCE] Source: rss",
                output_tags.get("comment", ""),
            )
            self.assertEqual(
                sum(s.get("codec_type") == "video" for s in actual.get("streams", [])),
                1,
            )
            pod2m4b._pod2m4b_validate_chapters(
                actual.get("chapters", []), expected
            )



class LockAndOptionalNotesTests(unittest.TestCase):
    def test_stale_lock_is_quarantined_and_reacquired(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "lock"
            lock.mkdir()
            (lock / "pid").write_text("987654", encoding="ascii")
            with patch.object(pod2m4b.os, "kill", side_effect=ProcessLookupError):
                pod2m4b._pod2m4b_acquire_lock(lock)
            self.assertEqual(
                (lock / "pid").read_text(encoding="ascii"),
                str(pod2m4b.os.getpid()),
            )
            self.assertFalse(list(Path(directory).glob("lock.stale-*")))

    def test_active_lock_is_preserved_and_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "lock"
            lock.mkdir()
            (lock / "pid").write_text("12345", encoding="ascii")
            with (
                patch.object(pod2m4b.os, "kill", return_value=None),
                patch.object(Path, "read_bytes", return_value=b"python pod2m4b --run"),
            ):
                with self.assertRaisesRegex(RuntimeError, "active.*process"):
                    pod2m4b._pod2m4b_acquire_lock(lock)
            self.assertEqual(
                (lock / "pid").read_text(encoding="ascii"), "12345"
            )

    def test_lock_with_unexpected_content_is_not_recovered(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "lock"
            lock.mkdir()
            (lock / "pid").write_text("987654", encoding="ascii")
            protected = lock / "user-data"
            protected.write_text("preserve", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "unexpected content"):
                pod2m4b._pod2m4b_acquire_lock(lock)
            self.assertEqual(protected.read_text(encoding="utf-8"), "preserve")

    def test_stale_partial_cleanup_removes_only_old_tool_owned_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stale = root / ".Episode.abc.partial.m4b"
            fresh = root / ".Episode.def.partial.txt"
            unrelated = root / ".Other.abc.partial.m4b"
            stale.write_bytes(b"stale")
            fresh.write_bytes(b"fresh")
            unrelated.write_bytes(b"unrelated")
            old_time = __import__("time").time() - 90000
            __import__("os").utime(stale, (old_time, old_time))
            removed = pod2m4b._pod2m4b_cleanup_stale_partials(root, "Episode")
            self.assertEqual(removed, 1)
            self.assertFalse(stale.exists())
            self.assertTrue(fresh.exists())
            self.assertTrue(unrelated.exists())

    def test_unverifiable_lock_is_not_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = Path(directory) / "lock"
            lock.mkdir()
            with self.assertRaisesRegex(RuntimeError, "unexpected content"):
                pod2m4b._pod2m4b_acquire_lock(lock)
            self.assertTrue(lock.is_dir())

    def test_valid_existing_m4b_restores_missing_companion_notes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "episode.mp3"
            source.write_bytes(b"read-only-source")
            show_dir = root / "output" / "Show"
            show_dir.mkdir(parents=True)
            output = show_dir / "Episode.m4b"
            output.write_bytes(b"validated-existing-m4b")
            state_root = root / "state"
            state_root.mkdir()
            args = SimpleNamespace(
                output=root / "output", force=False, dry_run=False, no_txt=False
            )
            episode = {
                "path": source, "title": "Episode", "duration_ms": 10000, "publication_date": "2026-12-21",
                "notes": "Useful embedded notes", "subchapters": [],
                "info": {"chapters": [
                    {"start_time": "0", "tags": {"title": "Opening"}},
                    {"start_time": "5", "tags": {"title": "Main topic"}},
                ]},
            }
            valid_info = {
                "format": {"duration": "10.0", "tags": {
                    "title": "Episode", "album": "Show", "date": "2026-12-21",
                    "description": "Useful embedded notes", "comment": "Useful embedded notes",
                }},
                "streams": [{"codec_type": "audio", "tags": {}}],
                "chapters": [
                    {"start_time": "0.000", "end_time": "5.000", "tags": {"title": "Opening"}},
                    {"start_time": "5.000", "end_time": "10.000", "tags": {"title": "Main topic"}},
                ],
            }
            _meta, expected_chapters, expected_duration, embedded_notes, timestamp_count = (
                pod2m4b._pod2m4b_episode_meta(
                    episode, [], root / "Podcast-Notes" / "Show" / "episode.ffmeta"
                )
            )
            source_sha256 = pod2m4b.orphan_cleanup.sha256_file(source)
            chapter_artifact = pod2m4b._pod2m4b_validate_chapter_artifact(
                expected_chapters, timestamp_count, expected_duration, source_sha256,
                episode["_chapter_artifact_provenance"],
            )
            output_sha256 = pod2m4b.orphan_cleanup.sha256_file(output)
            (show_dir / "Episode.source.json").write_text(json.dumps({
                "schema_version": 2, "status": "VALID_SUCCESS",
                "source_path": str(source.resolve()), "source_sha256": source_sha256,
                "output_path": str(output.resolve()), "output_sha256": output_sha256,
                "show": "Show", "title": "Episode", "publication_date": "2026-12-21",
                "duration_ms": expected_duration,
                "chapter_artifact_sha256": chapter_artifact["artifact_sha256"],
                "chapter_artifact_provenance": chapter_artifact["artifact_provenance"],
                "chapter_count": len(expected_chapters),
                "notes_sha256": __import__("hashlib").sha256(
                    embedded_notes.encode("utf-8")
                ).hexdigest(),
                "cover_present": False,
            }), encoding="utf-8")
            with (
                patch.object(pod2m4b, "STATE", state_root),
                patch.object(pod2m4b, "probe", return_value=valid_info),
                patch.object(
                    pod2m4b.subprocess, "run",
                    return_value=subprocess.CompletedProcess(
                        ["ffmpeg"], 0, "", ""
                    ),
                ),
                patch.object(pod2m4b, "run") as encode,
            ):
                result = pod2m4b._pod2m4b_build_episode(
                    args, "Show", episode, root / "Podcast-Notes"
                )
            notes = show_dir / "Episode.txt"
            self.assertEqual(result, "skipped")
            self.assertTrue(notes.is_file())
            self.assertIn("Useful embedded notes", notes.read_text(encoding="utf-8"))
            self.assertEqual(output.read_bytes(), b"validated-existing-m4b")
            encode.assert_not_called()

    def test_orphaned_notes_do_not_block_missing_m4b_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "episode.mp3"
            source.write_bytes(b"read-only-source")
            show_dir = root / "output" / "Show"
            show_dir.mkdir(parents=True)
            notes = show_dir / "Episode.txt"
            notes.write_text("preserve existing notes", encoding="utf-8")
            state_root = root / "state"
            state_root.mkdir()
            args = SimpleNamespace(
                output=root / "output", force=False, dry_run=False, no_txt=False
            )
            episode = {
                "path": source, "title": "Episode", "duration_ms": 10000, "publication_date": "2026-12-21",
                "publication_date_source": "rss",
                "publication_date_url": "https://publisher.example/feed.xml",
                "publication_date_raw": "Mon, 21 Dec 2026 00:00:00 GMT",
                "publication_date_match": "exact_guid",
                "publication_date_retrieved_at": "2026-12-21T12:00:00Z",
                "notes": "New notes", "subchapters": [],
                "info": {"chapters": [
                    {"start_time": "0", "tags": {"title": "Opening"}},
                    {"start_time": "5", "tags": {"title": "Main topic"}},
                ]},
            }
            valid_info = {
                "format": {"duration": "10.0", "tags": {
                    "description": "New notes\n\n[PUBLICATION DATE PROVENANCE]\nPublication date: 2026-12-21\nSource: rss\nURL: https://publisher.example/feed.xml\nRaw value: Mon, 21 Dec 2026 00:00:00 GMT\nMatch: exact_guid\nRetrieved at: 2026-12-21T12:00:00Z", "comment": "New notes\n\n[PUBLICATION DATE PROVENANCE]\nPublication date: 2026-12-21\nSource: rss\nURL: https://publisher.example/feed.xml\nRaw value: Mon, 21 Dec 2026 00:00:00 GMT\nMatch: exact_guid\nRetrieved at: 2026-12-21T12:00:00Z",
                }},
                "streams": [{"codec_type": "audio", "tags": {}}],
                "chapters": [
                    {"start_time": "0.000", "end_time": "5.000", "tags": {"title": "Opening"}},
                    {"start_time": "5.000", "end_time": "10.000", "tags": {"title": "Main topic"}},
                ],
            }

            encoded_commands = []
            def fake_ffmpeg(command):
                encoded_commands.append(command)
                Path(command[-1]).write_bytes(b"recovered-m4b")

            with (
                patch.object(pod2m4b, "STATE", state_root),
                patch.object(pod2m4b, "probe", return_value=valid_info),
                patch.object(pod2m4b, "run", side_effect=fake_ffmpeg),
                patch.object(pod2m4b, "run_with_progress", side_effect=lambda cmd, **kwargs: pod2m4b.run(cmd)),
                patch.object(
                    pod2m4b.subprocess, "run",
                    return_value=subprocess.CompletedProcess(
                        ["ffmpeg"], 0, "", ""
                    ),
                ),
            ):
                result = pod2m4b._pod2m4b_build_episode(
                    args, "Show", episode, root / "Podcast-Notes"
                )
            self.assertEqual(result, "built")
            self.assertTrue((show_dir / "Episode.m4b").is_file())
            command_text = " ".join(map(str, encoded_commands[0]))
            for value in (
                "[PUBLICATION DATE PROVENANCE]",
                "Publication date: 2026-12-21",
                "Source: rss",
                "URL: https://publisher.example/feed.xml",
                "Raw value: Mon, 21 Dec 2026 00:00:00 GMT",
                "Match: exact_guid",
                "Retrieved at: 2026-12-21T12:00:00Z",
            ):
                self.assertIn(value, command_text)
            self.assertEqual(notes.read_text(encoding="utf-8"), "preserve existing notes")


    def test_default_omits_companion_txt_when_no_notes_exist(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "episode.mp3"
            source.write_bytes(b"read-only-source")
            output_root = root / "output"
            state_root = root / "state"
            state_root.mkdir(parents=True)
            args = SimpleNamespace(
                output=output_root, force=False, dry_run=False, no_txt=False
            )
            episode = {
                "path": source, "title": "Episode", "duration_ms": 10000, "publication_date": "2026-12-21",
                "notes": "", "subchapters": [],
                "info": {"chapters": [
                    {"start_time": "0", "tags": {"title": "Opening"}},
                    {"start_time": "5", "tags": {"title": "Main topic"}},
                ]},
            }
            valid_output_info = {
                "format": {"duration": "10.0", "tags": {
                    "description": "[LYRICS-ENG]\\nUseful episode notes",
                    "comment": "[LYRICS-ENG]\\nUseful episode notes",
                }},
                "streams": [{"codec_type": "audio", "tags": {}}],
                "chapters": [
                    {"start_time": "0.000", "end_time": "5.000", "tags": {"title": "Opening"}},
                    {"start_time": "5.000", "end_time": "10.000", "tags": {"title": "Main topic"}},
                ],
            }

            def fake_ffmpeg(command):
                Path(command[-1]).write_bytes(b"mock-m4b-output")

            with (
                patch.object(pod2m4b, "STATE", state_root),
                patch.object(pod2m4b, "probe", return_value=valid_output_info),
                patch.object(pod2m4b, "run", side_effect=fake_ffmpeg),
                patch.object(pod2m4b, "run_with_progress", side_effect=lambda cmd, **kwargs: pod2m4b.run(cmd)),
                patch.object(
                    pod2m4b.subprocess, "run",
                    return_value=subprocess.CompletedProcess(
                        ["ffmpeg"], 0, "", ""
                    ),
                ),
            ):
                result = pod2m4b._pod2m4b_build_episode(
                    args, "Show", episode, root / "Podcast-Notes"
                )

            self.assertEqual(result, "built")
            self.assertTrue((output_root / "Show" / "Episode.m4b").is_file())
            self.assertFalse((output_root / "Show" / "Episode.txt").exists())


    def test_no_txt_build_publishes_m4b_without_companion_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "episode.mp3"
            source.write_bytes(b"read-only-source")
            output_root = root / "output"
            state_root = root / "state"
            state_root.mkdir(parents=True)
            existing_notes = output_root / "Show" / "Episode.txt"
            existing_notes.parent.mkdir(parents=True)
            existing_notes.write_text("user notes to preserve", encoding="utf-8")
            args = SimpleNamespace(
                output=output_root, force=False, dry_run=False, no_txt=True
            )
            episode = {
                "path": source, "title": "Episode", "duration_ms": 10000, "publication_date": "2026-12-21",
                "notes": "[LYRICS-ENG]\\nUseful episode notes", "subchapters": [],
                "info": {"chapters": [
                    {"start_time": "0", "tags": {"title": "Opening"}},
                    {"start_time": "5", "tags": {"title": "Main topic"}},
                ]},
            }
            valid_output_info = {
                "format": {"duration": "10.0", "tags": {
                    "description": "[LYRICS-ENG]\\nUseful episode notes",
                    "comment": "[LYRICS-ENG]\\nUseful episode notes",
                }},
                "streams": [{"codec_type": "audio", "tags": {}}],
                "chapters": [
                    {"start_time": "0.000", "end_time": "5.000", "tags": {"title": "Opening"}},
                    {"start_time": "5.000", "end_time": "10.000", "tags": {"title": "Main topic"}},
                ],
            }

            def fake_ffmpeg(command):
                Path(command[-1]).write_bytes(b"mock-m4b-output")

            with (
                patch.object(pod2m4b, "STATE", state_root),
                patch.object(pod2m4b, "probe", return_value=valid_output_info),
                patch.object(pod2m4b, "run", side_effect=fake_ffmpeg),
                patch.object(pod2m4b, "run_with_progress", side_effect=lambda cmd, **kwargs: pod2m4b.run(cmd)),
                patch.object(
                    pod2m4b.subprocess, "run",
                    return_value=subprocess.CompletedProcess(
                        ["ffmpeg"], 0, "", ""
                    ),
                ),
            ):
                result = pod2m4b._pod2m4b_build_episode(
                    args, "Show", episode, root / "Podcast-Notes"
                )

            self.assertEqual(result, "built")
            self.assertTrue((output_root / "Show" / "Episode.m4b").is_file())
            self.assertEqual(existing_notes.read_text(encoding="utf-8"), "user notes to preserve")
            self.assertEqual(source.read_bytes(), b"read-only-source")
            self.assertFalse((state_root / "lock").exists())






class ReadOnlyAuditTests(unittest.TestCase):
    def test_audit_reports_ready_episode_and_does_not_create_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source" / "Sample Show"
            source.mkdir(parents=True)
            episode = source / "episode.mp3"
            episode.write_bytes(b"unchanged")
            output = root / "output"
            info = {
                "format": {"duration": "600", "tags": {"title": "A Good Episode", "date": "2026-12-20", "description": "(0:00) Intro"}},
                "streams": [{"codec_type": "audio", "codec_name": "mp3", "sample_rate": "44100", "channels": 2, "tags": {}}],
            }
            args = SimpleNamespace(source=root / "source", audit_json=False)
            log = io.StringIO()
            with patch.object(pod2m4b, "probe", return_value=info), redirect_stdout(log):
                result = pod2m4b._pod2m4b_audit(args)
            self.assertEqual(result, 0)
            self.assertIn("NO_SHOW_NOTES", log.getvalue())
            self.assertIn("chapters=1", log.getvalue())
            self.assertFalse(output.exists())
            self.assertEqual(episode.read_bytes(), b"unchanged")

    def test_audit_json_marks_missing_notes(self):
        import json
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "source" / "Show"
            folder.mkdir(parents=True)
            episode = folder / "silent-notes.mp3"
            episode.write_bytes(b"unchanged")
            info = {
                "format": {"duration": "60", "tags": {}},
                "streams": [{"codec_type": "audio", "codec_name": "mp3", "sample_rate": "44100", "channels": 2, "tags": {}}],
                "chapters": [
                    {"start_time": "0.0", "tags": {"title": "Intro"}},
                    {"start_time": "30.0", "tags": {"title": "Main segment"}},
                ],
            }
            args = SimpleNamespace(source=root / "source", audit_json=True)
            log = io.StringIO()
            with patch.object(pod2m4b, "probe", return_value=info), redirect_stdout(log):
                result = pod2m4b._pod2m4b_audit(args)
            report = json.loads(log.getvalue())
            self.assertEqual(result, 0)
            self.assertEqual(report["counts"]["NO_SHOW_NOTES"], 1)
            self.assertEqual(report["episodes"][0]["status"], "NO_SHOW_NOTES")
            self.assertEqual(report["episodes"][0]["source_chapters"], [
                {"start_ms": 0, "title": "Intro"},
                {"start_ms": 30000, "title": "Main segment"},
            ])
            self.assertEqual(episode.read_bytes(), b"unchanged")


class DateFirstFilenameTests(unittest.TestCase):
    def test_embedded_publication_date_and_show_are_in_filename(self):
        date, source = pod2m4b._pod2m4b_publication_date({"date": "2026-12-20T23:30:00-05:00"})
        self.assertEqual(date, "2026-12-20")
        self.assertEqual(source, "embedded:date")
        stem = pod2m4b._pod2m4b_episode_output_stem(
            "Championship Preview", Path("/podcasts/Cover 3/episode.mp3"),
            False, show="Cover 3", publication_date="2026-12-21",
        )
        self.assertEqual(stem, "2026-12-21 - Cover 3 - Championship Preview")

    def test_missing_publication_date_stays_unknown_and_download_date_is_omitted(self):
        date, source = pod2m4b._pod2m4b_publication_date({})
        self.assertEqual((date, source), ("Unknown Date", "unavailable"))
        stem = pod2m4b._pod2m4b_episode_output_stem(
            "Episode", Path("/podcasts/Show/episode.mp3"), False,
            show="Show", publication_date="Unknown Date",
        )
        self.assertEqual(stem, "Show - Episode")

    def test_year_only_metadata_is_not_fabricated_into_january_first(self):
        self.assertEqual(
            pod2m4b._pod2m4b_publication_date({"date": "2021"}),
            ("Unknown Date", "unavailable"),
        )
        self.assertEqual(
            pod2m4b._pod2m4b_publication_date({"date": "2021-01"}),
            ("Unknown Date", "unavailable"),
        )

    def test_invalid_full_publication_date_is_rejected(self):
        self.assertEqual(
            pod2m4b._pod2m4b_publication_date({"date": "2021-02-30"}),
            ("Unknown Date", "unavailable"),
        )

    def test_filename_sanitizes_components_and_disambiguates_duplicates(self):
        stem = pod2m4b._pod2m4b_episode_output_stem(
            "A/B: Episode", Path("/podcasts/Show/a-b.mp3"), True,
            show="Show? Name", publication_date="2026-12-20",
        )
        self.assertNotIn("/", stem)
        self.assertNotIn(":", stem)
        self.assertTrue(stem.startswith("2026-12-20 - Show_ Name - A_B_ Episode - "))
        self.assertRegex(stem, r" - [0-9a-f]{10}$")


class DownloadOrderTests(unittest.TestCase):
    def test_episode_queue_filter_matches_one_exact_source(self):
        first = {"path": Path("/podcasts/show/one.mp3"), "show": "Show"}
        second = {"path": Path("/podcasts/show/two.mp3"), "show": "Show"}
        self.assertEqual(
            pod2m4b._pod2m4b_filter_episode_queue(
                [first, second], Path("/podcasts/show/two.mp3")
            ),
            [second],
        )

    def test_episode_queue_filter_fails_closed_when_source_missing(self):
        episode = {"path": Path("/podcasts/show/one.mp3"), "show": "Show"}
        with self.assertRaisesRegex(RuntimeError, "matched 0"):
            pod2m4b._pod2m4b_filter_episode_queue(
                [episode], Path("/podcasts/show/missing.mp3")
            )

    def test_episode_queue_filter_fails_closed_on_duplicate_path(self):
        path = Path("/podcasts/show/one.mp3")
        with self.assertRaisesRegex(RuntimeError, "matched 2"):
            pod2m4b._pod2m4b_filter_episode_queue(
                [{"path": path}, {"path": path}], path
            )

    def test_global_queue_sorts_newest_publication_date_first_across_shows(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            oldest_download = root / "oldest-download.mp3"
            newest_download = root / "newest-download.mp3"
            middle_download = root / "middle-download.mp3"
            for path in (oldest_download, newest_download, middle_download):
                path.write_bytes(b"x")
            os.utime(oldest_download, (100, 100))
            os.utime(newest_download, (300, 300))
            os.utime(middle_download, (200, 200))
            queue = [
                {"path": oldest_download, "show": "Zulu",
                 "publication_date": "2026-12-23", "publication_date_status": "VERIFIED"},
                {"path": newest_download, "show": "Alpha",
                 "publication_date": "2026-12-20", "publication_date_status": "VERIFIED"},
                {"path": middle_download, "show": "Bravo",
                 "publication_date": "2026-12-21", "publication_date_status": "VERIFIED"},
            ]
            queue.sort(key=pod2m4b._pod2m4b_publication_sort_key)
            self.assertEqual(
                [item["path"].name for item in queue],
                ["oldest-download.mp3", "middle-download.mp3", "newest-download.mp3"],
            )

    def test_equal_publication_dates_use_deterministic_show_and_filename_order(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            alpha = root / "same-a.mp3"
            bravo = root / "same-b.mp3"
            alpha.write_bytes(b"x")
            bravo.write_bytes(b"x")
            queue = [
                {"path": bravo, "show": "Zulu", "publication_date": "2026-12-22"},
                {"path": alpha, "show": "Alpha", "publication_date": "2026-12-22"},
            ]
            queue.sort(key=pod2m4b._pod2m4b_publication_sort_key)
            self.assertEqual(
                [(item["show"], item["path"].name) for item in queue],
                [("Alpha", "same-a.mp3"), ("Zulu", "same-b.mp3")],
            )

    def test_publication_cap_defaults_to_six_and_supports_explicit_override(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            queue = []
            for index in range(105):
                path = root / f"episode-{index:03}.mp3"
                path.write_bytes(b"x")
                queue.append({
                    "path": path, "show": f"Show {index % 4}",
                    "publication_date": (dt.date(2026, 1, 1) +
                                         dt.timedelta(days=index)).isoformat(),
                })
            selected, deferred = pod2m4b._pod2m4b_select_publication_queue(queue)
            self.assertEqual(len(selected), 6)
            self.assertEqual(len(deferred), 99)
            self.assertEqual(selected[0]["publication_date"], "2026-04-15")
            self.assertEqual(selected[-1]["publication_date"], "2026-04-10")
            self.assertEqual(deferred[0]["publication_date"], "2026-04-09")
            self.assertEqual(deferred[-1]["publication_date"], "2026-01-01")

            selected_override, deferred_override = (
                pod2m4b._pod2m4b_select_publication_queue(queue, limit=100)
            )
            self.assertEqual(len(selected_override), 100)
            self.assertEqual(len(deferred_override), 5)
            self.assertEqual(selected_override[0]["publication_date"], "2026-04-15")
            self.assertEqual(deferred_override[-1]["publication_date"], "2026-01-01")

    def test_main_rejects_nonpositive_episode_limit_before_scanning(self):
        with patch.object(sys, "argv", ["pod2m4b", "--limit", "0"]):
            with self.assertRaises(SystemExit) as raised:
                pod2m4b.main()
        self.assertEqual(raised.exception.code, 2)

    def test_publication_queue_rejects_missing_or_partial_dates(self):
        path = Path("/podcasts/show/episode.mp3")
        for value in ("", "2026", "Unknown Date", None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    pod2m4b._pod2m4b_publication_sort_key({
                        "path": path, "show": "Show", "publication_date": value,
                    })


    def test_main_processes_multi_show_queue_by_publication_date_not_download_time(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output_root = root / "output"
            state_root = root / "state"
            state_root.mkdir()
            fixtures = (
                ("Zulu Show", "old-download-new-publication.mp3", 100, "2026-12-23"),
                ("Alpha Show", "new-download-old-publication.mp3", 300, "2026-12-20"),
                ("Bravo Show", "middle-download.mp3", 200, "2026-12-21"),
            )
            publication_by_name = {}
            for show, filename, timestamp, publication_date in fixtures:
                folder = source_root / show
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / filename
                path.write_bytes(b"fixture")
                os.utime(path, (timestamp, timestamp))
                publication_by_name[filename] = publication_date

            def fake_probe(path):
                return {
                    "format": {"duration": "10.0",
                               "tags": {"date": publication_by_name[Path(path).name]},
                    },
                    "streams": [{"codec_type": "audio", "tags": {}}],
                    "chapters": [],
                }

            processed = []
            output_log = io.StringIO()
            args = [
                "pod2m4b", "--dry-run", "--source", str(source_root),
                "--output", str(output_root),
            ]
            def fake_build(_args, show, episode, *_pos, **_kwargs):
                processed.append((show, episode["path"].name))
                return "dry-run"

            with (
                patch.object(pod2m4b, "probe", side_effect=fake_probe),
                patch.object(pod2m4b, "_pod2m4b_build_episode", side_effect=fake_build),
                patch.object(pod2m4b, "STATE", state_root),
                patch.object(sys, "argv", args),
                redirect_stdout(output_log),
            ):
                result = pod2m4b.main()

            self.assertEqual(result, 0)
            self.assertIn("QUEUE_PRIORITY: four listening/readiness tiers", output_log.getvalue())
            self.assertIn("BATCH_SELECTION: verified_candidates=3 | candidate_pool=3 | successful_output_target=10", output_log.getvalue())
            self.assertIn("BATCH_PREVIEW_COMPLETE: initial_candidates=3 | candidate_pool=3 | successful_output_target=10 | max=10", output_log.getvalue())
            self.assertIn("SCANNING_SHOW [", output_log.getvalue())
            self.assertIn("PROBING [1/1]: new-download-old-publication.mp3", output_log.getvalue())
            self.assertEqual(
                processed,
                [
                    ("Zulu Show", "old-download-new-publication.mp3"),
                    ("Bravo Show", "middle-download.mp3"),
                    ("Alpha Show", "new-download-old-publication.mp3"),
                ],
            )


    def test_main_tops_up_after_unverified_outputs_skip_during_build(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output_root = root / "output"
            state_root = root / "state"
            state_root.mkdir()
            dates = {}
            for index in range(12):
                folder = source_root / f"Show {index}"
                folder.mkdir(parents=True)
                path = folder / f"episode-{index}.mp3"
                path.write_bytes(b"fixture")
                dates[path.name] = (
                    dt.date(2026, 12, 20) + dt.timedelta(days=index)
                ).isoformat()

            def fake_probe(path):
                return {
                    "format": {"duration": "10.0",
                               "tags": {"date": dates[Path(path).name]}},
                    "streams": [{"codec_type": "audio", "tags": {}}],
                    "chapters": [],
                }

            processed = []
            def fake_build(_args, show, episode, *_pos, **_kwargs):
                processed.append(episode["path"].name)
                # Six top-ranked candidates skip; the batch must continue until
                # two candidates pass dry-run validation or the pool is exhausted.
                if episode["path"].name in {
                    f"episode-{index}.mp3" for index in range(6, 12)
                }:
                    return "skipped"
                return "dry-run"

            output_log = io.StringIO()
            args = [
                "pod2m4b", "--dry-run", "--limit", "2",
                "--source", str(source_root), "--output", str(output_root),
            ]
            with (
                patch.object(pod2m4b, "probe", side_effect=fake_probe),
                patch.object(pod2m4b, "_pod2m4b_build_episode",
                             side_effect=fake_build),
                patch.object(pod2m4b, "STATE", state_root),
                patch.object(sys, "argv", args),
                redirect_stdout(output_log),
            ):
                result = pod2m4b.main()

            self.assertEqual(result, 0)
            self.assertEqual(
                processed,
                [f"episode-{index}.mp3" for index in range(11, 3, -1)],
            )
            self.assertIn("built=0 would_build=2 skipped=6", output_log.getvalue())
            self.assertIn("deferred_by_build_target=4", output_log.getvalue())

    def test_manifest_proven_successes_do_not_consume_new_build_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            output_root = root / "output"
            state_root = root / "state"
            state_root.mkdir()
            dates = {}
            for index in range(8):
                folder = source_root / f"Show {index}"
                folder.mkdir(parents=True)
                path = folder / f"episode-{index}.mp3"
                path.write_bytes(b"fixture")
                dates[path.name] = (
                    dt.date(2026, 12, 20) + dt.timedelta(days=index)
                ).isoformat()

            def fake_probe(path):
                return {
                    "format": {"duration": "10.0",
                               "tags": {"date": dates[Path(path).name]}},
                    "streams": [{"codec_type": "audio", "tags": {}}],
                    "chapters": [],
                }

            valid_names = {f"episode-{index}.mp3" for index in range(6)}
            processed = []
            def fake_build(_args, show, episode, *_pos, **_kwargs):
                processed.append(episode["path"].name)
                return "dry-run"

            output_log = io.StringIO()
            args = [
                "pod2m4b", "--dry-run", "--limit", "2",
                "--source", str(source_root), "--output", str(output_root),
            ]
            with (
                patch.object(pod2m4b, "probe", side_effect=fake_probe),
                patch.object(
                    pod2m4b, "_pod2m4b_manifest_proves_existing_success",
                    side_effect=lambda _output, episode:
                        episode["path"].name in valid_names,
                ),
                patch.object(pod2m4b, "_pod2m4b_build_episode",
                             side_effect=fake_build),
                patch.object(pod2m4b, "STATE", state_root),
                patch.object(sys, "argv", args),
                redirect_stdout(output_log),
            ):
                result = pod2m4b.main()

            self.assertEqual(result, 0)
            self.assertEqual(processed, ["episode-7.mp3", "episode-6.mp3"])
            self.assertIn(
                "BATCH_SELECTION: verified_candidates=8 | candidate_pool=2 | successful_output_target=2",
                output_log.getvalue(),
            )
            self.assertIn("preexisting_valid_success=6", output_log.getvalue())
            self.assertIn("deferred=0", output_log.getvalue())
            self.assertIn("BATCH_PREVIEW_COMPLETE: initial_candidates=2 | candidate_pool=2 | successful_output_target=2 | max=10",
                          output_log.getvalue())

    def test_probe_failure_is_reported_and_returns_nonzero(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "source" / "Show"
            folder.mkdir(parents=True)
            bad = folder / "bad.mp3"
            good = folder / "good.mp3"
            bad.write_bytes(b"bad")
            good.write_bytes(b"good")
            os.utime(bad, (300, 300))
            os.utime(good, (200, 200))
            source_info = {
                "format": {"duration": "10.0", "tags": {"date": "2026-12-21"}},
                "streams": [{"codec_type": "audio", "tags": {}}],
                "chapters": [],
            }
            def fake_probe(path):
                if Path(path).name == "bad.mp3":
                    raise RuntimeError("fixture probe failure")
                return source_info
            args = [
                "pod2m4b", "--dry-run", "--source", str(root / "source"),
                "--output", str(root / "output"),
            ]
            output_log = io.StringIO()
            with (
                patch.object(pod2m4b, "probe", side_effect=fake_probe),
                patch.object(pod2m4b, "_pod2m4b_build_episode", return_value="dry-run"),
                patch.object(sys, "argv", args),
                redirect_stdout(output_log),
            ):
                result = pod2m4b.main()

            self.assertEqual(result, 1)
            self.assertIn("probe_failed=1", output_log.getvalue())
            self.assertIn("SKIP_PROBE_ERROR: bad.mp3", output_log.getvalue())


class RssDiscoveryTests(unittest.TestCase):
    def test_discovery_returns_validated_candidate_feed_without_claiming_match(self):
        payload = b'{"results":[{"collectionName":"Example Show","artistName":"Host","feedUrl":"https://example.test/feed.xml","trackCount":42},{"collectionName":"Bad","feedUrl":"javascript:alert(1)"}]}'
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit): return payload
        with patch.object(pod2m4b.urllib.request, "urlopen", return_value=Response()):
            result = pod2m4b._pod2m4b_discover_rss_feeds(["Example Show"])
        self.assertTrue(result["read_only"])
        self.assertIn("unverified", result["warning"].lower())
        self.assertEqual(result["shows"][0]["status"], "CANDIDATES_REQUIRE_VERIFICATION")
        self.assertEqual(len(result["shows"][0]["candidates"]), 1)
        self.assertEqual(result["shows"][0]["candidates"][0]["feed_url"], "https://example.test/feed.xml")

    def test_discovery_ranks_missing_note_shows_and_respects_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "audit.json"
            report.write_text(json.dumps({"episodes": [
                {"show": "Small", "status": "NO_SHOW_NOTES"},
                {"show": "Large", "status": "NO_SHOW_NOTES"},
                {"show": "Large", "status": "NO_SHOW_NOTES"},
                {"show": "Ready", "status": "READY"},
            ]}), encoding="utf-8")
            with patch.object(pod2m4b, "_pod2m4b_discover_rss_feeds",
                              return_value={"shows": [{"show": "Large"}]}) as discover:
                result = pod2m4b._pod2m4b_rss_discovery_from_audit(report, limit=1)
        discover.assert_called_once_with(["Large", "Small"], limit=1)
        self.assertEqual(result["missing_episode_total_in_report"], 3)
        self.assertEqual(result["shows_considered"], 1)
        self.assertEqual(result["shows"][0]["missing_episode_count"], 2)

    def test_rss_preview_reports_exact_missing_and_duplicate_titles(self):
        payload = b"""<rss><channel>
          <item><title>Exact Episode</title><description>Notes</description></item>
          <item><title>Other Episode</title><description>Other</description></item>
          <item><title>Exact Episode</title><description>Duplicate</description></item>
        </channel></rss>"""
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, limit):
                nonlocal payload
                chunk, payload = payload[:limit], payload[limit:]
                return chunk
        with patch.object(pod2m4b.urllib.request, "urlopen", return_value=Response()):
            result = pod2m4b._pod2m4b_preview_rss_matches(
                "https://example.test/feed.xml",
                ["Exact Episode", "Missing Episode"],
            )
        self.assertEqual(result["matched"], [])
        self.assertEqual(result["ambiguous"], [
            {"episode_title": "Exact Episode", "match_count": 2,
             "reason": "duplicate_exact_titles_in_feed"}
        ])
        self.assertEqual(result["unmatched"], ["Missing Episode"])
        self.assertTrue(result["complete"])

    def test_rss_preview_certifies_unique_exact_match_only_after_complete_feed(self):
        payload = b"""<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
          <item><title>Exact Episode</title><content:encoded><![CDATA[Show notes]]></content:encoded></item>
          <item><title>Another Episode</title><description>Other</description></item>
        </channel></rss>"""
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, limit):
                nonlocal payload
                chunk, payload = payload[:limit], payload[limit:]
                return chunk
        with patch.object(pod2m4b.urllib.request, "urlopen", return_value=Response()):
            result = pod2m4b._pod2m4b_preview_rss_matches(
                "https://example.test/feed.xml", ["Exact Episode"])
        self.assertEqual(len(result["matched"]), 1)
        self.assertTrue(result["matched"][0]["has_notes"])
        self.assertEqual(result["unmatched"], [])

    def test_rss_preview_fails_closed_for_duplicate_source_episode_titles(self):
        payload = b"""<rss><channel>
          <item><title>Exact Episode</title><description>Notes</description></item>
        </channel></rss>"""
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, limit):
                nonlocal payload
                chunk, payload = payload[:limit], payload[limit:]
                return chunk
        with patch.object(pod2m4b.urllib.request, "urlopen", return_value=Response()):
            result = pod2m4b._pod2m4b_preview_rss_matches(
                "https://example.test/feed.xml",
                ["Exact Episode", " exact   episode "],
            )
        self.assertEqual(result["matched"], [])
        self.assertEqual(result["ambiguous"][0]["source_occurrences"], 2)
        self.assertEqual(result["ambiguous"][0]["reason"],
                         "duplicate_episode_titles_in_source_audit")

    def test_rss_preview_rejects_incomplete_feed_at_byte_limit(self):
        payload = b"<rss><channel>" + (b"<!-- padding -->" * 100)
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, limit):
                nonlocal payload
                chunk, payload = payload[:limit], payload[limit:]
                return chunk
        with patch.object(pod2m4b.urllib.request, "urlopen", return_value=Response()):
            with self.assertRaisesRegex(RuntimeError, "safety limit"):
                pod2m4b._pod2m4b_preview_rss_matches(
                    "https://example.test/feed.xml", ["Exact Episode"],
                    max_bytes=128, chunk_size=64)

    def test_rss_feed_discovery_covers_more_than_fifty_shows_and_preserves_order(self):
        names = [f"Show {index:02d}" for index in range(65)]
        payload = json.dumps({"results": []}).encode("utf-8")

        class Response:
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def read(self, _limit): return payload

        with patch.object(pod2m4b.urllib.request, "urlopen",
                          side_effect=lambda *_args, **_kwargs: Response()) as opened:
            result = pod2m4b._pod2m4b_discover_rss_feeds(names, limit=100)

        self.assertEqual(opened.call_count, 65)
        self.assertEqual([item["show"] for item in result["shows"]], names)
        self.assertTrue(all(item["status"] == "NO_CANDIDATES"
                            for item in result["shows"]))

    def test_discovery_rejects_invalid_limit(self):
        with self.assertRaisesRegex(RuntimeError, "between 1 and 200"):
            pod2m4b._pod2m4b_discover_rss_feeds(["Show"], limit=0)


if __name__ == "__main__":
    unittest.main()
