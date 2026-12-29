import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import reviewed_chapter_artifacts


class ReviewedChapterArtifactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "episode.mp3"
        self.source.write_bytes(b"source audio")
        self.source_hash = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.transcript = self.root / "transcript.json"
        transcript_segments = [
            {"start_seconds": 0, "end_seconds": 10, "text": "opening", "timecode_available": True},
            {"start_seconds": 120, "end_seconds": 130, "text": "topic two", "timecode_available": True},
            {"start_seconds": 240, "end_seconds": 250, "text": "topic three", "timecode_available": True},
            {"start_seconds": 360, "end_seconds": 370, "text": "topic four", "timecode_available": True},
        ]
        transcript_text_hash = hashlib.sha256(
            "\n".join(item["text"] for item in transcript_segments).encode()
        ).hexdigest()
        self.transcript_payload = {
            "text_sha256": transcript_text_hash,
            "segments": transcript_segments,
        }
        self.transcript.write_text(json.dumps(self.transcript_payload))
        self.manifest = self.root / "manifest.json"
        self.manifest.write_text(json.dumps({
            "audio_sha256": self.source_hash,
            "source_path": str(self.source.resolve()),
            "duration_seconds": 480.0,
            "segment_count": len(transcript_segments),
            "timecoded_segment_count": len(transcript_segments),
            "first_start_seconds": 0.0,
            "last_end_seconds": 370.0,
            "transcript_text_sha256": self.transcript_payload["text_sha256"],
            "transcript_json_sha256": hashlib.sha256(
                self.transcript.read_bytes()
            ).hexdigest(),
            "source_stable_during_run": True,
        }))
        self.review = self.root / "review.json"
        self.payload = {
            "schema_version": 1,
            "status": "APPROVED",
            "reviewer": "Human Reviewer",
            "reviewed_at": "2026-12-29T18:00:00Z",
            "source_audio_path": str(self.source.resolve()),
            "source_audio_sha256": self.source_hash,
            "duration_ms": 480_000,
            "transcript_path": str(self.transcript),
            "transcript_manifest_path": str(self.manifest),
            "transcript_text_sha256": self.transcript_payload["text_sha256"],
            "chapters": [
                {"start_ms": 0, "title": "Opening*"},
                {"start_ms": 120_000, "title": "Topic Two*"},
                {"start_ms": 240_000, "title": "Topic Three*"},
                {"start_ms": 360_000, "title": "Topic Four*"},
            ],
            "boundary_checks": [
                {"start_ms": at, "audio_confirmed": True,
                 "transcript_confirmed": True, "reviewer_note": "Listened and confirmed."}
                for at in (120_000, 240_000, 360_000)
            ],
        }
        self.review.write_text(json.dumps(self.payload))

    def tearDown(self):
        self.temp.cleanup()

    def validate(self):
        return reviewed_chapter_artifacts.load_approved_review(
            self.review, source_path=self.source,
            source_sha256=self.source_hash, duration_ms=480_000,
        )

    def test_approved_review_returns_complete_source_bound_timeline(self):
        result = self.validate()
        self.assertEqual(result["status"], "VALIDATED_HUMAN_REVIEW")
        self.assertEqual(result["artifact_provenance"], "user_verified_transcript_alignment")
        self.assertEqual(result["chapter_count"], 4)
        self.assertEqual(result["chapters"][0], (0, 120_000, "Opening*"))
        self.assertEqual(result["chapters"][-1], (360_000, 480_000, "Topic Four*"))
        self.assertEqual(len(result["review_artifact_sha256"]), 64)

    def test_unapproved_candidate_cannot_pass(self):
        self.payload["status"] = "REVIEW_REQUIRED"
        self.review.write_text(json.dumps(self.payload))
        with self.assertRaisesRegex(ValueError, "not explicitly APPROVED"):
            self.validate()

    def test_source_hash_mismatch_rejected(self):
        self.payload["source_audio_sha256"] = "b" * 64
        self.review.write_text(json.dumps(self.payload))
        with self.assertRaisesRegex(ValueError, "different source audio hash"):
            self.validate()

    def test_missing_audio_boundary_attestation_rejected(self):
        self.payload["boundary_checks"][1]["audio_confirmed"] = False
        self.review.write_text(json.dumps(self.payload))
        with self.assertRaisesRegex(ValueError, "was not confirmed"):
            self.validate()

    def test_transcript_boundary_must_be_near_reviewed_audio_boundary(self):
        self.transcript_payload["segments"] = [
            {"start_seconds": 0, "end_seconds": 10, "text": "only opening", "timecode_available": True}
        ]
        self.transcript_payload["text_sha256"] = hashlib.sha256(
            "only opening".encode()
        ).hexdigest()
        self.manifest_payload = json.loads(self.manifest.read_text())
        self.manifest_payload["transcript_text_sha256"] = (
            self.transcript_payload["text_sha256"]
        )
        self.manifest_payload["segment_count"] = len(
            self.transcript_payload["segments"]
        )
        self.manifest_payload["timecoded_segment_count"] = 1
        self.manifest_payload["first_start_seconds"] = 0.0
        self.manifest_payload["last_end_seconds"] = 10.0
        self.manifest_payload["transcript_json_sha256"] = hashlib.sha256(
            json.dumps(self.transcript_payload).encode()
        ).hexdigest()
        self.review_payload = json.loads(self.review.read_text())
        self.review_payload["transcript_text_sha256"] = (
            self.transcript_payload["text_sha256"]
        )
        self.manifest.write_text(json.dumps(self.manifest_payload))
        self.review.write_text(json.dumps(self.review_payload))
        self.transcript.write_text(json.dumps(self.transcript_payload))
        with self.assertRaisesRegex(ValueError, "no transcript evidence"):
            self.validate()

    def test_duplicate_or_missing_boundary_checks_rejected(self):
        self.payload["boundary_checks"].pop()
        self.review.write_text(json.dumps(self.payload))
        with self.assertRaisesRegex(ValueError, "individual review"):
            self.validate()

    def test_duration_mismatch_rejected(self):
        with self.assertRaisesRegex(ValueError, "duration does not match"):
            reviewed_chapter_artifacts.load_approved_review(
                self.review, source_path=self.source,
                source_sha256=self.source_hash, duration_ms=481_000,
            )


if __name__ == "__main__":
    unittest.main()
