import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import publication_dates


class VerifiedFeedCatalogTests(unittest.TestCase):
    def setUp(self):
        publication_dates._verified_show_feeds.cache_clear()

    def tearDown(self):
        publication_dates._verified_show_feeds.cache_clear()

    def test_catalog_maps_normalized_show_names(self):
        self.assertTrue(publication_dates.verified_feed_for_show("KSR"))
        self.assertEqual(
            publication_dates.verified_feed_for_show("  kSr  "),
            publication_dates.verified_feed_for_show("ksr"),
        )

    def test_unknown_show_has_no_verified_feed(self):
        self.assertIsNone(publication_dates.verified_feed_for_show("Unknown Show"))

    def test_catalog_loader_fails_closed_when_missing(self):
        with patch("builtins.open", side_effect=FileNotFoundError):
            self.assertEqual(publication_dates._verified_show_feeds(), {})


if __name__ == "__main__":
    unittest.main()
