import unittest

from ffmpeg_progress import _progress_seconds, _timestamp_seconds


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
