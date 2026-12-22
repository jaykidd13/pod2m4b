import unittest
from recovery_runner import candidate_matches, chapter_details, duration_compatible, norm, parse_date, reconcile

def row(show="Show", title="Episode 1", duration=600, path="/x"):
    return {"show":show,"title":title,"identity":norm(title),"duration_seconds":duration,"path":path,"chapters":0,"chapter_details":[],"size_bytes":100,"publication_date":"2026-12-21","date_evidence":"embedded:date=2026-12-21"}

class RecoveryRunnerTests(unittest.TestCase):
    def test_exact_unique_match(self):
        s=row(); self.assertEqual(len(candidate_matches(s,[row(path="/out/a.m4b")])),1)
    def test_ambiguous_duplicate_is_not_unique(self):
        s=row(); self.assertEqual(len(candidate_matches(s,[row(path="/out/a.m4b"),row(path="/out/b.m4b")])),2)
    def test_filename_or_similar_title_not_match(self):
        self.assertEqual(candidate_matches(row(title="Episode 1"),[row(title="Episode 10")]),[])
    def test_cross_show_not_match(self):
        self.assertEqual(candidate_matches(row(),[row(show="Other")]),[])
    def test_duration_mismatch_not_match(self):
        self.assertEqual(candidate_matches(row(duration=600),[row(duration=700)]),[])
    def test_duration_tolerance(self):
        self.assertTrue(duration_compatible(row(duration=600),row(duration=603)))
        self.assertFalse(duration_compatible(row(duration=600),row(duration=610)))
    def test_missing_and_invalid_date(self):
        self.assertEqual(parse_date({}),("", ""))
        self.assertEqual(parse_date({"date":"2026-02-30"}),("", ""))\n        self.assertEqual(parse_date({"date":"2026-12"}),("", ""))
    def test_valid_date_evidence(self):
        self.assertEqual(parse_date({"date":"2026-12-21"}),("2026-12-21","embedded_metadata:date=2026-12-21"))

    def test_one_output_cannot_be_assigned_to_duplicate_sources(self):
        sources = [row(path="/src/a.mp3"), row(path="/src/b.mp3")]
        outputs = [row(path="/out/episode.m4b")]
        rows, orphans = reconcile(sources, outputs)
        self.assertEqual([item["matching_confidence"] for item in rows], [
            "OUTPUT_CANDIDATE_SHARED_BY_MULTIPLE_SOURCES",
            "OUTPUT_CANDIDATE_SHARED_BY_MULTIPLE_SOURCES",
        ])
        self.assertTrue(all(item["disposition"] == "REVIEW" for item in rows))
        self.assertTrue(all(not item["output_path"] for item in rows))
        self.assertEqual(len(orphans), 1)

    def test_distinct_outputs_match_distinct_sources(self):
        sources = [row(title="Episode 1", path="/src/a.mp3"),
                   row(title="Episode 2", path="/src/b.mp3")]
        outputs = [row(title="Episode 1", path="/out/a.m4b"),
                   row(title="Episode 2", path="/out/b.m4b")]
        rows, orphans = reconcile(sources, outputs)
        self.assertEqual([item["matching_confidence"] for item in rows], ["HIGH", "HIGH"])
        self.assertEqual(len(orphans), 0)

    def test_chapter_details_preserve_timeline_and_titles(self):
        info = {"chapters": [
            {"start_time": "0.000", "end_time": "12.500", "tags": {"title": "Episode opening"}},
            {"start_time": "12.500", "end_time": "30.000", "tags": {"title": "Segment 1"}},
        ]}
        self.assertEqual(chapter_details(info), [
            {"start_seconds": 0.0, "end_seconds": 12.5, "title": "Episode opening"},
            {"start_seconds": 12.5, "end_seconds": 30.0, "title": "Segment 1"},
        ])

    def test_chapter_details_skip_invalid_times(self):
        self.assertEqual(chapter_details({"chapters": [{"start_time": "bad", "end_time": "3"}]}), [])

if __name__ == "__main__":
    unittest.main()
