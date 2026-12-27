"""Offline tests for publisher transcript formats."""
import json
import unittest

import podcast_transcripts as transcripts


class PublisherTranscriptTests(unittest.TestCase):
    def test_timestamp_formats(self):
        self.assertEqual(transcripts.parse_timestamp("00:01:02,250"), 62.25)
        self.assertEqual(transcripts.parse_timestamp("01:02:03.5"), 3723.5)
        self.assertEqual(transcripts.parse_timestamp("0:09"), 9.0)
        for value in ("", "1:60", "00:00:60.000", "-1:00"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    transcripts.parse_timestamp(value)

    def test_srt_cues_preserve_times_and_speaker(self):
        body = """1
00:00:00,000 --> 00:00:02,760
<v Sarah>In today's episode,

2
00:00:02,760 --> 00:00:06,090
you will learn something useful.
"""
        result = transcripts.parse_transcript(
            body, "application/x-subrip", duration_seconds=10
        )
        self.assertEqual(result["format"], "SRT")
        self.assertEqual(result["segment_count"], 2)
        self.assertEqual(result["timecoded_segment_count"], 2)
        self.assertEqual(result["segments"][0]["speaker"], "Sarah")
        self.assertEqual(result["last_end_seconds"], 6.09)

    def test_webvtt_header_and_cue_settings(self):
        body = """WEBVTT

00:00:00.000 --> 00:00:05.000 align:start
<v John>Hello there.</v>

00:00:05.000 --> 00:00:10.000
Next topic.
"""
        result = transcripts.parse_transcript(body, "text/vtt", duration_seconds=11)
        self.assertEqual(result["segment_count"], 2)
        self.assertEqual(result["segments"][0]["speaker"], "John")
        self.assertEqual(result["last_end_seconds"], 10.0)

    def test_plain_text_mime_with_srt_payload_is_auto_detected(self):
        body = """1\n00:00:00,000 --> 00:00:02,000\nPublisher caption"""
        result = transcripts.parse_transcript(
            body, "text/plain", duration_seconds=5
        )
        self.assertEqual(result["format"], "SRT")
        self.assertEqual(result["timecoded_segment_count"], 1)
        self.assertEqual(result["last_end_seconds"], 2.0)

    def test_podcasting_json_segments(self):
        body = json.dumps({"version": "1.0.0", "segments": [
            {"speaker": "A", "startTime": 0.5, "endTime": 1.0, "body": "Hello"},
            {"speaker": "B", "startTime": 1.5, "endTime": 2.0, "body": "World"},
        ]})
        result = transcripts.parse_transcript(body, "application/json", duration_seconds=3)
        self.assertEqual(result["format"], "JSON")
        self.assertEqual(result["word_count"], 2)
        self.assertEqual(result["first_start_seconds"], 0.5)

    def test_html_transcript_time_cite_and_paragraph(self):
        body = """<cite>Kevin:</cite><time>0:00</time><p>First monologue.</p>
        <cite>Alban:</cite><time>0:09</time><p>Second monologue.</p>"""
        result = transcripts.parse_transcript(body, "text/html", duration_seconds=20)
        self.assertEqual(result["format"], "HTML")
        self.assertEqual(result["timecoded_segment_count"], 2)
        self.assertEqual(result["segment_count"], 2)
        self.assertEqual(result["segments"][1]["speaker"], "Alban")
        self.assertEqual(result["segments"][1]["start_seconds"], 9.0)

    def test_html_without_timecodes_is_text_only_not_fabricated(self):
        result = transcripts.parse_transcript(
            "<p>Only a transcript, with no time markers.</p>", "text/html"
        )
        self.assertEqual(result["segment_count"], 1)
        self.assertEqual(result["timecoded_segment_count"], 0)
        self.assertIsNone(result["last_end_seconds"])

    def test_plain_text_timestamp_lines(self):
        result = transcripts.parse_transcript(
            "00:00 Intro\n05:30 Second topic", "text/plain", duration_seconds=400
        )
        self.assertEqual(result["segment_count"], 2)
        self.assertEqual(result["segments"][1]["start_seconds"], 330.0)

    def test_duration_and_order_guards(self):
        bad = "1\n00:00:00,000 --> 00:00:05,000\nToo long"
        with self.assertRaisesRegex(ValueError, "duration"):
            transcripts.parse_transcript(bad, "application/x-subrip", duration_seconds=4)
        reverse = """1
00:00:05,000 --> 00:00:06,000
Late

2
00:00:03,000 --> 00:00:04,000
Early"""
        with self.assertRaisesRegex(ValueError, "chronological"):
            transcripts.parse_transcript(reverse, "application/x-subrip", duration_seconds=10)

    def test_transcript_size_limit(self):
        with self.assertRaisesRegex(ValueError, "byte limit"):
            transcripts.parse_transcript(b"x" * (transcripts.MAX_TRANSCRIPT_BYTES + 1), "text/plain")


if __name__ == "__main__":
    unittest.main()
