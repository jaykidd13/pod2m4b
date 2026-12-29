import importlib.machinery
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader("pod2m4b_chapter_gate", str(ROOT / "pod2m4b"))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


class ChapterReviewGateTests(unittest.TestCase):
    def test_any_episode_without_timestamp_artifact_requires_review(self):
        for duration in (10_000, 600_000, 1_800_000, 3_600_000):
            chapters = [(0, duration, "Episode")]
            self.assertTrue(
                pod2m4b._pod2m4b_chapter_review_required(chapters, 0, duration)
            )

    def test_ten_unattested_chapters_do_not_bypass_the_gate(self):
        chapters = [(i * 360_000, (i + 1) * 360_000, f"Topic {i}")
                    for i in range(10)]
        self.assertTrue(
            pod2m4b._pod2m4b_chapter_review_required(chapters, 0, 3_600_000)
        )

    def test_source_timestamp_artifact_satisfies_review_presence_check(self):
        chapters = [(0, 900_000, "Part 1"), (900_000, 1_800_000, "Part 2")]
        self.assertFalse(
            pod2m4b._pod2m4b_chapter_review_required(chapters, 1, 1_800_000)
        )


if __name__ == "__main__":
    unittest.main()
