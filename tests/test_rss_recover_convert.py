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
                {"episode_title": "Good", "has_notes": True,
                 "publication_date": "2024-05-06"},
                {"episode_title": "No notes", "has_notes": False,
                 "publication_date": "2024-05-07"},
            ], "ambiguous": [{"episode_title": "Ambiguous",
                              "reason": "duplicate_exact_titles_in_feed"}]}
            with patch.object(batch.pod2m4b, "_pod2m4b_preview_rss_matches",
                              return_value=feed):
                plan = batch.build_plan(audit, {"Show": "https://example.test/feed"})
            statuses = {row["title"]: row["status"] for row in plan["episodes"]}
            self.assertEqual(statuses, {
                "Good": "READY", "Ambiguous": "AMBIGUOUS",
                "No notes": "MATCH_WITHOUT_NOTES_OR_CHAPTERS",
            })
            self.assertTrue(plan["read_only"])
            self.assertFalse(plan["applied"])

    def test_preview_selects_only_exact_name_candidate_feed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "preview.json"
            path.write_text(json.dumps({"shows": [{
                "show": "Example Show",
                "candidate_previews": [
                    {"podcast_title": "Example Show", "feed_url": "https://example.test/feed",
                     "complete": True, "matched": [{"episode_title": "Episode"}]},
                    {"podcast_title": "Example Show Fan Podcast", "feed_url": "https://fan.test/feed",
                     "complete": True, "matched": [{"episode_title": "Episode"}]},
                ],
            }]}), encoding="utf-8")
            self.assertEqual(batch.feeds_from_preview(path),
                             {"Example Show": "https://example.test/feed"})

    def test_preview_rejects_multiple_exact_name_feeds(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "preview.json"
            path.write_text(json.dumps({"shows": [{
                "show": "Example Show",
                "candidate_previews": [
                    {"podcast_title": "Example Show", "feed_url": "https://one.test/feed",
                     "complete": True, "matched": [{"episode_title": "Episode"}]},
                    {"podcast_title": "Example Show", "feed_url": "https://two.test/feed",
                     "complete": True, "matched": [{"episode_title": "Episode"}]},
                ],
            }]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "multiple exact-name"):
                batch.feeds_from_preview(path)

    def test_incomplete_feed_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            audit = root / "audit.json"
            audit.write_text(json.dumps({"episodes": [{
                "source": str(root / "Show" / "E.mp3"), "show": "Show",
                "title": "E", "duration_seconds": 10, "status": "NO_SHOW_NOTES",
            }]}), encoding="utf-8")
            with patch.object(batch.pod2m4b, "_pod2m4b_preview_rss_matches",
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
            completed = Mock(returncode=0, stdout="SUCCESS: output", stderr="")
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


    @unittest.skipUnless(__import__("shutil").which("ffmpeg") and
                         __import__("shutil").which("ffprobe"),
                         "FFmpeg tools are required for end-to-end conversion")
    def test_real_rss_batch_writes_chaptered_m4b_and_companion_notes(self):
        import http.server
        import os
        import shutil
        import subprocess
        import sys
        import threading

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            show_dir = source_root / "Show"
            show_dir.mkdir(parents=True)
            source = show_dir / "episode.mp3"
            subprocess.run([
                "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=5",
                "-metadata", "title=Exact Episode", "-metadata", "date=2026-12-21", "-c:a", "libmp3lame",
                "-b:a", "64k", str(source),
            ], check=True)
            audit = root / "audit.json"
            audit.write_text(json.dumps({
                "source": str(source_root),
                "episodes": [{
                    "source": str(source), "show": "Show",
                    "title": "Exact Episode", "duration_seconds": 5.0,
                    "status": "NO_SHOW_NOTES",
                }],
            }), encoding="utf-8")
            payload = (b'<?xml version="1.0"?><rss><channel><item>'
                       b'<title>Exact Episode</title><pubDate>Mon, 21 Dec 2026 00:00:00 GMT</pubDate><description><![CDATA['
                       b'Introductory show notes\n00:00 Intro\n00:01 First topic\n00:03 Second topic\nThanks for listening.'
                       b']]></description></item></channel></rss>')

            class Handler(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    self.send_response(200)
                    self.send_header("Content-Type", "application/rss+xml")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)

                def log_message(self, *_args):
                    pass

            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                output_root = root / "output"
                env = os.environ.copy()
                env["PREFIX"] = str(root / "termux-prefix")
                completed = subprocess.run([
                    sys.executable, str(batch.ROOT / "rss_recover_convert.py"),
                    str(audit), "--source", str(source_root),
                    "--output", str(output_root),
                    "--feed", f"Show=http://127.0.0.1:{server.server_port}/feed.xml",
                    "--apply",
                ], text=True, capture_output=True, env=env, timeout=90)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

            self.assertEqual(completed.returncode, 0, completed.stdout + "\n" + completed.stderr)
            m4bs = list(output_root.rglob("*.m4b"))
            txts = list(output_root.rglob("*.txt"))
            self.assertEqual(len(m4bs), 1)
            self.assertEqual(len(txts), 1)
            probe = subprocess.run([
                "ffprobe", "-v", "error", "-show_chapters", "-of", "json",
                str(m4bs[0]),
            ], text=True, capture_output=True, check=True)
            chapters = json.loads(probe.stdout)["chapters"]
            self.assertGreaterEqual(len(chapters), 3)
            titles = [item.get("tags", {}).get("title", "") for item in chapters]
            self.assertIn("First topic", titles)
            self.assertIn("Second topic", titles)
            note_text = txts[0].read_text(encoding="utf-8")
            self.assertIn("Introductory show notes", note_text)
            self.assertIn("Thanks for listening.", note_text)
            self.assertIn("00:01 First topic", note_text)
            self.assertIn("00:03 Second topic", note_text)


if __name__ == "__main__":
    unittest.main()
