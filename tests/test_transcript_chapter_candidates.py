import hashlib
import unittest

from podcast_transcripts import parse_transcript
from transcript_chapter_candidates import generate_candidates


def fixture_transcript(duration=1800, themes=5):
    labels = [
        ("quarterback", "touchdown", "football", "passing", "defense"),
        ("restaurant", "sandwich", "burger", "menu", "cooking"),
        ("movie", "actor", "director", "cinema", "scene"),
        ("election", "senator", "campaign", "voters", "policy"),
        ("music", "guitar", "album", "concert", "singer"),
        ("science", "planet", "research", "laboratory", "discovery"),
        ("travel", "airport", "hotel", "vacation", "flight"),
        ("history", "warrior", "kingdom", "battle", "empire"),
        ("technology", "computer", "software", "network", "device"),
        ("finance", "market", "stocks", "company", "revenue"),
    ]
    segments = []
    count = 50
    span = duration / count
    for index in range(count):
        theme = min(themes - 1, index * themes // count)
        words = labels[theme]
        segments.append({
            "start_seconds": index * span,
            "end_seconds": (index + 1) * span,
            "text": " ".join(words * 5),
            "speaker": "",
            "timecode_available": True,
        })
    text = "\n".join(row["text"] for row in segments)
    digest = hashlib.sha256(text.encode()).hexdigest()
    return {"segments": segments, "text_sha256": digest}


def evidence(transcript):
    return {
        "status": "VERIFIED",
        "audio_sha256": "a" * 64,
        "transcript_sha256": transcript["text_sha256"],
        "method": "manual cue-to-audio alignment review",
        "max_alignment_error_seconds": 1.0,
    }


class TranscriptChapterCandidatesTests(unittest.TestCase):
    def test_generates_five_reviewable_chapters_for_thirty_minutes(self):
        transcript = fixture_transcript()
        result = generate_candidates(transcript, 1800, evidence(transcript))
        self.assertEqual(result["status"], "CANDIDATES_READY")
        self.assertEqual(result["chapter_count"], 5)
        self.assertEqual(result["chapters"][0]["start_seconds"], 0.0)
        self.assertTrue(all(item["title"].endswith("*") for item in result["chapters"]))
        self.assertTrue(result["review_required"])

    def test_sixty_minute_episode_aims_for_ten_without_padding(self):
        transcript = fixture_transcript(duration=3600, themes=5)
        result = generate_candidates(transcript, 3600, evidence(transcript))
        self.assertEqual(result["target_chapters"], 10)
        self.assertLess(result["chapter_count"], 10)
        self.assertEqual(result["status"], "REVIEW_REQUIRED")
        self.assertTrue(result["review_required"])

    def test_titles_use_contiguous_distinctive_transcript_phrases(self):
        rows = [
            {"start": 0.0, "end": 60.0,
             "text": "Mike Tyson documentary boxing history Mike Tyson documentary boxing history"},
            {"start": 60.0, "end": 120.0,
             "text": "Mike Tyson documentary boxing history Mike Tyson documentary boxing history"},
        ]
        title = __import__("transcript_chapter_candidates")._chapter_title(
            rows, 0.0, 120.0, {"mike": 2.0, "tyson": 2.0, "documentary": 2.0,
                               "boxing": 1.0, "history": 1.0},
            opening=True,
        )
        self.assertIn("Mike Tyson Documentary", title)
        self.assertTrue(title.endswith("*"))


    def test_unverified_local_asr_candidates_are_source_bound_but_never_publishable(self):
        transcript = fixture_transcript()
        result = __import__("transcript_chapter_candidates").generate_review_candidates(
            transcript, 1800, "a" * 64
        )
        self.assertEqual(result["status"], "CANDIDATES_READY")
        self.assertEqual(result["alignment_status"], "UNVERIFIED")
        self.assertFalse(result["conversion_eligible"])
        self.assertTrue(result["review_required"])
        self.assertEqual(result["source_audio_sha256"], "a" * 64)
        self.assertTrue(all(item["title"].endswith("*") for item in result["chapters"]))

    def test_review_candidate_path_rejects_invalid_source_hash(self):
        transcript = fixture_transcript()
        with self.assertRaisesRegex(ValueError, "exact source audio SHA-256"):
            __import__("transcript_chapter_candidates").generate_review_candidates(
                transcript, 1800, "not-a-hash"
            )

    def test_rejects_unverified_alignment(self):
        transcript = fixture_transcript()
        proof = evidence(transcript)
        proof["status"] = "UNVERIFIED"
        with self.assertRaisesRegex(ValueError, "alignment is not verified"):
            generate_candidates(transcript, 1800, proof)

    def test_rejects_evidence_for_different_transcript(self):
        transcript = fixture_transcript()
        proof = evidence(transcript)
        proof["transcript_sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "does not identify"):
            generate_candidates(transcript, 1800, proof)

    def test_rejects_untimed_transcript(self):
        transcript = fixture_transcript()
        for row in transcript["segments"]:
            row["timecode_available"] = False
        with self.assertRaisesRegex(ValueError, "fewer than 12"):
            generate_candidates(transcript, 1800, evidence(transcript))

    def test_text_only_transcript_is_not_given_fake_timestamps(self):
        parsed = parse_transcript(
            "The hosts discuss football, then movies and music.",
            "text/plain",
            duration_seconds=1800,
        )
        with self.assertRaisesRegex(ValueError, "fewer than 12"):
            generate_candidates(parsed, 1800, evidence(parsed))

    def test_rejects_weak_topic_evidence_instead_of_padding(self):
        transcript = fixture_transcript(themes=1)
        result = generate_candidates(transcript, 1800, evidence(transcript))
        self.assertEqual(result["status"], "INSUFFICIENT_TOPIC_BOUNDARIES")
        self.assertEqual(result["chapters"], [])
        self.assertIn("no padding", result["reason"])

    def test_rejects_alignment_error_over_two_seconds(self):
        transcript = fixture_transcript()
        proof = evidence(transcript)
        proof["max_alignment_error_seconds"] = 2.01
        with self.assertRaisesRegex(ValueError, "2 seconds or less"):
            generate_candidates(transcript, 1800, proof)


if __name__ == "__main__":
    unittest.main()
