#!/usr/bin/env python3
"""Create a review template; this does not approve chapters or enable conversion."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

import reviewed_chapter_artifacts


def create_template(candidate_path: Path, output_path: Path) -> Path:
    candidate_path = Path(candidate_path).expanduser()
    if candidate_path.is_symlink() or not candidate_path.is_file():
        raise ValueError("candidate file must be a regular, non-symlink file")
    candidate_path = candidate_path.resolve()
    output_path = Path(output_path).expanduser()
    if output_path.exists() and output_path.is_symlink():
        raise ValueError("review template output must not be a symlink")
    candidate = json.loads(candidate_path.read_text(encoding="utf-8"))
    if candidate.get("conversion_eligible") is not False:
        raise ValueError("candidate artifact is not marked review-only")
    if candidate.get("alignment_status") != "UNVERIFIED":
        raise ValueError("candidate artifact has unexpected alignment status")
    if candidate.get("status") not in {"CANDIDATES_READY", "REVIEW_REQUIRED"}:
        raise ValueError("candidate artifact has no reviewable chapter candidates")
    if candidate.get("review_required") is not True:
        raise ValueError("candidate artifact is not explicitly review-required")
    chapters = candidate.get("chapters")
    if not isinstance(chapters, list) or not 4 <= len(chapters) <= 10:
        raise ValueError("candidate must contain 4 to 10 chapters before review")
    run_dir = candidate_path.parent
    transcript_path = run_dir / "transcript.json"
    manifest_path = run_dir / "manifest.json"
    if not transcript_path.is_file() or not manifest_path.is_file():
        raise ValueError("candidate's exact transcript and provenance manifest are missing")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
    source_hash = str(candidate.get("source_audio_sha256") or "").lower()
    transcript_hash = str(transcript.get("text_sha256") or "").lower()
    if manifest.get("audio_sha256") != source_hash:
        raise ValueError("candidate and transcript manifest source hashes differ")
    if manifest.get("transcript_text_sha256") != transcript_hash:
        raise ValueError("transcript JSON and manifest hashes differ")
    if candidate.get("transcript_sha256") != transcript_hash:
        raise ValueError("candidate is bound to a different transcript")
    raw_source = Path(candidate["source_audio_path"]).expanduser()
    if raw_source.is_symlink() or not raw_source.is_file():
        raise ValueError("candidate source audio must be a regular, existing file")
    source_path_obj = raw_source.resolve()
    source_hash = reviewed_chapter_artifacts.sha256_file(source_path_obj)
    if source_hash != str(candidate.get("source_audio_sha256") or "").lower():
        raise ValueError("candidate source audio hash no longer matches")
    if manifest.get("source_path") != str(source_path_obj):
        raise ValueError("candidate and transcript manifest source paths differ")
    if manifest.get("source_stable_during_run") is not True:
        raise ValueError("transcript source was not confirmed stable")
    if manifest.get("transcript_json_sha256") != hashlib.sha256(
        transcript_path.read_bytes()
    ).hexdigest():
        raise ValueError("transcript JSON failed its manifest hash check")
    source_path = str(source_path_obj)
    duration_ms = round(float(candidate["duration_seconds"]) * 1000)
    if abs(float(manifest.get("duration_seconds") or 0) * 1000 - duration_ms) > 10:
        raise ValueError("candidate duration differs from transcript manifest")
    normalized = []
    for chapter in chapters:
        start = round(float(chapter["start_seconds"]) * 1000)
        normalized.append({"start_ms": start, "title": str(chapter["title"])})
    template = {
        "schema_version": 1,
        "status": "REVIEW_REQUIRED",
        "reviewer": "",
        "reviewed_at": "",
        "source_audio_path": source_path,
        "source_audio_sha256": source_hash,
        "duration_ms": duration_ms,
        "transcript_path": str(transcript_path.resolve()),
        "transcript_manifest_path": str(manifest_path.resolve()),
        "transcript_text_sha256": transcript_hash,
        "chapters": normalized,
        "boundary_checks": [
            {
                "start_ms": chapter["start_ms"],
                "audio_confirmed": False,
                "transcript_confirmed": False,
                "reviewer_note": "",
            }
            for chapter in normalized[1:]
        ],
        "review_instructions": (
            "Listen to the original source audio at every chapter boundary. "
            "Edit titles/timestamps as needed. For every boundary, set both "
            "confirmation fields to true and write a meaningful reviewer_note. "
            "Set status to APPROVED only after completing every check. "
            "This file is not approved by generating the template."
        ),
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(
        prefix="." + output_path.name + ".", suffix=".tmp",
        dir=str(output_path.parent),
    )
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(template, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, output_path)
    finally:
        temporary.unlink(missing_ok=True)
    return output_path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        output = args.output or args.candidate.with_name("chapter_review.json")
        create_template(args.candidate, output)
        print("REVIEW_TEMPLATE_CREATED=YES")
        print("APPROVED=NO")
        print(f"REVIEW_FILE={output}")
        print("CONVERSION_ELIGIBLE=NO")
        return 0
    except Exception as exc:
        print(f"REVIEW_TEMPLATE_CREATED=NO")
        print(f"ERROR={type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
