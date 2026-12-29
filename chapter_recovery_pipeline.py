#!/usr/bin/env python3
"""Ranked, read-only chapter recovery across existing public discovery sources.

This orchestrates the existing chapter discovery runner. It prioritizes
sources with direct evidence of timestamp-bearing content, retains previously
reviewed episodes for publisher-page checks, and skips re-parsing RSS
descriptions already proven to contain no timestamps.

It never downloads podcast media, writes sidecars, changes source audio, or
converts episodes. The success cache is read-only in this pipeline.
"""
from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from collections import Counter
from pathlib import Path

import chapter_discovery_run as runner
import chapter_source_registry
import listening_priority_planner

def norm(value: object) -> str:
    return " ".join(str(value or "").split()).casefold()

def episode_id(show: object, title: object) -> tuple[str, str]:
    return norm(show), norm(title)

def load_json(path: Path | None) -> dict:
    if path is None:
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected a JSON object: {path}")
    return value

def walk_records(value, inherited_show="", inherited_feed=""):
    if isinstance(value, dict):
        show = value.get("show") or inherited_show
        feed = value.get("feed_url") or value.get("url") or inherited_feed
        title = value.get("episode_title") or value.get("title")
        if show and title:
            yield {**value, "show": show, "feed_url": feed}
        for child in value.values():
            yield from walk_records(child, show, feed)
    elif isinstance(value, list):
        for child in value:
            yield from walk_records(child, inherited_show, inherited_feed)

def timestamp_count(record: dict) -> int | None:
    for key in ("timestamp_count", "timestamps_count", "timestamp_matches",
                "timestamp_line_count", "timestamp_lines", "chapter_timestamps",
                "TIMESTAMPS", "timestamps", "chapters"):
        if key not in record:
            continue
        value = record[key]
        if isinstance(value, list):
            return len(value)
        if isinstance(value, int) and not isinstance(value, bool):
            return max(0, value)
    return None

def load_review_index(path: Path | None, rss_preview_path: Path | None = None) -> dict[tuple[str, str], dict]:
    payload = load_json(path)
    index = {}
    for record in walk_records(payload):
        title = record.get("episode_title") or record.get("title")
        key = episode_id(record.get("show"), title)
        count = timestamp_count(record)
        status = str(record.get("status") or "")
        if count is not None or "CONTENT_EXTRACTED" in status:
            index[key] = {"timestamp_count": count, "status": status,
                          "feed_url": record.get("feed_url") or record.get("url") or ""}
    # The exact RSS preview is a separate flat episodes[] report. Merge its
    # per-episode timestamp evidence into the same identity index so ranking
    # does not depend on the older nested content-review schema.
    preview = load_json(rss_preview_path)
    for record in preview.get("episodes", []):
        show = record.get("show")
        title = record.get("episode_title") or record.get("title")
        if not show or not title:
            continue
        key = episode_id(show, title)
        count = timestamp_count(record)
        if count is None:
            count = record.get("accepted_timestamp_count")
        if count is None and record.get("status") == "EXACT_NOTES_FOUND_NO_USABLE_TIMESTAMPS":
            count = 0
        if count is None:
            continue
        prior = index.get(key, {})
        # Preserve positive evidence from either report; never let a zero
        # timestamp preview overwrite a positive exact-item content review.
        prior_count = prior.get("timestamp_count")
        if prior_count is None or count > prior_count:
            index[key] = {
                "timestamp_count": count,
                "status": record.get("status") or prior.get("status", ""),
                "feed_url": record.get("feed_url") or prior.get("feed_url", ""),
            }
    return index

def load_rss_chapter_index(path: Path | None) -> dict[tuple[str, str], bool]:
    """Return exact-match structured-chapter evidence, including explicit negatives."""
    payload = load_json(path)
    found = {}
    for show_row in payload.get("shows", []):
        show = show_row.get("show", "")
        for candidate in show_row.get("candidate_previews", []):
            for item in candidate.get("matched", []):
                found[episode_id(show, item.get("episode_title") or item.get("title"))] = bool(
                    item.get("has_chapters")
                )
    return found

def feed_shows(candidates: dict) -> set[str]:
    return {
        norm(item.get("show"))
        for item in candidates.get("shows", [])
        if item.get("candidates") or item.get("candidate_previews")
    }

