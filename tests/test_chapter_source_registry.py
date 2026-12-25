import unittest

import chapter_source_registry as registry


class SourceRegistryTests(unittest.TestCase):
    def test_keeps_all_candidate_feeds_and_detects_timestamp_evidence(self):
        candidates = {"shows": [{"show": "Sample", "candidates": [
            {"feed_url": "https://example.com/a", "podcast_title": "Sample"},
            {"feed_url": "https://example.com/b", "podcast_title": "Sample"},
            {"feed_url": "https://example.com/a", "podcast_title": "Sample"},
        ]}]}
        preview = {"shows": [{"show": "Sample", "candidate_previews": [
            {"feed_url": "https://example.com/a", "matched": [
                {"episode_title": "One", "has_chapters": True}
            ]},
            {"feed_url": "https://example.com/b", "matched": [
                {"episode_title": "Two", "has_chapters": False}
            ]},
        ]}]}
        report = registry.build_registry(candidates, preview)
        self.assertEqual(report["show_count"], 1)
        self.assertEqual(report["feed_count"], 2)
        self.assertEqual(report["shows"][0]["timestamp_source_priority"], "HIGH")
        feeds = {item["url"]: item for item in report["shows"][0]["feeds"]}
        self.assertEqual(feeds["https://example.com/a"]["timestamp_evidence"],
                         "STRUCTURED_CHAPTERS_CONFIRMED")
        self.assertEqual(feeds["https://example.com/b"]["timestamp_evidence"],
                         "NO_STRUCTURED_CHAPTERS_IN_MATCHED_ITEMS")

    def test_indexes_flat_rss_preview_rows_by_feed_url(self):
        candidates = {"shows": [{"show": "Sample", "candidates": [
            {"feed_url": "https://example.com/a", "podcast_title": "Sample"},
            {"feed_url": "https://example.com/b", "podcast_title": "Sample"},
        ]}]}
        preview = {"episodes": [
            {"show": "Sample", "feed_url": "https://example.com/a",
             "episode_title": "One",
             "status": "TIMESTAMPS_VALIDATED_AGAINST_AUDIT_DURATION",
             "raw_timestamp_count": 4, "accepted_timestamp_count": 4},
            {"show": "Sample", "feed_url": "https://example.com/b",
             "episode_title": "Two",
             "status": "EXACT_NOTES_FOUND_NO_USABLE_TIMESTAMPS",
             "raw_timestamp_count": 0, "accepted_timestamp_count": 0},
        ]}
        report = registry.build_registry(candidates, preview)
        feeds = {item["url"]: item for item in report["shows"][0]["feeds"]}
        self.assertEqual(feeds["https://example.com/a"]["timestamp_evidence"],
                         "TIMESTAMPED_NOTES_CONFIRMED")
        self.assertEqual(feeds["https://example.com/a"]["timestamp_bearing_episode_count"], 1)
        self.assertEqual(feeds["https://example.com/b"]["timestamp_evidence"],
                         "CONTENT_REVIEWED_NO_TIMESTAMP_EVIDENCE")
        self.assertEqual(report["shows"][0]["timestamp_source_priority"], "HIGH")

    def test_terminal_states_do_not_claim_exhaustion_when_sources_are_missing(self):
        self.assertEqual(registry.final_state(
            {"status": "CHAPTERS_FOUND"}, False, False), "CHAPTERS_FOUND")
        self.assertEqual(registry.final_state(
            {"errors": [{"source": "page"}]}, True, True), "REVIEW_REQUIRED")
        self.assertEqual(registry.final_state(
            {}, False, True), "SOURCE_DISCOVERY_INCOMPLETE")
        self.assertEqual(registry.final_state(
            {}, True, True), "HIGH_VALUE_SOURCES_EXHAUSTED")

    def test_read_only_contract_is_explicit(self):
        report = registry.build_registry({"shows": []})
        self.assertTrue(report["read_only"])
        self.assertFalse(report["media_modified"])
        self.assertFalse(report["sidecars_written"])
        self.assertFalse(report["feed_registration"])
        self.assertFalse(report["conversion_performed"])


if __name__ == "__main__":
    unittest.main()
