import unittest
from unittest.mock import patch

from tools import discover_podcast_feeds as discovery


class PublisherRSSAutodiscoveryTests(unittest.TestCase):
    @patch("tools.discover_podcast_feeds.dates._fetch")
    def test_finds_relative_rss_and_atom_links(self, fetch):
        fetch.return_value = b"""<html><head>
          <link rel="alternate" type="application/rss+xml" href="/feed.xml">
          <link rel="alternate" type="application/atom+xml" href="episodes.atom">
          <link rel="stylesheet" type="text/css" href="site.css">
        </head></html>"""
        found = discovery._publisher_candidates("https://example.org/podcast/")
        self.assertEqual(
            [item["feed_url"] for item in found],
            ["https://example.org/feed.xml", "https://example.org/podcast/episodes.atom"],
        )
        self.assertTrue(all(item["discovery_source"] == "publisher_website" for item in found))

    @patch("tools.discover_podcast_feeds.dates._fetch")
    def test_ignores_non_https_and_non_feed_links(self, fetch):
        fetch.return_value = b"""<link rel="alternate" type="application/rss+xml" href="http://example.org/feed">
        <link rel="alternate" type="text/html" href="/episodes">"""
        self.assertEqual(discovery._publisher_candidates("https://example.org/"), [])


if __name__ == "__main__":
    unittest.main()
