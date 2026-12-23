"""Tests for metadata-only YouTube chapter discovery."""
import json
import subprocess
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

import youtube_chapter_discovery as discovery


class YouTubeChapterDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.url = "https://www.youtube.com/watch?v=aNaacpy_oUs"
        self.title = "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril"
        self.info = {
            "id": "aNaacpy_oUs",
            "title": self.title,
            "webpage_url": self.url,
            "duration": 6311,
            "chapters": [
                {"start_time": 0, "title": "Sam Tallent on Brut and writing novels"},
                {"start_time": 701, "title": "Road comedy's rough rooms and club economics"},
                {"start_time": 3155, "title": "Mike Tyson documentary and Russell Brand news"},
            ],
        }

    def build(self, info=None, **kwargs):
        defaults = {
            "url": self.url,
            "show": "We Might Be Drunk",
            "expected_title": self.title,
            "audio_duration": 6338.768878,
            "duration_tolerance": 90,
        }
        defaults.update(kwargs)
        return discovery.build_payload(info or self.info, **defaults)

    def test_structured_chapters_preserve_local_and_video_durations(self):
        payload = self.build()
        self.assertEqual(payload["duration_seconds"], 6338.768878)
        self.assertEqual(payload["source"]["duration_seconds"], 6311.0)
        self.assertEqual(payload["source"]["duration_delta_seconds"], 27.769)
        self.assertEqual(payload["source"]["type"], "YouTube structured chapters")
        self.assertEqual(len(payload["chapters"]), 3)

    def test_parses_chapters_from_description_when_structured_data_missing(self):
        info = dict(self.info)
        info["chapters"] = None
        info["description"] = (
            "Episode notes\n"
            "00:00:00 - Opening topic\n"
            "00:11:41 - Road stories\n"
            "01:34:36 - Closing plugs\n"
        )
        payload = self.build(info)
        self.assertEqual(payload["source"]["type"], "YouTube description chapters")
        self.assertEqual(payload["chapters"][1]["start"], 701.0)
        self.assertEqual(payload["chapters"][2]["start"], 5676.0)

    def test_rejects_video_id_and_title_mismatches(self):
        info = dict(self.info)
        info["id"] = "wrong-video"
        with self.assertRaisesRegex(ValueError, "video ID"):
            self.build(info)
        info = dict(self.info)
        info["title"] = "Different episode"
        with self.assertRaisesRegex(ValueError, "title mismatch"):
            self.build(info)

    def test_rejects_duration_difference_beyond_tolerance(self):
        with self.assertRaisesRegex(ValueError, "allowed tolerance"):
            self.build(duration_tolerance=10)

    def test_rejects_chapter_outside_local_audio(self):
        info = dict(self.info)
        info["chapters"] = list(self.info["chapters"]) + [
            {"start_time": 6400, "title": "Beyond end"}
        ]
        with self.assertRaisesRegex(ValueError, "outside the local audio"):
            self.build(info)

    def test_rejects_nonzero_first_chapter_and_duplicate_starts(self):
        info = dict(self.info)
        info["chapters"] = [
            {"start_time": 1, "title": "Not at zero"},
            {"start_time": 10, "title": "Next"},
        ]
        with self.assertRaisesRegex(ValueError, "start at zero"):
            self.build(info)
        info["chapters"] = [
            {"start_time": 0, "title": "Start"},
            {"start_time": 0, "title": "Duplicate"},
        ]
        with self.assertRaisesRegex(ValueError, "duplicated or out of order"):
            self.build(info)

    def test_accepts_youtube_short_and_rejects_non_youtube_url(self):
        self.assertEqual(
            discovery.video_id("https://youtu.be/aNaacpy_oUs"),
            "aNaacpy_oUs",
        )
        with self.assertRaisesRegex(ValueError, "public YouTube"):
            self.build(url="https://example.com/watch?v=aNaacpy_oUs")
        self.assertEqual(
            discovery.video_id("https://notyoutube.com/watch?v=aNaacpy_oUs"),
            "",
        )

    def test_cli_uses_metadata_only_yt_dlp_flags(self):
        completed = subprocess.CompletedProcess(
            args=["yt-dlp"], returncode=0,
            stdout=json.dumps(self.info), stderr="",
        )
        stdout = StringIO()
        with patch.object(discovery.shutil, "which", return_value="/usr/bin/yt-dlp"):
            with patch.object(discovery.subprocess, "run", return_value=completed) as run:
                with redirect_stdout(stdout):
                    code = discovery.main([
                        self.url, "--show", "We Might Be Drunk",
                        "--title", self.title, "--audio-duration", "6338.768878",
                    ])
        self.assertEqual(code, 0)
        command = run.call_args.args[0]
        self.assertIn("--skip-download", command)
        self.assertIn("--dump-single-json", command)
        self.assertIn("--no-playlist", command)
        self.assertIn('"duration_seconds": 6338.768878', stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
