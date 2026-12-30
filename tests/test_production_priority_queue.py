"""Production queue ordering follows listening priority and verified dates."""
import importlib.machinery
import importlib.util
import io
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys

ROOT = Path(__file__).resolve().parents[1]
LOADER = importlib.machinery.SourceFileLoader(
    "pod2m4b_priority_queue_test", str(ROOT / "pod2m4b")
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


class ProductionPriorityQueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = pod2m4b.listening_priority_planner.load_priority_config(
            ROOT / "listening_priority.json"
        )
        cls.now = 1_798_560_000.0

    def episode(self, show, title, date, download_age_days, timestamp_count):
        return {
            "show": show,
            "title": title,
            "publication_date": date,
            "duration_ms": 3_600_000,
            "download_mtime": self.now - download_age_days * 86400,
            "subchapters": [(0, "Opening")] * timestamp_count,
            "info": {},
            "path": Path("/fixture") / (title + ".mp3"),
        }

    def key(self, episode):
        return pod2m4b._pod2m4b_listening_priority_sort_key(
            episode, self.config, self.now
        )

    def test_four_tiers_precede_publication_date(self):
        rows = [
            self.episode("Other Show", "general recovery", "2026-12-29", 1, 0),
            self.episode("KSR", "priority recovery", "2026-12-01", 1, 0),
            self.episode("Other Show", "timestamped", "2026-12-20", 60, 2),
            self.episode("KSR", "priority recent timestamped", "2026-12-01", 1, 2),
        ]
        ordered = sorted(rows, key=self.key)
        self.assertEqual(
            [self.key(row)[0] for row in ordered], [1, 2, 3, 4]
        )
        self.assertEqual(
            [row["title"] for row in ordered],
            ["priority recent timestamped", "timestamped",
             "priority recovery", "general recovery"],
        )

    def test_cumulative_listening_priority_precedes_date_within_priority_tier(self):
        rows = [
            self.episode("Gary Parrish Show", "Gary Parrish newer", "2026-12-29", 1, 2),
            self.episode("KSR", "KSR older", "2026-12-01", 1, 2),
        ]
        self.assertEqual(
            [row["show"] for row in sorted(rows, key=self.key)],
            ["KSR", "Gary Parrish Show"],
        )

    def test_user_verified_transcript_override_counts_as_usable_evidence(self):
        episode = self.episode(
            "If Books Could Kill", "Expecting Better", "2026-12-20", 60, 0
        )
        episode["duration_ms"] = 5_000_000
        key = self.key(episode)
        self.assertEqual(key[0], 2)
        self.assertEqual(key[6], 14)
        self.assertEqual(
            key[7], "user_verified_transcript_chapter_index"
        )

    def test_approved_source_bound_sidecar_counts_as_usable_queue_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            sidecar = Path(directory) / "episode.ffmeta"
            sidecar.write_text(";FFMETADATA1\n", encoding="utf-8")
            episode = self.episode(
                "Other Show", "sidecar-only", "2026-12-20", 60, 0
            )
            episode["sidecar_path"] = sidecar
            parsed = [
                (0, 120_000, "Opening"),
                (120_000, 600_000, "Main topic"),
            ]
            with patch.object(
                pod2m4b, "_pod2m4b_read_sidecar", return_value=parsed
            ), patch.object(
                pod2m4b, "_pod2m4b_validate_imported_sidecar_artifact",
                return_value=2,
            ):
                key = self.key(episode)
            self.assertEqual(key[0], 2)
            self.assertEqual(key[6], 2)
            self.assertEqual(key[7], "approved_public_chapter_sidecar")

    def test_publication_date_not_download_mtime_orders_episodes_within_show(self):
        rows = [
            self.episode("KSR", "older pub but newest download", "2026-12-01", 1, 2),
            self.episode("KSR", "newer pub", "2026-12-20", 20, 2),
        ]
        self.assertEqual(
            [row["title"] for row in sorted(rows, key=self.key)],
            ["newer pub", "older pub but newest download"],
        )

    def test_nonpriority_timestamped_episode_precedes_priority_recovery(self):
        priority_missing = self.episode("KSR", "missing", "2026-12-28", 1, 0)
        other_timestamped = self.episode("Other", "timestamped", "2026-12-01", 60, 2)
        self.assertLess(self.key(other_timestamped), self.key(priority_missing))

    def test_main_dry_run_selects_and_previews_no_more_than_ten_episodes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_root = root / "source"
            show_dir = source_root / "Other Show"
            show_dir.mkdir(parents=True)
            output_root = root / "output"
            state_root = root / "state"
            publication_dates = {}
            for index in range(12):
                path = show_dir / f"episode-{index:02d}.mp3"
                path.write_bytes(b"source-fixture")
                publication_dates[path.name] = (
                    __import__("datetime").date(2026, 12, 1)
                    + __import__("datetime").timedelta(days=index)
                ).isoformat()

            def fake_probe(path):
                return {
                    "format": {
                        "duration": "600.0",
                        "tags": {"title": Path(path).stem,
                                 "date": publication_dates[Path(path).name]},
                    },
                    "streams": [{"codec_type": "audio"}],
                    "chapters": [],
                }

            processed = []
            output_log = io.StringIO()

            def fake_build(_args, _show, episode, *_pos, **_kwargs):
                processed.append(episode["path"].name)
                return "dry-run"

            argv = [
                "pod2m4b", "--dry-run", "--limit", "10",
                "--source", str(source_root), "--output", str(output_root),
            ]
            with (
                patch.object(pod2m4b, "probe", side_effect=fake_probe),
                patch.object(pod2m4b, "_pod2m4b_build_episode",
                             side_effect=fake_build),
                patch.object(pod2m4b, "STATE", state_root),
                patch.object(sys, "argv", argv),
                redirect_stdout(output_log),
            ):
                result = pod2m4b.main()

            self.assertEqual(result, 0)
            self.assertEqual(len(processed), 10)
            self.assertEqual(
                processed,
                [f"episode-{index:02d}.mp3" for index in range(11, 1, -1)],
            )
            self.assertIn("candidate_pool=12 | successful_output_target=10", output_log.getvalue())
            self.assertIn("BATCH_PREVIEW_COMPLETE: initial_candidates=10 | candidate_pool=12 | successful_output_target=10 | max=10",
                          output_log.getvalue())
            self.assertFalse(output_root.exists())

    def test_batch_limit_rejects_more_than_ten(self):
        with patch.object(sys, "argv", ["pod2m4b", "--limit", "11"]):
            with self.assertRaises(SystemExit) as raised:
                pod2m4b.main()
        self.assertEqual(raised.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
