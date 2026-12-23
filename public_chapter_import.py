#!/usr/bin/env python3
"""Validate public podcast chapter data and safely emit FFmetadata sidecars.

Input is a JSON object with show, episode_title, duration_seconds, source,
and chapters. Default mode is a read-only preview; --apply creates a new
sidecar exclusively and never overwrites an existing file.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from urllib.parse import urlparse


def _identity(value: object) -> str:
    return " ".join(str(value or "").split()).casefold()


def _seconds(value: object) -> float:
    if isinstance(value, bool):
        raise ValueError("boolean is not a timestamp")
    if isinstance(value, (int, float)):
        result = float(value)
    else:
        raw = str(value).strip()
        parts = raw.split(":")
        if not 1 <= len(parts) <= 3:
            raise ValueError(f"invalid timestamp: {value!r}")
        try:
            nums = [float(part) for part in parts]
        except ValueError as exc:
            raise ValueError(f"invalid timestamp: {value!r}") from exc
        if any(not (0 <= n < 60) for n in nums[1:]):
            raise ValueError(f"invalid timestamp component: {value!r}")
        if len(nums) == 1:
            result = nums[0]
        elif len(nums) == 2:
            result = nums[0] * 60 + nums[1]
        else:
            result = nums[0] * 3600 + nums[1] * 60 + nums[2]
    if result < 0 or result != result or result == float("inf"):
        raise ValueError(f"invalid timestamp: {value!r}")
    return result


def _escape(value: object) -> str:
    return (str(value).replace("\\", "\\\\").replace("=", "\\=")
            .replace(";", "\\;").replace("#", "\\#")
            .replace("\r", " ").replace("\n", " "))


def validate_payload(payload: dict, expected_show: str, expected_title: str,
                     duration_seconds: float, duration_tolerance_seconds: float = 5.0) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("input JSON must be an object")
    if _identity(payload.get("show")) != _identity(expected_show):
        raise ValueError("show does not exactly match requested episode")
    if _identity(payload.get("episode_title")) != _identity(expected_title):
        raise ValueError("episode title does not exactly match requested episode")

    source = payload.get("source")
    if not isinstance(source, dict):
        raise ValueError("source provenance object is required")
    source_type = str(source.get("type") or "").strip()
    source_url = str(source.get("url") or "").strip()
    parsed = urlparse(source_url)
    if not source_type or parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("source type and valid HTTP(S) source URL are required")

    reported_duration = payload.get("duration_seconds")
    if (not isinstance(reported_duration, (int, float)) or
            isinstance(reported_duration, bool) or
            not math.isfinite(float(reported_duration))):
        raise ValueError("payload duration_seconds must be finite and numeric")
    if abs(float(reported_duration) - duration_seconds) > 5:
        raise ValueError("payload audio duration differs from verified audio duration by more than 5 seconds")
    if not math.isfinite(duration_seconds) or duration_seconds <= 0:
        raise ValueError("verified audio duration must be finite and positive")
    if not math.isfinite(duration_tolerance_seconds) or duration_tolerance_seconds < 0:
        raise ValueError("duration tolerance must be finite and non-negative")
    source_duration = source.get("duration_seconds", reported_duration)
    if (not isinstance(source_duration, (int, float)) or
            isinstance(source_duration, bool) or
            not math.isfinite(float(source_duration)) or float(source_duration) <= 0):
        raise ValueError("source duration_seconds must be finite, numeric, and positive")
    duration_delta = abs(float(source_duration) - duration_seconds)
    if duration_delta > duration_tolerance_seconds:
        raise ValueError(
            f"source duration differs from verified audio duration by {duration_delta:.2f} seconds "
            f"(allowed {duration_tolerance_seconds:.2f})"
        )

    raw_chapters = payload.get("chapters")
    if not isinstance(raw_chapters, list) or len(raw_chapters) < 2:
        raise ValueError("at least two chapter entries are required")

    chapters = []
    seen = set()
    previous = -1
    for index, item in enumerate(raw_chapters, 1):
        if not isinstance(item, dict):
            raise ValueError(f"chapter {index} must be an object")
        title = " ".join(str(item.get("title") or "").split())
        if not title:
            raise ValueError(f"chapter {index} has no title")
        raw_start = item.get("start_seconds", item.get("start"))
        if raw_start is None:
            raise ValueError(f"chapter {index} has no start or start_seconds")
        seconds = _seconds(raw_start)
        milliseconds = round(seconds * 1000)
        if milliseconds in seen:
            raise ValueError(f"duplicate chapter timestamp at chapter {index}")
        if milliseconds <= previous:
            raise ValueError(f"chapter timestamps are not strictly increasing at chapter {index}")
        if seconds >= duration_seconds:
            raise ValueError(f"chapter {index} starts at or beyond audio duration")
        seen.add(milliseconds)
        previous = milliseconds
        chapters.append({"start_ms": milliseconds, "title": title})

    if chapters[0]["start_ms"] != 0:
        raise ValueError("first chapter must start at 00:00")

    total_ms = round(duration_seconds * 1000)
    for index, chapter in enumerate(chapters):
        chapter["end_ms"] = (
            chapters[index + 1]["start_ms"]
            if index + 1 < len(chapters) else total_ms
        )
    return {
        "show": str(expected_show).strip(),
        "episode_title": str(expected_title).strip(),
        "duration_ms": total_ms,
        "source": {
            "type": source_type,
            "url": source_url,
            "retrieved_at": str(source.get("retrieved_at") or "").strip(),
            "match_method": str(source.get("match_method") or "exact_show_and_episode_title").strip(),
            "duration_seconds": float(source_duration),
            "duration_delta_seconds": round(duration_delta, 3),
            "duration_tolerance_seconds": float(duration_tolerance_seconds),
        },
        "chapters": chapters,
    }


def ffmetadata_text(validated: dict) -> str:
    source = validated["source"]
    lines = [
        ";FFMETADATA1",
        "; Generated by pod2m4b public chapter import",
        "; Source type: " + _escape(source["type"]),
        "; Source URL: " + _escape(source["url"]),
        "; Match method: " + _escape(source["match_method"]),
    ]
    if source["retrieved_at"]:
        lines.append("; Retrieved at: " + _escape(source["retrieved_at"]))
    for chapter in validated["chapters"]:
        lines.extend([
            "",
            "[CHAPTER]",
            "TIMEBASE=1/1000",
            f"START={chapter['start_ms']}",
            f"END={chapter['end_ms']}",
            "title=" + _escape(chapter["title"]),
        ])
    return "\n".join(lines) + "\n"


def build_report(validated: dict, output: Path, applied: bool) -> dict:
    return {
        "version": 1,
        "status": "CREATED" if applied else "DRY_RUN_VALIDATED",
        "read_only": not applied,
        "media_modified": False,
        "show": validated["show"],
        "episode_title": validated["episode_title"],
        "duration_ms": validated["duration_ms"],
        "chapter_count": len(validated["chapters"]),
        "source": validated["source"],
        "output": str(output),
        "chapters": validated["chapters"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source_json", type=Path)
    parser.add_argument("--show", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--duration", required=True, type=float,
                        help="verified local audio duration in seconds")
    parser.add_argument("--duration-tolerance", type=float, default=5.0,
                        help="maximum source/local duration difference in seconds (default: 5)")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--apply", action="store_true",
                        help="create sidecar; refuses to overwrite")
    args = parser.parse_args(argv)
    try:
        payload = json.loads(args.source_json.read_text(encoding="utf-8"))
        validated = validate_payload(
            payload, args.show, args.title, args.duration, args.duration_tolerance
        )
        text = ffmetadata_text(validated)
        if args.output.exists():
            if args.output.read_text(encoding="utf-8") == text:
                status = "ALREADY_EXISTS_IDENTICAL"
                applied = False
            else:
                raise FileExistsError(f"refusing to overwrite existing sidecar: {args.output}")
        elif args.apply:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            status = "CREATED"
            applied = True
        else:
            status = "DRY_RUN_VALIDATED"
            applied = False
        report = build_report(validated, args.output, applied)
        report["status"] = status
        report["read_only"] = not applied
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if not applied and status == "DRY_RUN_VALIDATED":
            print("\n--- FFMETADATA PREVIEW ---")
            print(text, end="")
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
