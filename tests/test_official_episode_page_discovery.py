import io
import unittest
from unittest.mock import patch
import official_episode_page_discovery as discovery

FEED = b"""<rss><channel><item><title>Exact Episode</title><link>https://publisher.example/episodes/exact</link><pubDate>Thu, 24 Dec 2026 10:00:00 +0000</pubDate></item></channel></rss>"""
PAGE = b"""<html><head><title>Exact Episode - Sample Podcast</title></head><body><h1>Exact Episode</h1><p>00:00 Opening topic</p><p>12:34 Interview begins</p><p>45:00 Closing thoughts</p></body></html>"""

class OfficialPageTests(unittest.TestCase):
    def row(self):
        return {"show":"Sample Podcast","episode_title":"Exact Episode",
                "duration_seconds":3600,"publication_date":"2026-12-24"}

    def test_extracts_exact_rss_linked_publisher_page(self):
        def opener(request, timeout=0):
            return io.BytesIO(FEED if request.full_url.endswith("/feed") else PAGE)
        with patch.object(discovery.urllib.request, "urlopen", opener):
            result = discovery.discover(self.row(), "https://publisher.example/feed")
        self.assertEqual(result["status"], "CHAPTERS_FOUND")
        self.assertEqual([x["start_seconds"] for x in result["chapters"]], [0, 754, 2700])
        self.assertEqual(result["source"]["type"], "Official publisher episode page timestamps")

    def test_rejects_wrong_page_title(self):
        page = PAGE.replace(b"Exact Episode - Sample Podcast", b"Different Episode")
        def opener(request, timeout=0):
            return io.BytesIO(FEED if request.full_url.endswith("/feed") else page)
        with patch.object(discovery.urllib.request, "urlopen", opener):
            with self.assertRaisesRegex(ValueError, "title mismatch"):
                discovery.discover(self.row(), "https://publisher.example/feed")

    def test_rejects_duplicate_exact_rss_titles(self):
        duplicate = FEED.replace(b"</channel>", b"<item><title>Exact Episode</title><link>https://publisher.example/other</link></item></channel>")
        with patch.object(discovery.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(duplicate)):
            with self.assertRaisesRegex(ValueError, "duplicate exact"):
                discovery.discover(self.row(), "https://publisher.example/feed")

    def test_page_without_multiple_timestamps_returns_none(self):
        page = PAGE.replace(b"12:34 Interview begins", b"No timestamp here").replace(b"45:00 Closing thoughts", b"Still no timestamp")
        def opener(request, timeout=0):
            return io.BytesIO(FEED if request.full_url.endswith("/feed") else page)
        with patch.object(discovery.urllib.request, "urlopen", opener):
            self.assertIsNone(discovery.discover(self.row(), "https://publisher.example/feed"))

if __name__ == "__main__":
    unittest.main()
