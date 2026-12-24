import unittest

import rss_show_matching as matching


class ShowMatchingTests(unittest.TestCase):
    def test_filename_punctuation_and_apostrophe_normalization(self):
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

    def test_exact_title_ranks_before_more_popular_false_positive(self):
        items = [
            {"podcast_title": "Doughboy Johnny", "track_count": 900},
            {"podcast_title": "Doughboys", "track_count": 40},
        ]
        ranked = matching.rank_candidates([
            dict(item, **matching.score_candidate("Doughboys", item)) for item in items
        ])
        self.assertEqual(ranked[0]["podcast_title"], "Doughboys")
        self.assertTrue(ranked[0]["exact_title_match"])

    def test_subtitle_variant_is_not_accepted_by_similarity_alone(self):
        result = matching.score_candidate(
            "Newcomers: Marvel", {"podcast_title": "Newcomers: Sports", "artist": ""}
        )
        self.assertFalse(result["exact_title_match"])
        self.assertTrue(result["verification_required"])

    def test_search_queries_are_primary_then_targeted_fallbacks(self):
        queries = matching.search_queries("Newcomers: Marvel with Nicole Byer")
        self.assertLessEqual(len(queries), 3)
        self.assertEqual(queries[0], "newcomers marvel with nicole byer")
        self.assertIn("newcomers marvel nicole byer", queries)

    def test_only_exact_or_unambiguous_strong_candidates_skip_fallback(self):
        exact = matching.score_candidate("Doughboys", {"podcast_title": "Doughboys"})
        self.assertFalse(matching.needs_fallback_search([exact]))
        weak = matching.score_candidate("KSR", {"podcast_title": "KSR Clips"})
        self.assertTrue(matching.needs_fallback_search([weak]))
        tied = [
            dict(matching.score_candidate("Doughboys", {"podcast_title": "Doughboys"}),
                 feed_url="https://one.example/feed"),
            dict(matching.score_candidate("Doughboys", {"podcast_title": "Doughboys"}),
                 feed_url="https://two.example/feed"),
        ]
        self.assertTrue(matching.needs_fallback_search(tied))


if __name__ == "__main__":
    unittest.main()
