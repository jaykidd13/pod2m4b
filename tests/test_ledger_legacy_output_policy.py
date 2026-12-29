"""Completion-ledger state must not mask invalid existing M4B files."""
import importlib.machinery
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader(
    "pod2m4b_ledger_legacy_policy_test", str(ROOT / "pod2m4b")
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


class ConsumedLedgerLegacyOutputTests(unittest.TestCase):
    def test_consumed_record_skips_only_when_output_is_missing(self):
        record = {"status": "consumed", "output_path": "/old/Episode.m4b"}
        self.assertTrue(pod2m4b._pod2m4b_ledger_consumed_skip(record, False))
        self.assertFalse(pod2m4b._pod2m4b_ledger_consumed_skip(record, True))

    def test_non_consumed_record_does_not_short_circuit_existing_output_audit(self):
        record = {"status": "completed", "output_path": "/old/Episode.m4b"}
        self.assertFalse(pod2m4b._pod2m4b_ledger_consumed_skip(record, True))
        self.assertFalse(pod2m4b._pod2m4b_ledger_consumed_skip(record, False))

    def test_malformed_or_missing_ledger_record_never_authorizes_skip(self):
        for record in (None, {}, "consumed", {"status": "complete"}):
            with self.subTest(record=record):
                self.assertFalse(
                    pod2m4b._pod2m4b_ledger_consumed_skip(record, False)
                )


if __name__ == "__main__":
    unittest.main()
