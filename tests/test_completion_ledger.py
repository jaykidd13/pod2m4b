import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import completion_ledger as ledger


class CompletionLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "completion-ledger.json"
        self.digest = "a" * 64

    def tearDown(self):
        self.temp.cleanup()

    def record(self):
        return ledger.record_completed(
            self.digest, "Example Show", "Episode One",
            source_path="/sources/episode.mp3",
            output_path="/outputs/episode.m4b",
            output_sha256="b" * 64,
            chapter_count=5,
            path=self.path,
        )

    def test_new_ledger_is_empty_and_uses_versioned_schema(self):
        self.assertEqual(ledger.load(self.path), {"schema_version": 1, "records": {}})

    def test_completed_record_survives_missing_or_moved_output(self):
        self.record()
        found = ledger.get_record(
            self.digest, "Example Show", "Episode One",
            "/sources/episode.mp3", self.path
        )
        self.assertEqual(found["status"], "completed")
        self.assertEqual(found["output_path"], "/outputs/episode.m4b")
        # The ledger deliberately preserves the completion even if that path
        # no longer exists; the converter can report moved/deleted ambiguity.
        self.assertFalse(Path(found["output_path"]).exists())

    def test_identity_survives_show_and_title_renames_but_not_source_changes(self):
        self.record()
        found = ledger.get_record(
            self.digest, "Renamed Show", "Renamed Episode",
            "/sources/episode.mp3", self.path
        )
        self.assertEqual(found["status"], "completed")
        self.assertIsNone(ledger.get_record(
            self.digest, "Example Show", "Episode One",
            "/sources/other-copy.mp3", self.path
        ))
        self.assertIsNone(ledger.get_record(
            "c" * 64, "Example Show", "Episode One",
            "/sources/episode.mp3", self.path
        ))

    def test_explicit_consumed_state_cannot_be_downgraded(self):
        ledger.mark_consumed(
            self.digest, "Example Show", "Episode One",
            source_path="/sources/episode.mp3", path=self.path,
        )
        result = self.record()
        self.assertEqual(result["status"], "consumed")
        self.assertIsNone(result.get("output_sha256"))

    def test_explicit_rebuild_can_reset_consumed_state(self):
        ledger.mark_consumed(
            self.digest, "Example Show", "Episode One",
            source_path="/sources/episode.mp3", path=self.path,
        )
        result = ledger.record_completed(
            self.digest, "Example Show", "Episode One",
            source_path="/sources/episode.mp3",
            output_path="/outputs/episode.m4b",
            output_sha256="b" * 64,
            chapter_count=5,
            allow_consumed_reset=True,
            path=self.path,
        )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["output_sha256"], "b" * 64)

    def test_existing_ledger_is_backed_up_before_update(self):
        self.record()
        first = self.path.read_bytes()
        ledger.mark_consumed(
            self.digest, "Example Show", "Episode One",
            source_path="/sources/episode.mp3", path=self.path,
        )
        self.assertTrue(self.path.with_suffix(".json.bak").exists())
        self.assertEqual(self.path.with_suffix(".json.bak").read_bytes(), first)

    def test_corrupt_ledger_fails_closed(self):
        self.path.write_text("{broken", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "cannot be read safely"):
            ledger.load(self.path)

    def test_unsupported_schema_fails_closed(self):
        self.path.write_text(json.dumps({"schema_version": 2, "records": {}}), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "unsupported or malformed"):
            ledger.load(self.path)

    def test_invalid_record_fails_closed(self):
        self.path.write_text(json.dumps({
            "schema_version": 1,
            "records": {"d" * 64: {"status": "unknown"}},
        }), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "invalid record"):
            ledger.load(self.path)

    def test_write_failure_does_not_replace_previous_ledger(self):
        self.record()
        original = self.path.read_bytes()
        with patch.object(ledger.os, "replace", side_effect=OSError("synthetic replace failure")):
            with self.assertRaises(OSError):
                ledger.mark_consumed(
                    self.digest, "Example Show", "Episode One",
                    source_path="/sources/episode.mp3", path=self.path,
                )
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.path.parent.glob("*.partial")))

    def test_rejects_invalid_hashes_and_chapter_counts(self):
        with self.assertRaises(ValueError):
            ledger.record_completed(
                "bad", "Example Show", "Episode One",
                source_path="/sources/episode.mp3",
                output_path="/outputs/episode.m4b",
                output_sha256="b" * 64, chapter_count=5, path=self.path,
            )
        with self.assertRaises(ValueError):
            ledger.record_completed(
                self.digest, "Example Show", "Episode One",
                source_path="/sources/episode.mp3",
                output_path="/outputs/episode.m4b",
                output_sha256="b" * 64, chapter_count=0, path=self.path,
            )


if __name__ == "__main__":
    unittest.main()
