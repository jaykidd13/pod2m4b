#!/usr/bin/env python3
"""Discover chapters from a public YouTube video without downloading media.

Requires yt-dlp to already be installed. The command only retrieves public
metadata/description JSON and writes a reviewable importer JSON file.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse


def video_id(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"}:
        return ""
    if host in {"youtu.be", "www.youtu.be"}:
        return parsed.path.strip("/").split("/")[0]
    if host == "youtube.com" or host.endswith(".youtube.com"):
        if parsed.path == "/watch":
            return parse_qs(parsed.query).get("v", [""])[0]
        parts = [part for part in parsed.path.split("/") if part]
        if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live"}:
            return parts[1]
    return ""


def identity(value: object) -> str:
    return " ".join(str(value or "").split()).casefold()


def parse_timestamp(value: str) -> float:
    parts = [float(part) for part in value.strip().split(":")]
    if len(parts) not in (2, 3) or any(part < 0 for part in parts):
        raise ValueError(f"invalid chapter timestamp: {value}")
    if any(part >= 60 for part in parts[1:]):
        raise ValueError(f"invalid chapter timestamp component: {value}")
    return parts[0] * (3600 if len(parts) == 3 else 60) + (
        parts[1] * 60 + parts[2] if len(parts) == 3 else parts[1]
    )


def description_chapters(description: str) -> list[dict]:
    pattern = re.compile(
        r"^\s*(?P<stamp>(?:\d{1,2}:)?\d{1,2}:\d{2})"
        r"\s*(?:[-–—|]\s*)?(?P<title>\S.*?)\s*$"
    )
    found = []
    for line in description.splitlines():
        match = pattern.match(line)
        if match:
            found.append({
                "start_time": parse_timestamp(match.group("stamp")),
                "title": match.group("title").strip(),
            })
    return found


def build_payload(info: dict, url: str, show: str, expected_title: str,
                  audio_duration: float, duration_tolerance: float) -> dict:
    requested_id = video_id(url)
    if not requested_id:
        raise ValueError("URL must be a public YouTube watch, youtu.be, shorts, embed, or live URL")
    returned_id = str(info.get("id") or "")
    if returned_id != requested_id:
        raise ValueError(
            f"yt-dlp returned video ID {returned_id!r}, expected {requested_id!r}"
        )
    returned_title = str(info.get("title") or "").strip()
    if identity(returned_title) != identity(expected_title):
        raise ValueError(
            f"video title mismatch: expected {expected_title!r}, received {returned_title!r}"
        )

    video_duration = info.get("duration")
    if (not isinstance(video_duration, (int, float)) or
            isinstance(video_duration, bool) or
            not math.isfinite(float(video_duration)) or float(video_duration) <= 0):
        raise ValueError("YouTube metadata did not provide a valid video duration")
    if not math.isfinite(audio_duration) or audio_duration <= 0:
        raise ValueError("verified local audio duration must be finite and positive")
    if not math.isfinite(duration_tolerance) or duration_tolerance < 0:
        raise ValueError("duration tolerance must be finite and non-negative")
    delta = abs(float(video_duration) - audio_duration)
    if delta > duration_tolerance:
        raise ValueError(
            f"YouTube video differs from local audio by {delta:.2f}s; "
            f"allowed tolerance is {duration_tolerance:.2f}s"
        )

    chapters = info.get("chapters")
    source_kind = "YouTube structured chapters"
    if not isinstance(chapters, list) or len(chapters) < 2:
        chapters = description_chapters(str(info.get("description") or ""))
        source_kind = "YouTube description chapters"
    if len(chapters) < 2:
        raise ValueError("fewer than two public YouTube chapter timestamps were found")

    normalized = []
    previous = -1.0
    for index, item in enumerate(chapters, 1):
        if not isinstance(item, dict):
            raise ValueError(f"chapter {index} is not an object")
        start = item.get("start_time")
        title = " ".join(str(item.get("title") or "").split())
        if (not isinstance(start, (int, float)) or isinstance(start, bool) or
                not math.isfinite(float(start)) or float(start) < 0):
            raise ValueError(f"chapter {index} has an invalid start time")
        if not title:
            raise ValueError(f"chapter {index} has no title")
        if float(start) <= previous:
            raise ValueError("YouTube chapter timestamps are duplicated or out of order")
        if float(start) >= audio_duration:
            raise ValueError(f"chapter {index} starts outside the local audio duration")
        normalized.append({"start": float(start), "title": title})
        previous = float(start)

    if normalized[0]["start"] != 0:
        raise ValueError("first YouTube chapter must start at zero")

    canonical_url = str(info.get("webpage_url") or url)
    if video_id(canonical_url) != requested_id:
        raise ValueError("returned canonical YouTube URL does not match requested video")

    return {
        "show": show,
        "episode_title": expected_title,
        "duration_seconds": float(audio_duration),
        "source": {
            "type": source_kind,
            "url": canonical_url,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "match_method": "exact_youtube_video_id_and_title",
            "duration_seconds": float(video_duration),
            "duration_delta_seconds": round(delta, 3),
            "duration_tolerance_seconds": float(duration_tolerance),
            "video_id": requested_id,
        },
        "chapters": normalized,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", help="exact public YouTube video URL")
    parser.add_argument("--show", required=True)
    parser.add_argument("--title", required=True, help="exact expected YouTube video title")
    parser.add_argument("--audio-duration", required=True, type=float,
                        help="independently verified local podcast audio duration in seconds")
    parser.add_argument("--duration-tolerance", type=float, default=90.0,
                        help="maximum video/audio duration difference in seconds (default: 90)")
    parser.add_argument("--output", type=Path,
                        help="write JSON exclusively to this path; otherwise print to stdout")
    parser.add_argument("--yt-dlp", default="yt-dlp",
                        help="existing yt-dlp executable (default: yt-dlp)")
    parser.add_argument("--timeout", type=int, default=90)
    args = parser.parse_args(argv)

    executable = shutil.which(args.yt_dlp)
    if not executable:
        print(
            f"ERROR: yt-dlp executable not found: {args.yt_dlp}. "
            "Install it separately only if you choose; this tool will not install packages.",
            file=sys.stderr,
        )
        return 2
    try:
        result = subprocess.run(
            [executable, "--quiet", "--no-warnings", "--skip-download",
             "--dump-single-json", "--no-playlist", args.url],
            check=True, capture_output=True, text=True, timeout=args.timeout,
        )
        info = json.loads(result.stdout)
        payload = build_payload(
            info, args.url, args.show, args.title,
            args.audio_duration, args.duration_tolerance,
        )
        rendered = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(rendered)
            print(json.dumps({
                "status": "DISCOVERED_JSON_CREATED",
                "output": str(args.output),
                "chapters": len(payload["chapters"]),
                "source": payload["source"],
                "media_downloaded": False,
                "media_modified": False,
            }, indent=2))
        else:
            print(rendered, end="")
        return 0
    except FileExistsError:
        print(f"ERROR: refusing to overwrite existing output: {args.output}", file=sys.stderr)
        return 1
    except subprocess.TimeoutExpired:
        print(f"ERROR: yt-dlp metadata lookup timed out after {args.timeout}s", file=sys.stderr)
        return 1
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip()
        print(f"ERROR: yt-dlp metadata lookup failed: {detail[:1200]}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
