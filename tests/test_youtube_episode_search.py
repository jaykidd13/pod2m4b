"""Tests for bounded automatic public YouTube episode search."""
import json
import subprocess
import unittest
from unittest.mock import patch

import youtube_episode_search as search


class YouTubeEpisodeSearchTests(unittest.TestCase):
    def setUp(self):
        self.row = {"show": "Sample Show", "episode_title": "Episode One", "duration_seconds": 600}
        self.search_result = {
            "entries": [
                {"id": "abc123", "title": "Episode One",
                 "webpage_url": "https://www.youtube.com/watch?v=abc123"},
                {"id": "wrong1", "title": "Episode One extended clip",
                 "webpage_url": "https://www.youtube.com/watch?v=wrong1"},
            ]
        }
        self.metadata = {
            "id": "abc123", "title": "Episode One", "duration": 600,
            "webpage_url": "https://www.youtube.com/watch?v=abc123",
            "chapters": [
                {"start_time": 0, "title": "Opening"},
                {"start_time": 120, "title": "Main topic"},
            ],
        }

    def completed(self, payload):
        return subprocess.CompletedProcess(["yt-dlp"], 0, json.dumps(payload), "")

    def test_search_is_bounded_metadata_only_and_requires_exact_title(self):
        with patch.object(search.shutil, "which", return_value="/usr/bin/yt-dlp"), \
             patch.object(search.subprocess, "run", side_effect=[
                 self.completed(self.search_result), self.completed(self.metadata),
             ]) as run:
            result = search.discover(self.row, timeout=12)

        self.assertEqual(result["status"], "CHAPTERS_FOUND")
        self.assertEqual(result["chapter_count"], 2)
        self.assertEqual(result["source"]["match_method"],
                         "yt_dlp_search_exact_episode_title_video_id_and_duration")
        search_command = run.call_args_list[0].args[0]
        metadata_command = run.call_args_list[1].args[0]
        self.assertIn("ytsearch8:Sample Show Episode One", search_command)
        self.assertIn("--skip-download", search_command)
        self.assertIn("--flat-playlist", search_command)
        self.assertIn("--skip-download", metadata_command)
        self.assertIn("--dump-single-json", metadata_command)

    def test_non_exact_search_titles_are_not_fetched(self):
        payload = {"entries": [{
            "id": "clip1", "title": "Episode One highlights",
            "webpage_url": "https://www.youtube.com/watch?v=clip1",
        }]}
        with patch.object(search.shutil, "which", return_value="/usr/bin/yt-dlp"), \
             patch.object(search.subprocess, "run", return_value=self.completed(payload)) as run:
            result = search.discover(self.row)
        self.assertIsNone(result)
        run.assert_called_once()

    def test_multiple_valid_exact_title_videos_are_ambiguous(self):
        payload = {"entries": [
            {"id": "abc123", "title": "Episode One"},
            {"id": "def456", "title": "Episode One"},
        ]}
        metadata_a = {**self.metadata, "id": "abc123",
                      "webpage_url": "https://www.youtube.com/watch?v=abc123"}
        metadata_b = {**self.metadata, "id": "def456",
                      "webpage_url": "https://www.youtube.com/watch?v=def456"}
        built = {
            "source": {"type": "YouTube description chapters", "url": ""},
            "chapters": [{"start": 0, "title": "Opening"},
                         {"start": 120, "title": "Topic"}],
        }
        with patch.object(search.shutil, "which", return_value="/usr/bin/yt-dlp"), \
             patch.object(search.subprocess, "run", side_effect=[
                 self.completed(payload), self.completed(metadata_a), self.completed(metadata_b),
             ]), patch.object(search.youtube_chapter_discovery, "build_payload",
                              side_effect=[built, built]):
            with self.assertRaisesRegex(RuntimeError, "ambiguous YouTube search"):
                search.discover(self.row)


if __name__ == "__main__":
    unittest.main()
