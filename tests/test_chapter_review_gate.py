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
    def test_one_chapter_without_publisher_timestamps_requires_review(self):
        self.assertTrue(pod2m4b._pod2m4b_chapter_review_required([(0, 1800000, "Episode")], 0))

    def test_two_or_three_chapters_without_publisher_timestamps_require_review(self):
        chapters = [(0, 600000, "A"), (600000, 1200000, "B"), (1200000, 1800000, "C")]
        self.assertTrue(pod2m4b._pod2m4b_chapter_review_required(chapters, 0))

    def test_four_or_more_chapters_without_publisher_timestamps_are_not_blocked(self):
        chapters = [(i * 450000, (i + 1) * 450000, f"Topic {i}") for i in range(4)]
        self.assertFalse(pod2m4b._pod2m4b_chapter_review_required(chapters, 0))

    def test_publisher_timestamped_chapters_remain_authoritative(self):
        self.assertFalse(pod2m4b._pod2m4b_chapter_review_required([(0, 900000, "Part 1"), (900000, 1800000, "Part 2")], 1))

    def test_empty_chapter_list_without_publisher_timestamps_requires_review(self):
        self.assertTrue(pod2m4b._pod2m4b_chapter_review_required([], 0))


if __name__ == "__main__":
    unittest.main()