def rank_episode(row: dict, candidate_shows: set[str],
                 reviewed: dict[tuple[str, str], dict],
                 rss_chapters: dict[tuple[str, str], bool],
                 yt_available: bool) -> tuple[int, str, list[str]]:
    key = episode_id(row.get("show"), row.get("episode_title") or row.get("title"))
    reasons = []
    if rss_chapters.get(key) is True:
        return 120, "STRUCTURED_RSS_CHAPTERS", ["Exact RSS item advertises Podcasting 2.0 chapters"]
    prior = reviewed.get(key)
    if prior and (prior.get("timestamp_count") or 0) > 0:
        return 115, "TIMESTAMPED_RSS_NOTES", ["Prior exact-item review found timestamp lines"]
    has_feed = norm(row.get("show")) in candidate_shows
    if prior and prior.get("timestamp_count") == 0:
        reasons.append("RSS description already reviewed: zero timestamp lines")
        if has_feed:
            reasons.append("Still eligible for linked official episode-page discovery")
        return 55 if has_feed else (45 if yt_available else 15), "RSS_DESCRIPTION_EXHAUSTED", reasons
    if has_feed:
        return 85, "FEED_AND_PUBLISHER_PAGE_AVAILABLE", [
            "Candidate feed can expose structured chapters and exact publisher episode links"
        ]
    if yt_available:
        return 50, "AUTOMATIC_YOUTUBE_METADATA_SEARCH", [
            "No candidate RSS feed; bounded metadata-only YouTube search is available"
        ]
    return 20, "NO_CONFIGURED_HIGH_YIELD_SOURCE", [
        "No candidate feed or yt-dlp metadata search; retain for later source discovery"
    ]

def build_ranked_coverage(coverage_path: Path, candidates: dict,
                          reviewed: dict, rss_chapters: set,
                          yt_available: bool,
                          priority_config_path: Path | None = None) -> tuple[dict, list[dict]]:
    payload = load_json(coverage_path)
    rows = payload.get("episodes")
    if not isinstance(rows, list):
        raise ValueError("coverage report must contain an episodes array")
    queue, other = [], []
    config_path = priority_config_path or Path(__file__).with_name("listening_priority.json")
    priority_config = listening_priority_planner.load_priority_config(config_path)
    for row in rows:
        if row.get("status") == "NEEDS_PUBLIC_DISCOVERY":
            score, tier, reasons = rank_episode(
                row, feed_shows(candidates), reviewed, rss_chapters, yt_available
            )
            show_priority = priority_config["aliases"].get(
                listening_priority_planner.normalize_show(row.get("show"))
            )
            listening_seconds = show_priority["listening_seconds"] if show_priority else 0
            item = {"show": row.get("show"),
                    "episode_title": row.get("episode_title") or row.get("title"),
                    "priority": score, "tier": tier, "reasons": reasons,
                    "listening_priority_seconds": listening_seconds,
                    "priority_show": bool(show_priority)}
            queue.append((score, listening_seconds, norm(row.get("show")),
                          norm(row.get("episode_title") or row.get("title")), row, item))
        else:
            other.append(row)
    # Source evidence remains the primary ordering; user listening history
    # breaks ties within the same evidence tier before deterministic names.
    queue.sort(key=lambda item: (-item[0], -item[1], item[2], item[3]))
    ranked_rows = [item[4] for item in queue] + other
    return {**payload, "episodes": ranked_rows}, [item[5] for item in queue]

