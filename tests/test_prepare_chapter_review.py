import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import prepare_chapter_review


class PrepareChapterReviewTests(unittest.TestCase):
    def test_template_is_review_required_and_cannot_authorize_conversion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "episode.mp3"
            source.write_bytes(b"audio")
            source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
            segments = [
                {"start_seconds": 0, "end_seconds": 20, "text": "opening"},
                {"start_seconds": 120, "end_seconds": 140, "text": "second"},
                {"start_seconds": 240, "end_seconds": 260, "text": "third"},
                {"start_seconds": 360, "end_seconds": 380, "text": "fourth"},
            ]
            text_hash = hashlib.sha256(
                "\n".join(item["text"] for item in segments).encode()
            ).hexdigest()
            transcript = root / "transcript.json"
            transcript.write_text(json.dumps({
                "text_sha256": text_hash, "segments": segments,
            }))
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({
                "audio_sha256": source_hash,
                "source_path": str(source.resolve()),
                "duration_seconds": 480,
                "source_stable_during_run": True,
                "transcript_text_sha256": text_hash,
                "transcript_json_sha256": hashlib.sha256(
                    transcript.read_bytes()
                ).hexdigest(),
            }))
            candidate = root / "chapter_candidates.json"
            candidate.write_text(json.dumps({
                "status": "CANDIDATES_READY",
                "review_required": True,
                "conversion_eligible": False,
                "alignment_status": "UNVERIFIED",
                "source_audio_path": str(source),
                "source_audio_sha256": source_hash,
                "transcript_sha256": text_hash,
                "duration_seconds": 480,
                "chapters": [
                    {"start_seconds": 0, "title": "Opening*"},
                    {"start_seconds": 120, "title": "Second*"},
                    {"start_seconds": 240, "title": "Third*"},
                    {"start_seconds": 360, "title": "Fourth*"},
                ],
            }))
            output = root / "chapter_review.json"
            prepare_chapter_review.create_template(candidate, output)
            review = json.loads(output.read_text())
            self.assertEqual(review["status"], "REVIEW_REQUIRED")
            self.assertEqual(review["reviewer"], "")
            self.assertTrue(all(
                item["audio_confirmed"] is False
                and item["transcript_confirmed"] is False
                for item in review["boundary_checks"]
            ))
            self.assertEqual(review["transcript_path"], str(transcript.resolve()))

    def test_template_refuses_unverified_source_identity_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "episode.mp3"
            source.write_bytes(b"audio")
            transcript = root / "transcript.json"
            transcript.write_text(json.dumps({"text_sha256": "a" * 64, "segments": []}))
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({
                "audio_sha256": "b" * 64,
                "source_path": str(source.resolve()),
                "duration_seconds": 500,
                "source_stable_during_run": True,
                "transcript_text_sha256": "a" * 64,
                "transcript_json_sha256": hashlib.sha256(
                    transcript.read_bytes()
                ).hexdigest(),
            }))
            candidate = root / "chapter_candidates.json"
            candidate.write_text(json.dumps({
                "status": "CANDIDATES_READY",
                "review_required": True,
                "conversion_eligible": False,
                "alignment_status": "UNVERIFIED",
                "source_audio_path": str(source),
                "source_audio_sha256": "c" * 64,
                "transcript_sha256": "a" * 64,
                "duration_seconds": 500,
                "chapters": [
                    {"start_seconds": i * 120, "title": f"Topic {i}*"}
                    for i in range(4)
                ],
            }))
            with self.assertRaisesRegex(ValueError, "source hashes differ"):
                prepare_chapter_review.create_template(candidate, root / "review.json")


if __name__ == "__main__":
    unittest.main()
