import unittest
from unittest.mock import patch
import publication_dates


class PublicationDateHoldDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        publication_dates._apple_feed_for_show.cache_clear()

    def resolve(self, tags=None, feed=""):
        return publication_dates.resolve_publication_date(
            tags=tags or {}, title="Exact Episode", show="Example Show",
            explicit_feed_url=feed,
        )

    def test_embedded_full_date_still_wins_without_network(self):
        result = self.resolve({"originaldate": "2024-05-06"})
        self.assertEqual(result["status"], "VERIFIED")
        self.assertEqual(result["source"], "embedded:originaldate")
        self.assertEqual(result["diagnostics"], [])

    def test_no_show_feed_has_specific_hold_reason(self):
        with patch.object(publication_dates, "_apple_feed_for_show", return_value=None):
            result = self.resolve()
        self.assertEqual(result["status"], "HOLD")
        self.assertEqual(result["diagnostic_reason"], "APPLE_SHOW_FEED_NOT_FOUND")

    def test_rss_without_exact_title_stays_held_and_is_classified(self):
        with patch.object(publication_dates, "_rss_date_for_exact_title", return_value=None), \
             patch.object(publication_dates, "_apple_feed_for_show", return_value=None):
            result = self.resolve(feed="https://publisher.example/feed.xml")
        self.assertEqual(result["status"], "HOLD")
        self.assertEqual(result["diagnostic_reason"], "NO_EXACT_EPISODE_MATCH")

    def test_rss_network_failure_is_reported_not_silently_hidden(self):
        with patch.object(publication_dates, "_rss_date_for_exact_title", side_effect=OSError()), \
             patch.object(publication_dates, "_apple_feed_for_show", return_value=None):
            result = self.resolve(feed="https://publisher.example/feed.xml")
        self.assertEqual(result["status"], "HOLD")
        self.assertEqual(result["diagnostic_reason"], "LOOKUP_ERROR")
        self.assertEqual(result["diagnostics"][0]["error"], "OSError")

    def test_apple_discovered_feed_accepts_unique_exact_episode(self):
        match = {"date": "2024-05-06", "source": "rss", "raw": "Mon, 06 May 2024 00:00:00 GMT",
                 "url": "https://publisher.example/feed.xml", "match": "unique_exact_title"}
        with patch.object(publication_dates, "_apple_feed_for_show",
                          return_value="https://publisher.example/feed.xml"), \
             patch.object(publication_dates, "_rss_date_for_exact_title", return_value=match):
            result = self.resolve()
        self.assertEqual(result["status"], "VERIFIED")
        self.assertEqual(result["date"], "2024-05-06")
        self.assertEqual(result["source"], "apple_discovered_rss")

    def test_apple_feed_without_exact_episode_remains_held(self):
        with patch.object(publication_dates, "_apple_feed_for_show",
                          return_value="https://publisher.example/feed.xml"), \
             patch.object(publication_dates, "_rss_date_for_exact_title", return_value=None):
            result = self.resolve()
        self.assertEqual(result["status"], "HOLD")
        self.assertEqual(result["diagnostic_reason"], "NO_EXACT_EPISODE_MATCH")


if __name__ == "__main__":
    unittest.main()
