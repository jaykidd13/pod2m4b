#!/usr/bin/env python3
"""Import one reviewed public-chapter discovery result as a pod2m4b sidecar.

Default mode is read-only. Creating a sidecar requires both --approve and
--apply, exact episode identity, verified local duration, and a free target.
The normal pod2m4b conversion pipeline already reads this .ffmeta location.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import public_chapter_import


def safe_show_stem(value: str, max_bytes: int = 220) -> str:
    """Match pod2m4b's portable, UTF-8 byte-limited show-folder naming."""
    text = re.sub(r'[<>:"/\\\\|?*\\x00-\\x1f]', "_", str(value))
    text = re.sub(r"\\s+", " ", text).strip(" .")
    encoded = text.encode("utf-8")
    if len(encoded) > max_bytes:
        text = encoded[:max_bytes].decode("utf-8", errors="ignore").rstrip(" .")
    return text or "episode"


def conversion_sidecar_path(output_root: Path, show: str, audio_path: Path) -> Path:
    """Return the exact Podcast-Notes sidecar path read by pod2m4b conversion."""
    audio_path = Path(audio_path)
    if audio_path.suffix.lower() not in {
        ".mp3", ".m4a", ".m4b", ".aac", ".ogg", ".opus", ".flac", ".wav", ".wma"
    }:
        raise ValueError("audio path must name a supported podcast audio file")
    return (
        Path(output_root) / "Podcast-Notes" / safe_show_stem(show)
        / (audio_path.stem + ".ffmeta")
    )

def build_payload(result: dict, expected_show: str, expected_title: str) -> dict:
    if not isinstance(result, dict):
        raise ValueError("discovery result must be an object")
    if result.get("status") != "CHAPTERS_FOUND":
        raise ValueError("only CHAPTERS_FOUND results can be imported")
    if result.get("review_required") is not True:
        raise ValueError("discovery result is missing review-required provenance")
    if result.get("sidecar_written") is not False:
        raise ValueError("discovery result must not claim a sidecar was already written")
    if public_chapter_import._identity(result.get("show")) != public_chapter_import._identity(expected_show):
        raise ValueError("show does not exactly match the requested episode")
    if public_chapter_import._identity(result.get("episode_title")) != public_chapter_import._identity(expected_title):
        raise ValueError("episode title does not exactly match the requested episode")
    source = result.get("source")
    if not isinstance(source, dict):
        raise ValueError("discovery result has no source provenance")
    duration = result.get("local_duration_seconds", result.get("duration_seconds"))
    if not isinstance(duration, (int, float)) or isinstance(duration, bool):
        raise ValueError("discovery result has no verified local audio duration")
    source_duration = source.get("duration_seconds", duration)
    payload = {
        "show": result.get("show"),
        "episode_title": result.get("episode_title"),
        "duration_seconds": duration,
        "source": {
            **source,
            "type": source.get("type"),
            "url": source.get("url"),
            "duration_seconds": source_duration,
        },
        "chapters": result.get("chapters"),
    }
    if not payload["source"].get("url"):
        payload["source"]["url"] = source.get("video_url")
    return payload


def import_result(result: dict, expected_show: str, expected_title: str,
                  duration_seconds: float, output: Path,
                  duration_tolerance: float = 90.0,
                  apply: bool = False, approve: bool = False) -> dict:
    if apply and not approve:
        raise ValueError("--apply requires explicit --approve")
    if output.suffix.lower() != ".ffmeta":
        raise ValueError("output must end in .ffmeta")
    payload = build_payload(result, expected_show, expected_title)
    validated = public_chapter_import.validate_payload(
        payload, expected_show, expected_title, duration_seconds,
        duration_tolerance,
    )
    content = public_chapter_import.ffmetadata_text(validated)
    if output.exists():
        existing = output.read_text(encoding="utf-8")
        if existing == content:
            status = "ALREADY_EXISTS_IDENTICAL"
            applied = False
        else:
            raise FileExistsError(f"refusing to overwrite existing sidecar: {output}")
    elif apply:
        output.parent.mkdir(parents=True, exist_ok=True)
        with output.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        status = "CREATED"
        applied = True
    else:
        status = "DRY_RUN_VALIDATED"
        applied = False
    return {
        "status": status,
        "read_only": not applied,
        "media_modified": False,
        "source_audio_modified": False,
        "existing_m4b_modified": False,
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
    parser.add_argument("discovery_json", type=Path,
                        help="one CHAPTERS_FOUND episode object or a discovery report")
    parser.add_argument("--show", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--duration", required=True, type=float,
                        help="independently verified local audio duration in seconds")
    parser.add_argument("--output-root", required=True, type=Path,
                        help="same M4B output root used by pod2m4b")
    parser.add_argument("--audio", required=True, type=Path,
                        help="exact source audio path; determines the matching sidecar filename")
    parser.add_argument("--duration-tolerance", type=float, default=90.0)
    parser.add_argument("--approve", action="store_true",
                        help="confirm this exact discovery result has been reviewed")
    parser.add_argument("--apply", action="store_true",
                        help="create the sidecar; requires --approve; never overwrites")
    args = parser.parse_args(argv)
    try:
        document = json.loads(args.discovery_json.read_text(encoding="utf-8"))
        if isinstance(document, dict) and isinstance(document.get("episodes"), list):
            matches = [
                item for item in document["episodes"]
                if isinstance(item, dict)
                and public_chapter_import._identity(item.get("show")) == public_chapter_import._identity(args.show)
                and public_chapter_import._identity(item.get("episode_title")) == public_chapter_import._identity(args.title)
            ]
            if len(matches) != 1:
                raise ValueError(f"expected exactly one matching discovery result; found {len(matches)}")
            result = matches[0]
        else:
            result = document
        output = conversion_sidecar_path(args.output_root, args.show, args.audio)
        report = import_result(
            result, args.show, args.title, args.duration, output,
            args.duration_tolerance, args.apply, args.approve,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
