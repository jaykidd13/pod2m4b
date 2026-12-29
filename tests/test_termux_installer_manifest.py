"""Release installer must validate all runtime modules introduced by production."""
from pathlib import Path
import unittest


class TermuxInstallerManifestTests(unittest.TestCase):
    def test_public_transcript_adapter_is_required_and_import_smoke_tested(self):
        installer = Path(__file__).resolve().parents[1] / "termux_install.sh"
        content = installer.read_text(encoding="utf-8")
        self.assertIn("podcast_transcript_sources.py", content)
        self.assertIn("podlove_chapters, podcast_transcripts, podcast_transcript_sources, completion_ledger", content)


if __name__ == "__main__":
    unittest.main()
