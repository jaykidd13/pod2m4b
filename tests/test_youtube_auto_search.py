import unittest
from unittest.mock import patch

import youtube_auto_search as auto

ROW = {"show": "Sample Show", "episode_title": "Big Episode",
       "duration_seconds": 600, "publication_date": "2026-12-01"}


def video(video_id="abc123", **changes):
    info = {"id": video_id, "title": "Big Episode | Sample Show", "channel": "Sample Show",
            "duration": 610, "upload_date": "20261201",
            "description": "0:00 Opening\n2:00 Next",
            "webpage_url": f"https://www.youtube.com/watch?v={video_id}"}
    info.update(changes)
    return info


def fake(*videos):
    by_url = {v["webpage_url"]: v for v in videos}

    def fetch(executable, target, timeout, flat=False):
        if flat:
            return {"entries": [{"id": v["id"], "title": v["title"]} for v in videos]}
        return by_url[target]
    return fetch


class AutoSearchTests(unittest.TestCase):
    def search(self, *videos):
        with patch.object(auto, "fetch", fake(*videos)):
            return auto.search(ROW, "yt-dlp")

    def test_accepts_official_video(self):
        result = self.search(video())
        self.assertEqual(result["episode_title"], "Big Episode")
        self.assertEqual([c["start_seconds"] for c in result["chapters"]], [0, 120])

    def test_rejects_other_channel_title_and_date(self):
        self.assertIsNone(self.search(video(channel="Fan Clips")))
        self.assertIsNone(self.search(video(title="Big Episode 2")))
        self.assertIsNone(self.search(video(upload_date="20261101")))

    def test_duration_mismatch_and_two_matches_raise(self):
        with self.assertRaisesRegex(ValueError, "rejected"):
            self.search(video(duration=900))
        with self.assertRaisesRegex(ValueError, "more than one"):
            self.search(video(), video("def456"))

    def test_enrich_only_touches_unresolved_and_keeps_review_status(self):
        report = {"episodes": [{"show": "Sample Show", "episode_title": "Big Episode",
                                "status": "NEEDS_REVIEW", "errors": []}]}
        with patch.object(auto, "fetch", fake()):
            out = auto.enrich(report, [ROW], "yt-dlp")
        self.assertEqual(out["episodes"][0]["status"], "NEEDS_REVIEW")
        self.assertEqual(out["episodes"][0]["attempted_sources"], ["youtube_search"])
        with patch.object(auto, "fetch", fake(video())):
            out = auto.enrich(report, [ROW], "yt-dlp")
        self.assertEqual(out["counts"], {"CHAPTERS_FOUND": 1})


if __name__ == "__main__":
    unittest.main()
