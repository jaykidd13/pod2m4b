import unittest
from unittest.mock import patch
import socket
import publication_dates
from publication_dates import parse_full_date, normalize_title, embedded_date


class PublicationDateTests(unittest.TestCase):
    def setUp(self):
        # The production resolver caches Apple show discovery per process/run.
        # Isolate mocked network responses between tests.
        publication_dates._apple_feed_for_show.cache_clear()
        publication_dates._rss_feed_items.cache_clear()

    def test_iso_full_date(self):
        self.assertEqual(parse_full_date("2026-12-21T13:45:00Z"), "2026-12-21")

    def test_rfc2822_date(self):
        self.assertEqual(parse_full_date("Mon, 21 Dec 2026 09:30:00 -0500"), "2026-12-21")

    def test_compact_date(self):
        self.assertEqual(parse_full_date("20261221"), "2026-12-21")

    def test_rejects_partial_dates(self):
        self.assertIsNone(parse_full_date("2026"))
        self.assertIsNone(parse_full_date("2026-12"))

    def test_rejects_invalid_calendar_date(self):
        self.assertIsNone(parse_full_date("2026-02-30"))

    def test_normalizes_title_whitespace_and_case(self):
        self.assertEqual(normalize_title("  New  EPISODE "), "new episode")

    def test_embedded_metadata_priority_and_provenance(self):
        result = embedded_date({"date": "2026-12-21", "originaldate": "2025-04-03"})
        self.assertEqual(result["date"], "2025-04-03")
        self.assertEqual(result["source"], "embedded:originaldate")

    def test_explicit_rss_feed_is_used_for_exact_episode_date(self):
        payload = b"""<rss><channel><item>
          <title>Exact Episode</title>
          <pubDate>Mon, 06 May 2024 00:00:00 GMT</pubDate>
        </item></channel></rss>"""
        with patch.object(publication_dates, "_fetch", return_value=payload):
            result = publication_dates.resolve_publication_date(
                tags={}, title="Exact Episode", show="Example Show",
                explicit_feed_url="https://publisher.example/feed.xml"
            )
        self.assertEqual(result["date"], "2024-05-06")
        self.assertEqual(result["source"], "rss")
        self.assertEqual(result["status"], "VERIFIED")
        self.assertEqual(result["match"], "unique_exact_title")

    def test_batch_rss_date_resolution_fetches_feed_once(self):
        payload = b"""<rss><channel>
          <item><guid>episode-one</guid><title>Episode One</title><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item>
          <item><guid>episode-two</guid><title>Episode Two</title><pubDate>Mon, 01 Jan 2025 00:00:00 GMT</pubDate></item>
        </channel></rss>"""
        with patch.object(publication_dates, "_fetch", return_value=payload) as fetch:
            results = publication_dates.resolve_rss_dates_for_episodes(
                "https://publisher.example/feed.xml",
                [{"title": "Episode One"}, {"title": "Episode Two", "guid": "episode-two"}],
            )
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual([item["date"] for item in results], ["2024-01-01", "2025-01-01"])
        self.assertEqual(results[1]["match"], "exact_guid")

    def test_batch_rss_holds_duplicate_exact_titles_without_identifier(self):
        payload = b"""<rss><channel>
          <item><guid>one</guid><title>Same Title</title><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item>
          <item><guid>two</guid><title>Same Title</title><pubDate>Mon, 01 Jan 2025 00:00:00 GMT</pubDate></item>
        </channel></rss>"""
        with patch.object(publication_dates, "_fetch", return_value=payload):
            results = publication_dates.resolve_rss_dates_for_episodes(
                "https://publisher.example/feed.xml", [{"title": "Same Title"}]
            )
        self.assertEqual(results, [None])

    def test_creation_time_is_not_treated_as_publication_date(self):
        self.assertIsNone(embedded_date({"creation_time": "2026-12-21T13:45:00Z"}))

    def test_page_upload_date_is_not_treated_as_publication_date(self):
        html_page = """
        <html><head><title>Episode One</title></head>
        <body><script type="application/ld+json">
        {"@type":"PodcastEpisode","name":"Episode One",
         "uploadDate":"2026-12-21"}
        </script></body></html>
        """
        with patch.object(publication_dates, "_fetch", return_value=html_page.encode()):
            self.assertIsNone(publication_dates._page_date(
                "https://example.com/episode", "Episode One", source="publisher"
            ))

    def test_rejects_private_literal_hosts(self):
        for url in (
            "https://127.0.0.1/feed.xml",
            "https://10.0.0.2/feed.xml",
            "https://[::1]/feed.xml",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                publication_dates._validate_public_https_url(url)

    def test_rejects_hostnames_resolving_to_private_addresses(self):
        with patch.object(
            socket, "getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "",
                           ("192.168.1.20", 443))],
        ):
            with self.assertRaisesRegex(ValueError, "non-public"):
                publication_dates._validate_public_https_url(
                    "https://publisher.example/feed.xml"
                )

    def test_redirect_handler_revalidates_destination_before_following(self):
        handler = publication_dates._SafeRedirect()
        request = publication_dates.urllib.request.Request(
            "https://public.example/feed.xml"
        )
        with patch.object(
            publication_dates, "_validate_public_https_url",
            side_effect=lambda url: url,
        ) as validate:
            redirected = handler.redirect_request(
                request, None, 302, "Found", {}, "https://cdn.example/feed.xml"
            )
        validate.assert_called_once_with("https://cdn.example/feed.xml")
        self.assertEqual(redirected.full_url, "https://cdn.example/feed.xml")

    def test_redirect_handler_rejects_private_destination(self):
        handler = publication_dates._SafeRedirect()
        request = publication_dates.urllib.request.Request(
            "https://public.example/feed.xml"
        )
        with patch.object(
            publication_dates, "_validate_public_https_url",
            side_effect=ValueError("non-public redirect target"),
        ):
            with self.assertRaisesRegex(ValueError, "non-public"):
                handler.redirect_request(
                    request, None, 302, "Found", {},
                    "https://127.0.0.1/private"
                )

    def test_rss_response_limit_covers_large_feeds(self):
        self.assertEqual(publication_dates.MAX_BYTES, 16 * 1024 * 1024)


    def test_rss_prefers_exact_guid_over_duplicate_titles(self):
        payload = b"""<rss><channel>
          <item><guid>episode-one</guid><title>Same Title</title><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item>
          <item><guid>episode-two</guid><title>Same Title</title><pubDate>Mon, 01 Jan 2025 00:00:00 GMT</pubDate></item>
        </channel></rss>"""
        with patch.object(publication_dates, "_fetch", return_value=payload):
            result = publication_dates._rss_date_for_exact_title(
                "https://publisher.example/feed.xml", "Same Title",
                guid="episode-two")
        self.assertEqual(result["date"], "2025-01-01")
        self.assertEqual(result["match"], "exact_guid")

    def test_rss_prefers_exact_enclosure_url(self):
        payload = b"""<rss><channel>
          <item><enclosure url="https://cdn.example/one.mp3"/><title>Same Title</title><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item>
          <item><enclosure url="https://cdn.example/two.mp3"/><title>Same Title</title><pubDate>Mon, 01 Jan 2025 00:00:00 GMT</pubDate></item>
        </channel></rss>"""
        with patch.object(publication_dates, "_fetch", return_value=payload):
            result = publication_dates._rss_date_for_exact_title(
                "https://publisher.example/feed.xml", "Same Title",
                enclosure_url="https://cdn.example/two.mp3")
        self.assertEqual(result["date"], "2025-01-01")
        self.assertEqual(result["match"], "exact_enclosure")

    def test_undated_duplicate_title_prevents_false_unique_match(self):
        payload = b"""<rss><channel>
          <item><guid>dated</guid><title>Same Title</title><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item>
          <item><guid>undated</guid><title>Same Title</title></item>
        </channel></rss>"""
        with patch.object(publication_dates, "_fetch", return_value=payload):
            result = publication_dates._rss_date_for_exact_title(
                "https://publisher.example/feed.xml", "Same Title")
        self.assertIsNone(result)

    def test_exact_guid_with_no_publication_date_remains_held(self):
        payload = b"""<rss><channel>
          <item><guid>episode-1</guid><title>Episode One</title></item>
        </channel></rss>"""
        with patch.object(publication_dates, "_fetch", return_value=payload):
            result = publication_dates._rss_date_for_exact_title(
                "https://publisher.example/feed.xml", "Episode One",
                guid="episode-1")
        self.assertIsNone(result)

    def test_rss_duplicate_exact_title_without_identifier_is_held(self):
        payload = b"""<rss><channel>
          <item><title>Same Title</title><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item>
          <item><title>Same Title</title><pubDate>Mon, 01 Jan 2025 00:00:00 GMT</pubDate></item>
        </channel></rss>"""
        with patch.object(publication_dates, "_fetch", return_value=payload):
            result = publication_dates._rss_date_for_exact_title(
                "https://publisher.example/feed.xml", "Same Title")
        self.assertIsNone(result)


    def test_publisher_page_requires_exact_episode_identity(self):
        html = b"""<html><head><title>Example Episode</title>
          <script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"PodcastEpisode","name":"Example Episode","datePublished":"2024-05-06"}]}</script>
        </head></html>"""
        with patch.object(publication_dates, "_fetch", return_value=html):
            result = publication_dates._page_date(
                "https://publisher.example/episode", "Example Episode",
                source="publisher")
        self.assertEqual(result["date"], "2024-05-06")
        self.assertEqual(result["match"], "exact_episode_page")

    def test_publisher_page_does_not_accept_similar_episode_title(self):
        html = b"""<html><head><title>Example Episode - Extended Cut</title>
          <meta property="article:published_time" content="2024-05-06"/>
        </head></html>"""
        with patch.object(publication_dates, "_fetch", return_value=html):
            result = publication_dates._page_date(
                "https://publisher.example/episode", "Example Episode",
                source="publisher")
        self.assertIsNone(result)

    def test_apple_show_search_requires_unique_exact_show_and_feed(self):
        payload = b"""{"results":[
          {"collectionName":"Example Show","feedUrl":"https://publisher.example/feed.xml"},
          {"collectionName":"Example Show Extra","feedUrl":"https://other.example/feed.xml"}
        ]}"""
        with patch.object(publication_dates, "_fetch", return_value=payload):
            result = publication_dates._apple_feed_for_show("Example Show")
        self.assertEqual(result, "https://publisher.example/feed.xml")

    def test_apple_show_search_rejects_ambiguous_exact_show(self):
        payload = b"""{"results":[
          {"collectionName":"Example Show","feedUrl":"https://one.example/feed.xml"},
          {"collectionName":"Example Show","feedUrl":"https://two.example/feed.xml"}
        ]}"""
        with patch.object(publication_dates, "_fetch", return_value=payload):
            result = publication_dates._apple_feed_for_show("Example Show")
        self.assertIsNone(result)

    def test_podcast_index_prefers_guid_over_duplicate_titles(self):
        payload = {'items': [
            {'guid': 'one', 'title': 'Same Title', 'datePublished': 1704067200},
            {'guid': 'two', 'title': 'Same Title', 'datePublished': 1735689600},
        ]}
        import json
        with patch.dict('os.environ', {'PODCASTINDEX_API_KEY': 'test-key', 'PODCASTINDEX_API_SECRET': 'test-secret'}), patch.object(publication_dates, '_fetch', return_value=json.dumps(payload).encode()):
            result = publication_dates._podcast_index_date('https://publisher.example/feed', 'Same Title', guid='two')
        self.assertEqual(result['date'], '2025-01-01')
        self.assertEqual(result['match'], 'exact_guid')

    def test_podcast_index_duplicate_title_without_identifier_is_held(self):
        payload = {'items': [
            {'guid': 'one', 'title': 'Same Title', 'datePublished': 1704067200},
            {'guid': 'two', 'title': 'Same Title', 'datePublished': 1735689600},
        ]}
        import json
        with patch.dict('os.environ', {'PODCASTINDEX_API_KEY': 'test-key', 'PODCASTINDEX_API_SECRET': 'test-secret'}), patch.object(publication_dates, '_fetch', return_value=json.dumps(payload).encode()):
            result = publication_dates._podcast_index_date('https://publisher.example/feed', 'Same Title')
        self.assertIsNone(result)

    def test_verified_and_held_results_record_utc_retrieval_time(self):
        verified = publication_dates.resolve_publication_date(
            tags={'originaldate': '2024-05-06'}, title='Episode', show='Show'
        )
        self.assertEqual(verified['status'], 'VERIFIED')
        self.assertTrue(verified['retrieved_at'].endswith('Z'))
        publication_dates.dt.datetime.fromisoformat(
            verified['retrieved_at'].replace('Z', '+00:00')
        )

        with patch.object(publication_dates, '_apple_feed_for_show', return_value=None):
            held = publication_dates.resolve_publication_date(
                tags={'url': 'https:///broken'}, title='Example', show='Show'
            )
        self.assertEqual(held['status'], 'HOLD')
        self.assertTrue(held['retrieved_at'].endswith('Z'))

    def test_apple_discovered_feed_is_checked_for_exact_episode(self):
        date_result = {'date': '2024-05-06', 'source': 'rss', 'raw': 'Mon, 06 May 2024 00:00:00 GMT', 'url': 'https://publisher.example/feed', 'match': 'exact_guid'}
        with patch.object(publication_dates, '_apple_feed_for_show', return_value='https://publisher.example/feed') as apple, patch.object(publication_dates, '_rss_date_for_exact_title', return_value=date_result) as rss:
            result = publication_dates.resolve_publication_date(tags={}, title='Example Episode', show='Example Show')
        apple.assert_called_once_with('Example Show')
        rss.assert_called_once()
        self.assertEqual(result['date'], '2024-05-06')
        self.assertEqual(result['source'], 'apple_discovered_rss')

    def test_atom_entry_id_is_used_as_episode_guid(self):
        payload = b'''<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>tag:example.com,2024:episode-7</id><title>Episode Seven</title><published>2024-07-08T00:00:00Z</published></entry></feed>'''
        with patch.object(publication_dates, '_fetch', return_value=payload):
            result = publication_dates._rss_date_for_exact_title('https://publisher.example/feed', 'Different display title', guid='tag:example.com,2024:episode-7')
        self.assertEqual(result['date'], '2024-07-08')
        self.assertEqual(result['match'], 'exact_guid')


if __name__ == "__main__":
    unittest.main()
