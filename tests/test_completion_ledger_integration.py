import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import importlib.machinery
import importlib.util

import completion_ledger

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader("pod2m4b_ledger_test", str(ROOT / "pod2m4b"))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


class CompletionLedgerIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "episode.mp3"
        self.source.write_bytes(b"stable source bytes")
        self.output_root = self.root / "outputs"
        self.ledger_path = self.root / "cache" / "completion-ledger.json"
        self.episode = {
            "path": self.source,
            "title": "Episode One",
            "output_stem": "2026-12-01 - Example Show - Episode One",
            "duration_ms": 1800000,
            "publication_date": "2026-12-01",
            "notes": "",
            "tags": {},
            "info": {"streams": [{"codec_type": "audio"}]},
            "show": "Example Show",
        }
        self.args = SimpleNamespace(
            output=self.output_root,
            dry_run=True,
            no_txt=True,
            rebuild_completed=False,
        )

    def tearDown(self):
        self.temp.cleanup()

    def _record(self, status="completed"):
        digest = pod2m4b.orphan_cleanup.sha256_file(self.source)
        if status == "consumed":
            completion_ledger.mark_consumed(
                digest, "Example Show", "Episode One",
                source_path=str(self.source), path=self.ledger_path,
            )
        else:
            completion_ledger.record_completed(
                digest, "Example Show", "Episode One",
                source_path=str(self.source),
                output_path=str(self.output_root / "Example Show" / "episode.m4b"),
                output_sha256="b" * 64,
                chapter_count=5,
                path=self.ledger_path,
            )

    def _build(self):
        with patch.object(completion_ledger, "ledger_path", return_value=self.ledger_path), \
             patch.object(pod2m4b, "_pod2m4b_episode_meta",
                          return_value=("meta", [(0, 1800000, "Episode One")],
                                        1800000, "", 1)):
            return pod2m4b._pod2m4b_build_episode(
                self.args, "Example Show", self.episode, self.root / "notes"
            )

    def test_missing_recorded_output_is_not_silently_rebuilt(self):
        self._record()
        log = io.StringIO()
        with redirect_stdout(log):
            result = self._build()
        self.assertEqual(result, "skipped")
        self.assertIn("SKIP_LEDGER_COMPLETED_OUTPUT_NOT_AT_RECORDED_PATH", log.getvalue())

    def test_moved_output_is_reported_and_not_rebuilt(self):
        self._record()
        moved = self.root / "moved" / "episode.m4b"
        moved.parent.mkdir()
        moved.write_bytes(b"moved output")
        digest = pod2m4b.orphan_cleanup.sha256_file(self.source)
        completion_ledger.record_completed(
            digest, "Example Show", "Episode One",
            source_path=str(self.source), output_path=str(moved),
            output_sha256=pod2m4b.orphan_cleanup.sha256_file(moved), chapter_count=5, path=self.ledger_path,
        )
        log = io.StringIO()
        with redirect_stdout(log):
            result = self._build()
        self.assertEqual(result, "skipped")
        self.assertIn("SKIP_LEDGER_OUTPUT_RELOCATED", log.getvalue())

    def test_explicit_rebuild_bypasses_missing_completed_record(self):
        self._record()
        self.args.rebuild_completed = True
        self.assertEqual(self._build(), "dry-run")

    def test_consumed_episode_is_not_rebuilt(self):
        self._record(status="consumed")
        log = io.StringIO()
        with redirect_stdout(log):
            result = self._build()
        self.assertEqual(result, "skipped")
        self.assertIn("SKIP_LEDGER_CONSUMED", log.getvalue())

    def test_consumed_state_does_not_bypass_existing_output_audit(self):
        output = self.output_root / "Example Show" / (
            "2026-12-01 - Example Show - Episode One.m4b"
        )
        output.parent.mkdir(parents=True)
        output.write_bytes(b"existing consumed output")
        self._record(status="consumed")
        log = io.StringIO()
        with redirect_stdout(log):
            result = self._build()
        self.assertEqual(result, "review")
        self.assertIn("LEGACY_OUTPUT_REPAIR_REQUIRED", log.getvalue())
        self.assertNotIn("SKIP_LEDGER_CONSUMED", log.getvalue())
        self.assertEqual(output.read_bytes(), b"existing consumed output")

    def test_mark_consumed_cli_persists_explicit_user_state_under_lock(self):
        source_root = self.root / "sources"
        show_dir = source_root / "Example Show"
        show_dir.mkdir(parents=True)
        source = show_dir / "episode.mp3"
        source.write_bytes(b"listened source")
        state = self.root / "termux-state"
        argv = [
            "pod2m4b", "--mark-consumed", "--source", str(source_root),
            "--episode-source", str(source),
        ]
        with patch.object(sys, "argv", argv), \
             patch.object(pod2m4b, "STATE", state), \
             patch.object(pod2m4b.shutil, "which", return_value="/usr/bin/ffprobe"), \
             patch.object(pod2m4b, "probe", return_value={"streams": []}), \
             patch.object(pod2m4b, "tagmap", return_value={}), \
             patch.object(pod2m4b, "_pod2m4b_episode_title", return_value="Episode One"), \
             patch.object(completion_ledger, "ledger_path", return_value=self.ledger_path):
            self.assertEqual(pod2m4b.main(), 0)
        digest = pod2m4b.orphan_cleanup.sha256_file(source)
        record = completion_ledger.get_record(
            digest, "Example Show", "Episode One",
            str(source), self.ledger_path
        )
        self.assertEqual(record["status"], "consumed")
        self.assertFalse((state / "lock").exists())


if __name__ == "__main__":
    unittest.main()
