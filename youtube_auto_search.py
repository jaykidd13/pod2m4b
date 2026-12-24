#!/usr/bin/env python3
"""Find official YouTube descriptions for episodes that discovery left unresolved.

Run after chapter_discovery_run.py. Metadata only: no media, sidecar or cache
writes. Needs an already installed yt-dlp. A video is accepted only when the
channel is named like the show, the title matches the episode, the duration
(and upload date, when known) agree, and exactly one video qualifies.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import youtube_chapter_discovery as youtube

SOURCE = "youtube_search"
UNRESOLVED = {"NEEDS_REVIEW", "NO_PUBLIC_CHAPTERS_FOUND"}
SEPARATOR = re.compile(r"\s+[|\-–—•]\s+")
DATE_TOLERANCE_DAYS = 3


def show_key(name: object) -> str:
    text = str(name or "").casefold().replace("'", "").replace("\u2019", "")
    words = re.sub(r"[^\w]+", " ", text).split()
    if words[:1] == ["the"]:
        words = words[1:]
    if words[-1:] == ["podcast"]:
        words = words[:-1]
    return "".join(words)


def title_matches(video_title: str, episode_title: str, show: str) -> bool:
    """Exact title, optionally with the show name before or after a separator."""
    wanted = youtube.identity(episode_title)
    if youtube.identity(video_title) == wanted:
        return True
    for found in SEPARATOR.finditer(video_title):
        head, tail = video_title[:found.start()], video_title[found.end():]
        for title, extra in ((head, tail), (tail, head)):
            if youtube.identity(title) == wanted and show_key(extra) == show_key(show):
                return True
    return False


def official_channel(info: dict, show: str) -> bool:
    key = show_key(show)
    return bool(key) and any(
        show_key(info.get(field)) == key for field in ("channel", "uploader")
    )


def date_matches(upload_date: object, publication_date: object) -> bool:
    try:
        uploaded = str(upload_date)
        first = date(int(uploaded[:4]), int(uploaded[4:6]), int(uploaded[6:8]))
        second = date.fromisoformat(str(publication_date)[:10])
    except ValueError:
        return True  # one side unknown: title, channel and duration still apply
    return abs((first - second).days) <= DATE_TOLERANCE_DAYS


def fetch(executable: str, target: str, timeout: int, flat: bool = False) -> dict:
    command = [executable, "--quiet", "--no-warnings", "--skip-download",
               "--dump-single-json", "--flat-playlist" if flat else "--no-playlist", target]
    done = subprocess.run(command, check=True, capture_output=True, text=True, timeout=timeout)
    return json.loads(done.stdout)


def search(row: dict, executable: str, timeout: int = 45,
           tolerance: float = 90.0) -> dict | None:
    show = str(row.get("show") or "").strip()
    title = str(row.get("episode_title") or row.get("title") or "").strip()
    duration = float(row["duration_seconds"])
    listing = fetch(executable, f"ytsearch5:{show} {title}", timeout, flat=True)
    accepted, rejected = [], []
    for entry in listing.get("entries") or []:
        video = str(entry.get("id") or "")
        name = str(entry.get("title") or "")
        if not video or not title_matches(name, title, show):
            continue
        url = f"https://www.youtube.com/watch?v={video}"
        info = fetch(executable, url, timeout)
        if not official_channel(info, show):
            continue
        if not date_matches(info.get("upload_date"), row.get("publication_date")):
            continue
        try:
            payload = youtube.build_payload(
                info, url, show, str(info.get("title") or ""), duration, tolerance
            )
        except ValueError as exc:
            rejected.append(str(exc))
            continue
        accepted.append(payload)
    if len(accepted) > 1:
        raise ValueError("more than one official video qualifies")
    if not accepted:
        if rejected:
            raise ValueError("matching official video rejected: " + rejected[0])
        return None
    payload = accepted[0]
    source = dict(payload["source"])
    source["match_method"] = "search_official_channel_title_duration_date"
    return {
        "status": "CHAPTERS_FOUND",
        "show": show,
        "episode_title": title,
        "duration_seconds": duration,
        "local_duration_seconds": duration,
        "source": source,
        "chapters": [{"start_seconds": c["start"], "title": c["title"]}
                     for c in payload["chapters"]],
        "chapter_count": len(payload["chapters"]),
        "review_required": True,
        "sidecar_written": False,
    }


def _key(item: dict) -> tuple[str, str]:
    return (youtube.identity(item.get("show")),
            youtube.identity(item.get("episode_title") or item.get("title")))


def enrich(report: dict, rows: list[dict], executable: str, timeout: int = 45,
           limit: int = 50, workers: int = 4) -> dict:
    seen = Counter(_key(row) for row in rows)
    by_key = {_key(row): row for row in rows}
    episodes = list(report["episodes"])
    queue = [i for i, item in enumerate(episodes)
             if item.get("status") in UNRESOLVED and seen[_key(item)] == 1][:limit]

    def one(index: int) -> dict:
        old = episodes[index]
        attempted = list(old.get("attempted_sources", [])) + [SOURCE]
        errors = list(old.get("errors", []))
        try:
            found = search(by_key[_key(old)], executable, timeout)
        except Exception as exc:
            errors.append({"source": SOURCE, "error": str(exc)[:300]})
            return {**old, "status": "NEEDS_REVIEW",
                    "attempted_sources": attempted, "errors": errors}
        if found:
            return {**found, "attempted_sources": attempted}
        return {**old, "attempted_sources": attempted}

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for index, result in zip(queue, pool.map(one, queue)):
            episodes[index] = result
    return {
        **report,
        "episodes": episodes,
        "counts": dict(Counter(item["status"] for item in episodes)),
        "youtube_searched": len(queue),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("coverage_json", type=Path)
    parser.add_argument("discovery_report", type=Path)
    parser.add_argument("--report", type=Path, required=True, help="new output file")
    parser.add_argument("--yt-dlp", default="yt-dlp")
    parser.add_argument("--timeout", type=int, default=45)
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args(argv)
    executable = shutil.which(args.yt_dlp)
    if not executable:
        print(f"ERROR: yt-dlp executable not found: {args.yt_dlp}", file=sys.stderr)
        return 2
    try:
        if args.report.exists():
            raise ValueError(f"refusing to overwrite: {args.report}")
        rows = json.loads(args.coverage_json.read_text(encoding="utf-8"))["episodes"]
        report = json.loads(args.discovery_report.read_text(encoding="utf-8"))
        result = enrich(report, rows, executable, args.timeout, args.limit)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        with args.report.open("x", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2)
        print(f"YOUTUBE_SEARCHED={result['youtube_searched']}")
        for status, count in sorted(result["counts"].items()):
            print(f"{status}={count}")
        print(f"REPORT={args.report}")
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
