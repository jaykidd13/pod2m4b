"""Strict validation for timestamped chapter artifacts used by conversion."""
import importlib.machinery
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader(
    "pod2m4b_artifact_gate_test", str(ROOT / "pod2m4b")
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


class ChapterArtifactValidationTests(unittest.TestCase):
    def setUp(self):
        self.duration_ms = 600_000
        self.chapters = [
            (0, 120_000, "Opening"),
            (120_000, 420_000, "Main topic"),
            (420_000, 600_000, "Closing"),
        ]
        self.source_sha256 = "a" * 64

    def validate(self, **overrides):
        values = {
            "chapters": self.chapters,
            "timestamp_source_count": 3,
            "duration_ms": self.duration_ms,
            "source_sha256": self.source_sha256,
        }
        values.update(overrides)
        return pod2m4b._pod2m4b_validate_chapter_artifact(**values)

    def test_valid_publisher_artifact_is_bound_to_source_and_full_duration(self):
        artifact = self.validate()
        self.assertEqual(artifact["status"], "VALIDATED")
        self.assertEqual(artifact["source_sha256"], self.source_sha256)
        self.assertEqual(artifact["duration_ms"], self.duration_ms)
        self.assertEqual(artifact["chapters"][-1]["end_ms"], self.duration_ms)
        self.assertEqual(len(artifact["artifact_sha256"]), 64)

    def test_rejects_missing_timestamp_provenance_even_with_many_chapters(self):
        ten = [
            (index * 60_000, (index + 1) * 60_000, f"Topic {index}*")
            for index in range(10)
        ]
        with self.assertRaisesRegex(ValueError, "no verified timestamped chapter evidence"):
            self.validate(chapters=ten, timestamp_source_count=0)

    def test_user_verified_alignment_requires_independent_review_evidence(self):
        with self.assertRaisesRegex(ValueError, "requires a validated human review artifact"):
            self.validate(
                artifact_provenance="user_verified_transcript_alignment"
            )

    def test_validated_human_review_evidence_is_included_in_artifact_identity(self):
        evidence = {
            "status": "VALIDATED_HUMAN_REVIEW",
            "review_artifact_sha256": "b" * 64,
            "transcript_text_sha256": "c" * 64,
            "reviewer": "Human reviewer",
            "reviewed_at": "2026-12-29T18:00:00Z",
        }
        artifact = self.validate(
            artifact_provenance="user_verified_transcript_alignment",
            review_evidence=evidence,
        )
        self.assertEqual(
            artifact["artifact_provenance"],
            "user_verified_transcript_alignment",
        )
        self.assertEqual(artifact["review_artifact_sha256"], "b" * 64)
        self.assertEqual(artifact["transcript_text_sha256"], "c" * 64)

    def test_unapproved_transcript_provenance_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "provenance is not approved"):
            self.validate(artifact_provenance="unreviewed_transcript")


    def test_user_verified_expect_better_override_is_source_bound_evidence(self):
        episode = {
            "show": "If Books Could Kill",
            "title": "Expecting Better",
            "duration_ms": 5_000_000,
            "notes": "",
            "tags": {},
            "info": {},
        }
        _meta, chapters, duration_ms, _notes, evidence_count = (
            pod2m4b._pod2m4b_episode_meta(
                episode, [], ROOT / "missing-sidecar.ffmeta"
            )
        )
        self.assertEqual(duration_ms, 5_000_000)
        self.assertEqual(evidence_count, 14)
        self.assertEqual(len(chapters), 14)
        self.assertEqual(
            episode["_chapter_artifact_provenance"],
            "user_verified_transcript_chapter_index",
        )
        self.assertTrue(chapters[0][2].endswith("*"))
        artifact = pod2m4b._pod2m4b_validate_chapter_artifact(
            chapters, evidence_count, duration_ms, self.source_sha256,
            episode["_chapter_artifact_provenance"],
        )
        self.assertEqual(artifact["status"], "VALIDATED")
        self.assertEqual(
            artifact["artifact_provenance"],
            "user_verified_transcript_chapter_index",
        )

    def test_batch_episode_meta_loads_approved_review_when_publisher_evidence_absent(self):
        episode = {
            "show": "Test Show",
            "title": "Test Episode",
            "duration_ms": 600_000,
            "notes": "",
            "tags": {},
            "info": {},
            "path": ROOT / "fixture-source.mp3",
        }
        evidence = {
            "status": "VALIDATED_HUMAN_REVIEW",
            "artifact_provenance": "user_verified_transcript_alignment",
            "review_artifact_sha256": "d" * 64,
            "transcript_text_sha256": "e" * 64,
            "reviewer": "Human reviewer",
            "reviewed_at": "2026-12-29T18:00:00Z",
            "chapter_count": 4,
            "chapters": [
                (0, 150_000, "Opening*"),
                (150_000, 300_000, "Topic Two*"),
                (300_000, 450_000, "Topic Three*"),
                (450_000, 600_000, "Closing*"),
            ],
        }
        with patch.object(
            pod2m4b, "_pod2m4b_load_reviewed_chapters", return_value=evidence
        ):
            _meta, chapters, _total, notes, count = pod2m4b._pod2m4b_episode_meta(
                episode, [], ROOT / "missing-reviewed-test.ffmeta"
            )
        self.assertEqual(count, 4)
        self.assertEqual(
            episode["_chapter_artifact_provenance"],
            "user_verified_transcript_alignment",
        )
        self.assertEqual(episode["_reviewed_chapter_evidence"], evidence)
        self.assertEqual(len(chapters), 4)
        self.assertIn("[HUMAN-REVIEWED TRANSCRIPT CHAPTERS]", notes)

    def test_unverified_public_transcript_override_is_not_applied(self):
        episode = {
            "show": "The Rewatchables",
            "title": "‘Scarface’ With Bill Simmons, Chris Ryan, Sean Fennessey, and Van Lathan",
            "duration_ms": 10_000_000,
            "notes": "",
            "tags": {},
            "info": {},
        }
        override = pod2m4b._pod2m4b_recovery_override(
            episode["show"], episode["title"], episode["duration_ms"] / 1000
        )
        self.assertEqual(
            override["source_type"], "public_timestamped_transcript_chapter_index"
        )
        _meta, chapters, _duration_ms, _notes, evidence_count = (
            pod2m4b._pod2m4b_episode_meta(
                episode, [], ROOT / "missing-sidecar.ffmeta"
            )
        )
        self.assertEqual(evidence_count, 0)
        self.assertEqual(
            episode["_chapter_artifact_provenance"], ""
        )
        self.assertEqual(len(chapters), 1)


    def test_rejects_invalid_source_hash(self):
        with self.assertRaisesRegex(ValueError, "source SHA-256"):
            self.validate(source_sha256="not-a-hash")

    def test_rejects_chapter_gap_or_overlap(self):
        bad = [(0, 120_000, "Opening"), (121_000, 420_000, "Main"), (420_000, 600_000, "End")]
        with self.assertRaisesRegex(ValueError, "gap, overlap"):
            self.validate(chapters=bad)

    def test_rejects_chapter_plan_that_does_not_cover_source_end(self):
        bad = [(0, 120_000, "Opening"), (120_000, 420_000, "Main"), (420_000, 599_000, "End")]
        with self.assertRaisesRegex(ValueError, "complete source duration"):
            self.validate(chapters=bad)

    def test_rejects_empty_titles_and_nonzero_first_start(self):
        with self.assertRaisesRegex(ValueError, "no title"):
            self.validate(chapters=[(0, 600_000, "   ")])
        with self.assertRaisesRegex(ValueError, "begin at 00:00"):
            self.validate(chapters=[(1, 600_000, "Opening")])

    def test_rejects_boolean_or_non_integer_timing(self):
        with self.assertRaisesRegex(ValueError, "non-integer timing"):
            self.validate(chapters=[(False, 600_000, "Opening")])


if __name__ == "__main__":
    unittest.main()
