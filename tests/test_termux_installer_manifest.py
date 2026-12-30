"""Release installer must validate all runtime modules introduced by production."""
from pathlib import Path
import unittest


class TermuxInstallerManifestTests(unittest.TestCase):
    def test_public_transcript_adapter_is_required_and_import_smoke_tested(self):
        installer = Path(__file__).resolve().parents[1] / "termux_install.sh"
        content = installer.read_text(encoding="utf-8")
        self.assertIn("podcast_transcript_sources.py", content)
        self.assertIn("podlove_chapters, podcast_transcripts, podcast_transcript_sources, completion_ledger", content)

    def test_download_first_runner_defaults_to_ten_and_enforces_same_hard_max(self):
        runner = Path(__file__).resolve().parents[1] / "termux_download_first.sh"
        content = runner.read_text(encoding="utf-8")
        self.assertIn("LIMIT=10", content)
        self.assertIn('LIMIT="$1"', content)
        self.assertIn('[ "$LIMIT" -le 10 ]', content)
        self.assertIn('--limit "$LIMIT"', content)


if __name__ == "__main__":
    unittest.main()
