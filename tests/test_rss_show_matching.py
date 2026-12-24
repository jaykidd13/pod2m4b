import unittest

import rss_show_matching as matching


class ShowMatchingTests(unittest.TestCase):
    def test_punctuation_and_apostrophe_normalization(self):
        pairs = [
            ("How Did This Get Made_", "How Did This Get Made?"),
            ("Stavvy_s World", "Stavvy's World"),
            ("Black Men Can_t Jump _In Hollywood_", "Black Men Can't Jump [In Hollywood]"),
            ("The Field of 68 AFTER DARK Podcast", "The Field of 68: After Dark Podcast"),
        ]
        for left, right in pairs:
            with self.subTest(left=left):
                self.assertEqual(matching.normalize_show_name(left),
                                 matching.normalize_show_name(right))

    def test_exact_candidate_ranks_first(self):
        items = [
            {"podcast_title": "Doughboy Johnny", "track_count": 900},
            {"podcast_title": "Doughboys", "track_count": 40},
        ]
        ranked = matching.rank_candidates([
            dict(item, **matching.score_candidate("Doughboys", item)) for item in items
        ])
        self.assertEqual(ranked[0]["podcast_title"], "Doughboys")
        self.assertEqual(ranked[0]["match_tier"], "EXACT")

    def test_distinct_subtitle_remains_review_not_exact(self):
        result = matching.score_candidate(
            "Newcomers: Marvel", {"podcast_title": "Newcomers: Sports", "artist": ""}
        )
        self.assertNotEqual(result["match_tier"], "EXACT")
        self.assertTrue(result["verification_required"])

    def test_search_queries_are_bounded_and_deduplicated(self):
        queries = matching.search_queries("The Field of 68: After Dark Podcast")
        self.assertLessEqual(len(queries), 3)
        self.assertEqual(len(queries), len(set(queries)))
        self.assertEqual(queries[0], "field of 68 after dark")


if __name__ == "__main__":
    unittest.main()
