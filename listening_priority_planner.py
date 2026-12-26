#!/usr/bin/env python3
"""Read-only show/listening/download priority planner for chapter recovery."""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path


def normalize_show(value: object) -> str:
    text = re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold())
    text = " ".join(text.split())
    if text.startswith("the "):
        text = text[4:]
    return text


def load_priority_config(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("shows"), list):
        raise ValueError("priority config must be version 1 with a shows array")
    aliases: dict[str, dict] = {}
    for index, item in enumerate(data["shows"], 1):
        if not isinstance(item, dict):
            raise ValueError(f"priority show {index} must be an object")
        name = str(item.get("name") or "").strip()
        seconds = item.get("listening_seconds")
        if not name or not isinstance(seconds, int) or isinstance(seconds, bool) or seconds <= 0:
            raise ValueError(f"priority show {index} needs a name and positive integer listening_seconds")
        names = [name, *item.get("aliases", [])]
        for alias in names:
            key = normalize_show(alias)
            if not key:
                raise ValueError(f"priority show {name!r} has an empty alias")
            if key in aliases and aliases[key]["name"] != name:
                raise ValueError(f"ambiguous priority alias {alias!r}")
            aliases[key] = {"name": name, "listening_seconds": seconds}
    recent_days = data.get("recent_download_days", 30)
    if not isinstance(recent_days, int) or isinstance(recent_days, bool) or recent_days < 1:
        raise ValueError("recent_download_days must be a positive integer")
    return {"aliases": aliases, "show_count": len(data["shows"]),
            "recent_download_days": recent_days}


def load_cache(path: Path | None) -> list[dict]:
    if path is None or not path.exists():
        return []
    if not path.is_file():
        raise ValueError(f"cache path is not a regular file: {path}")
    records = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"cache line {line_no} is malformed: {exc}") from exc
        result = record.get("result") if isinstance(record, dict) else None
        if (isinstance(record, dict) and record.get("cache_version") == 1
                and isinstance(result, dict) and result.get("status") == "CHAPTERS_FOUND"):
            records.append(result)
    return records


def cached_match(row: dict, records: list[dict], tolerance: float = 5.0) -> dict | None:
    show = normalize_show(row.get("show"))
    title = " ".join(str(row.get("episode_title") or row.get("title") or "").split()).casefold()
    try:
        duration = float(row.get("duration_seconds"))
    except (TypeError, ValueError):
        return None
    matches = []
    for item in records:
        if normalize_show(item.get("show")) != show:
            continue
        cached_title = " ".join(str(item.get("episode_title") or item.get("title") or "").split()).casefold()
        if cached_title != title:
            continue
        try:
            delta = abs(float(item.get("duration_seconds")) - duration)
        except (TypeError, ValueError):
            continue
        if delta <= tolerance and len(item.get("chapters") or []) >= 2:
            matches.append(item)
    return matches[0] if len(matches) == 1 else None


def download_timestamp(source: object) -> tuple[float | None, str]:
    raw = str(source or "").strip()
    if not raw:
        return None, "missing_source_path"
    path = Path(raw).expanduser()
    try:
        stat = path.stat()
    except OSError:
        return None, "source_path_unavailable"
    if not path.is_file():
        return None, "source_not_a_file"
    if not math.isfinite(stat.st_mtime) or stat.st_mtime <= 0:
        return None, "invalid_source_mtime"
    return stat.st_mtime, "source_file_mtime_download_provenance"


def _timestamp_count(row: dict) -> int:
    try:
        notes = int(row.get("note_timestamp_count") or row.get("chapter_timestamps") or 0)
        embedded = int(row.get("source_chapter_count") or len(row.get("source_chapters") or []))
    except (TypeError, ValueError):
        return 0
    return max(0, notes, embedded)