def run_pipeline(coverage_path: Path, candidates_path: Path | None,
                 rss_preview_path: Path | None, rss_review_path: Path | None,
                 cache_path: Path, report_path: Path, limit: int = 50,
                 timeout: int = 45, prior_report_path: Path | None = None,
                 priority_config_path: Path | None = None) -> dict:
    candidates = load_json(candidates_path)
    reviewed = load_review_index(rss_review_path, rss_preview_path)
    rss_chapters = load_rss_chapter_index(rss_preview_path)
    ranked, priority_rows = build_ranked_coverage(
        coverage_path, candidates, reviewed, rss_chapters,
        bool(shutil.which("yt-dlp")), priority_config_path,
    )
    # Reuse previously validated successes by exact show/title identity. Do
    # not search them again; verify chapter structure and local duration first.
    prior_successes = {}
    if prior_report_path:
        prior_payload = load_json(prior_report_path)
        coverage_rows = load_json(coverage_path).get("episodes", [])
        durations = {episode_id(row.get("show"), row.get("episode_title") or row.get("title")):
                     float(row.get("duration_seconds") or 0) for row in coverage_rows}
        for result in prior_payload.get("episodes", []):
            key = episode_id(result.get("show"), result.get("episode_title"))
            if result.get("status") != "CHAPTERS_FOUND" or key not in durations:
                continue
            chapters = result.get("chapters") or []
            starts = [float(item.get("start_seconds", -1)) for item in chapters]
            duration = durations[key]
            if (len(chapters) < 2 or abs(float(result.get("duration_seconds") or 0) - duration) > 1.0
                    or starts[0] != 0 or any(b <= a for a, b in zip(starts, starts[1:]))
                    or any(x < 0 or x >= duration for x in starts)):
                continue
            reused = dict(result)
            reused["cache_status"] = "PRIOR_REPORT_HIT"
            reused["reuse_validation"] = "EXACT_SHOW_TITLE_AND_LOCAL_DURATION_AND_CHAPTER_SEQUENCE"
            prior_successes[key] = reused
    if prior_successes:
        ranked["episodes"] = [
            row for row in ranked.get("episodes", [])
            if episode_id(row.get("show"), row.get("episode_title") or row.get("title")) not in prior_successes
        ]
        priority_rows = [
            item for item in priority_rows
            if episode_id(item.get("show"), item.get("episode_title")) not in prior_successes
        ]
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    ranked_path = None
    original_skip = set(runner.KNOWN_NO_RSS_TIMESTAMPS)
    prior_skip = set(original_skip)
    for key, value in reviewed.items():
        # Skip RSS parsing only when both prior reports independently confirm
        # an exact item match, no structured chapters, and no timestamp lines.
        if value.get("timestamp_count") == 0 and rss_preview_path is not None:
            if rss_chapters.get(key) is False:
                prior_skip.add(key)
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", suffix=".json",
            prefix="ranked-coverage-", dir=str(cache_path.parent), delete=False
        ) as handle:
            ranked_path = Path(handle.name)
            json.dump(ranked, handle, ensure_ascii=False)
            handle.write("\n")
        runner.KNOWN_NO_RSS_TIMESTAMPS = prior_skip
        report = runner.run(
            ranked_path, {}, candidates, set(), cache_path,
            limit, timeout, save_cache=False,
        )
    finally:
        runner.KNOWN_NO_RSS_TIMESTAMPS = original_skip
        if ranked_path is not None:
            ranked_path.unlink(missing_ok=True)

    if prior_successes:
        report["episodes"] = list(prior_successes.values()) + report.get("episodes", [])
        counts = Counter(item.get("status", "UNKNOWN") for item in report["episodes"])
        report["counts"] = dict(counts)
        report["processed"] = len(report["episodes"])
        report["prior_report_reused"] = len(prior_successes)
    priorities = {
        episode_id(item["show"], item["episode_title"]): item
        for item in priority_rows
    }
    for episode in report.get("episodes", []):
        key = episode_id(episode.get("show"), episode.get("episode_title"))
        if key in priorities:
            episode["recovery_priority"] = priorities[key]
    tiers = Counter(item["tier"] for item in priority_rows)
    registry = chapter_source_registry.build_registry(
        candidates, load_json(rss_preview_path), load_json(rss_review_path),
        report.get("episodes", []),
    )
    report["source_registry"] = registry
    # Terminal states distinguish validated success, human review, genuinely
    # exhausted configured sources, and incomplete source coverage.
    for episode in report.get("episodes", []):
        if episode.get("status") == "CHAPTERS_FOUND":
            episode["final_state"] = "CHAPTERS_FOUND"
            continue
        if episode.get("status") == "TRANSCRIPT_FOUND_REVIEW_REQUIRED":
            episode["final_state"] = "TRANSCRIPT_FOUND_REVIEW_REQUIRED"
            continue
        attempted = set(episode.get("attempted_sources", []))
        unconfigured = set(episode.get("unconfigured_sources", []))
        complete = (
            "automatic_youtube_search" in attempted
            and "rss_show_notes" not in unconfigured
            and "automatic_youtube_search" not in unconfigured
            and ("official_episode_page" in attempted or "rss_show_notes" not in attempted)
        )
        if episode.get("errors"):
            episode["final_state"] = "REVIEW_REQUIRED"
        elif complete:
            episode["final_state"] = "HIGH_VALUE_SOURCES_EXHAUSTED"
        else:
            episode["final_state"] = "SOURCE_DISCOVERY_INCOMPLETE"
    report["final_state_counts"] = dict(Counter(
        item.get("final_state", "SOURCE_DISCOVERY_INCOMPLETE")
        for item in report.get("episodes", [])
    ))
    report["coverage_report"] = str(coverage_path)
    report.update({
        "pipeline": "RANKED_READ_ONLY_CHAPTER_RECOVERY",
        "original_coverage_report": str(coverage_path),
        "rss_exact_preview": str(rss_preview_path) if rss_preview_path else None,
        "rss_content_review": str(rss_review_path) if rss_review_path else None,
        "priority_tiers": dict(tiers),
        "priority_queue": priority_rows,
        "priority_queue_count": len(priority_rows),
        "prior_report_reused": len(prior_successes),
        "cache_written": False,
        "cache_mode": "READ_ONLY",
        "media_modified": False,
        "sidecars_written": False,
        "podcast_media_downloaded": False,
    })
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
    return report

