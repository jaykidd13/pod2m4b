"""Regression tests for independent audio-stream endpoint validation."""
import importlib.machinery
import importlib.util
import unittest
from unittest.mock import patch

ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader(
    "pod2m4b_audio_endpoint_test", str(ROOT / "pod2m4b")
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


class AudioStreamEndpointValidationTests(unittest.TestCase):
    def test_duration_uses_positive_container_duration_first(self):
        info = {
            "format": {"duration": "3599.0"},
            "streams": [{"codec_type": "audio", "duration": "3600.0"}],
        }
        self.assertEqual(pod2m4b.duration_ms(info), 3_599_000)

    def test_duration_falls_back_when_container_duration_is_zero(self):
        info = {
            "format": {"duration": "0"},
            "streams": [{"codec_type": "audio", "duration": "3600.0"}],
        }
        self.assertEqual(pod2m4b.duration_ms(info), 3_600_000)

    def test_duration_falls_back_to_audio_duration_ts(self):
        info = {
            "format": {},
            "streams": [{
                "codec_type": "audio",
                "duration_ts": 158760000,
                "time_base": "1/44100",
            }],
        }
        self.assertEqual(pod2m4b.duration_ms(info), 3_600_000)

    def test_duration_fails_closed_when_no_positive_duration_exists(self):
        with self.assertRaisesRegex(ValueError, "positive container or audio-stream"):
            pod2m4b.duration_ms({"format": {"duration": "0"}, "streams": []})

    def test_zero_container_duration_cannot_exempt_long_episode_from_chapter_gate(self):
        info = {
            "format": {"duration": "0"},
            "streams": [{"codec_type": "audio", "duration": "3600.0"}],
        }
        resolved_duration = pod2m4b.duration_ms(info)
        self.assertEqual(resolved_duration, 3_600_000)
        self.assertTrue(
            pod2m4b._pod2m4b_chapter_review_required(
                [(0, resolved_duration, "Episode")], 0, resolved_duration
            )
        )

    def test_short_container_duration_conflicting_with_long_audio_fails_closed(self):
        info = {
            "format": {"duration": "90.0"},
            "streams": [{"codec_type": "audio", "duration": "3600.0"}],
        }
        with self.assertRaisesRegex(
            RuntimeError, "source audio stream endpoint mismatch"
        ):
            pod2m4b._pod2m4b_validate_source_audio_duration(
                info, pod2m4b.duration_ms(info)
            )

    def test_reads_audio_stream_duration(self):
        info = {"streams": [{"codec_type": "audio", "duration": "3600.0"}]}
        self.assertEqual(pod2m4b._pod2m4b_audio_stream_duration_ms(info), 3_600_000)

    def test_falls_back_to_duration_ts_and_time_base(self):
        info = {
            "streams": [{
                "codec_type": "audio",
                "duration_ts": 158760000,
                "time_base": "1/44100",
            }]
        }
        self.assertEqual(pod2m4b._pod2m4b_audio_stream_duration_ms(info), 3_600_000)

    def test_missing_stream_duration_is_reported_as_unavailable(self):
        info = {"streams": [{"codec_type": "audio", "duration": "N/A"}]}
        self.assertIsNone(pod2m4b._pod2m4b_audio_stream_duration_ms(info))

    def test_source_validation_accepts_matching_audio_endpoint(self):
        info = {"streams": [{"codec_type": "audio", "duration": "3600.0"}]}
        self.assertEqual(
            pod2m4b._pod2m4b_validate_source_audio_duration(info, 3_600_000),
            3_600_000,
        )

    def test_source_validation_rejects_audio_ending_75_seconds_early(self):
        info = {"streams": [{"codec_type": "audio", "duration": "3525.0"}]}
        with self.assertRaisesRegex(
            RuntimeError, "source audio stream endpoint mismatch"
        ):
            pod2m4b._pod2m4b_validate_source_audio_duration(info, 3_600_000)

    def test_rejects_container_whose_audio_stream_ends_75_seconds_early(self):
        info = {
            "format": {"duration": "3600.0"},
            "streams": [{
                "codec_type": "audio",
                "duration": "3525.0",
            }],
            "chapters": [],
        }
        with patch.object(pod2m4b, "probe", return_value=info), patch.object(
            pod2m4b, "_pod2m4b_validate_chapters"
        ), patch.object(pod2m4b.subprocess, "run") as decode:
            valid = pod2m4b._pod2m4b_existing_output_valid(
                "episode.m4b", [], 3_600_000
            )
        self.assertFalse(valid)
        decode.assert_not_called()


if __name__ == "__main__":
    unittest.main()
