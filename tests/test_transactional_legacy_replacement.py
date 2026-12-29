"""Crash-safe rollback tests for replacement of invalid legacy M4Bs."""
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader(
    "pod2m4b_transactional_repair_test", str(ROOT / "pod2m4b")
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


class TransactionalLegacyReplacementTests(unittest.TestCase):
    def test_restore_uses_verified_atomic_same_directory_replacement(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "Episode.m4b"
            backup = root / "backup" / "Episode.m4b"
            backup.parent.mkdir()
            original.write_bytes(b"original-valid-backup")
            backup.write_bytes(original.read_bytes())
            original.write_bytes(b"partially-published-replacement")

            pod2m4b._pod2m4b_restore_existing_files(
                [(backup, original)], [original]
            )

            self.assertEqual(original.read_bytes(), b"original-valid-backup")
            self.assertEqual(
                pod2m4b.orphan_cleanup.sha256_file(original),
                pod2m4b.orphan_cleanup.sha256_file(backup),
            )
            self.assertEqual(
                list(root.glob(".Episode.m4b.restore.*.partial")), []
            )
            self.assertEqual(backup.read_bytes(), b"original-valid-backup")

    def test_rollback_refuses_symlink_backup_without_touching_original(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = root / "Episode.m4b"
            target = root / "target"
            target.write_bytes(b"do-not-use")
            backup = root / "backup.m4b"
            backup.symlink_to(target)
            original.write_bytes(b"currently-published")

            with self.assertRaisesRegex(RuntimeError, "backup is unavailable"):
                pod2m4b._pod2m4b_restore_existing_files(
                    [(backup, original)], [original]
                )

            self.assertEqual(original.read_bytes(), b"currently-published")

    def test_newly_published_artifact_is_removed_only_when_regular_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            new_output = root / "new.m4b"
            new_output.write_bytes(b"new output")

            pod2m4b._pod2m4b_restore_existing_files([], [new_output])
            self.assertFalse(new_output.exists())

    def test_rollback_refuses_to_unlink_symlink_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "target"
            target.write_bytes(b"keep")
            link = root / "new.m4b"
            link.symlink_to(target)

            with self.assertRaisesRegex(RuntimeError, "non-regular"):
                pod2m4b._pod2m4b_restore_existing_files([], [link])

            self.assertTrue(link.is_symlink())
            self.assertEqual(target.read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
