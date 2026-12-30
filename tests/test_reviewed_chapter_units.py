import importlib.machinery
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load():
    loader = importlib.machinery.SourceFileLoader("pod2m4b_units", str(ROOT / "pod2m4b"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


class ReviewedChapterUnitTests(unittest.TestCase):
    """Reviewed chapter starts are milliseconds and must stay milliseconds."""

    def test_show_build_path_keeps_integer_milliseconds(self):
        pod = load()
        starts = [0, 150000, 300000, 450000]
        review = {
            "status": "VALIDATED_HUMAN_REVIEW", "chapter_count": 4,
            "review_artifact_sha256": "a" * 64, "transcript_text_sha256": "b" * 64,
            "reviewer": "Listener", "reviewed_at": "2026-12-30T00:00:00+00:00",
            "chapters": [(s, s + 150000, f"T{i}*") for i, s in enumerate(starts)],
        }
        episode = {"show": "S", "title": "E", "duration_ms": 600000, "notes": "",
                   "path": Path("episode.mp3"), "info": {}}
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(pod, "_pod2m4b_load_reviewed_chapters", return_value=review), \
                patch.object(pod, "_pod2m4b_recovery_override", return_value=None):
            _, chapters, _, _, count = pod._pod2m4b_episode_meta(
                episode, [], Path(temp) / "none.ffmeta")
        self.assertEqual(count, 4)
        self.assertEqual([c[0] for c in chapters], starts)
        result = pod._pod2m4b_validate_chapter_artifact(
            chapters, count, 600000, "c" * 64, "user_verified_transcript_alignment",
            review_evidence=review)
        self.assertEqual([c["start_ms"] for c in result["chapters"]], starts)

    def test_no_path_converts_reviewed_starts_to_seconds(self):
        self.assertNotIn("start_ms / 1000.0", (ROOT / "pod2m4b").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
