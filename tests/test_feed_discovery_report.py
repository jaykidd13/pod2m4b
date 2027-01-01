import unittest
from unittest.mock import patch

from tools import discover_podcast_feeds as discovery


class FeedDiscoveryReportTests(unittest.TestCase):
    @patch("tools.discover_podcast_feeds.dates._match_rss_item")
    @patch("tools.discover_podcast_feeds.dates._rss_feed_items", return_value=[])
    @patch("tools.discover_podcast_feeds._apple_candidates")
    def test_one_match_in_multi_episode_show_is_reported_as_partial(
        self, apple, _feed_items, match_item
    ):
        apple.return_value = [{
            "feed_url": "https://example.org/feed.xml",
            "podcast_title": "Example Show",
            "artist": "Example",
        }]
        match_item.side_effect = lambda _items, title, **_kwargs: (
            {"date": "2026-12-22", "raw": "Tue, 22 Dec 2026 19:00:36 +0000", "match": "guid"}
            if title == "Episode A" else None
        )

        result = discovery.analyze_show({
            "show": "Example Show",
            "episodes": [{"title": "Episode A"}, {"title": "Episode B"}],
        })

        self.assertEqual(result["status"], "PARTIAL_MATCH")
        self.assertEqual(result["verified_episode_count"], 1)
        self.assertEqual(result["total_episode_count"], 2)
        self.assertEqual(result["unmatched_episodes"], ["Episode B"])


    @patch("tools.discover_podcast_feeds.dates._match_rss_item")
    @patch("tools.discover_podcast_feeds.dates._rss_feed_items", return_value=[])
    @patch("tools.discover_podcast_feeds._apple_candidates")
    def test_duplicate_titles_with_distinct_guids_are_counted_separately(
        self, apple, _feed_items, match_item
    ):
        apple.return_value = [{
            "feed_url": "https://example.org/feed.xml",
            "podcast_title": "Example Show",
            "artist": "Example",
        }]
        match_item.side_effect = lambda _items, title, **kwargs: (
            {"date": "2026-12-22", "raw": "2026-12-22", "match": "guid"}
            if kwargs.get("guid") in {"guid-a", "guid-b"} else None
        )

        result = discovery.analyze_show({
            "show": "Example Show",
            "episodes": [
                {"title": "Bonus Episode", "guid": "guid-a"},
                {"title": "Bonus Episode", "guid": "guid-b"},
            ],
        })

        self.assertEqual(result["status"], "VERIFIED")
        self.assertEqual(result["verified_episode_count"], 2)
        self.assertEqual(result["total_episode_count"], 2)
        self.assertEqual(result["unmatched_episodes"], [])
        matches = result["candidates"][0]["matches"]
        self.assertEqual([row["episode_index"] for row in matches], [0, 1])

    @patch("tools.discover_podcast_feeds.dates._match_rss_item")
    @patch("tools.discover_podcast_feeds.dates._rss_feed_items", return_value=[])
    @patch("tools.discover_podcast_feeds._apple_candidates")
    def test_candidate_match_records_keep_guid_and_enclosure_identity(
        self, apple, _feed_items, match_item
    ):
        apple.return_value = [{
            "feed_url": "https://example.org/feed.xml",
            "podcast_title": "Example Show",
            "artist": "Example",
        }]
        match_item.return_value = {
            "date": "2026-12-30", "raw": "Wed, 30 Dec 2026", "match": "guid"
        }
        result = discovery.analyze_show({
            "show": "Example Show",
            "episodes": [{
                "title": "Bonus Episode", "guid": "guid-a",
                "enclosure_url": "https://example.org/a.mp3",
            }],
        })
        record = result["candidates"][0]["matches"][0]
        self.assertEqual(record["guid"], "guid-a")
        self.assertEqual(record["enclosure_url"], "https://example.org/a.mp3")
        self.assertEqual(record["episode_index"], 0)
        self.assertEqual(record["identity_match"], "guid")

    @patch("tools.discover_podcast_feeds.dates._match_rss_item", return_value=None)
    @patch("tools.discover_podcast_feeds.dates._rss_feed_items", return_value=[])
    @patch("tools.discover_podcast_feeds._apple_candidates")
    def test_unmatched_duplicate_titles_keep_distinct_episode_identities(
        self, apple, _feed_items, _match_item
    ):
        apple.return_value = [{
            "feed_url": "https://example.org/feed.xml",
            "podcast_title": "Example Show",
            "artist": "Example",
        }]
        result = discovery.analyze_show({
            "show": "Example Show",
            "episodes": [
                {"title": "Bonus Episode", "guid": "guid-a", "enclosure_url": "https://example.org/a.mp3"},
                {"title": "Bonus Episode", "guid": "guid-b", "enclosure_url": "https://example.org/b.mp3"},
            ],
        })
        self.assertEqual(result["unmatched_episodes"], ["Bonus Episode", "Bonus Episode"])
        self.assertEqual(result["unmatched_episode_records"], [
            {"episode_index": 0, "episode_title": "Bonus Episode", "guid": "guid-a",
             "enclosure_url": "https://example.org/a.mp3"},
            {"episode_index": 1, "episode_title": "Bonus Episode", "guid": "guid-b",
             "enclosure_url": "https://example.org/b.mp3"},
        ])
        self.assertEqual(
            [row["guid"] for row in result["candidates"][0]["unmatched"]],
            ["guid-a", "guid-b"],
        )
        self.assertEqual(
            [row["enclosure_url"] for row in result["candidates"][0]["unmatched"]],
            ["https://example.org/a.mp3", "https://example.org/b.mp3"],
        )

    def test_held_identity_summary_keeps_episode_identity_compact(self):
        line = discovery.format_held_episode({
            "episode_index": 3,
            "episode_title": "Bonus Episode",
            "guid": "publisher-guid-123",
            "enclosure_url": "https://media.example.org/audio/bonus.mp3?token=secret#fragment",
        })
        self.assertEqual(
            line,
            "HELD[3]: Bonus Episode | guid=publisher-guid-123 | enclosure=media.example.org/audio/bonus.mp3",
        )
        self.assertNotIn("secret", line)
        self.assertNotIn("fragment", line)

    def test_held_identity_summary_handles_missing_identifiers(self):
        line = discovery.format_held_episode({
            "episode_index": 0, "episode_title": "Unmatched"
        })
        self.assertIn("guid=(missing)", line)
        self.assertIn("enclosure=(missing)", line)

    @patch("tools.discover_podcast_feeds._apple_candidates", return_value=[])
    def test_no_candidates_has_explicit_status(self, _apple):
        result = discovery.analyze_show({
            "show": "Unknown Show",
            "episodes": [{"title": "Episode A"}],
        })
        self.assertEqual(result["status"], "NO_CANDIDATE_FEEDS")
        self.assertEqual(result["verified_episode_count"], 0)
        self.assertEqual(result["unmatched_episodes"], ["Episode A"])


if __name__ == "__main__":
    unittest.main()
