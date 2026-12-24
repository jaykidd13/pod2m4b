#!/usr/bin/env python3
"""Free, metadata-only YouTube search for exact podcast episode descriptions.

Searches a small bounded set of public YouTube results, then fetches full
metadata only for exact episode-title candidates. No media is downloaded.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess

import youtube_chapter_discovery


def identity(value: object) -> str:
    return " ".join(str(value or "").split()).casefold()


def discover(row: dict, yt_dlp: str = "yt-dlp", timeout: int = 45,
             duration_tolerance: float = 90.0, max_results: int = 8) -> dict | None:
    show = str(row.get("show") or "").strip()
    title = str(row.get("episode_title") or row.get("title") or "").strip()
    duration = row.get("duration_seconds")
    if not show or not title:
        raise ValueError("YouTube search requires an exact show and episode title")
    if (not isinstance(duration, (int, float)) or isinstance(duration, bool)
            or not math.isfinite(float(duration)) or float(duration) <= 0):
        raise ValueError("YouTube search requires a verified positive local duration")
    if timeout < 1 or max_results < 1 or max_results > 10:
        raise ValueError("timeout must be positive and max_results must be between 1 and 10")

    executable = shutil.which(yt_dlp)
    if not executable:
        raise RuntimeError(f"yt-dlp executable not found: {yt_dlp}")

    query = f"{show} {title}"
    search_url = f"ytsearch{max_results}:{query}"
    search = subprocess.run(
        [executable, "--quiet", "--no-warnings", "--skip-download",
         "--flat-playlist", "--dump-single-json", search_url],
        check=True, capture_output=True, text=True, timeout=timeout,
    )
    data = json.loads(search.stdout)
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        entries = [data] if isinstance(data, dict) else []

    candidates = []
    seen_ids = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        candidate_title = str(entry.get("title") or "").strip()
        video_id = str(entry.get("id") or "")
        if identity(candidate_title) != identity(title) or not video_id or video_id in seen_ids:
            continue
        url = str(entry.get("webpage_url") or f"https://www.youtube.com/watch?v={video_id}")
        if youtube_chapter_discovery.video_id(url) != video_id:
            continue
        seen_ids.add(video_id)
        candidates.append((url, candidate_title))

    if not candidates:
        return None

    validated = []
    failures = []
    for url, candidate_title in candidates:
        try:
            completed = subprocess.run(
                [executable, "--quiet", "--no-warnings", "--skip-download",
                 "--dump-single-json", "--no-playlist", url],
                check=True, capture_output=True, text=True, timeout=timeout,
            )
            info = json.loads(completed.stdout)
            payload = youtube_chapter_discovery.build_payload(
                info, url, show, title, float(duration), duration_tolerance,
            )
            payload["source"]["match_method"] = "yt_dlp_search_exact_episode_title_video_id_and_duration"
            payload["source"]["search_query"] = query
            validated.append(payload)
        except Exception as exc:
            failures.append(f"{url}: {exc}")

    if len(validated) > 1:
        raise RuntimeError(
            f"ambiguous YouTube search: {len(validated)} exact-title videos passed duration and chapter validation"
        )
    if not validated:
        detail = "; ".join(failures[:3])
        raise RuntimeError(f"exact-title YouTube candidates failed validation: {detail}")

    payload = validated[0]
    return {
        "status": "CHAPTERS_FOUND",
        "show": show,
        "episode_title": title,
        "duration_seconds": float(duration),
        "local_duration_seconds": float(duration),
        "source": {
            **payload["source"],
            "type": "YouTube description chapters (automatic public search)",
        },
        "chapters": [
            {"start_seconds": item["start"], "title": item["title"]}
            for item in payload["chapters"]
        ],
        "chapter_count": len(payload["chapters"]),
        "review_required": True,
        "sidecar_written": False,
    }
