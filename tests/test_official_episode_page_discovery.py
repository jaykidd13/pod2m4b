import io
import unittest
from unittest.mock import patch
import official_episode_page_discovery as discovery

FEED = b"""<rss><channel><item><title>Exact Episode</title><link>https://publisher.example/episodes/exact</link><pubDate>Thu, 24 Dec 2026 10:00:00 +0000</pubDate></item></channel></rss>"""
PAGE = b"""<html><head><title>Exact Episode - Sample Podcast</title></head><body><h1>Exact Episode</h1><p>00:00 Opening topic</p><p>12:34 Interview begins</p><p>45:00 Closing thoughts</p></body></html>"""

class OfficialPageTests(unittest.TestCase):
    def row(self):
        return {"show": "Sample Podcast", "episode_title": "Exact Episode",
                "duration_seconds": 3600, "publication_date": "2026-12-24"}

    def run_page(self, page, feed=FEED):
        def opener(request, timeout=0):
            return io.BytesIO(feed if request.full_url.endswith("/feed") else page)
        with patch.object(discovery.urllib.request, "urlopen", opener):
            return discovery.discover(self.row(), "https://publisher.example/feed")

    def starts(self, page):
        return [x["start_seconds"] for x in self.run_page(page)["chapters"]]

    def test_extracts_exact_rss_linked_publisher_page(self):
        result = self.run_page(PAGE)
        self.assertEqual(result["status"], "CHAPTERS_FOUND")
        self.assertEqual([x["start_seconds"] for x in result["chapters"]], [0, 754, 2700])
        self.assertEqual(result["source"]["type"], "Official publisher episode page timestamps")

    def test_list_br_and_dash_formats(self):
        for body in (b"<ul><li><a>0:00</a> - Open</li><li><a>1:00:00</a> \xe2\x80\x94 End part</li></ul>",
                     b"<p>0:00 Open<br/>1:00:00: End part</p>"):
            page = b"<title>Exact Episode</title>" + body
            with self.assertRaisesRegex(ValueError, "exceeds"):
                self.run_page(page)
            self.assertEqual(self.starts(page.replace(b"1:00:00", b"59:00")), [0, 3540])

    def test_rejects_wrong_page_title(self):
        with self.assertRaisesRegex(ValueError, "title mismatch"):
            self.run_page(PAGE.replace(b"Exact Episode - Sample Podcast", b"Different Episode"))

    def test_rejects_longer_title_containing_requested_title(self):
        with self.assertRaisesRegex(ValueError, "title mismatch"):
            self.run_page(PAGE.replace(b"Exact Episode - Sample", b"Exact Episode2 - Sample"))

    def test_rejects_unordered_timestamps(self):
        with self.assertRaisesRegex(ValueError, "strictly increasing"):
            self.run_page(PAGE.replace(b"45:00 Closing", b"10:00 Closing"))

    def test_ignores_script_timestamps(self):
        page = PAGE.replace(b"</body>", b"<script>\n00:00 not a chapter\n</script></body>")
        self.assertEqual(self.starts(page), [0, 754, 2700])

    def test_rejects_duplicate_exact_rss_titles(self):
        duplicate = FEED.replace(b"</channel>", b"<item><title>Exact Episode</title><link>https://publisher.example/other</link></item></channel>")
        with self.assertRaisesRegex(ValueError, "duplicate exact"):
            self.run_page(PAGE, duplicate)

    def test_page_without_multiple_timestamps_returns_none(self):
        page = PAGE.replace(b"12:34 Interview begins", b"No timestamp here").replace(b"45:00 Closing thoughts", b"Still no timestamp")
        self.assertIsNone(self.run_page(page))

    def test_ordering_failure_has_machine_readable_review_code(self):
        with self.assertRaises(discovery.OfficialPageValidationError) as caught:
            self.run_page(PAGE.replace(b"45:00 Closing", b"10:00 Closing"))
        self.assertEqual(caught.exception.reason_code, "OFFICIAL_PAGE_TIMESTAMP_ORDER")
        self.assertTrue(caught.exception.details.get("page_url"))

    def test_title_failure_has_machine_readable_review_code(self):
        with self.assertRaises(discovery.OfficialPageValidationError) as caught:
            self.run_page(PAGE.replace(b"Exact Episode - Sample", b"Different Episode"))
        self.assertEqual(caught.exception.reason_code, "OFFICIAL_PAGE_TITLE_MISMATCH")
        self.assertEqual(caught.exception.details.get("episode_title"), "Exact Episode")

if __name__ == "__main__":
    unittest.main()
