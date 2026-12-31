"""Tests for cached, resumable public chapter discovery."""
import json
from datetime import datetime, timezone
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import chapter_batch_discovery as discovery


def row(title, status="NEEDS_PUBLIC_DISCOVERY", show="Sample", duration=600):
    return {
        "show": show, "episode_title": title, "duration_seconds": duration,
        "status": status,
    }


class BatchDiscoveryTests(unittest.TestCase):
    def write_coverage(self, root, rows):
        path = root / "coverage.json"
        path.write_text(json.dumps({"episodes": rows}), encoding="utf-8")
        return path

    def found(self, source_type="RSS"):
        return {
            "status": "CHAPTERS_FOUND", "show": "Sample", "episode_title": "Episode",
            "source": {"type": source_type, "url": "https://example.com/feed"},
            "chapters": [
                {"start_seconds": 0, "title": "Start"},
                {"start_seconds": 120, "title": "Next"},
            ],
            "chapter_count": 2, "review_required": True, "sidecar_written": False,
        }

    def test_multiple_source_chapters_are_offset_by_cumulative_duration(self):
        combined = discovery.combine_source_timelines([
            {
                "episode_title": "Part One", "duration_seconds": 100,
                "chapters": [
                    {"start_seconds": 0, "title": "Opening"},
                    {"start_seconds": 30, "title": "Middle"},
                ],
            },
            {
                "episode_title": "Part Two", "duration_seconds": 200,
                "chapters": [
                    {"start_seconds": 0, "title": "Second opening"},
                    {"start_seconds": 50, "title": "Second middle"},
                ],
            },
        ])
        self.assertEqual(
            [chapter["start_ms"] for chapter in combined["chapters"]],
            [0, 30000, 100000, 150000],
        )
        self.assertIn("Part One", combined["chapters"][0]["title"])
        self.assertIn("Opening", combined["chapters"][0]["title"])
        self.assertIn("Part Two", combined["chapters"][2]["title"])
        self.assertIn("Second opening", combined["chapters"][2]["title"])
        self.assertEqual(combined["duration_ms"], 300000)
        self.assertTrue(combined["read_only"])
        self.assertFalse(combined["sidecars_written"])

    def test_combined_source_timeline_rejects_out_of_range_chapters(self):
        with self.assertRaisesRegex(ValueError, "outside its duration"):
            discovery.combine_source_timelines([{
                "episode_title": "Bad", "duration_seconds": 10,
                "chapters": [{"start_seconds": 10, "title": "Too late"}],
            }])

    def test_episode_key_is_stable_and_changes_with_source_identity(self):
        episode = row("Episode")
        first = discovery.episode_key(episode, "https://example.com/feed")
        self.assertEqual(first, discovery.episode_key(episode, "https://example.com/feed"))
        self.assertNotEqual(first, discovery.episode_key(episode, "https://other.example/feed"))

    def test_feed_mapping_requires_exact_show_and_http_url(self):
        self.assertEqual(
            discovery.parse_feeds(["Sample=https://example.com/feed"]),
            {"Sample": "https://example.com/feed"},
        )
        with self.assertRaises(ValueError):
            discovery.parse_feeds(["Sample=file:///etc/passwd"])

    def test_rss_publication_date_mismatch_is_rejected(self):
        preview = {
            "complete": True, "ambiguous": [],
            "matched": [{"episode_title": "Episode", "publication_date": "2026-12-01"}],
        }
        with patch.object(
            discovery.rss_chapter_preview.pod2m4b,
            "_pod2m4b_preview_rss_matches", return_value=preview
        ), patch.object(discovery.rss_chapter_preview, "inspect_episode") as inspect:
            with self.assertRaisesRegex(RuntimeError, "publication date mismatch"):
                discovery.discover_rss(
                    {**row("Episode"), "publication_date": "2026-12-02"},
                    "https://example.com/feed", 10,
                )
        inspect.assert_not_called()

    def test_rss_matching_publication_date_is_retained_as_evidence(self):
        preview = {
            "complete": True, "ambiguous": [],
            "matched": [{"episode_title": "Episode", "publication_date": "2026-12-01"}],
        }
        notes = {
            "status": "TIMESTAMPS_VALIDATED_AGAINST_AUDIT_DURATION",
            "chapters": [
                {"time_seconds": 0, "label": "Start"},
                {"time_seconds": 120, "label": "Next"},
            ],
        }
        with patch.object(
            discovery.rss_chapter_preview.pod2m4b,
            "_pod2m4b_preview_rss_matches", return_value=preview
        ), patch.object(discovery.rss_chapter_preview, "inspect_episode", return_value=notes):
            result = discovery.discover_rss(
                {**row("Episode"), "publication_date": "2026-12-01"},
                "https://example.com/feed", 10,
            )
        self.assertEqual(result["status"], "CHAPTERS_FOUND")
        self.assertEqual(result["duration_seconds"], 600)
        self.assertEqual(result["chapter_count"], 2)

    def test_public_transcript_index_uses_mirrored_timestamped_notes_after_publisher_sources(self):
        candidate = {
            "source_url": "https://podcasttranscript.ai/library/episode",
            "description": "(00:00) Publisher intro\n(01:30) Publisher topic",
            "match_method": "exact_episode_title_and_publisher_rss_enclosure",
            "rss_enclosure_url": "https://example.test/audio.mp3",
            "audio_url": "https://example.test/audio.mp3",
        }
        order = []
        with patch.object(discovery, "discover_rss",
                          side_effect=lambda *_args: order.append("rss")), \
             patch.object(discovery.official_episode_page_discovery, "discover",
                          side_effect=lambda *_args: order.append("publisher_page")), \
             patch.object(discovery, "discover_public_description",
                          side_effect=lambda *_args: order.append("public_description")), \
             patch.object(discovery, "discover_youtube",
                          side_effect=lambda *_args: order.append("mapped_youtube")), \
             patch.object(discovery.shutil, "which", return_value="yt-dlp"), \
             patch.object(discovery.youtube_episode_search, "discover",
                          side_effect=lambda *_args: order.append("automatic_youtube")), \
             patch.object(discovery.podcast_transcript_sources, "search_candidate",
                          side_effect=lambda *_args, **_kwargs: (order.append("public_transcript"), candidate)[1]), \
             patch.object(discovery.podcast_transcript_sources, "fetch_transcript") as fetch:
            result = discovery.discover_one(
                row("Episode"), "https://example.test/feed.xml",
                {"Sample": {"Episode": {"url": "https://youtube.test/watch?v=abc"}}},
                "yt-dlp", 10, 90,
                {"Sample": {"Episode": {"description": "public notes"}}},
            )
        self.assertEqual(result["status"], "CHAPTERS_FOUND")
        self.assertEqual(result["chapter_count"], 2)
        self.assertEqual(result["source"]["type"], "Public mirrored publisher show notes")
        fetch.assert_not_called()
        self.assertEqual(order, [
            "rss", "publisher_page", "public_description", "mapped_youtube",
            "automatic_youtube", "public_transcript",
        ])

    def test_public_transcript_index_retrieves_transcript_when_mirror_has_no_timestamps(self):
        candidate = {
            "source_url": "https://podcasttranscript.ai/library/episode",
            "description": "An ordinary un-timestamped episode description.",
            "match_method": "exact_episode_title_and_publisher_rss_enclosure",
        }
        transcript = {
            "status": "TRANSCRIPT_FOUND_REVIEW_REQUIRED",
            "show": "Sample",
            "episode_title": "Episode",
            "timecoded_segment_count": 2,
            "source": {"type": "PodcastTranscript.ai public transcript library"},
            "review_required": True,
            "chapter_artifact_created": False,
        }
        with patch.object(discovery.podcast_transcript_sources, "search_candidate",
                          return_value=candidate), \
             patch.object(discovery.podcast_transcript_sources, "fetch_transcript",
                          return_value=transcript) as fetch:
            result = discovery.discover_one(
                row("Episode"), "", {}, "missing-yt-dlp", 10, 90
            )
        self.assertEqual(result["status"], "TRANSCRIPT_FOUND_REVIEW_REQUIRED")
        fetch.assert_called_once()

    def test_duration_mismatched_public_transcript_is_rejected_without_failing_search(self):
        candidate = {
            "source_url": "https://podcasttranscript.ai/library/episode",
            "description": "No timestamped publisher notes.",
            "match_method": "exact_episode_title_and_publisher_rss_enclosure",
        }
        rejected = {
            "status": "TRANSCRIPT_REJECTED_DURATION_MISMATCH",
            "reason": "transcript segment 2847 exceeds local audio duration",
            "source": {"type": "PodcastTranscript.ai public transcript library"},
        }
        with patch.object(discovery.podcast_transcript_sources, "search_candidate",
                          return_value=candidate), \
             patch.object(discovery.podcast_transcript_sources, "fetch_transcript",
                          return_value=rejected):
            result = discovery.discover_one(
                row("Episode"), "", {}, "missing-yt-dlp", 10, 90
            )
        self.assertEqual(result["status"], "NO_PUBLIC_CHAPTERS_FOUND")
        self.assertEqual(len(result["rejected_sources"]), 1)
        self.assertIn("duration", result["rejected_sources"][0]["reason"])

    def test_transcript_results_are_reusable_from_success_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cache.jsonl"
            result = {
                "status": "TRANSCRIPT_FOUND_REVIEW_REQUIRED",
                "show": "Sample", "episode_title": "Episode",
                "source": {"type": "PodcastTranscript.ai public transcript library"},
            }
            discovery.append_cache(path, "episode-key", result)
            cached = discovery.load_cache(path)
        self.assertEqual(cached["episode-key"]["status"],
                         "TRANSCRIPT_FOUND_REVIEW_REQUIRED")

    def test_rss_is_tried_before_youtube(self):
        episode = row("Episode")
        rss_result = self.found()
        with patch.object(discovery, "discover_rss", return_value=rss_result) as rss, \
             patch.object(discovery, "discover_youtube") as youtube:
            result = discovery.discover_one(
                episode, "https://example.com/feed", {"Sample": {}},
                "yt-dlp", 10, 90,
            )
        rss.assert_called_once()
        youtube.assert_not_called()
        self.assertEqual(result["status"], "CHAPTERS_FOUND")

    def test_youtube_is_fallback_when_rss_has_no_chapters(self):
        episode = row("Episode")
        youtube_result = self.found("YouTube description chapters")
        with patch.object(discovery, "discover_rss", return_value=None), \
             patch.object(discovery, "discover_youtube", return_value=youtube_result) as youtube:
            result = discovery.discover_one(
                episode, "https://example.com/feed", {"Sample": {"Episode": {}}},
                "yt-dlp", 10, 90,
            )
        youtube.assert_called_once()
        self.assertEqual(result["source"]["type"], "YouTube description chapters")

    def test_automatic_youtube_search_runs_without_curated_map(self):
        episode = row("Episode")
        found = self.found("YouTube description chapters (automatic public search)")
        with patch.object(discovery.shutil, "which", return_value="/usr/bin/yt-dlp"), \
             patch.object(discovery.official_episode_page_discovery, "discover", return_value=None), \
             patch.object(discovery.youtube_episode_search, "discover", return_value=found) as search:
            result = discovery.discover_one(
                episode, "", {}, "yt-dlp", 10, 90,
            )
        search.assert_called_once_with(episode, "yt-dlp", 10, 90)
        self.assertEqual(result["status"], "CHAPTERS_FOUND")
        self.assertEqual(result["source"]["type"],
                         "YouTube description chapters (automatic public search)")

    def test_rss_error_is_preserved_as_review_not_silent_no_match(self):
        with patch.object(discovery, "discover_rss", side_effect=RuntimeError("duplicate exact titles")), \
             patch.object(discovery, "discover_youtube", return_value=None):
            result = discovery.discover_one(
                row("Episode"), "https://example.com/feed", {},
                "yt-dlp", 10, 90,
            )
        self.assertEqual(result["status"], "NEEDS_REVIEW")
        self.assertIn("duplicate exact titles", result["errors"][0]["error"])

    def test_success_cache_is_append_only_and_resumes_without_network(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            coverage = self.write_coverage(root, [row("Episode")])
            cache_path = root / "cache.jsonl"
            with patch.object(discovery, "discover_one", return_value=self.found()) as lookup:
                first = discovery.build_report(
                    coverage, {}, {}, cache_path, True, False, 50, "yt-dlp", 10, 90
                )
            self.assertTrue(first["cache_written"])
            self.assertTrue(cache_path.is_file())
            with patch.object(discovery, "discover_one") as lookup:
                second = discovery.build_report(
                    coverage, {}, {}, cache_path, False, False, 50, "yt-dlp", 10, 90
                )
            lookup.assert_not_called()
            self.assertEqual(second["episodes"][0]["cache_status"], "HIT")
            self.assertEqual(second["episodes"][0]["status"], "CHAPTERS_FOUND")

    def test_cache_default_is_read_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            coverage = self.write_coverage(root, [row("Episode")])
            cache_path = root / "cache.jsonl"
            with patch.object(discovery, "discover_one", return_value=self.found()):
                report = discovery.build_report(
                    coverage, {}, {}, cache_path, False, False, 50, "yt-dlp", 10, 90
                )
            self.assertFalse(cache_path.exists())
            self.assertFalse(report["cache_written"])
            self.assertTrue(report["read_only"])

    def test_limit_defers_remaining_rows_for_next_run(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            coverage = self.write_coverage(root, [row("One"), row("Two"), row("Three")])
            with patch.object(discovery, "discover_one", return_value=self.found()) as lookup:
                report = discovery.build_report(
                    coverage, {}, {}, None, False, False, 2, "yt-dlp", 10, 90
                )
            self.assertEqual(lookup.call_count, 2)
            self.assertEqual(report["processed"], 2)
            self.assertEqual(report["deferred_for_resume"], 1)
            self.assertEqual(report["deferred"][0]["episode_title"], "Two")

    def test_resume_skips_cached_rows_and_processes_next_uncached_episode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            coverage = self.write_coverage(root, [
                row("One"), row("Two"), row("Three")
            ])
            cache_path = root / "cache.jsonl"

            def result_for(episode, *args):
                result = self.found()
                result["episode_title"] = episode["episode_title"]
                return result

            with patch.object(discovery, "discover_one", side_effect=result_for) as lookup:
                first = discovery.build_report(
                    coverage, {}, {}, cache_path, True, False, 1, "yt-dlp", 10, 90
                )
            self.assertEqual(first["processed"], 1)
            self.assertEqual(first["deferred_for_resume"], 2)

            with patch.object(discovery, "discover_one", side_effect=result_for) as lookup:
                second = discovery.build_report(
                    coverage, {}, {}, cache_path, True, False, 1, "yt-dlp", 10, 90
                )
            self.assertEqual(lookup.call_count, 1)
            self.assertEqual(lookup.call_args.args[0]["episode_title"], "Three")
            self.assertEqual(second["processed"], 2)
            self.assertEqual(second["episodes"][0]["cache_status"], "HIT")
            self.assertEqual(second["episodes"][1]["episode_title"], "Three")
            self.assertEqual(second["deferred_for_resume"], 1)

    def test_only_missing_coverage_rows_are_queried(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            coverage = self.write_coverage(root, [
                row("Already done", status="ALREADY_CHAPTERED"),
                row("Needs lookup"),
            ])
            with patch.object(discovery, "discover_one", return_value=self.found()) as lookup:
                report = discovery.build_report(
                    coverage, {}, {}, None, False, False, 50, "yt-dlp", 10, 90
                )
            self.assertEqual(lookup.call_count, 1)
            self.assertEqual(report["queued_for_discovery"], 1)

    def test_malformed_cache_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cache.jsonl"
            path.write_text("{not-json}\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "malformed"):
                discovery.load_cache(path)

    def test_youtube_uses_metadata_only_arguments(self):
        info = {
            "id": "abc123", "title": "Episode", "duration": 600,
            "chapters": [
                {"start_time": 0, "title": "Start"},
                {"start_time": 120, "title": "Next"},
            ],
            "webpage_url": "https://www.youtube.com/watch?v=abc123",
        }
        completed = type("Result", (), {"stdout": json.dumps(info)})()
        mapping = {"Sample": {"Episode": {
            "url": "https://www.youtube.com/watch?v=abc123",
            "video_title": "Episode",
        }}}
        with patch.object(discovery.shutil, "which", return_value="/usr/bin/yt-dlp"), \
             patch.object(discovery.subprocess, "run", return_value=completed) as run:
            result = discovery.discover_youtube(
                row("Episode"), mapping, "yt-dlp", 10, 90
            )
        args = run.call_args.args[0]
        self.assertIn("--skip-download", args)
        self.assertIn("--dump-single-json", args)
        self.assertNotIn("--write-subs", args)
        self.assertEqual(result["status"], "CHAPTERS_FOUND")
        self.assertEqual(result["duration_seconds"], 600)
        self.assertFalse(result["sidecar_written"])

    def test_report_never_claims_media_or_sidecar_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            coverage = self.write_coverage(root, [row("Episode")])
            with patch.object(discovery, "discover_one", return_value=self.found()):
                report = discovery.build_report(
                    coverage, {}, {}, None, False, False, 50, "yt-dlp", 10, 90
                )
            self.assertTrue(report["read_only"])
            self.assertFalse(report["media_modified"])
            self.assertFalse(report["sidecars_written"])


    def test_public_mirror_description_fallback_validates_all_chapters(self):
        description = """0:00 Sam Tallent on Brut and writing novels
11:41 Road comedy’s rough rooms and club economics
24:10 Brut casting talk and favorite dark films
33:33 Unpaid comedy gigs and family book stories
40:32 WWE fandom, Ric Flair, and Andre the Giant
52:36 Mike Tyson documentary and Russell Brand news
59:28 Sponsor messages
1:03:16 Adam Ray joins the podcast
1:16:48 Writers, noir novels, and kids’ movie nostalgia
1:28:06 Adam Ray’s Seattle sports connections
1:34:36 Pregnancy news and closing plugs"""
        mapping = {"We Might Be Drunk": {
            "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril": {
                "source_url": "https://zolotube.com/watch?v=aNaacpy_oUs",
                "video_url": "https://www.youtube.com/watch?v=aNaacpy_oUs",
                "video_title": "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril - We Might Be Drunk Podcast",
                "video_duration_seconds": 6311,
                "description": description,
            }
        }}
        episode = row(
            "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril",
            show="We Might Be Drunk", duration=6338.769,
        )
        result = discovery.discover_public_description(episode, mapping, 90)
        self.assertEqual(result["status"], "CHAPTERS_FOUND")
        self.assertEqual(result["chapter_count"], 11)
        self.assertEqual(result["chapters"][3]["start_seconds"], 2013)
        self.assertEqual(result["chapters"][4]["start_seconds"], 2432)
        self.assertEqual(result["chapters"][6]["start_seconds"], 3568)
        self.assertEqual(result["source"]["type"], "Public mirrored description chapters")
        self.assertEqual(result["source"]["url"], "https://zolotube.com/watch?v=aNaacpy_oUs")
        self.assertEqual(result["source"]["video_id"], "aNaacpy_oUs")
        self.assertEqual(result["source"]["duration_delta_seconds"], 27.769)
        self.assertTrue(result["review_required"])
        self.assertFalse(result["sidecar_written"])

    def test_public_description_is_tried_before_unavailable_youtube_metadata(self):
        description = """0:00 Opening
1:00 Next chapter"""
        mapping = {"Sample": {"Episode": {
            "source_url": "https://mirror.example/watch?id=abc123",
            "video_url": "https://www.youtube.com/watch?v=abc123",
            "video_title": "Episode",
            "video_duration_seconds": 600,
            "description": description,
        }}}
        with patch.object(discovery, "discover_youtube", side_effect=RuntimeError("YouTube blocked")) as youtube:
            result = discovery.discover_one(
                row("Episode"), "", {}, "yt-dlp", 10, 90, mapping,
            )
        youtube.assert_not_called()
        self.assertEqual(result["status"], "CHAPTERS_FOUND")
        self.assertEqual(result["source"]["type"], "Public mirrored description chapters")

    def test_public_description_duration_mismatch_is_rejected(self):
        mapping = {"Sample": {"Episode": {
            "source_url": "https://mirror.example/watch?id=abc123",
            "video_url": "https://www.youtube.com/watch?v=abc123",
            "video_title": "Episode",
            "video_duration_seconds": 500,
            "description": "0:00 Opening\\n1:00 Next chapter",
        }}}
        with self.assertRaisesRegex(ValueError, "differs from local audio"):
            discovery.discover_public_description(row("Episode"), mapping, 10)

    def test_public_description_cache_key_tracks_description_changes(self):
        episode = row("Episode")
        base = {
            "source_url": "https://mirror.example/watch?id=abc123",
            "video_url": "https://www.youtube.com/watch?v=abc123",
            "video_title": "Episode",
            "video_duration_seconds": 600,
            "description": "0:00 Opening\\n1:00 Next chapter",
        }
        changed = {**base, "description": "0:00 Opening\\n2:00 Different chapter"}
        self.assertNotEqual(
            discovery.episode_key(episode, public_description=base),
            discovery.episode_key(episode, public_description=changed),
        )



class DiscoveryCacheExpiryTests(unittest.TestCase):
    def test_positive_results_receive_thirty_day_ttl(self):
        result = {"status": "CHAPTERS_FOUND"}
        self.assertEqual(
            discovery.cache_ttl_seconds(result),
            discovery.POSITIVE_CACHE_TTL_SECONDS,
        )

    def test_negative_results_receive_seven_day_ttl_and_are_reused(self):
        result = {
            "status": "NO_PUBLIC_CHAPTERS_FOUND",
            "errors": [],
            "rejected_sources": [{"reason": "transcript duration mismatch"}],
        }
        self.assertEqual(
            discovery.cache_ttl_seconds(result),
            discovery.NEGATIVE_CACHE_TTL_SECONDS,
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "discovery.jsonl"
            discovery.append_cache(
                path, "episode-key", result,
                discovery.cache_ttl_seconds(result),
            )
            record = json.loads(path.read_text(encoding="utf-8"))
            cached_at = datetime.fromisoformat(record["cached_at"])
            expires_at = datetime.fromisoformat(record["expires_at"])
            self.assertEqual(
                round((expires_at - cached_at).total_seconds()),
                discovery.NEGATIVE_CACHE_TTL_SECONDS,
            )
            loaded = discovery.load_cache(path)
        self.assertEqual(
            loaded["episode-key"]["status"], "NO_PUBLIC_CHAPTERS_FOUND"
        )

    def test_expired_negative_result_is_ignored(self):
        result = {"status": "NO_PUBLIC_CHAPTERS_FOUND", "errors": []}
        record = {
            "cache_version": 1,
            "key": "episode-key",
            "cached_at": "2020-01-01T00:00:00+00:00",
            "expires_at": "2020-01-08T00:00:00+00:00",
            "result": result,
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "discovery.jsonl"
            path.write_text(json.dumps(record) + "\n", encoding="utf-8")
            self.assertEqual(discovery.load_cache(path), {})

    def test_expired_latest_record_invalidates_older_cached_result(self):
        positive = {"status": "CHAPTERS_FOUND"}
        expired_negative = {"status": "NO_PUBLIC_CHAPTERS_FOUND", "errors": []}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "discovery.jsonl"
            discovery.append_cache(path, "episode-key", positive)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({
                    "cache_version": 1,
                    "key": "episode-key",
                    "cached_at": "2020-01-01T00:00:00+00:00",
                    "expires_at": "2020-01-08T00:00:00+00:00",
                    "result": expired_negative,
                }) + "\n")
            self.assertEqual(discovery.load_cache(path), {})

    def test_transient_discovery_errors_are_not_cached(self):
        result = {"status": "NEEDS_REVIEW", "errors": ["network timeout"]}
        self.assertIsNone(discovery.cache_ttl_seconds(result))


    def test_discovery_limit_prioritizes_listening_priority_before_input_order(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            general = row("General episode", show="Sample")
            priority = row(
                "Priority episode", show="The Ringer Fantasy Football Show"
            )
            coverage = root / "coverage.json"
            coverage.write_text(json.dumps({"episodes": [general, priority]}), encoding="utf-8")
            with patch.object(
                discovery, "discover_one",
                side_effect=lambda item, *_args: {
                    "status": "NO_PUBLIC_CHAPTERS_FOUND",
                    "show": item["show"],
                    "episode_title": item["episode_title"],
                    "errors": [],
                },
            ) as discover:
                report = discovery.build_report(
                    coverage, {}, {}, limit=1, timeout=1
                )
            self.assertEqual(report["processed"], 1)
            self.assertEqual(
                discover.call_args.args[0]["show"],
                "The Ringer Fantasy Football Show",
            )
            self.assertEqual(report["deferred_for_resume"], 1)

if __name__ == "__main__":
    unittest.main()