def plan(coverage_path: Path, config_path: Path, cache_path: Path | None = None,
         limit: int | None = None, now: datetime | None = None) -> dict:
    if limit is not None and limit < 1:
        raise ValueError("limit must be at least 1")
    config = load_priority_config(config_path)
    payload = json.loads(coverage_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("episodes"), list):
        raise ValueError("coverage report must contain an episodes array")
    cache = load_cache(cache_path)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    recent_cutoff = now.timestamp() - config["recent_download_days"] * 86400
    rows = []
    for index, row in enumerate(payload["episodes"]):
        if not isinstance(row, dict):
            raise ValueError(f"coverage episode {index + 1} must be an object")
        show = str(row.get("show") or "").strip()
        title = str(row.get("episode_title") or row.get("title") or "").strip()
        if not show or not title:
            raise ValueError(f"coverage episode {index + 1} is missing show or title")
        priority = config["aliases"].get(normalize_show(show))
        listening_seconds = priority["listening_seconds"] if priority else 0
        downloaded_at, download_source = download_timestamp(row.get("source"))
        cache_hit = cached_match(row, cache)
        note_count = _timestamp_count(row)
        existing = row.get("existing_m4b") or {}
        already_chaptered = (str(row.get("status") or "") == "ALREADY_CHAPTERED"
                             or int(existing.get("chapter_count") or 0) > 1)
        coverage_status = str(row.get("status") or "UNKNOWN")
        # Timestamp counts alone are not proof: NEEDS_REVIEW rows can contain
        # timestamp-looking text that failed the source audit's validation.
        has_published = note_count >= 2 and coverage_status == "SOURCE_CHAPTERS_AVAILABLE"
        has_usable = has_published or cache_hit is not None
        is_recent_download = downloaded_at is not None and downloaded_at >= recent_cutoff
        if already_chaptered:
            tier, tier_name, reason, action = (0, "ALREADY_COMPLETE", "existing_chaptered_m4b", "SKIP_EXISTING_OUTPUT")
        elif existing:
            # Review holds are intentionally last: they are not actionable work
            # and must never block episodes that can be built or recovered.
            tier, tier_name, reason, action = (5, "OUTPUT_REVIEW_HOLD", "matched_existing_output_requires_validation_before_rebuild", "HOLD_FOR_REVIEW")
        elif coverage_status in ("NEEDS_REVIEW", "FAILED_OR_BLOCKED"):
            tier, tier_name, reason, action = (6, "SOURCE_REVIEW_HOLD", "coverage_report_requires_manual_review", "HOLD_FOR_REVIEW")
        elif has_usable and priority and is_recent_download:
            tier, tier_name, reason, action = (1, "PRIORITY_SHOW_TIMESTAMPED", "priority_show_with_usable_chapters_and_recent_verified_download_mtime", "BUILD_OR_IMPORT_CHAPTERS")
        elif has_usable:
            tier, tier_name, reason, action = (2, "OTHER_TIMESTAMPED", "usable_chapters_available_outside_recent_priority_evidence", "BUILD_OR_IMPORT_CHAPTERS")
        elif priority:
            tier, tier_name, reason, action = (3, "PRIORITY_SHOW_RECOVERY", "priority_show_needs_public_recovery_before_transcription", "PUBLIC_DISCOVERY_THEN_TRANSCRIPTION")
        else:
            tier, tier_name, reason, action = (4, "GENERAL_RECOVERY", "non_priority_episode_needs_recovery", "PUBLIC_DISCOVERY_LAST_RESORT_TRANSCRIPTION")
        rows.append({
            "show": show, "episode_title": title, "source": str(row.get("source") or ""),
            "tier": tier, "tier_name": tier_name, "reason": reason, "next_action": action,
            "listening_priority_seconds": listening_seconds,
            "priority_show": bool(priority),
            "download_timestamp": datetime.fromtimestamp(downloaded_at, timezone.utc).isoformat() if downloaded_at else None,
            "download_timestamp_source": download_source,
            "published_timestamp_count": note_count,
            "cached_chapters": bool(cache_hit),
            "cached_chapter_count": len(cache_hit.get("chapters") or []) if cache_hit else 0,
            "existing_output_status": "ALREADY_CHAPTERED" if already_chaptered else ("EXISTS_NEEDS_REVIEW" if existing else "NO_MATCHED_OUTPUT"),
            "publication_date": row.get("publication_date"),
            "publication_date_source": row.get("publication_date_source") or "",
            "_sort_download": downloaded_at or 0,
        })
    rows.sort(key=lambda item: (
        item["tier"],
        -item["listening_priority_seconds"] if item["tier"] in (1, 3) else 0,
        -item["_sort_download"],
        normalize_show(item["show"]),
        item["episode_title"].casefold(),
    ))
    for item in rows:
        item.pop("_sort_download", None)
    selected = rows if limit is None else rows[:limit]
    return {
        "planner_version": 1, "read_only": True, "media_modified": False,
        "sidecars_written": False, "cache_written": False,
        "coverage_source": str(coverage_path), "priority_config": str(config_path),
        "priority_shows": config["show_count"], "recent_download_days": config["recent_download_days"],
        "episodes_scanned": len(rows),
        "limit": limit, "selected": len(selected), "deferred": len(rows) - len(selected),
        "counts": {name: sum(item["tier_name"] == name for item in rows) for name in (
            "ALREADY_COMPLETE", "OUTPUT_REVIEW_HOLD", "SOURCE_REVIEW_HOLD",
            "PRIORITY_SHOW_TIMESTAMPED", "OTHER_TIMESTAMPED",
            "PRIORITY_SHOW_RECOVERY", "GENERAL_RECOVERY")},
        "episodes": selected,
        "deferred_episodes": [{"show": item["show"], "episode_title": item["episode_title"], "tier": item["tier"]}
                              for item in rows[len(selected):]],
        "next_step": "Review this read-only ordering; do not invoke discovery or conversion from planner mode.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("coverage_json", type=Path)
    parser.add_argument("--priority-config", type=Path, required=True)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    try:
        report = plan(args.coverage_json, args.priority_config, args.cache, args.limit)
        rendered = json.dumps(report, ensure_ascii=False, indent=2)
        if args.report:
            protected = {args.coverage_json.resolve(), args.priority_config.resolve()}
            if args.cache:
                protected.add(args.cache.resolve())
            if args.report.resolve() in protected:
                raise ValueError("--report must differ from all inputs")
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(rendered + "\n", encoding="utf-8")
        print(rendered)
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
