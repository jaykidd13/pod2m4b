"""Offline tests for strict Podlove Simple Chapters parsing."""
import unittest

import podlove_chapters as psc


FEED = b"""<?xml version="1.0"?>
<rss xmlns:psc="http://podlove.org/simple-chapters">
  <channel><title>Example</title><item>
    <title>Episode One</title><guid>episode-1</guid>
    <psc:chapters version="1.2">
      <psc:chapter start="0" title="Intro"/>
      <psc:chapter start="7:48.250" title="Topic" href="https://example.org/topic"/>
      <psc:chapter start="01:35:52" title="Outro"/>
    </psc:chapters>
  </item></channel>
</rss>"""


class PodloveChapterTests(unittest.TestCase):
    def test_npt_supported_forms_and_fractional_seconds(self):
        self.assertEqual(psc.parse_npt("37"), 37.0)
        self.assertEqual(psc.parse_npt("7:48"), 468.0)
        self.assertEqual(psc.parse_npt("7:48.250"), 468.25)
        self.assertEqual(psc.parse_npt("01:35:52"), 5752.0)
        self.assertEqual(psc.parse_npt("npt=00:00:01.5"), 1.5)

    def test_invalid_npt_is_rejected(self):
        for value in ("", "-1", "1:60", "1:02:60", "1:2:3:4", "NaN", True):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    psc.parse_npt(value)

    def test_exact_episode_inline_psc_is_extracted(self):
        result = psc.parse_feed_episode(FEED, "Episode One", 6000,
                                        expected_guid="episode-1")
        self.assertEqual(result["chapter_count"], 3)
        self.assertEqual(result["chapters"][1]["start_seconds"], 468.25)
        self.assertEqual(result["chapters"][1]["url"], "https://example.org/topic")
        self.assertEqual(result["match_method"], "unique_exact_episode_title_and_guid")

    def test_episode_title_is_exact_and_casefolded_not_fuzzy(self):
        self.assertIsNone(psc.parse_feed_episode(FEED, "Episode 1", 6000))
        self.assertIsNotNone(psc.parse_feed_episode(FEED, "episode one", 6000))

    def test_guid_mismatch_is_held(self):
        with self.assertRaisesRegex(ValueError, "GUID"):
            psc.parse_feed_episode(FEED, "Episode One", 6000,
                                   expected_guid="different")

    def test_duplicate_exact_titles_are_ambiguous(self):
        duplicate = FEED.replace(
            b"</channel>",
            b"<item><title>Episode One</title></item></channel>"
        )
        with self.assertRaisesRegex(ValueError, "duplicate"):
            psc.parse_feed_episode(duplicate, "Episode One", 6000)

    def test_unsorted_chapters_are_normalized_by_timestamp(self):
        xml = b"""<psc:chapters xmlns:psc="http://podlove.org/simple-chapters">
        <psc:chapter start="2:00" title="Second"/>
        <psc:chapter start="0" title="Intro"/>
        </psc:chapters>"""
        result = psc.parse_psc_document(xml, 600)
        self.assertEqual([c["title"] for c in result], ["Intro", "Second"])

    def test_duplicate_or_out_of_range_chapters_are_rejected(self):
        duplicate = b"""<psc:chapters xmlns:psc="http://podlove.org/simple-chapters">
        <psc:chapter start="0" title="A"/><psc:chapter start="0" title="B"/>
        </psc:chapters>"""
        out_of_range = b"""<psc:chapters xmlns:psc="http://podlove.org/simple-chapters">
        <psc:chapter start="0" title="A"/><psc:chapter start="10:00" title="B"/>
        </psc:chapters>"""
        for xml, duration in ((duplicate, 600), (out_of_range, 599)):
            with self.subTest(duration=duration):
                with self.assertRaises(ValueError):
                    psc.parse_psc_document(xml, duration)

    def test_zero_start_and_minimum_count_are_required(self):
        no_zero = b"""<psc:chapters xmlns:psc="http://podlove.org/simple-chapters">
        <psc:chapter start="1" title="A"/><psc:chapter start="2" title="B"/>
        </psc:chapters>"""
        one = b"""<psc:chapters xmlns:psc="http://podlove.org/simple-chapters">
        <psc:chapter start="0" title="A"/>
        </psc:chapters>"""
        for xml in (no_zero, one):
            with self.subTest(xml=xml):
                with self.assertRaises(ValueError):
                    psc.parse_psc_document(xml, 600)

    def test_external_psc_only_allowed_for_single_item_feed_and_https(self):
        single = b"""<rss xmlns:atom="http://www.w3.org/2005/Atom">
        <channel><item><title>One</title></item>
        <atom:link rel="http://podlove.org/simple-chapters"
          href="https://example.org/chapters.psc"/></channel></rss>"""
        self.assertEqual(psc.external_psc_url(single), "https://example.org/chapters.psc")
        multi = single.replace(
            b"</channel>", b"<item><title>Two</title></item></channel>"
        )
        self.assertIsNone(psc.external_psc_url(multi))
        http = single.replace(b"https://", b"http://")
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            psc.external_psc_url(http)


if __name__ == "__main__":
    unittest.main()
