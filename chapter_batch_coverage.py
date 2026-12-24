#!/usr/bin/env python3
"""Read-only batch chapter coverage inventory for a pod2m4b audit JSON."""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path


def identity(value: object) -> str:
    return " ".join(str(value or "").split()).casefold()


def load_audit(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("episodes"), list):
        raise ValueError("audit JSON must contain an episodes array")
    rows = payload["episodes"]
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"audit episode {index} is not an object")
        if not str(row.get("show") or "").strip() or not str(row.get("title") or "").strip():
            raise ValueError(f"audit episode {index} is missing show or title")
        duration = row.get("duration_seconds")
        if (not isinstance(duration, (int, float)) or isinstance(duration, bool)
                or not math.isfinite(float(duration)) or float(duration) <= 0):
            if row.get("status") != "INVALID_SOURCE":
                raise ValueError(f"audit episode {index} has invalid duration_seconds")
        markers = row.get("chapter_timestamps", 0)
        if not isinstance(markers, int) or isinstance(markers, bool) or markers < 0:
            raise ValueError(f"audit episode {index} has invalid chapter_timestamps")
        chapters = row.get("source_chapters", [])
        if not isinstance(chapters, list):
            raise ValueError(f"audit episode {index} has invalid source_chapters")
    return rows


def probe_m4b(path: Path, ffprobe: str = "ffprobe", timeout: int = 20) -> dict:
    result = subprocess.run(
        [ffprobe, "-v", "error", "-show_format", "-show_chapters", "-of", "json", str(path)],
        check=True, capture_output=True, text=True, timeout=timeout,
    )
    data = json.loads(result.stdout)
    fmt = data.get("format") or {}
    tags = fmt.get("tags") or {}
    title = tags.get("title") or tags.get("TITLE") or ""
    album = tags.get("album") or tags.get("ALBUM") or ""
    try:
        duration = float(fmt.get("duration"))
    except (TypeError, ValueError):
        duration = 0.0
    return {
        "path": str(path), "title": str(title).strip(),
        "show": str(album).strip(), "duration_seconds": duration,
        "chapter_count": len(data.get("chapters") or []),
    }


def inventory_m4b(output_dir: Path | None, ffprobe: str, timeout: int) -> tuple[list[dict], list[dict]]:
    if output_dir is None:
        return [], []
    if not output_dir.is_dir():
        raise ValueError(f"M4B output folder not found: {output_dir}")
    found, errors = [], []
    for path in sorted(output_dir.rglob("*.m4b"), key=lambda item: str(item).casefold()):
        try:
            found.append(probe_m4b(path, ffprobe=ffprobe, timeout=timeout))
        except Exception as exc:
            errors.append({"path": str(path), "error": str(exc)})
    return found, errors


def match_existing_m4b(episode: dict, outputs: list[dict], tolerance: float) -> tuple[dict | None, str]:
    candidates = []
    for item in outputs:
        if identity(item.get("title")) != identity(episode.get("title")):
            continue
        if item.get("show") and identity(item["show"]) != identity(episode.get("show")):
            continue
        duration = float(episode.get("duration_seconds") or 0)
        if item.get("duration_seconds", 0) <= 0:
            continue
        delta = abs(float(item["duration_seconds"]) - duration)
        if delta <= tolerance:
            candidates.append((item, delta))
    if len(candidates) == 1:
        return candidates[0][0], "exact_show_title_and_duration"
    if len(candidates) > 1:
        return None, "multiple_exact_output_matches"
    return None, "no_exact_output_match"


def classify(episode: dict, outputs: list[dict], tolerance: float) -> dict:
    matched, match_method = match_existing_m4b(episode, outputs, tolerance)
    note_count = episode.get("chapter_timestamps", 0)
    source_chapters = episode.get("source_chapters") or []
    embedded_count = len(source_chapters)
    audit_status = str(episode.get("status") or "UNKNOWN")
    if matched and matched.get("chapter_count", 0) > 1:
        status = "ALREADY_CHAPTERED"
    elif match_method == "multiple_exact_output_matches":
        status = "NEEDS_REVIEW"
    elif audit_status == "INVALID_SOURCE":
        status = "FAILED_OR_BLOCKED"
    elif audit_status == "NEEDS_REVIEW" and (note_count or episode.get("issues")):
        status = "NEEDS_REVIEW"
    elif embedded_count > 1:
        status = "SOURCE_CHAPTERS_AVAILABLE"
    elif note_count >= 2 and audit_status == "READY":
        status = "SOURCE_CHAPTERS_AVAILABLE"
    elif note_count == 1:
        status = "NEEDS_REVIEW"
    else:
        status = "NEEDS_PUBLIC_DISCOVERY"
    return {
        "show": episode["show"], "episode_title": episode["title"],
        "source": episode.get("source", ""),
        "duration_seconds": episode.get("duration_seconds"),
        "publication_date": episode.get("date", ""),
        "publication_date_source": episode.get("date_source", ""),
        "audit_status": audit_status,
        "source_chapter_count": embedded_count,
        "source_chapter_titles": [item.get("title", "") for item in source_chapters],
        "note_timestamp_count": note_count,
        "existing_m4b": matched, "output_match_method": match_method,
        "status": status, "issues": list(episode.get("issues") or []),
    }


def build_report(audit_path: Path, output_dir: Path | None = None,
                 ffprobe: str = "ffprobe", timeout: int = 20,
                 duration_tolerance: float = 5.0) -> dict:
    if not math.isfinite(duration_tolerance) or duration_tolerance < 0:
        raise ValueError("duration tolerance must be finite and non-negative")
    if timeout < 1:
        raise ValueError("timeout must be at least 1 second")
    episodes = load_audit(audit_path)
    outputs, probe_errors = inventory_m4b(output_dir, ffprobe, timeout)
    results = [classify(row, outputs, duration_tolerance) for row in episodes]
    statuses = (
        "ALREADY_CHAPTERED", "SOURCE_CHAPTERS_AVAILABLE",
        "NEEDS_PUBLIC_DISCOVERY", "NEEDS_REVIEW", "FAILED_OR_BLOCKED",
    )
    counts = {status: sum(row["status"] == status for row in results) for status in statuses}
    return {
        "report_version": 2, "read_only": True, "media_modified": False,
        "sidecars_written": False, "audit_source": str(audit_path),
        "m4b_output_dir": str(output_dir) if output_dir else None,
        "episodes_scanned": len(results), "m4b_files_inspected": len(outputs),
        "m4b_probe_errors": probe_errors, "duration_tolerance_seconds": duration_tolerance,
        "counts": counts, "episodes": results,
        "next_step": (
            "Run public-source discovery only for NEEDS_PUBLIC_DISCOVERY rows; "
            "review ambiguous or invalid rows before any sidecar creation."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit_json", type=Path)
    parser.add_argument("--output-dir", type=Path,
                        help="optional existing M4B output directory to inspect with ffprobe")
    parser.add_argument("--ffprobe", default="ffprobe")
    parser.add_argument("--timeout", type=int, default=20)
    parser.add_argument("--duration-tolerance", type=float, default=5.0)
    args = parser.parse_args(argv)
    try:
        report = build_report(args.audit_json, args.output_dir, args.ffprobe,
                              args.timeout, args.duration_tolerance)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if report["counts"]["FAILED_OR_BLOCKED"] or report["m4b_probe_errors"] else 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
