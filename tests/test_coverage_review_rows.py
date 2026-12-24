import unittest

import chapter_batch_coverage as batch


def row(timestamps, status="NEEDS_REVIEW"):
    return {"show": "Sample", "title": "Ep", "duration_seconds": 600,
            "status": status, "chapter_timestamps": timestamps, "issues": []}


def output(chapters):
    return {"title": "Ep", "show": "Sample", "duration_seconds": 600,
            "chapter_count": chapters}


class ReviewRowTests(unittest.TestCase):
    def status(self, episode, outputs=()):
        return batch.classify(episode, list(outputs), 5)["status"]

    def test_review_row_without_chapters_is_searched(self):
        result = batch.classify(row(0), [], 5)
        self.assertEqual(result["status"], "NEEDS_PUBLIC_DISCOVERY")
        self.assertEqual(result["audit_status"], "NEEDS_REVIEW")

    def test_unchaptered_existing_output_is_searched(self):
        self.assertEqual(self.status(row(0), [output(1)]), "NEEDS_PUBLIC_DISCOVERY")

    def test_review_row_with_issues_remains_for_review(self):
        episode = row(0)
        episode["issues"] = ["publication date is unverified"]
        self.assertEqual(self.status(episode), "NEEDS_REVIEW")

    def test_protected_cases_are_unchanged(self):
        self.assertEqual(self.status(row(3)), "NEEDS_REVIEW")
        self.assertEqual(self.status(row(0), [output(5)]), "ALREADY_CHAPTERED")
        self.assertEqual(self.status(row(0), [output(0), output(0)]), "NEEDS_REVIEW")


if __name__ == "__main__":
    unittest.main()
