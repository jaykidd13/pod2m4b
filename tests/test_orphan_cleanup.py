import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import orphan_cleanup


class OrphanCleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.sources = self.root / 'sources'
        self.outputs = self.root / 'outputs'
        self.sources.mkdir()
        self.outputs.mkdir()
        self.show_out = self.outputs / 'Example Show'
        self.show_out.mkdir()
        self.source = self.sources / 'episode.mp3'
        self.source.write_bytes(b'original audio bytes')
        self.m4b = self.show_out / 'episode.m4b'
        self.txt = self.show_out / 'episode.txt'
        self.m4b.write_bytes(b'converted audio')
        import hashlib
        digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.txt.write_text(
            f'Source identity path: {self.source.resolve()}\n'
            f'Source identity sha256: {digest}\n', encoding='utf-8')

    def tearDown(self):
        self.tmp.cleanup()

    def test_preview_does_not_delete(self):
        self.source.unlink()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            orphan_cleanup.prune_deleted_sources(self.sources, self.outputs, False)
        self.assertTrue(self.m4b.exists())
        self.assertIn('ORPHAN_CLEANUP_CANDIDATES=1', out.getvalue())

    def test_apply_deletes_orphan_and_sidecar(self):
        self.source.unlink()
        orphan_cleanup.prune_deleted_sources(self.sources, self.outputs, True)
        self.assertFalse(self.m4b.exists())
        self.assertFalse(self.txt.exists())

    def test_existing_source_is_kept(self):
        orphan_cleanup.prune_deleted_sources(self.sources, self.outputs, True)
        self.assertTrue(self.m4b.exists())
        self.assertTrue(self.txt.exists())

    def test_moved_source_is_kept_by_hash(self):
        moved = self.sources / 'renamed.mp3'
        self.source.rename(moved)
        orphan_cleanup.prune_deleted_sources(self.sources, self.outputs, True)
        self.assertTrue(self.m4b.exists())

    def test_legacy_sidecar_is_never_eligible(self):
        self.txt.write_text('Source: episode.mp3\n', encoding='utf-8')
        self.source.unlink()
        orphan_cleanup.prune_deleted_sources(self.sources, self.outputs, True)
        self.assertTrue(self.m4b.exists())


if __name__ == '__main__':
    unittest.main()
