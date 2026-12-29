import hashlib
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader(
    "pod2m4b_legacy_output_policy_test", str(ROOT / "pod2m4b")
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


class LedgerAndCompanionArtifactTests(unittest.TestCase):
    def test_consumed_ledger_only_skips_when_output_is_absent(self):
        record = {"status": "consumed"}
        self.assertTrue(pod2m4b._pod2m4b_ledger_consumed_skip(record, False))
        self.assertFalse(pod2m4b._pod2m4b_ledger_consumed_skip(record, True))

    def test_malformed_ledger_never_authorizes_skip(self):
        for record in (None, {}, "consumed", {"status": "completed"}):
            self.assertFalse(pod2m4b._pod2m4b_ledger_consumed_skip(record, False))

    def test_fast_success_manifest_requires_companion_txt_hash_match(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.mp3"
            source.write_bytes(b"source")
            output = root / "episode.m4b"
            output.write_bytes(b"valid m4b")
            companion = root / "episode.txt"
            companion.write_bytes(b"matching companion notes")
            source_hash = pod2m4b.orphan_cleanup.sha256_file(source)
            output_hash = pod2m4b.orphan_cleanup.sha256_file(output)
            companion_hash = pod2m4b.orphan_cleanup.sha256_file(companion)
            manifest = {
                "schema_version": 2,
                "status": "VALID_SUCCESS",
                "source_path": str(source.resolve()),
                "source_sha256": source_hash,
                "output_path": str(output.resolve()),
                "output_sha256": output_hash,
                "show": "Test Show",
                "title": "Test Episode",
                "publication_date": "2026-12-01",
                "duration_ms": 600_000,
                "chapter_artifact_sha256": "a" * 64,
                "chapter_artifact_provenance": "publisher_timestamped_source",
                "chapter_count": 4,
                "notes_sha256": "b" * 64,
                "companion_txt_sha256": companion_hash,
            }
            pod2m4b._pod2m4b_identity_manifest_path(output).write_text(
                json.dumps(manifest)
            )
            episode = {
                "path": source, "show": "Test Show", "title": "Test Episode",
                "publication_date": "2026-12-01", "duration_ms": 600_000,
            }
            self.assertTrue(
                pod2m4b._pod2m4b_manifest_proves_existing_success(output, episode)
            )
            companion.write_bytes(b"stale companion notes")
            self.assertFalse(
                pod2m4b._pod2m4b_manifest_proves_existing_success(output, episode)
            )


if __name__ == "__main__":
    unittest.main()
