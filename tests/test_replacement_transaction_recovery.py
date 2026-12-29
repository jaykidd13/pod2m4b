"""Crash recovery tests for journaled M4B replacement transactions."""
import importlib.machinery
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader(
    "pod2m4b_transaction_journal_test", str(ROOT / "pod2m4b")
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


class ReplacementTransactionRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.output = self.root / "Episode.m4b"
        self.identity = self.root / "Episode.source.json"
        self.output.write_bytes(b"old audio")
        self.identity.write_bytes(b"old identity")
        self.backup_dir = self.root / "backups"
        self.backup_dir.mkdir()
        self.backup_output = self.backup_dir / self.output.name
        self.backup_identity = self.backup_dir / self.identity.name
        self.backup_output.write_bytes(self.output.read_bytes())
        self.backup_identity.write_bytes(self.identity.read_bytes())
        self.backups = [
            (self.backup_output, self.output),
            (self.backup_identity, self.identity),
        ]

    def tearDown(self):
        self.temp.cleanup()

    def start_journal(self):
        expected = {
            self.output: pod2m4b.orphan_cleanup.sha256_file(self.root / "new.m4b"),
            self.identity: pod2m4b.orphan_cleanup.sha256_file(self.root / "new.json"),
        }
        return pod2m4b._pod2m4b_write_transaction_journal(
            self.output, "a" * 64, self.backups, expected
        )

    def test_partial_publication_is_atomically_rolled_back(self):
        (self.root / "new.m4b").write_bytes(b"new audio")
        (self.root / "new.json").write_bytes(b"new identity")
        journal = self.start_journal()
        self.output.write_bytes(b"new audio")

        result = pod2m4b._pod2m4b_recover_transaction(self.output)

        self.assertEqual(result, "ROLLED_BACK")
        self.assertEqual(self.output.read_bytes(), b"old audio")
        self.assertEqual(self.identity.read_bytes(), b"old identity")
        self.assertFalse(journal.exists())
        self.assertTrue(self.backup_output.is_file())
        self.assertTrue(self.backup_identity.is_file())

    def test_fully_published_transaction_is_finalized(self):
        (self.root / "new.m4b").write_bytes(b"new audio")
        (self.root / "new.json").write_bytes(b"new identity")
        journal = self.start_journal()
        self.output.write_bytes(b"new audio")
        self.identity.write_bytes(b"new identity")

        result = pod2m4b._pod2m4b_recover_transaction(self.output)

        self.assertEqual(result, "COMMITTED")
        self.assertEqual(self.output.read_bytes(), b"new audio")
        self.assertEqual(self.identity.read_bytes(), b"new identity")
        self.assertFalse(journal.exists())

    def test_new_output_without_prior_backup_is_removed_on_partial_publish(self):
        self.output.unlink()
        self.identity.unlink()
        new_output = self.root / "new.m4b"
        new_identity = self.root / "new.json"
        new_output.write_bytes(b"new audio")
        new_identity.write_bytes(b"new identity")
        journal = pod2m4b._pod2m4b_write_transaction_journal(
            self.output, "b" * 64, [],
            {
                self.output: pod2m4b.orphan_cleanup.sha256_file(new_output),
                self.identity: pod2m4b.orphan_cleanup.sha256_file(new_identity),
            },
        )
        self.output.write_bytes(b"new audio")

        result = pod2m4b._pod2m4b_recover_transaction(self.output)

        self.assertEqual(result, "ROLLED_BACK")
        self.assertFalse(self.output.exists())
        self.assertFalse(self.identity.exists())
        self.assertFalse(journal.exists())

    def test_corrupt_backup_blocks_recovery_without_overwriting_output(self):
        (self.root / "new.m4b").write_bytes(b"new audio")
        (self.root / "new.json").write_bytes(b"new identity")
        journal = self.start_journal()
        self.output.write_bytes(b"new audio")
        self.backup_output.write_bytes(b"corrupted backup")

        with self.assertRaisesRegex(RuntimeError, "backup failed verification"):
            pod2m4b._pod2m4b_recover_transaction(self.output)

        self.assertEqual(self.output.read_bytes(), b"new audio")
        self.assertTrue(journal.is_file())

    def test_symlinked_partial_target_is_not_removed(self):
        new_output = self.root / "new.m4b"
        new_identity = self.root / "new.json"
        new_output.write_bytes(b"new audio")
        new_identity.write_bytes(b"new identity")
        journal = pod2m4b._pod2m4b_write_transaction_journal(
            self.output, "c" * 64, [],
            {
                self.output: pod2m4b.orphan_cleanup.sha256_file(new_output),
                self.identity: pod2m4b.orphan_cleanup.sha256_file(new_identity),
            },
        )
        self.output.unlink()
        target = self.root / "keep.bin"
        target.write_bytes(b"keep")
        self.output.symlink_to(target)
        with self.assertRaisesRegex(RuntimeError, "transaction output is a symlink"):
            pod2m4b._pod2m4b_recover_transaction(self.output)
        self.assertTrue(self.output.is_symlink())
        self.assertEqual(target.read_bytes(), b"keep")
        self.assertTrue(journal.is_file())


if __name__ == "__main__":
    unittest.main()
