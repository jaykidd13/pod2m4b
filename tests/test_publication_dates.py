import unittest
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


if __name__ == "__main__":
    unittest.main()
