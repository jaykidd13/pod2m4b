"""Offline end-to-end tests for chapter_discovery_run using the real engine."""
import io
import json
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest.mock import patch

import chapter_discovery_run as runner

FEED = "https://example.com/feed"
OTHER = "https://example.com/other"
CHAPTERS = "https://example.com/chapters.json"
GOOD = [{"startTime": 0, "title": "A"}, {"startTime": 90, "title": "B"}]


def feed(channel="The Sample Podcast", padding=0, json_notes="No markers"):
    return (
        '<rss xmlns:podcast="https://podcastindex.org/namespace/1.0"><channel>'
        f"<title>{channel}</title>"
        "<item><title>Notes</title><description>00:00 Start\n02:00 Next</description></item>"
        "<item><title>Json</title><pubDate>Tue, 01 Dec 2026 12:00:00 +0000</pubDate>"
        f"<description>{json_notes}</description>"
        f'<podcast:chapters url="{CHAPTERS}" type="application/json+chapters"/></item>'
        f"<!--{'x' * padding}--></channel></rss>"
    ).encode()


class RunnerTests(unittest.TestCase):
    def run_with(self, body, titles=("Notes", "Json"), chapters=GOOD, explicit=None,
                 urls=(), accepted=(), save=False, date="", runs=1):
        calls = []

        def opener(request, *args, **kwargs):
            url = request.full_url
            calls.append(url)
            if url == CHAPTERS:
                return io.BytesIO(json.dumps({"chapters": chapters}).encode())
            return io.BytesIO(body)

        candidates = {"shows": [{"show": "Sample",
                                 "candidates": [{"feed_url": url} for url in urls]}]}
        if explicit is None:
            explicit = {} if urls else {"Sample": FEED}
        with tempfile.TemporaryDirectory() as directory:
            coverage = Path(directory) / "coverage.json"
            coverage.write_text(json.dumps({"episodes": [
                {"show": "Sample", "episode_title": title, "duration_seconds": 600,
                 "publication_date": date, "status": "NEEDS_PUBLIC_DISCOVERY"}
                for title in titles
            ]}), encoding="utf-8")
            cache = Path(directory) / "cache.jsonl"
            # Optional yt-dlp availability must not change these configured-source tests.
            with patch("urllib.request.urlopen", opener), patch("chapter_batch_discovery.shutil.which", return_value=None):
                for _ in range(runs):
                    report = runner.run(coverage, explicit, candidates, set(accepted),
                                        cache, 50, 10, save)
            self.cache_lines = len(cache.read_text().splitlines()) if cache.exists() else 0
        return report, calls

    def test_notes_and_chapter_json_with_one_fetch_per_url(self):
        report, calls = self.run_with(feed())
        self.assertEqual(report["counts"], {"CHAPTERS_FOUND": 2})
        self.assertEqual(sorted(calls), [CHAPTERS, FEED])
        self.assertEqual(report["episodes"][1]["source"]["type"], runner.JSON_SOURCE)
        self.assertIn("CACHE_MODE=READ_ONLY", runner.summarize(report))
        self.assertEqual(self.cache_lines, 0)

    def test_cache_is_opt_in_append_only_and_reused(self):
        report, _calls = self.run_with(feed(), save=True, runs=2)
        self.assertEqual(self.cache_lines, 2)
        self.assertEqual({e["cache_status"] for e in report["episodes"]}, {"HIT"})

    def test_known_timestamp_free_description_still_checks_structured_chapters(self):
        previous = runner.KNOWN_NO_RSS_TIMESTAMPS
        runner.KNOWN_NO_RSS_TIMESTAMPS = {("sample", "json")}
        try:
            report, calls = self.run_with(
                feed(json_notes="No timestamp lines"), titles=("Json",)
            )
        finally:
            runner.KNOWN_NO_RSS_TIMESTAMPS = previous
        self.assertEqual(report["counts"], {"CHAPTERS_FOUND": 1})
        self.assertEqual(report["episodes"][0]["source"]["type"], runner.JSON_SOURCE)
        self.assertEqual(sorted(calls), [CHAPTERS, FEED])

    def test_bad_chapter_json_is_rejected(self):
        a, b = GOOD
        bad = [
            [a], [b, {"startTime": 100, "title": "C"}], [a, b, b], [a, b, {"startTime": 30, "title": "C"}],
            [a, {"startTime": -1, "title": "C"}], [a, {"startTime": 600, "title": "C"}],
            [a, {"startTime": 90, "title": " "}],
        ]
        for chapters in bad:
            with self.subTest(chapters=chapters):
                report, _calls = self.run_with(feed(), titles=("Json",), chapters=chapters)
                self.assertNotIn("CHAPTERS_FOUND", report["counts"])

    def test_bad_chapter_json_falls_back_to_show_notes(self):
        report, _calls = self.run_with(
            feed(json_notes="00:00 Start\n02:00 Next"), titles=("Json",), chapters=[])
        self.assertEqual(report["episodes"][0]["source"]["type"], "RSS timestamped show notes")

    def test_publication_date_mismatch(self):
        report, _calls = self.run_with(feed(), titles=("Json",), date="2026-11-01")
        self.assertEqual(report["counts"], {"NEEDS_REVIEW": 1})

    def test_two_matching_candidates_are_ambiguous_in_any_order(self):
        for urls in ((FEED, OTHER), (OTHER, FEED)):
            report, _calls = self.run_with(feed(), urls=urls, accepted=("Sample",), save=True)
            self.assertEqual(report["feeds"][0]["status"], "AMBIGUOUS_FEED")
            self.assertEqual(self.cache_lines, 0)

    def test_exact_apple_catalog_title_reduces_feed_preflight_requests(self):
        candidates = {"shows": [{
            "show": "Sample",
            "candidates": [
                {"podcast_title": "Other Podcast", "feed_url": OTHER},
                {"podcast_title": "Sample", "feed_url": FEED},
            ],
        }]}
        with patch.object(runner, "channel_title", return_value="Sample") as channel:
            feeds, log = runner.select_feeds(["Sample"], {}, candidates, set(), 10)
        channel.assert_called_once_with(FEED, 10)
        self.assertEqual(feeds, {"Sample": FEED})
        self.assertEqual(log[0]["status"], "ACCEPTED")

    def test_wrong_title_needs_approval_and_a_single_url(self):
        body = feed("Another Show")
        report, _calls = self.run_with(body)
        self.assertEqual(report["feeds"][0]["status"], "TITLE_MISMATCH")
        self.assertEqual(report["episodes_without_verified_feed"], 2)
        report, _calls = self.run_with(body, accepted=("Sample",))
        self.assertEqual(report["feeds"][0]["status"], "ACCEPTED")
        report, _calls = self.run_with(body, urls=(FEED, OTHER), accepted=("Sample",))
        self.assertEqual(report["episodes_without_verified_feed"], 2)

    def test_feed_over_eight_mebibytes_is_usable(self):
        report, _calls = self.run_with(feed(padding=9 * 1024 * 1024), titles=("Notes",))
        self.assertEqual(report["counts"], {"CHAPTERS_FOUND": 1})

    def test_download_limit_is_exact(self):
        for size, allowed in ((100, True), (101, False), (100 + 64 * 1024, False)):
            with self.subTest(size=size):
                with patch("urllib.request.urlopen", lambda *a, **k: io.BytesIO(b"x" * size)):
                    with runner.fetch_cache(max_bytes=100):
                        request = urllib.request.Request(FEED)
                        if allowed:
                            with urllib.request.urlopen(request) as response:
                                self.assertEqual(len(response.read()), size)
                        else:
                            with self.assertRaises(runner.FeedTooLarge):
                                urllib.request.urlopen(request)

    def test_engine_and_urlopen_are_restored_after_errors(self):
        engine = runner.discovery.rss_chapter_preview.pod2m4b

        def state():
            return (engine._pod2m4b_preview_rss_matches, urllib.request.urlopen,
                    runner.discovery.discover_rss)

        before = state()
        with self.assertRaises(KeyError):
            with runner.fetch_cache():
                raise KeyError("boom")
        self.assertEqual(before, state())


    def test_public_transcript_index_is_attempted_without_publisher_sources(self):
        row = {"show": "Sample", "episode_title": "Unknown", "duration_seconds": 600}
        with patch("chapter_batch_discovery.shutil.which", return_value=None), \
             patch.object(runner.discovery.podcast_transcript_sources, "search_candidate",
                          return_value=None):
            result = runner.discovery.discover_one(row, "", {}, "yt-dlp", 5, 90.0, {})
        self.assertEqual(result["status"], "NO_PUBLIC_CHAPTERS_FOUND")
        self.assertEqual(
            result["attempted_sources"], ["public_transcript_index_podcasttranscript_ai"]
        )
        self.assertIn("rss_show_notes", result["unconfigured_sources"])

    def test_no_chapters_is_reported_only_after_configured_sources_were_checked(self):
        row = {"show": "Sample", "episode_title": "Unknown", "duration_seconds": 600}
        with (
            patch.object(runner.discovery, "discover_rss", return_value=None),
            patch.object(runner.discovery.official_episode_page_discovery, "discover",
                         return_value=None),
            patch.object(runner.discovery.podcast_transcript_sources, "search_candidate",
                         return_value=None),
            patch("chapter_batch_discovery.shutil.which", return_value=None),
        ):
            result = runner.discovery.discover_one(
                row, FEED, {}, "yt-dlp", 5, 90.0, {}
            )
        self.assertEqual(result["status"], "NO_PUBLIC_CHAPTERS_FOUND")
        self.assertEqual(
            result["attempted_sources"], [
                "rss_show_notes", "official_episode_page",
                "public_transcript_index_podcasttranscript_ai",
            ]
        )

    def test_official_page_fetch_reuses_the_runner_feed_cache(self):
        calls = []
        payload = b"<rss><channel/></rss>"

        def opener(request, *args, **kwargs):
            calls.append(request.full_url)
            return io.BytesIO(payload)

        with patch("urllib.request.urlopen", opener):
            with runner.fetch_cache():
                first = runner.discovery.official_episode_page_discovery._get(
                    FEED, 5, 1024
                )
                second = runner.discovery.official_episode_page_discovery._get(
                    FEED, 5, 1024
                )
        self.assertEqual(first, payload)
        self.assertEqual(second, payload)
        self.assertEqual(calls, [FEED])


    def test_cached_verified_feed_mapping_is_reused_without_catalog_fetch(self):
        with patch.object(runner, "channel_title", side_effect=AssertionError("network fetch")):
            feeds, log = runner.select_feeds(
                ["Sample"], {}, {"shows": []}, set(), 1,
                {"Sample": FEED},
            )
        self.assertEqual(feeds, {"Sample": FEED})
        self.assertEqual(log[0]["status"], "CACHED_VERIFIED_MAPPING")



    def test_run_forwards_curated_youtube_and_public_description_maps(self):
        youtube_map = {"Sample": {"Notes": {
            "url": "https://www.youtube.com/watch?v=abcdefghijk",
            "video_title": "Notes",
        }}}
        description_map = {"Sample": {"Notes": {
            "source_url": "https://example.com/mirror",
            "video_url": "https://www.youtube.com/watch?v=abcdefghijk",
            "video_title": "Notes",
            "video_duration_seconds": 600,
            "description": "00:00 Start\\n02:00 Next",
        }}}
        with tempfile.TemporaryDirectory() as directory:
            coverage = Path(directory) / "coverage.json"
            coverage.write_text(json.dumps({"episodes": [{
                "show": "Sample", "episode_title": "Notes",
                "duration_seconds": 600, "status": "NEEDS_PUBLIC_DISCOVERY",
            }]}), encoding="utf-8")
            cache = Path(directory) / "cache.jsonl"
            expected = {"episodes": [], "feeds": []}
            with (
                patch.object(runner, "fetch_cache"),
                patch.object(runner, "select_feeds", return_value=({"Sample": FEED}, [])),
                patch.object(runner.discovery, "build_report", return_value=expected) as build,
            ):
                runner.run(coverage, {}, {}, set(), cache, 1, 5, False,
                           youtube_map, description_map)
        self.assertEqual(build.call_args.args[2], youtube_map)
        self.assertEqual(build.call_args.args[-1], description_map)


    def test_feed_preflight_uses_priority_order_before_episode_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            coverage = root / "coverage.json"
            coverage.write_text(json.dumps({"episodes": [
                {"show": "Sample", "episode_title": "General", "duration_seconds": 600,
                 "status": "NEEDS_PUBLIC_DISCOVERY"},
                {"show": "The Ringer Fantasy Football Show", "episode_title": "Priority",
                 "duration_seconds": 600, "status": "NEEDS_PUBLIC_DISCOVERY"},
            ]}), encoding="utf-8")
            cache = root / "cache.jsonl"
            captured = {}

            def select(shows, *_args, **_kwargs):
                captured["shows"] = shows
                return {}, []

            with (
                patch.object(runner, "fetch_cache"),
                patch.object(runner, "select_feeds", side_effect=select),
                patch.object(runner.discovery, "build_report",
                             return_value={"episodes": [], "feeds": []}),
            ):
                runner.run(coverage, {}, {}, set(), cache, 1, 5)
            self.assertEqual(captured["shows"], [
                "The Ringer Fantasy Football Show"
            ])

if __name__ == "__main__":
    unittest.main()
