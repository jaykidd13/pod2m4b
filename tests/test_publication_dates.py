import unittest
from unittest.mock import patch
import socket
import publication_dates
from publication_dates import parse_full_date, normalize_title, embedded_date


class PublicationDateTests(unittest.TestCase):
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

    def test_redirect_handler_refuses_redirects(self):
        handler = publication_dates._NoRedirect()
        request = publication_dates.urllib.request.Request(
            "https://public.example/feed.xml"
        )
        with self.assertRaises(publication_dates.urllib.error.HTTPError):
            handler.redirect_request(
                request, None, 302, "Found", {}, "https://127.0.0.1/private"
            )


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

    def test_rss_duplicate_exact_title_without_identifier_is_held(self):
        payload = b"""<rss><channel>
          <item><title>Same Title</title><pubDate>Mon, 01 Jan 2024 00:00:00 GMT</pubDate></item>
          <item><title>Same Title</title><pubDate>Mon, 01 Jan 2025 00:00:00 GMT</pubDate></item>
        </channel></rss>"""
        with patch.object(publication_dates, "_fetch", return_value=payload):
            result = publication_dates._rss_date_for_exact_title(
                "https://publisher.example/feed.xml", "Same Title")
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
