#!/usr/bin/env python3
"""Read-only RSS chapter recovery preview for a local pod2m4b audit JSON.

The audit JSON stays local. Supply explicit show-to-feed mappings with
--feed "Show Name=https://...". Only complete-feed, unique exact-title RSS
matches are examined. No media or sidecar files are written.
"""
from __future__ import annotations

import argparse
import importlib.machinery
import importlib.util
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
LOADER = importlib.machinery.SourceFileLoader(
    "pod2m4b_for_rss_preview", str(ROOT / "pod2m4b")
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


def parse_feed_mapping(values: list[str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for value in values:
        show, separator, url = value.partition("=")
        show, url = show.strip(), url.strip()
        parsed = urlparse(url)
        if not separator or not show or parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"invalid --feed mapping: {value!r}")
        if show in mapping and mapping[show] != url:
            raise ValueError(f"conflicting feed URLs supplied for show: {show}")
        mapping[show] = url
    return mapping


def inspect_episode(episode: dict, feed_url: str) -> dict:
    title = str(episode.get("title") or "").strip()
    duration = episode.get("duration_seconds")
    if not title or not isinstance(duration, (int, float)) or duration <= 0:
        raise ValueError("audit episode is missing a title or valid duration_seconds")

    notes = pod2m4b._pod2m4b_fetch_rss_notes(feed_url, title)
    plain = pod2m4b._pod2m4b_note_text(notes)
    duration_ms = round(float(duration) * 1000)
    parsed = pod2m4b.timestamp_items(plain, float(duration))
    raw = []
    issues = []
    seen = set()
    last_ms = -1

    for line in plain.splitlines():
        match = pod2m4b.TS_RE.match(line)
        if not match or not match.group("label"):
            continue
        try:
            seconds = pod2m4b.ts_seconds(match.group("t"))
        except (ValueError, IndexError):
            issues.append("malformed_timestamp")
            continue
        marker_ms = round(seconds * 1000)
        if marker_ms in seen:
            if "duplicate_timestamp" not in issues:
                issues.append("duplicate_timestamp")
        seen.add(marker_ms)
        if seconds < 0 or seconds >= float(duration) - 0.25:
            if "out_of_range_timestamp" not in issues:
                issues.append("out_of_range_timestamp")
        if marker_ms != 0 and marker_ms < last_ms - 300_000:
            if "large_backward_timestamp_jump" not in issues:
                issues.append("large_backward_timestamp_jump")
        last_ms = max(last_ms, marker_ms)
        raw.append({"seconds": seconds, "label": match.group("label").strip()})

    accepted = [
        {"time_ms": marker_ms, "time_seconds": round(marker_ms / 1000, 3), "label": label}
        for marker_ms, label in parsed
    ]
    if len(accepted) != len(raw) and not issues:
        issues.append("one_or_more_markers_rejected_by_timestamp_parser")

    if issues:
        status = "REVIEW_REQUIRED"
    elif accepted:
        status = "TIMESTAMPS_VALIDATED_AGAINST_AUDIT_DURATION"
    else:
        status = "EXACT_NOTES_FOUND_NO_USABLE_TIMESTAMPS"

    return {
        "show": episode.get("show", ""),
        "episode_title": title,
        "duration_seconds": round(float(duration), 3),
        "match_method": "unique_exact_title",
        "notes_available": True,
        "raw_timestamp_count": len(raw),
        "accepted_timestamp_count": len(accepted),
        "issues": issues,
        "status": status,
        "chapters": accepted,
    }


def build_preview(audit_path: Path, feed_mapping: dict[str, str], timeout: int = 20) -> dict:
    report = json.loads(audit_path.read_text(encoding="utf-8"))
    if not isinstance(report, dict) or not isinstance(report.get("episodes"), list):
        raise ValueError("audit report must contain an episodes array")

    results = []
    skipped_shows = []
    for show, feed_url in feed_mapping.items():
        episodes = [
            row for row in report["episodes"]
            if row.get("status") == "NO_SHOW_NOTES" and row.get("show") == show
        ]
        if not episodes:
            skipped_shows.append({"show": show, "reason": "no_NO_SHOW_NOTES_rows_in_audit"})
            continue
        titles = [str(row.get("title") or "").strip() for row in episodes]
        preview = pod2m4b._pod2m4b_preview_rss_matches(
            feed_url, titles, timeout=timeout
        )
        if not preview.get("complete"):
            raise RuntimeError(f"feed preview incomplete for {show}; refusing certification")
        matched_by_title = {row["episode_title"]: row for row in preview["matched"]}
        for episode in episodes:
            title = str(episode.get("title") or "").strip()
            if title not in matched_by_title:
                results.append({
                    "show": show, "feed_url": feed_url, "episode_title": title,
                    "status": "UNMATCHED_OR_AMBIGUOUS",
                    "match_method": "none",
                })
                continue
            try:
                result = inspect_episode(episode, feed_url)
                result["feed_url"] = feed_url
                results.append(result)
            except Exception as exc:
                results.append({
                    "show": show, "feed_url": feed_url, "episode_title": title,
                    "status": "PREVIEW_ERROR", "error": str(exc),
                    "match_method": "unique_exact_title",
                })

    counts: dict[str, int] = {}
    for row in results:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {
        "preview_version": 1,
        "read_only": True,
        "media_modified": False,
        "notes_applied": False,
        "warning": (
            "Exact-title RSS matches and timestamps are preview evidence only. "
            "Human review is required before any notes are applied or media is changed."
        ),
        "counts": counts,
        "episodes": results,
        "skipped_shows": skipped_shows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit_json", type=Path, help="local --audit-json report")
    parser.add_argument(
        "--feed", action="append", default=[], metavar="SHOW=URL",
        help="explicit RSS feed mapping; repeat once per show",
    )
    parser.add_argument("--timeout", type=int, default=20)
    args = parser.parse_args()
    if not 1 <= args.timeout <= 60:
        parser.error("--timeout must be between 1 and 60 seconds")
    try:
        mapping = parse_feed_mapping(args.feed)
        if not mapping:
            parser.error("supply at least one explicit --feed SHOW=URL mapping")
        result = build_preview(args.audit_json, mapping, timeout=args.timeout)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result["counts"].get("PREVIEW_ERROR") else 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