def summarize(report: dict) -> str:
    lines = [
        "POD2M4B — RANKED READ-ONLY CHAPTER RECOVERY",
        f"NEW_QUEUE={report.get('queued_for_discovery', 0)}",
        f"PRIOR_REPORT_REUSED={report.get('prior_report_reused', 0)}",
        f"TOTAL_PROCESSED_INCLUDING_REUSED={report.get('processed', 0)}",
        f"DEFERRED={report.get('deferred_for_resume', 0)}",
        f"PRIORITY_TIERS={json.dumps(report.get('priority_tiers', {}), sort_keys=True)}",
        f"FEEDS_WITHOUT_VERIFICATION={report.get('episodes_without_verified_feed', 0)}",
        f"SOURCE_REGISTRY_SHOWS={report.get('source_registry', {}).get('show_count', 0)}",
        f"SOURCE_REGISTRY_FEEDS={report.get('source_registry', {}).get('feed_count', 0)}",
        f"SOURCE_REGISTRY_PRIORITY={json.dumps(report.get('source_registry', {}).get('priority_counts', {}), sort_keys=True)}",
        f"FINAL_STATE_COUNTS={json.dumps(report.get('final_state_counts', {}), sort_keys=True)}",
    ]
    lines.extend(f"LEGACY_STATUS_{key}={value}" for key, value in sorted(report.get("counts", {}).items()))
    for episode in report.get("episodes", []):
        priority = episode.get("recovery_priority", {})
        lines.append(
            f"{episode.get('final_state', 'SOURCE_DISCOVERY_INCOMPLETE')} "
            f"[{episode.get('status', 'UNKNOWN')}]: P{priority.get('priority', 0)} "
            f"{episode.get('show')} / {episode.get('episode_title')}"
        )
    lines.extend([
        "CACHE_WRITTEN=NO",
        "MEDIA_MODIFIED=NO",
        "SIDECARS_WRITTEN=NO",
        "PODCAST_MEDIA_DOWNLOADED=NO",
    ])
    return "\n".join(lines)

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("coverage_json", type=Path)
    parser.add_argument("--candidates", type=Path)
    parser.add_argument("--rss-preview", type=Path)
    parser.add_argument("--rss-review", type=Path)
    parser.add_argument("--prior-report", type=Path,
                        help="reuse validated CHAPTERS_FOUND results from an earlier report")
    parser.add_argument("--priority-config", type=Path,
                        default=Path(__file__).with_name("listening_priority.json"),
                        help="user listening-priority configuration (default: bundled file)")
    parser.add_argument("--cache", type=Path, required=True,
                        help="existing success cache to read; never written")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--timeout", type=int, default=45)
    args = parser.parse_args(argv)
    if args.limit < 1 or args.timeout < 1:
        parser.error("--limit and --timeout must be positive")
    if args.report.resolve() in {args.coverage_json.resolve(),
                                 args.cache.resolve(),
                                 args.priority_config.resolve(),
                                 *(p.resolve() for p in
                                   (args.candidates, args.rss_preview, args.rss_review, args.prior_report) if p)}:
        parser.error("--report must not overwrite any input or cache file")
    try:
        report = run_pipeline(
            args.coverage_json, args.candidates, args.rss_preview,
            args.rss_review, args.cache, args.report, args.limit, args.timeout,
            args.prior_report, args.priority_config
        )
        print(summarize(report))
        print(f"REPORT={args.report}")
        return 0
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
