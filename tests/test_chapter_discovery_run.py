"""Offline end-to-end tests for chapter_discovery_run using the real engine."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import chapter_discovery_run as runner

FEED = "https://example.com/feed"
CHAPTERS = "https://example.com/chapters.json"


def feed(channel="The Sample Podcast", padding=0):
    return (
        '<rss xmlns:podcast="https://podcastindex.org/namespace/1.0"><channel>'
        f"<title>{channel}</title>"
        "<item><title>Notes</title><description>00:00 Start\n02:00 Next</description></item>"
        "<item><title>Json</title><description>No markers</description>"
        f'<podcast:chapters url="{CHAPTERS}" type="application/json+chapters"/></item>'
        f"<!--{'x' * padding}--></channel></rss>"
    ).encode()


class RunnerTests(unittest.TestCase):
    def run_with(self, body, titles=("Notes", "Json")):
        calls = []

        def opener(request, *args, **kwargs):
            url = request.full_url
            calls.append(url)
            if url == CHAPTERS:
                return io.BytesIO(json.dumps({"chapters": [
                    {"startTime": 0, "title": "A"}, {"startTime": 90, "title": "B"},
                ]}).encode())
            return io.BytesIO(body)

        with tempfile.TemporaryDirectory() as directory:
            coverage = Path(directory) / "coverage.json"
            coverage.write_text(json.dumps({"episodes": [
                {"show": "Sample", "episode_title": title, "duration_seconds": 600,
                 "status": "NEEDS_PUBLIC_DISCOVERY"} for title in titles
            ]}), encoding="utf-8")
            with patch("urllib.request.urlopen", opener):
                report = runner.run(coverage, {"Sample": FEED}, {}, set(),
                                    Path(directory) / "cache.jsonl", 50, 10)
        return report, calls

    def test_notes_and_chapter_json_with_one_fetch_per_url(self):
        report, calls = self.run_with(feed())
        self.assertEqual(report["counts"], {"CHAPTERS_FOUND": 2})
        self.assertEqual(sorted(calls), [CHAPTERS, FEED])

    def test_feed_over_eight_mebibytes_is_usable(self):
        report, _calls = self.run_with(feed(padding=9 * 1024 * 1024), titles=("Notes",))
        self.assertEqual(report["counts"], {"CHAPTERS_FOUND": 1})

    def test_wrong_channel_title_is_not_trusted(self):
        report, _calls = self.run_with(feed("Another Show"))
        self.assertEqual(report["feeds"][0]["status"], "TITLE_MISMATCH")
        self.assertEqual(report["counts"], {"NO_PUBLIC_CHAPTERS_FOUND": 2})

    def test_engine_and_urlopen_are_restored(self):
        engine = runner.discovery.rss_chapter_preview.pod2m4b

        def state():
            return (engine._pod2m4b_preview_rss_matches, runner.urllib.request.urlopen,
                    runner.discovery.discover_rss)

        before = state()
        self.run_with(feed())
        self.assertEqual(before, state())


if __name__ == "__main__":
    unittest.main()
