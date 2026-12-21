"""Podcasting 2.0 RSS chapter recovery integration tests."""
import http.server
import importlib.machinery
import importlib.util
import json
import pathlib
import threading
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader(
    "pod2m4b_rss_chapters_test", str(ROOT / "pod2m4b")
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
converter = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(converter)


class ChapterFeedHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/chapters.json":
            payload = json.dumps({"version": "1.2.0", "chapters": [
                {"startTime": 0, "title": "Introduction"},
                {"startTime": 3.25, "title": "Main topic"},
                {"startTime": 8, "title": "Beyond duration"},
                {"startTime": -1, "title": "Invalid"},
                {"startTime": "NaN", "title": "Not a number"},
                {"startTime": "Infinity", "title": "Infinite"},
                {"startTime": 1e300, "title": "Unbounded"},
            ]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
        else:
            payload = (b'<?xml version="1.0"?><rss xmlns:podcast="https://podcastindex.org/namespace/1.0">'
                       b'<channel><item><title>Exact Episode</title>'
                       b'<podcast:chapters url="/chapters.json" type="application/json"/>'
                       b'</item></channel></rss>')
            self.send_response(200)
            self.send_header("Content-Type", "application/rss+xml")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args):
        pass


class Podcasting20ChapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), ChapterFeedHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.feed_url = f"http://127.0.0.1:{cls.server.server_port}/feed.xml"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def test_recovers_chapter_json_and_omits_out_of_range_entries(self):
        text = converter._pod2m4b_fetch_rss_chapter_text(
            self.feed_url, "Exact Episode", 6
        )
        self.assertEqual(
            text,
            "00:00:00 Introduction\n00:00:03 Main topic",
        )
        parsed = converter.timestamp_items(text, 6)
        self.assertEqual([title for _start, title in parsed],
                         ["Introduction", "Main topic"])

    def test_nonmatching_episode_does_not_reuse_another_items_chapters(self):
        text = converter._pod2m4b_fetch_rss_chapter_text(
            self.feed_url, "Different Episode", 6
        )
        self.assertEqual(text, "")

    def test_batch_preview_recognizes_chapter_only_exact_match(self):
        preview = converter._pod2m4b_preview_rss_matches(
            self.feed_url, ["Exact Episode"]
        )
        self.assertTrue(preview["complete"])
        self.assertEqual(len(preview["matched"]), 1)
        self.assertFalse(preview["matched"][0]["has_notes"])
        self.assertTrue(preview["matched"][0]["has_chapters"])


if __name__ == "__main__":
    unittest.main()
