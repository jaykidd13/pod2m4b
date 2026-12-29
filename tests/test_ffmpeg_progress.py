import unittest

from ffmpeg_progress import _completion_summary, _progress_seconds, _timestamp_seconds


class FFmpegCompletionMetricTests(unittest.TestCase):
    def test_completion_summary_reports_real_time_and_speed(self):
        summary = _completion_summary(
            "Show / Episode", 100.0, 3600.0, success=True
        )
        self.assertEqual(
            summary,
            "FFMPEG_COMPLETE: Show / Episode | elapsed=100.0s "
            "| audio_duration=3600.0s | speed=36.00x",
        )

    def test_failure_summary_includes_return_code(self):
        summary = _completion_summary(
            "Show / Episode", 12.0, 0.0, success=False, return_code=1
        )
        self.assertIn("FFMPEG_FAILED: Show / Episode", summary)
        self.assertIn("return_code=1", summary)


class FFmpegProgressParsingTests(unittest.TestCase):
    def test_timestamp_seconds(self):
        self.assertEqual(_timestamp_seconds("01:02:03.500000"), 3723.5)

    def test_invalid_timestamp_is_ignored(self):
        self.assertIsNone(_timestamp_seconds("N/A"))

    def test_out_time_is_preferred(self):
        self.assertEqual(
            _progress_seconds({"out_time": "00:00:12.250000", "out_time_ms": "1"}),
            12.25,
        )

    def test_out_time_ms_uses_microseconds(self):
        self.assertEqual(_progress_seconds({"out_time_ms": "12500000"}), 12.5)

    def test_missing_progress_is_unknown(self):
        self.assertIsNone(_progress_seconds({}))


if __name__ == "__main__":
    unittest.main()
