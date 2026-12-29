"""Offline tests for public podcast transcript retrieval and matching."""
import json
import unittest
from unittest.mock import patch

import podcast_transcript_sources as sources


class RawResponse:
    def __init__(self, payload):
        self.payload = payload.encode("utf-8") if isinstance(payload, str) else payload
        self.headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, limit):
        return self.payload[:limit]


class Response:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")
        self.headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, limit):
        return self.payload[:limit]


def episode_row(title="Episode One", show="Sample Show", duration=600):
    return {"episode_title": title, "show": show, "duration_seconds": duration}


def search_payload(rows):
    return {"ok": True, "data": rows}


def detail_payload(**overrides):
    value = {
        "id": "transcript-1",
        "slug": "episode-one",
        "title": "Episode One",
        "podcast_title": "Sample Show",
        "duration": 600,
        "segments": [
            {"start": 0, "end": 12, "text": "Opening discussion.", "speaker": "Host"},
            {"start": 12, "end": 35, "text": "The main topic begins.", "speaker": "Guest"},
        ],
    }
    value.update(overrides)
    return {"ok": True, "data": {"transcription": value}}


class PublicTranscriptSourceTests(unittest.TestCase):
    def test_exact_show_episode_retrieves_timecoded_segments_without_auth(self):
        with patch.object(sources.urllib.request, "urlopen", side_effect=[
            Response(search_payload([{
                "id": "transcript-1", "slug": "episode-one",
                "title": "Episode One", "podcast_title": "Sample Show",
                "duration": 600,
            }])),
            Response(detail_payload()),
        ]) as request:
            result = sources.discover(episode_row())

        self.assertEqual(result["status"], "TRANSCRIPT_FOUND_REVIEW_REQUIRED")
        self.assertEqual(result["timecoded_segment_count"], 2)
        self.assertEqual(result["word_count"], 6)
        self.assertEqual(result["segments"][1]["start_seconds"], 12.0)
        self.assertEqual(result["source"]["match_method"],
                         "exact_normalized_show_title_and_episode_title_and_duration")
        self.assertFalse(result["chapter_artifact_created"])
        self.assertFalse(result["sidecar_written"])
        self.assertFalse(result["media_modified"])
        self.assertEqual(request.call_count, 2)
        self.assertFalse(any(key.casefold() == "authorization" for key, _value in request.call_args_list[0].args[0].header_items()))

    def test_same_title_from_wrong_show_is_not_retrieved(self):
        with patch.object(sources.urllib.request, "urlopen", return_value=Response(
            search_payload([{
                "id": "wrong", "title": "Episode One",
                "podcast_title": "Different Show", "duration": 600,
            }])
        )) as request:
            result = sources.discover(episode_row())
        self.assertIsNone(result)
        request.assert_called_once()

    def test_duration_mismatch_is_not_retrieved(self):
        with patch.object(sources.urllib.request, "urlopen", return_value=Response(
            search_payload([{
                "id": "wrong-duration", "title": "Episode One",
                "podcast_title": "Sample Show", "duration": 720,
            }])
        )) as request:
            result = sources.discover(episode_row())
        self.assertIsNone(result)
        request.assert_called_once()

    def test_exact_rss_enclosure_matches_when_public_record_omits_show_name(self):
        enclosure = "https://cdn.example.test/episode-one.mp3"
        with patch.object(sources.urllib.request, "urlopen", return_value=Response(
            search_payload([{
                "id": "transcript-1", "slug": "episode-one",
                "title": "Episode One", "duration": 600,
                "audio_url": enclosure,
            }])
        )):
            candidate = sources.search_candidate(
                episode_row(), rss_enclosure_url=enclosure
            )
        self.assertIsNotNone(candidate)
        self.assertTrue(candidate["audio_identity_matched"])
        self.assertEqual(candidate["match_method"],
                         "exact_episode_title_and_publisher_rss_enclosure")

    def test_rss_enclosure_mismatch_rejects_same_title_without_show_identity(self):
        with patch.object(sources.urllib.request, "urlopen", return_value=Response(
            search_payload([{
                "id": "wrong-audio", "title": "Episode One", "duration": 600,
                "audio_url": "https://cdn.example.test/different.mp3",
            }])
        )):
            candidate = sources.search_candidate(
                episode_row(),
                rss_enclosure_url="https://cdn.example.test/episode-one.mp3",
            )
        self.assertIsNone(candidate)

    def test_feed_url_can_supply_exact_rss_enclosure_identity(self):
        feed = b"""<rss><channel><title>Sample Show</title>
          <item><title>Episode One</title>
            <enclosure url="https://cdn.example.test/episode-one.mp3"/>
          </item>
        </channel></rss>"""
        with patch.object(sources.urllib.request, "urlopen", side_effect=[
            Response(search_payload([{
                "id": "transcript-1", "title": "Episode One", "duration": 600,
                "audio_url": "https://cdn.example.test/episode-one.mp3",
            }])),
            RawResponse(feed),
        ]):
            candidate = sources.search_candidate(
                episode_row(), feed_url="https://example.test/feed.xml"
            )
        self.assertIsNotNone(candidate)
        self.assertTrue(candidate["audio_identity_matched"])

    def test_duplicate_exact_show_and_title_matches_are_ambiguous(self):
        rows = [
            {"id": "one", "title": "Episode One", "podcast_title": "Sample Show", "duration": 600},
            {"id": "two", "title": "Episode One", "podcast_title": "Sample Show", "duration": 600},
        ]
        with patch.object(sources.urllib.request, "urlopen",
                          return_value=Response(search_payload(rows))):
            with self.assertRaisesRegex(sources.PublicTranscriptError, "ambiguous"):
                sources.discover(episode_row())

    def test_text_only_transcript_is_retrieved_without_inventing_timestamps(self):
        detail = detail_payload()
        detail["data"]["transcription"].pop("segments")
        detail["data"]["transcription"]["transcript"] = "An un-timestamped transcript with useful words."
        with patch.object(sources.urllib.request, "urlopen", side_effect=[
            Response(search_payload([{
                "id": "transcript-1", "title": "Episode One",
                "podcast_title": "Sample Show", "duration": 600,
            }])),
            Response(detail),
        ]):
            result = sources.discover(episode_row())
        self.assertEqual(result["timecoded_segment_count"], 0)
        self.assertEqual(result["segments"][0]["timecode_available"], False)
        self.assertIn("un-timestamped transcript", result["transcript_text"])

    def test_missing_show_identity_is_not_guessed_from_episode_title(self):
        with patch.object(sources.urllib.request, "urlopen", return_value=Response(
            search_payload([{"id": "unknown", "title": "Episode One", "duration": 600}])
        )):
            self.assertIsNone(sources.discover(episode_row()))

    def test_api_error_is_reported_as_a_source_error(self):
        with patch.object(sources.urllib.request, "urlopen", return_value=Response({
            "ok": False, "error": {"type": "rate_limited", "message": "slow down"}
        })):
            with self.assertRaisesRegex(sources.PublicTranscriptError, "rate_limited"):
                sources.discover(episode_row())


if __name__ == "__main__":
    unittest.main()
