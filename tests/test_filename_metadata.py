import importlib.machinery
import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader("pod2m4b_under_test", str(ROOT / "pod2m4b"))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
POD2M4B = importlib.util.module_from_spec(SPEC)
import sys
sys.modules[LOADER.name] = POD2M4B
LOADER.exec_module(POD2M4B)


class FilenameMetadataTests(unittest.TestCase):
    def test_recovers_explicit_podcast_addict_download_date(self):
        title, date_value = POD2M4B._pod2m4b_filename_metadata(
            pathlib.Path("8196393_2026-04-12-200733_881480.mp3")
        )
        self.assertEqual(date_value, "2026-04-12")
        self.assertEqual(title, "Episode")

    def test_hides_opaque_default_mp3_identifier(self):
        title, date_value = POD2M4B._pod2m4b_filename_metadata(
            pathlib.Path(
                "default_mp3_ywr3ahjkcgo_f3f222afd6072da88da91d17c34e35fd_31502059_881562.mp3"
            )
        )
        self.assertEqual(title, "Episode")
        self.assertEqual(date_value, "Unknown Date")

    def test_strips_trailing_numeric_download_id_from_readable_title(self):
        title, _date_value = POD2M4B._pod2m4b_filename_metadata(
            pathlib.Path("Locked On SEC Episode 31502059_881562.mp3")
        )
        self.assertEqual(title, "Locked On SEC Episode")

    def test_rejects_opaque_embedded_default_mp3_title(self):
        title = POD2M4B._pod2m4b_episode_title(
            {"title": "default_mp3_ywr3ahjkcgo_f3f222afd6072da88da91d17c34e35fd_31502059_881562"},
            pathlib.Path("default_mp3_ywr3ahjkcgo_f3f222afd6072da88da91d17c34e35fd_31502059_881562.mp3"),
        )
        self.assertEqual(title, "Episode")

    def test_rejects_numeric_timestamp_embedded_title(self):
        title = POD2M4B._pod2m4b_episode_title(
            {"title": "8196393_2026-04-12-200733_881480"},
            pathlib.Path("8196393_2026-04-12-200733_881480.mp3"),
        )
        self.assertEqual(title, "Episode")

    def test_omits_missing_date_from_output_filename(self):
        name = POD2M4B._pod2m4b_episode_output_stem(
            "Episode Title",
            pathlib.Path("/downloads/Example Show/source.mp3"),
            False,
            show="Example Show",
            publication_date="Unknown Date",
        )
        self.assertEqual(name, "Example Show - Episode Title")
        self.assertNotIn("Unknown Date", name)

    def test_includes_verified_date_in_output_filename(self):
        name = POD2M4B._pod2m4b_episode_output_stem(
            "Episode Title",
            pathlib.Path("/downloads/Example Show/source.mp3"),
            False,
            show="Example Show",
            publication_date="2026-04-12",
        )
        self.assertEqual(name, "2026-04-12 - Example Show - Episode Title")

    def test_filename_download_date_does_not_become_publication_date(self):
        source = pathlib.Path("8196393_2026-04-12-200733_881480.mp3")
        download_date, download_source = POD2M4B._pod2m4b_download_date(
            source, 1770000000
        )
        publication_date, publication_source = POD2M4B._pod2m4b_publication_date({})
        self.assertEqual(download_date, "2026-04-12")
        self.assertEqual(download_source, "filename:explicit-download-date")
        self.assertEqual(publication_date, "Unknown Date")
        self.assertEqual(publication_source, "unavailable")

    def test_download_date_falls_back_to_filesystem_mtime(self):
        source = pathlib.Path("episode-without-date.mp3")
        download_date, source_name = POD2M4B._pod2m4b_download_date(
            source, 1770000000
        )
        self.assertEqual(
            download_date,
            POD2M4B.clock.from_timestamp(1770000000).date().isoformat(),
        )
        self.assertEqual(source_name, "filesystem:mtime")

    def test_parses_rss_publication_date(self):
        date_value, source, raw_value = POD2M4B._pod2m4b_rss_publication_date(
            {"pubdate": "Sun, 12 Apr 2026 20:07:33 GMT"}
        )
        self.assertEqual(date_value, "2026-04-12")
        self.assertEqual(source, "rss:pubdate")
        self.assertEqual(raw_value, "Sun, 12 Apr 2026 20:07:33 GMT")

    def test_rejects_invalid_calendar_date(self):
        _title, date_value = POD2M4B._pod2m4b_filename_metadata(
            pathlib.Path("episode_2026-02-31-200733.mp3")
        )
        self.assertEqual(date_value, "Unknown Date")


if __name__ == "__main__":
    unittest.main()
