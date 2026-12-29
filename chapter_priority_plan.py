#!/usr/bin/env python3
"""Read-only deterministic chapter-recovery priority planner.

The planner ranks a local coverage report before any discovery limit is applied.
It never fetches feeds, writes sidecars, or modifies media. Priority shows are
explicit local inputs; filesystem mtime is recorded only as download provenance.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date, datetime, timezone
from pathlib import Path


def identity(value: object) -> str:
    return " ".join(str(value or "").split()).casefold()


def load_priority_shows(values: list[str], path: Path | None) -> set[str]:
    shows = {identity(value) for value in values if identity(value)}
    if path is not None:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            payload = payload.get("priority_shows")
        if not isinstance(payload, list) or any(not isinstance(x, str) or not x.strip() for x in payload):
            raise ValueError("priority-show file must be a JSON array or an object with priority_shows array")
        shows.update(identity(value) for value in payload)
    return shows


def load_cache(path: Path | None) -> set[tuple[str, str, int]]:
    found: set[tuple[str, str, int]] = set()
    if path is None or not path.exists():
        return found
    if not path.is_file():
        raise ValueError(f"cache is not a regular file: {path}")
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"malformed cache JSONL line {number}: {exc}") from exc
        if not isinstance(record, dict):
            continue
        result = record.get("result", {})
        if record.get("cache_version") != 1 or not isinstance(result, dict) or result.get("status") != "CHAPTERS_FOUND":
            continue
        show = identity(result.get("show"))
        title = identity(result.get("episode_title"))
        duration = result.get("duration_seconds")
        if show and title and isinstance(duration, (int, float)) and math.isfinite(float(duration)):
            found.add((show, title, round(float(duration) * 1000)))
    return found


def load_coverage(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("episodes"), list):
        raise ValueError("coverage report must contain an episodes array")
    rows = payload["episodes"]
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"episode {number} is not an object")
        if not identity(row.get("show")) or not identity(row.get("episode_title") or row.get("title")):
            raise ValueError(f"episode {number} is missing show or title")
        duration = row.get("duration_seconds")
        if not isinstance(duration, (int, float)) or isinstance(duration, bool) or not math.isfinite(float(duration)) or duration <= 0:
            raise ValueError(f"episode {number} has invalid duration")
    return rows


def plan(coverage: list[dict], priority_shows: set[str], cache: set[tuple[str, str, int]] | None = None,
         limit: int | None = None) -> dict:
    if limit is not None and limit < 0:
        raise ValueError("limit must be non-negative")
    cache = cache or set()
    ranked = []
    for row in coverage:
        show = str(row["show"]).strip()
        title = str(row.get("episode_title") or row.get("title")).strip()
        duration = float(row["duration_seconds"])
        duration_ms = round(duration * 1000)
        priority = identity(show) in priority_shows
        timestamp_count = max(
            int(row.get("source_chapter_count") or 0),
            int(row.get("note_timestamp_count") or 0),
        )
        has_timestamps = timestamp_count >= 2
        existing = row.get("existing_m4b") or {}
        already_chaptered = (
            isinstance(existing, dict) and int(existing.get("chapter_count") or 0) > 1
        )
        source = str(row.get("source") or "")
        mtime_ns = None
        downloaded_at = ""
        try:
            stat = Path(source).stat() if source else None
            if stat and Path(source).is_file():
                mtime_ns = stat.st_mtime_ns
                downloaded_at = datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat()
        except (OSError, ValueError):
            pass
        cached = any(
            cshow == identity(show) and ctitle == identity(title)
            and abs(cduration - duration_ms) <= 1000
            for cshow, ctitle, cduration in cache
        )
        if priority and has_timestamps:
            tier, reason = 1, "priority show with usable source timestamps"
        elif has_timestamps:
            tier, reason = 2, "usable source timestamps; independent of show priority"
        elif priority:
            tier, reason = 3, "priority show missing timestamps; exhaust free public sources first"
        else:
            tier, reason = 4, "remaining episode; public recovery before transcription"
        if already_chaptered:
            action = "SKIP_ALREADY_CHAPTERED"
        elif has_timestamps:
            action = "REVIEW_SOURCE_TIMESTAMPS"
        elif cached:
            action = "REUSE_DISCOVERY_CACHE"
        else:
            action = "PUBLIC_DISCOVERY"
        pubdate = str(row.get("publication_date") or "")
        try:
            publication_ordinal = date.fromisoformat(pubdate[:10]).toordinal()
        except ValueError:
            publication_ordinal = 0
        # Filesystem mtime is download provenance, never a publication date.
        sort_mtime = -(mtime_ns or 0)
        ranked.append({
            **row,
            "priority_tier": tier,
            "priority_reason": reason,
            "priority_show": priority,
            "timestamp_count": timestamp_count,
            "timestamp_available": has_timestamps,
            "download_mtime_ns": mtime_ns,
            "downloaded_at_utc": downloaded_at,
            "download_time_is_publication_date": False,
            "discovery_cache_status": "HIT" if cached else ("MISS" if cache else "NOT_CHECKED"),
            "next_action": action,
            "_sort": (
                tier,
                sort_mtime if tier in (1, 3) else -publication_ordinal,
                -publication_ordinal if tier in (1, 3) else sort_mtime,
                identity(show), identity(title),
            ),
        })
    ranked.sort(key=lambda item: item["_sort"])
    actionable = [item for item in ranked if item["next_action"] != "SKIP_ALREADY_CHAPTERED"]
    selected_ids = {id(item) for item in (actionable if limit is None else actionable[:limit])}
    selected_count = len(selected_ids)
    for item in ranked:
        item.pop("_sort", None)
        item["selected_for_processing"] = id(item) in selected_ids
    counts = {str(tier): sum(row["priority_tier"] == tier for row in ranked) for tier in range(1, 5)}
    return {
        "report_version": 1,
        "read_only": True,
        "media_modified": False,
        "sidecars_written": False,
        "priority_shows": sorted(priority_shows),
        "episodes_ranked": len(ranked),
        "actionable_episodes": len(actionable),
        "episodes_selected": selected_count,
        "deferred_after_limit": len(actionable) - selected_count,
        "tier_counts": counts,
        "limit_applied_after_ranking": True,
        "episodes": ranked,
        "next_step": "Process selected rows in order; reuse validated cache, review source timestamps, and exhaust free public discovery before transcription.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("coverage_json", type=Path)
    parser.add_argument("--priority-show", action="append", default=[], metavar="SHOW")
    parser.add_argument("--priority-shows-file", type=Path)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        protected = {args.coverage_json.resolve()}
        if args.cache:
            protected.add(args.cache.resolve())
        if args.priority_shows_file:
            protected.add(args.priority_shows_file.resolve())
        if args.report.resolve() in protected:
            raise ValueError("--report must differ from every input file")
        priority = load_priority_shows(args.priority_show, args.priority_shows_file)
        cache = load_cache(args.cache)
        result = plan(load_coverage(args.coverage_json), priority, cache, args.limit)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"EPISODES_RANKED={result['episodes_ranked']}")
        print(f"ACTIONABLE_EPISODES={result['actionable_episodes']}")
        print(f"EPISODES_SELECTED={result['episodes_selected']}")
        print(f"DEFERRED_AFTER_LIMIT={result['deferred_after_limit']}")
        for tier, count in result["tier_counts"].items():
            print(f"PRIORITY_TIER_{tier}={count}")
        print("READ_ONLY=TRUE MEDIA_MODIFIED=FALSE SIDECARS_WRITTEN=FALSE")
        print(f"REPORT={args.report}")
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
