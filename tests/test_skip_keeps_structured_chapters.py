"""The timestamp-free description shortcut must not hide structured chapters."""
import unittest
from unittest.mock import patch

import chapter_discovery_run as runner

FEED = "https://example.com/feed"
ROW = {"show": "Sample", "episode_title": "Json", "duration_seconds": 600}
KEY = {("sample", "json")}


def preview(has_chapters):
    return {"complete": True, "ambiguous": False,
            "matched": [{"has_chapters": has_chapters}]}


class SkipKeepsStructuredChaptersTests(unittest.TestCase):
    def test_skipped_description_still_checks_structured_chapters(self):
        engine = runner._engine()
        with patch.object(runner, "KNOWN_NO_RSS_TIMESTAMPS", KEY), \
             patch.object(engine, "_pod2m4b_preview_rss_matches",
                          return_value=preview(True)), \
             patch.object(engine, "_pod2m4b_fetch_rss_chapter_text") as fetch, \
             patch.object(runner, "_original_discover_rss") as notes:
            fetch.return_value = None
            runner.discover_rss(ROW, FEED, 5)
        # With no chapter URL opened the JSON is rejected, but it was attempted.
        fetch.assert_called_once()
        notes.assert_not_called()

    def test_skipped_description_without_structured_chapters_returns_none(self):
        engine = runner._engine()
        with patch.object(runner, "KNOWN_NO_RSS_TIMESTAMPS", KEY), \
             patch.object(engine, "_pod2m4b_preview_rss_matches",
                          return_value=preview(False)), \
             patch.object(runner, "_original_discover_rss") as notes:
            self.assertIsNone(runner.discover_rss(ROW, FEED, 5))
        notes.assert_not_called()


if __name__ == "__main__":
    unittest.main()
