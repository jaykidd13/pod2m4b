"""Tests for the production batch RSS recovery bridge."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import rss_recover_convert as batch


class BatchRecoveryTests(unittest.TestCase):
    def test_only_unique_exact_matches_with_notes_are_ready(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "Show" / "Episode.mp3"
            source.parent.mkdir()
            source.write_bytes(b"fixture")
            audit = root / "audit.json"
            audit.write_text(json.dumps({"source": str(root), "episodes": [
                {"source": str(source), "show": "Show", "title": "Good",
                 "duration_seconds": 120, "status": "NO_SHOW_NOTES"},
                {"source": str(source), "show": "Show", "title": "Ambiguous",
                 "duration_seconds": 120, "status": "NO_SHOW_NOTES"},
                {"source": str(source), "show": "Show", "title": "No notes",
                 "duration_seconds": 120, "status": "NO_SHOW_NOTES"},
            ]}), encoding="utf-8")
            feed = {"complete": True, "matched": [
                {"episode_title": "Good", "has_notes": True},
                {"episode_title": "No notes", "has_notes": False},
            ], "ambiguous": [{"episode_title": "Ambiguous",
                              "reason": "duplicate_exact_titles_in_feed"}]}
            with patch.object(batch.preview.pod2m4b, "_pod2m4b_preview_rss_matches",
                              return_value=feed):
                plan = batch.build_plan(audit, {"Show": "https://example.test/feed"})
            statuses = {row["title"]: row["status"] for row in plan["episodes"]}
            self.assertEqual(statuses, {
                "Good": "READY", "Ambiguous": "AMBIGUOUS",
                "No notes": "MATCH_WITHOUT_NOTES",
            })
            self.assertTrue(plan["read_only"])
            self.assertFalse(plan["applied"])

    def test_incomplete_feed_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            audit = root / "audit.json"
            audit.write_text(json.dumps({"episodes": [{
                "source": str(root / "Show" / "E.mp3"), "show": "Show",
                "title": "E", "duration_seconds": 10, "status": "NO_SHOW_NOTES",
            }]}), encoding="utf-8")
            with patch.object(batch.preview.pod2m4b, "_pod2m4b_preview_rss_matches",
                              return_value={"complete": False}):
                with self.assertRaisesRegex(RuntimeError, "incomplete"):
                    batch.build_plan(audit, {"Show": "https://example.test/feed"})

    def test_apply_invokes_real_converter_without_force_or_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "Show" / "Episode.mp3"
            source.parent.mkdir()
            source.write_bytes(b"fixture")
            plan = {"episodes": [{
                "status": "READY", "source": str(source), "show": "Show",
                "title": "Episode", "feed_url": "https://example.test/feed",
            }]}
            completed = Mock(returncode=0, stdout="SUCCESS", stderr="")
            with patch.object(batch.subprocess, "run", return_value=completed) as run:
                result = batch.apply_plan(plan, root, root / "out")
            command = run.call_args.args[0]
            self.assertIn(str(batch.CONVERTER), command)
            self.assertIn("--episode-source", command)
            self.assertIn("--rss-feed-url", command)
            self.assertNotIn("--force", command)
            self.assertEqual(result[0]["status"], "CONVERTED")

    def test_apply_blocks_source_outside_audit_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            outside = root.parent / "not-inside-pod2m4b-fixture.mp3"
            outside.write_bytes(b"fixture")
            try:
                result = batch.apply_plan({"episodes": [{
                    "status": "READY", "source": str(outside), "show": "Show",
                    "title": "Episode", "feed_url": "https://example.test/feed",
                }]}, root, root / "out")
                self.assertEqual(result[0]["status"], "BLOCKED_SOURCE_PATH")
            finally:
                outside.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
