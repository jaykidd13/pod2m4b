#!/usr/bin/env python3
"""Cached, resumable public chapter and transcript discovery for a batch report.

Publisher RSS/pages and chaptered video descriptions are checked first.
The free public transcript index is queried only afterward. Successful
chapter and transcript evidence can be cached; no media or sidecars are written.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import listening_priority_planner
import rss_chapter_preview
import youtube_chapter_discovery
import official_episode_page_discovery
import podcast_transcript_sources
import youtube_episode_search


def identity(value: object) -> str:
    return " ".join(str(value or "").split()).casefold()


def prioritize_discovery_rows(rows: list[dict], coverage_path: Path) -> list[dict]:
    """Order missing-chapter work by the user's configured listening priority.

    The priority planner is read-only. Apply the episode limit only after
    ordering so early rows in an audit cannot starve higher-priority shows.
    """
    config_path = Path(__file__).with_name("listening_priority.json")
    plan = listening_priority_planner.plan(
        coverage_path, config_path, cache_path=None, limit=None
    )
    rank = {}
    for item in plan.get("episodes", []):
        key = (
            listening_priority_planner.normalize_show(item.get("show")),
            identity(item.get("episode_title")),
        )
        rank.setdefault(key, (
            int(item.get("tier", 99)),
            -int(item.get("listening_priority_seconds", 0)),
        ))
    indexed = list(enumerate(rows))
    indexed.sort(key=lambda pair: (
        rank.get((
            listening_priority_planner.normalize_show(pair[1].get("show")),
            identity(pair[1].get("episode_title", pair[1].get("title"))),
        ), (99, 0)),
        pair[0],
    ))
    return [row for _index, row in indexed]


def episode_key(row: dict, feed_url: str = "", youtube: dict | None = None,
               public_description: dict | None = None) -> str:
    youtube = youtube or {}
    public_description = public_description or {}
    description_text = str(public_description.get("description") or "")
    material = {
        "show": identity(row.get("show")),
        "title": identity(row.get("episode_title", row.get("title"))),
        "duration_ms": round(float(row.get("duration_seconds") or 0) * 1000),
        "feed_url": feed_url.strip(),
        "youtube_url": str(youtube.get("url") or "").strip(),
        "youtube_title": identity(youtube.get("video_title")),
        "public_description_url": str(public_description.get("source_url") or "").strip(),
        "public_description_video_url": str(public_description.get("video_url") or "").strip(),
        "public_description_title": identity(public_description.get("video_title")),
        "public_description_duration": public_description.get("video_duration_seconds"),
        "public_description_sha256": hashlib.sha256(description_text.encode("utf-8")).hexdigest(),
    }
    encoded = json.dumps(material, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def load_coverage(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("episodes"), list):
        raise ValueError("coverage report must contain an episodes array")
    rows = payload["episodes"]
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"coverage episode {index} is not an object")
        if not str(row.get("show") or "").strip() or not str(
            row.get("episode_title") or row.get("title") or ""
        ).strip():
            raise ValueError(f"coverage episode {index} is missing show or title")
        duration = row.get("duration_seconds")
        if (not isinstance(duration, (int, float)) or isinstance(duration, bool)
                or not math.isfinite(float(duration)) or float(duration) <= 0):
            raise ValueError(f"coverage episode {index} has invalid duration")
    return rows


def parse_feeds(values: list[str]) -> dict[str, str]:
    feeds: dict[str, str] = {}
    from urllib.parse import urlparse
    for value in values:
        show, sep, url = value.partition("=")
        show, url = show.strip(), url.strip()
        parsed = urlparse(url)
        if not sep or not show or parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"invalid --feed mapping: {value!r}")
        if show in feeds and feeds[show] != url:
            raise ValueError(f"conflicting RSS feeds for show: {show}")
        feeds[show] = url
    return feeds


def load_youtube_map(path: Path | None) -> dict:
    if path is None:
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("YouTube map must be a JSON object keyed by exact show name")
    for show, episodes in data.items():
        if not isinstance(show, str) or not show.strip() or not isinstance(episodes, dict):
            raise ValueError("YouTube map entries must be show -> episode-title -> object")
        for title, item in episodes.items():
            if not isinstance(title, str) or not title.strip() or not isinstance(item, dict):
                raise ValueError("YouTube episode mappings must be titled objects")
            if not str(item.get("url") or "").strip() or not str(
                item.get("video_title") or ""
            ).strip():
                raise ValueError(f"YouTube mapping for {show} / {title} needs url and video_title")
    return data


def load_public_description_map(path: Path | None) -> dict:
    """Load explicit, curated public-page descriptions keyed by exact episode identity."""
    if path is None:
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("public description map must be a JSON object keyed by exact show name")
    for show, episodes in data.items():
        if not isinstance(show, str) or not show.strip() or not isinstance(episodes, dict):
            raise ValueError("public description entries must be show -> episode-title -> object")
        for title, item in episodes.items():
            if not isinstance(title, str) or not title.strip() or not isinstance(item, dict):
                raise ValueError("public description mappings must be titled objects")
            required = ("source_url", "video_url", "video_title", "video_duration_seconds", "description")
            if any(item.get(key) in (None, "") for key in required):
                raise ValueError(f"public description mapping for {show} / {title} is incomplete")
            for key in ("source_url", "video_url"):
                from urllib.parse import urlparse
                parsed = urlparse(str(item[key]))
                if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                    raise ValueError(f"public description {key} must be an HTTP(S) URL")
            duration = item["video_duration_seconds"]
            if (not isinstance(duration, (int, float)) or isinstance(duration, bool)
                    or not math.isfinite(float(duration)) or float(duration) <= 0):
                raise ValueError("public description video duration must be finite and positive")
            if not isinstance(item["description"], str):
                raise ValueError("public description text must be a string")
    return data


POSITIVE_CACHE_TTL_SECONDS = 30 * 24 * 60 * 60
NEGATIVE_CACHE_TTL_SECONDS = 7 * 24 * 60 * 60


def cache_ttl_seconds(result: dict) -> int | None:
    status = result.get("status")
    if status in {"CHAPTERS_FOUND", "TRANSCRIPT_FOUND_REVIEW_REQUIRED"}:
        return POSITIVE_CACHE_TTL_SECONDS
    if status == "NO_PUBLIC_CHAPTERS_FOUND" and not result.get("errors"):
        return NEGATIVE_CACHE_TTL_SECONDS
    return None


def load_cache(path: Path | None) -> dict[str, dict]:
    cache: dict[str, dict] = {}
    if path is None or not path.exists():
        return cache
    if not path.is_file():
        raise ValueError(f"cache path is not a regular file: {path}")
    now = datetime.now(timezone.utc)
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"cache JSONL line {line_number} is malformed: {exc}") from exc
        if not isinstance(row, dict) or row.get("cache_version") != 1:
            raise ValueError(f"cache JSONL line {line_number} has an unsupported record")
        key, result = row.get("key"), row.get("result")
        if not isinstance(key, str) or not isinstance(result, dict):
            continue
        expires_at = row.get("expires_at")
        if expires_at:
            try:
                expiry = datetime.fromisoformat(str(expires_at))
                if expiry.tzinfo is None:
                    expiry = expiry.replace(tzinfo=timezone.utc)
            except ValueError as exc:
                raise ValueError(
                    f"cache JSONL line {line_number} has an invalid expiry: {exc}"
                ) from exc
            if expiry <= now:
                cache.pop(key, None)
                continue
        status = result.get("status")
        if status in {"CHAPTERS_FOUND", "TRANSCRIPT_FOUND_REVIEW_REQUIRED"}:
            cache[key] = result
        elif status == "NO_PUBLIC_CHAPTERS_FOUND" and expires_at:
            cache[key] = result
        else:
            cache.pop(key, None)
    return cache


def append_cache(
    path: Path, key: str, result: dict, ttl_seconds: int | None = None
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    record = {
        "cache_version": 1,
        "key": key,
        "cached_at": now.isoformat(),
        "result": result,
    }
    if ttl_seconds is not None:
        if isinstance(ttl_seconds, bool) or ttl_seconds <= 0:
            raise ValueError("cache TTL must be a positive integer")
        record["expires_at"] = (now + timedelta(seconds=ttl_seconds)).isoformat()
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")


def discover_rss(row: dict, feed_url: str, timeout: int) -> dict | None:
    title = str(row.get("episode_title") or row.get("title") or "").strip()
    show = str(row.get("show") or "").strip()
    preview = rss_chapter_preview.pod2m4b._pod2m4b_preview_rss_matches(
        feed_url, [title], timeout=timeout
    )
    if not preview.get("complete"):
        raise RuntimeError("RSS feed preview was incomplete")
    if preview.get("ambiguous"):
        raise RuntimeError("RSS feed contains ambiguous duplicate exact episode titles")
    if len(preview.get("matched", [])) != 1:
        return None
    rss_date = str(preview["matched"][0].get("publication_date") or "").strip()
    audit_date = str(row.get("publication_date") or "").strip()
    if audit_date and audit_date.casefold() not in {"unknown date", "unknown", "none"}:
        if rss_date and rss_date != audit_date:
            raise RuntimeError(
                f"RSS publication date mismatch: audit={audit_date!r}, feed={rss_date!r}"
            )
    notes = rss_chapter_preview.inspect_episode({
        "show": show, "title": title,
        "duration_seconds": float(row["duration_seconds"]),
    }, feed_url)
    if notes.get("status") != "TIMESTAMPS_VALIDATED_AGAINST_AUDIT_DURATION":
        return None
    chapters = [
        {"start_seconds": item["time_seconds"], "title": item["label"]}
        for item in notes.get("chapters", [])
    ]
    if len(chapters) < 2 or chapters[0]["start_seconds"] != 0:
        return None
    return {
        "status": "CHAPTERS_FOUND",
        "show": show,
        "episode_title": title,
        "duration_seconds": float(row["duration_seconds"]),
        "local_duration_seconds": float(row["duration_seconds"]),
        "source": {
            "type": "RSS timestamped show notes",
            "url": feed_url,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "match_method": "unique_exact_rss_episode_title",
            "duration_basis": "timestamps_checked_against_verified_local_audio_duration",
        },
        "chapters": chapters,
        "chapter_count": len(chapters),
        "review_required": True,
        "sidecar_written": False,
    }


def discover_youtube(row: dict, mapping: dict, yt_dlp: str, timeout: int,
                     duration_tolerance: float) -> dict | None:
    show = str(row.get("show") or "").strip()
    title = str(row.get("episode_title") or row.get("title") or "").strip()
    show_map = mapping.get(show, {})
    item = show_map.get(title)
    if item is None:
        return None
    executable = shutil.which(yt_dlp)
    if not executable:
        raise RuntimeError(f"yt-dlp executable not found: {yt_dlp}")
    url = str(item["url"])
    completed = subprocess.run(
        [executable, "--quiet", "--no-warnings", "--skip-download",
         "--dump-single-json", "--no-playlist", url],
        check=True, capture_output=True, text=True, timeout=timeout,
    )
    info = json.loads(completed.stdout)
    payload = youtube_chapter_discovery.build_payload(
        info, url, show, str(item["video_title"]),
        float(row["duration_seconds"]), duration_tolerance,
    )
    return {
        "status": "CHAPTERS_FOUND",
        "show": show,
        "episode_title": title,
        "duration_seconds": float(row["duration_seconds"]),
        "local_duration_seconds": float(row["duration_seconds"]),
        "source": payload["source"],
        "chapters": [
            {"start_seconds": item["start"], "title": item["title"]}
            for item in payload["chapters"]
        ],
        "chapter_count": len(payload["chapters"]),
        "review_required": True,
        "sidecar_written": False,
    }


def discover_public_description(row: dict, mapping: dict,
                                duration_tolerance: float) -> dict | None:
    """Validate a curated public mirror description against exact video identity and local duration."""
    show = str(row.get("show") or "").strip()
    title = str(row.get("episode_title") or row.get("title") or "").strip()
    item = mapping.get(show, {}).get(title)
    if item is None:
        return None
    video_url = str(item["video_url"])
    info = {
        "id": youtube_chapter_discovery.video_id(video_url),
        "title": str(item["video_title"]),
        "duration": float(item["video_duration_seconds"]),
        "description": str(item["description"]),
        "webpage_url": video_url,
    }
    payload = youtube_chapter_discovery.build_payload(
        info, video_url, show, str(item["video_title"]),
        float(row["duration_seconds"]), duration_tolerance,
    )
    source = dict(payload["source"])
    source.update({
        "type": "Public mirrored description chapters",
        "url": str(item["source_url"]),
        "video_url": video_url,
        "match_method": "exact_show_episode_mapping_video_id_title_and_duration",
        "description_provenance": "curated_public_page_snapshot",
    })
    return {
        "status": "CHAPTERS_FOUND",
        "show": show,
        "episode_title": title,
        "duration_seconds": float(row["duration_seconds"]),
        "local_duration_seconds": float(row["duration_seconds"]),
        "source": source,
        "chapters": [
            {"start_seconds": chapter["start"], "title": chapter["title"]}
            for chapter in payload["chapters"]
        ],
        "chapter_count": len(payload["chapters"]),
        "review_required": True,
        "sidecar_written": False,
    }


def discover_one(row: dict, feed_url: str, youtube: dict, yt_dlp: str,
                 timeout: int, duration_tolerance: float,
                 public_descriptions: dict | None = None) -> dict:
    """Discover chapters and distinguish a completed search from no search."""
    errors = []
    attempted = []
    rejected_sources = []
    show = str(row.get("show") or "").strip()
    title = str(row.get("episode_title") or row.get("title") or "").strip()

    if feed_url:
        attempted.append("rss_show_notes")
        try:
            found = discover_rss(row, feed_url, timeout)
            if found:
                return found
        except Exception as exc:
            errors.append({"source": "rss", "error": str(exc)})

        # RSS item link -> exact publisher episode page. The CLI's shared
        # fetch_cache also caches this module's urllib requests, so each feed
        # is downloaded once per run even when many episodes use it.
        attempted.append("official_episode_page")
        try:
            found = official_episode_page_discovery.discover(row, feed_url, timeout)
            if found:
                return found
        except Exception as exc:
            entry = {"source": "official_episode_page", "error": str(exc)}
            reason_code = getattr(exc, "reason_code", "")
            if reason_code:
                entry["reason_code"] = reason_code
                entry["recoverable_review"] = True
                entry["review_details"] = getattr(exc, "details", {})
            errors.append(entry)

    description_item = (public_descriptions or {}).get(show, {}).get(title)
    if description_item is not None:
        attempted.append("public_mirrored_description")
        try:
            found = discover_public_description(
                row, public_descriptions or {}, duration_tolerance
            )
            if found:
                return found
        except Exception as exc:
            errors.append({"source": "public_description", "error": str(exc)})

    youtube_item = (youtube or {}).get(show, {}).get(title)
    if youtube_item is not None:
        attempted.append("mapped_youtube_description")
        try:
            found = discover_youtube(
                row, youtube, yt_dlp, timeout, duration_tolerance
            )
            if found:
                return found
        except Exception as exc:
            errors.append({"source": "youtube", "error": str(exc)})

    # Free automatic search is bounded to eight YouTube results. It is
    # optional: do not turn an otherwise completed RSS/page search into an
    # error merely because yt-dlp is not installed on this device.
    automatic_youtube_available = bool(shutil.which(yt_dlp))
    if automatic_youtube_available:
        attempted.append("automatic_youtube_search")
        try:
            found = youtube_episode_search.discover(
                row, yt_dlp, timeout, duration_tolerance
            )
            if found:
                return found
        except Exception as exc:
            errors.append({"source": "automatic_youtube_search", "error": str(exc)})

    # Public transcript indexes are the final cloud-research step after
    # publisher timestamps, official pages, and public video descriptions.
    # Reuse the existing transcript parser; a transcript is review evidence,
    # never a chapter artifact or conversion authorization.
    attempted.append("public_transcript_index_podcasttranscript_ai")
    try:
        candidate = podcast_transcript_sources.search_candidate(
            row, timeout, duration_tolerance, feed_url=feed_url
        )
        if candidate:
            description = str(candidate.get("description") or "")
            mirrored_chapters = rss_chapter_preview.pod2m4b.timestamp_items(
                description, float(row["duration_seconds"])
            )
            if len(mirrored_chapters) >= 2:
                return {
                    "status": "CHAPTERS_FOUND",
                    "show": show,
                    "episode_title": title,
                    "duration_seconds": float(row["duration_seconds"]),
                    "source": {
                        "type": "Public mirrored publisher show notes",
                        "url": candidate["source_url"],
                        "provider": "PodcastTranscript.ai public library",
                        "match_method": candidate["match_method"],
                        "description_provenance": "publisher_notes_mirrored_by_public_transcript_library",
                        "rss_enclosure_url": candidate.get("rss_enclosure_url", ""),
                        "audio_url": candidate.get("audio_url", ""),
                    },
                    "chapters": [
                        {"start_seconds": round(start_ms / 1000, 3), "title": label}
                        for start_ms, label in mirrored_chapters
                    ],
                    "chapter_count": len(mirrored_chapters),
                    "review_required": True,
                    "sidecar_written": False,
                    "media_modified": False,
                }
            found = podcast_transcript_sources.fetch_transcript(
                candidate, row, timeout
            )
            if found and found.get("status") == "TRANSCRIPT_REJECTED_DURATION_MISMATCH":
                rejected_sources.append({
                    "source": found.get("source", {}),
                    "reason": found.get("reason", "transcript duration mismatch"),
                })
            elif found:
                return found
    except Exception as exc:
        errors.append({"source": "public_transcript_index_podcasttranscript_ai",
                       "error": str(exc)})

    # A missing feed/map is not evidence that public notes do not exist.
    # Reserve NO_PUBLIC_CHAPTERS_FOUND for episodes where at least one
    # configured source was actually queried and all queried sources completed.
    status = "NEEDS_REVIEW" if errors or not attempted else "NO_PUBLIC_CHAPTERS_FOUND"
    return {
        "status": status,
        "show": row.get("show", ""),
        "episode_title": row.get("episode_title", row.get("title", "")),
        "attempted_sources": attempted,
        "unconfigured_sources": [
            source for source, configured in (
                ("rss_show_notes", bool(feed_url)),
                ("public_mirrored_description", description_item is not None),
                ("mapped_youtube_description", youtube_item is not None),
                ("automatic_youtube_search", automatic_youtube_available),
                ("public_transcript_index_podcasttranscript_ai", True),
            ) if not configured
        ],
        "errors": errors,
        "rejected_sources": rejected_sources,
        "review_required": True,
        "sidecar_written": False,
    }


def build_report(coverage_path: Path, feeds: dict[str, str], youtube_map: dict,
                 cache_path: Path | None = None, save_cache: bool = False,
                 refresh: bool = False, limit: int = 50, yt_dlp: str = "yt-dlp",
                 timeout: int = 90, duration_tolerance: float = 90.0,
                 public_descriptions: dict | None = None) -> dict:
    if limit < 1 or timeout < 1 or duration_tolerance < 0:
        raise ValueError("limit/timeout must be positive and duration tolerance non-negative")
    if save_cache and cache_path is None:
        raise ValueError("--save-cache requires --cache PATH")
    rows = load_coverage(coverage_path)
    cache = {} if refresh else load_cache(cache_path)
    queue = prioritize_discovery_rows(
        [row for row in rows if row.get("status") == "NEEDS_PUBLIC_DISCOVERY"],
        coverage_path,
    )
    selected, deferred = [], []
    fresh_selected = 0
    for row in queue:
        title = str(row.get("episode_title") or row.get("title") or "").strip()
        show = str(row.get("show") or "").strip()
        feed_url = feeds.get(show, "")
        yt = youtube_map.get(show, {}).get(title, {})
        description = (public_descriptions or {}).get(show, {}).get(title, {})
        key = episode_key(row, feed_url, yt, description)
        if not refresh and key in cache:
            selected.append(row)
        elif fresh_selected < limit:
            selected.append(row)
            fresh_selected += 1
        else:
            deferred.append(row)
    results = []
    for row in selected:
        title = str(row.get("episode_title") or row.get("title") or "").strip()
        show = str(row.get("show") or "").strip()
        feed_url = feeds.get(show, "")
        yt = youtube_map.get(show, {}).get(title, {})
        description = (public_descriptions or {}).get(show, {}).get(title, {})
        key = episode_key(row, feed_url, yt, description)
        if key in cache:
            result = dict(cache[key])
            result["cache_status"] = "HIT"
        else:
            result = discover_one(
                row, feed_url, youtube_map, yt_dlp, timeout, duration_tolerance,
                public_descriptions,
            )
            result["cache_status"] = "MISS"
            ttl_seconds = cache_ttl_seconds(result)
            if save_cache and ttl_seconds is not None:
                append_cache(cache_path, key, result, ttl_seconds)
        result["cache_key"] = key
        results.append(result)
    counts = {}
    for result in results:
        status = result["status"]
        counts[status] = counts.get(status, 0) + 1
    return {
        "discovery_version": 1,
        "read_only": True,
        "media_modified": False,
        "sidecars_written": False,
        "cache_written": bool(save_cache and any(
            item["cache_status"] == "MISS" and cache_ttl_seconds(item) is not None
            for item in results
        )),
        "cache_mode": "REFRESH" if refresh else "READ_WRITE" if save_cache else "READ_ONLY",
        "coverage_report": str(coverage_path),
        "queued_for_discovery": len(queue),
        "processed": len(results),
        "deferred_for_resume": len(deferred),
        "counts": counts,
        "episodes": results,
        "deferred": [
            {"show": row.get("show"), "episode_title": row.get("episode_title", row.get("title"))}
            for row in deferred
        ],
        "next_step": (
            "Review CHAPTERS_FOUND results, then pass approved JSON through "
            "public_chapter_import.py; this command never creates sidecars."
        ),
    }


def combine_source_timelines(source_items: list[dict]) -> dict:
    """Build one ordered timeline while preserving each source boundary.

    Each source's show-note timestamps stay relative to that source. They are
    offset by the cumulative duration of preceding source items. If a source
    has a show-note chapter at zero, its title is combined with the source
    boundary label so both pieces of information survive without duplicate
    timestamps that the FFmetadata importer would correctly reject.
    """
    if not isinstance(source_items, list) or not source_items:
        raise ValueError("at least one source item is required")
    combined = []
    cumulative_ms = 0
    for index, source in enumerate(source_items, 1):
        if not isinstance(source, dict):
            raise ValueError(f"source item {index} must be an object")
        title = str(source.get("episode_title") or source.get("title") or "").strip()
        duration = source.get("duration_seconds")
        if not title:
            raise ValueError(f"source item {index} has no title")
        if (not isinstance(duration, (int, float)) or isinstance(duration, bool)
                or not math.isfinite(float(duration)) or float(duration) <= 0):
            raise ValueError(f"source item {index} has invalid duration")
        duration_ms = round(float(duration) * 1000)
        chapters = source.get("chapters") or []
        if not isinstance(chapters, list):
            raise ValueError(f"source item {index} chapters must be an array")
        normalized = []
        previous_ms = -1
        for chapter_index, chapter in enumerate(chapters, 1):
            if not isinstance(chapter, dict):
                raise ValueError(f"source item {index} chapter {chapter_index} must be an object")
            label = " ".join(str(chapter.get("title") or "").split())
            start = chapter.get("start_seconds")
            if not label or not isinstance(start, (int, float)) or isinstance(start, bool):
                raise ValueError(f"source item {index} chapter {chapter_index} is incomplete")
            if not math.isfinite(float(start)) or float(start) < 0 or float(start) >= duration_ms / 1000:
                raise ValueError(f"source item {index} chapter {chapter_index} is outside its duration")
            start_ms = round(float(start) * 1000)
            if start_ms <= previous_ms:
                raise ValueError(f"source item {index} chapter timestamps are not strictly increasing")
            normalized.append({"start_ms": start_ms, "title": label})
            previous_ms = start_ms

        boundary_title = f"Source: {title}"
        if normalized and normalized[0]["start_ms"] == 0:
            first = normalized.pop(0)
            boundary_title = f"{boundary_title} — {first['title']}"
        combined.append({
            "start_ms": cumulative_ms,
            "start_seconds": cumulative_ms / 1000,
            "title": boundary_title,
            "source_boundary": True,
        })
        for chapter in normalized:
            combined_ms = cumulative_ms + chapter["start_ms"]
            combined.append({
                "start_ms": combined_ms,
                "start_seconds": combined_ms / 1000,
                "title": chapter["title"],
                "source_boundary": False,
            })
        cumulative_ms += duration_ms

    starts = [item["start_ms"] for item in combined]
    if any(right <= left for left, right in zip(starts, starts[1:])):
        raise ValueError("combined source timeline contains duplicate or unordered chapter starts")
    return {
        "duration_ms": cumulative_ms,
        "duration_seconds": cumulative_ms / 1000,
        "chapters": combined,
        "source_item_count": len(source_items),
        "read_only": True,
        "media_modified": False,
        "sidecars_written": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("coverage_json", type=Path)
    parser.add_argument("--feed", action="append", default=[], metavar="SHOW=URL")
    parser.add_argument("--youtube-map", type=Path,
                        help="JSON: {show: {exact_episode_title: {url, video_title}}}")
    parser.add_argument("--description-map", type=Path,
                        help="JSON of curated public descriptions keyed by exact show and episode title")
    parser.add_argument("--cache", type=Path, help="append-only JSONL success cache")
    parser.add_argument("--save-cache", action="store_true",
                        help="append validated discoveries to --cache; default is read-only")
    parser.add_argument("--refresh", action="store_true",
                        help="ignore existing cache entries and query public sources again")
    parser.add_argument("--limit", type=int, default=50,
                        help="maximum missing episodes per run; remaining rows are resumable")
    parser.add_argument("--yt-dlp", default="yt-dlp")
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--duration-tolerance", type=float, default=90.0)
    args = parser.parse_args(argv)
    try:
        report = build_report(
            args.coverage_json, parse_feeds(args.feed),
            load_youtube_map(args.youtube_map), args.cache, args.save_cache,
            args.refresh, args.limit, args.yt_dlp, args.timeout,
            args.duration_tolerance,
            load_public_description_map(args.description_map),
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
