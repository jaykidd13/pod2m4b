class ProductionChapterReviewGateTests(unittest.TestCase):
    def test_full_length_episode_with_one_chapter_and_no_publisher_timestamps_is_held(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "episode.mp3"
            source.write_bytes(b"source-fixture")
            duration_ms = 3_600_000
            one_chapter = [(0, duration_ms, "Episode")]
            args = SimpleNamespace(
                output=root / "outputs",
                dry_run=False,
                no_txt=True,
                rebuild_completed=False,
            )
            episode = {
                "path": source,
                "title": "One chapter long episode",
                "duration_ms": duration_ms,
                "publication_date": "2026-12-28",
                "publication_date_source": "test",
                "tags": {},
            }
            with patch.object(
                pod2m4b, "_pod2m4b_episode_meta",
                return_value=(";FFMETADATA1", one_chapter, duration_ms, "", 0),
            ), patch.object(
                pod2m4b.orphan_cleanup, "sha256_file", return_value="source-hash"
            ), patch.object(
                pod2m4b.completion_ledger, "get_record", return_value=None
            ), patch.object(
                pod2m4b.subprocess, "run"
            ) as ffmpeg:
                result = pod2m4b._pod2m4b_build_episode(
                    args, "Test Show", episode, root / "Podcast-Notes"
                )
            self.assertEqual(result, "review")
            ffmpeg.assert_not_called()
            self.assertFalse(list((root / "outputs").rglob("*.m4b")))
