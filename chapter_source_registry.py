#!/usr/bin/env python3
"""Build a reusable show-level registry of candidate chapter sources.

This module is deliberately read-only with respect to media and discovery
caches. It consumes existing candidate, preview, review, and episode reports.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

TIMESTAMP = re.compile(r"(?<!\d)(?:\d{1,2}:)?\d{1,2}:\d{2}(?!\d)")


def norm(value):
    return " ".join(str(value or "").split()).casefold()


def _feed_url(item):
    return str(item.get("feed_url") or item.get("url") or "").strip()


def build_registry(candidates, rss_preview=None, rss_review=None, episodes=None):
    """Return one show record per candidate show, retaining every feed URL."""
    preview = rss_preview or {}
    review = rss_review or {}
    episode_results = episodes or []
    preview_by_show = {}
    for row in preview.get("shows", []):
        show = norm(row.get("show"))
        preview_by_show.setdefault(show, []).extend(row.get("candidate_previews", []))
    # rss_chapter_preview.py emits flat episode rows, not nested candidate_previews.
    # Preserve their feed identity so evidence is attributed to the correct candidate.
    for item in preview.get("episodes", []):
        show = norm(item.get("show"))
        feed_url = _feed_url(item)
        if not show or not feed_url:
            continue
        matched_item = {
            "episode_title": item.get("episode_title") or item.get("title") or "",
            "has_chapters": item.get("has_chapters"),
            "description": item.get("description") or item.get("notes") or "",
            "raw_timestamp_count": item.get("raw_timestamp_count", 0),
            "accepted_timestamp_count": item.get("accepted_timestamp_count", 0),
            "status": item.get("status", ""),
        }
        preview_by_show.setdefault(show, []).append({
            "feed_url": feed_url, "matched": [matched_item],
        })

    review_by_show = {}
    def walk_review(value, inherited_show="", inherited_feed=""):
        if isinstance(value, dict):
            show = value.get("show") or inherited_show
            feed_url = value.get("feed_url") or value.get("url") or inherited_feed
            title = value.get("episode_title") or value.get("title")
            if show and title:
                text = " ".join(str(value.get(field) or "") for field in
                                ("description", "notes", "content", "text"))
                timestamp_lines = max(len(TIMESTAMP.findall(text)),
                                    len(value.get("timestamps", [])) if isinstance(value.get("timestamps"), list) else 0,
                                    int(value.get("timestamp_count", 0) or 0))
                review_by_show.setdefault(norm(show), []).append({
                    "feed_url": feed_url,
                    "episode_title": title,
                    "timestamp_count": timestamp_lines,
                })
            for child in value.values():
                walk_review(child, show, feed_url)
        elif isinstance(value, list):
            for child in value:
                walk_review(child, inherited_show, inherited_feed)
    walk_review(review)

    results_by_show = {}
    for row in episode_results:
        results_by_show.setdefault(norm(row.get("show")), []).append(row)

    registry = []
    for show_row in candidates.get("shows", []):
        show = str(show_row.get("show") or "").strip()
        key = norm(show)
        feeds = []
        seen = set()
        for item in show_row.get("candidates", []):
            url = _feed_url(item)
            if not url or url in seen:
                continue
            seen.add(url)
            feeds.append({
                "url": url,
                "catalog_title": item.get("podcast_title") or item.get("title") or "",
                "artist": item.get("artist") or item.get("author") or "",
                "timestamp_evidence": "UNINSPECTED",
                "matched_episode_count": 0,
                "timestamp_bearing_episode_count": 0,
                "structured_chapter_episode_count": 0,
            })

        for candidate in preview_by_show.get(key, []):
            url = _feed_url(candidate)
            feed = next((item for item in feeds if item["url"] == url), None)
            if feed is None:
                continue
            matched = candidate.get("matched", [])
            feed["matched_episode_count"] = len(matched)
            feed["structured_chapter_episode_count"] = sum(
                bool(item.get("has_chapters")) for item in matched
            )
            feed["timestamp_bearing_episode_count"] = sum(
                max(
                    len(TIMESTAMP.findall(str(item.get("description") or item.get("notes") or ""))),
                    int(item.get("raw_timestamp_count", 0) or 0),
                    int(item.get("accepted_timestamp_count", 0) or 0),
                ) >= 2
                or item.get("status") == "TIMESTAMPS_VALIDATED_AGAINST_AUDIT_DURATION"
                for item in matched
            )
            if feed["structured_chapter_episode_count"]:
                feed["timestamp_evidence"] = "STRUCTURED_CHAPTERS_CONFIRMED"
            elif feed["timestamp_bearing_episode_count"]:
                feed["timestamp_evidence"] = "TIMESTAMPED_NOTES_CONFIRMED"
            elif matched and all(item.get("has_chapters") is False for item in matched):
                feed["timestamp_evidence"] = "NO_STRUCTURED_CHAPTERS_IN_MATCHED_ITEMS"
            elif matched and any(item.get("status") == "EXACT_NOTES_FOUND_NO_USABLE_TIMESTAMPS"
                                  for item in matched):
                feed["timestamp_evidence"] = "CONTENT_REVIEWED_NO_TIMESTAMP_EVIDENCE"

        for feed in feeds:
            if feed["timestamp_evidence"] == "UNINSPECTED":
                prior_rows = [row for row in review_by_show.get(key, [])
                              if row.get("feed_url") == feed["url"]]
                if any(row.get("timestamp_count", 0) >= 2 for row in prior_rows):
                    feed["timestamp_evidence"] = "TIMESTAMPED_NOTES_CONFIRMED"
                    feed["timestamp_bearing_episode_count"] = sum(
                        row.get("timestamp_count", 0) >= 2 for row in prior_rows
                    )
                elif prior_rows:
                    feed["timestamp_evidence"] = "CONTENT_REVIEWED_NO_TIMESTAMP_EVIDENCE"

        if any(f["timestamp_evidence"] in {
            "STRUCTURED_CHAPTERS_CONFIRMED", "TIMESTAMPED_NOTES_CONFIRMED"
        } for f in feeds):
            priority = "HIGH"
        elif feeds:
            priority = "MEDIUM"
        else:
            priority = "MISSING"
        show_results = results_by_show.get(key, [])
        transcript_results = [
            item for item in show_results
            if item.get("status") == "TRANSCRIPT_FOUND_REVIEW_REQUIRED"
        ]
        registry.append({
            "show": show,
            "candidate_feed_count": len(feeds),
            "transcript_found_episode_count": len(transcript_results),
            "timecoded_transcript_episode_count": sum(
                int(item.get("timecoded_segment_count") or 0) > 0
                for item in transcript_results
            ),
            "transcript_sources": sorted({
                str((item.get("source") or {}).get("type") or "")
                for item in transcript_results
                if (item.get("source") or {}).get("type")
            }),
            "timestamp_source_priority": priority,
            "feeds": feeds,
            "episode_result_count": len(results_by_show.get(key, [])),
        })

    registry.sort(key=lambda row: ({"HIGH": 0, "MEDIUM": 1, "MISSING": 2}[row["timestamp_source_priority"]],
                                   norm(row["show"])))
    return {
        "schema_version": 1,
        "read_only": True,
        "media_modified": False,
        "sidecars_written": False,
        "feed_registration": False,
        "conversion_performed": False,
        "show_count": len(registry),
        "feed_count": sum(row["candidate_feed_count"] for row in registry),
        "priority_counts": dict(Counter(row["timestamp_source_priority"] for row in registry)),
        "shows": registry,
    }


def final_state(result, configured_high_value, discovery_complete):
    """Use evidence-aware terminal states; never call missing sources exhausted."""
    if result.get("status") == "CHAPTERS_FOUND":
        return "CHAPTERS_FOUND"
    if result.get("errors") or result.get("review_required"):
        return "REVIEW_REQUIRED"
    if not discovery_complete or not configured_high_value:
        return "SOURCE_DISCOVERY_INCOMPLETE"
    return "HIGH_VALUE_SOURCES_EXHAUSTED"


def load(path):
    if not path:
        return {}
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidates", required=True, type=Path)
    parser.add_argument("--rss-preview", type=Path)
    parser.add_argument("--rss-review", type=Path)
    parser.add_argument("--episode-report", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    protected = {p.resolve() for p in (args.candidates, args.rss_preview,
                                        args.rss_review, args.episode_report) if p}
    if args.output.resolve() in protected:
        parser.error("--output must not overwrite an input")
    report = build_registry(load(args.candidates), load(args.rss_preview),
                            load(args.rss_review),
                            load(args.episode_report).get("episodes", []))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(f"SHOWS={report['show_count']} FEEDS={report['feed_count']}")
    print(f"PRIORITY_COUNTS={json.dumps(report['priority_counts'], sort_keys=True)}")
    print("MEDIA_MODIFIED=NO SIDECARS_WRITTEN=NO FEED_REGISTRATION=NO CONVERSION=NO")
    print(f"REGISTRY={args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
