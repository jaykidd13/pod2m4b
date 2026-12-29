"""Validate human-reviewed, source-bound transcript chapter artifacts.

This module deliberately does not create approvals. A person must listen to the
source audio at every chapter boundary and explicitly attest each boundary in
the review JSON. Candidate generation alone can never satisfy this validator.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
import re


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_approved_review(
    review_path: Path,
    *,
    source_path: Path,
    source_sha256: str,
    duration_ms: int,
) -> dict:
    """Return normalized chapters only after independent human review checks pass."""
    review_path = Path(review_path).expanduser()
    raw_source_path = Path(source_path).expanduser()
    if raw_source_path.is_symlink():
        raise ValueError("source audio must not be a symlink")
    source_path = raw_source_path.resolve()
    if review_path.is_symlink() or not review_path.is_file():
        raise ValueError("review artifact must be a regular, non-symlink file")
    if source_path.is_symlink() or not source_path.is_file():
        raise ValueError("source audio must be a regular, non-symlink file")
    actual_source_hash = sha256_file(source_path)
    if actual_source_hash != str(source_sha256).lower():
        raise ValueError("source audio hash changed before chapter review validation")

    try:
        payload = json.loads(review_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError(f"review artifact is unreadable: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise ValueError("unsupported chapter review artifact schema")
    if payload.get("status") != "APPROVED":
        raise ValueError("chapter review artifact is not explicitly APPROVED")
    reviewer = " ".join(str(payload.get("reviewer") or "").split())
    if not reviewer:
        raise ValueError("chapter review artifact has no reviewer identity")
    reviewed_at = str(payload.get("reviewed_at") or "")
    try:
        reviewed_datetime = datetime.fromisoformat(reviewed_at.replace("Z", "+00:00"))
        if reviewed_datetime.tzinfo is None:
            raise ValueError("reviewed_at must include an explicit timezone")
    except ValueError:
        raise ValueError("chapter review artifact has no valid ISO-8601 reviewed_at") from None

    if str(payload.get("source_audio_path") or "") != str(source_path):
        raise ValueError("review artifact identifies a different source path")
    if str(payload.get("source_audio_sha256") or "").lower() != actual_source_hash:
        raise ValueError("review artifact identifies a different source audio hash")
    if payload.get("duration_ms") != int(duration_ms):
        raise ValueError("review artifact duration does not match exact source duration")

    transcript_path = Path(str(payload.get("transcript_path") or "")).expanduser()
    manifest_path = Path(str(payload.get("transcript_manifest_path") or "")).expanduser()
    if (transcript_path.is_symlink() or manifest_path.is_symlink()
            or not transcript_path.is_file() or not manifest_path.is_file()):
        raise ValueError("review artifact transcript and manifest must be regular files")
    try:
        transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError(f"review transcript provenance is unreadable: {exc}") from exc
    if not isinstance(transcript, dict) or not isinstance(manifest, dict):
        raise ValueError("transcript and manifest must be JSON objects")
    transcript_segments = transcript.get("segments")
    if not isinstance(transcript_segments, list) or not transcript_segments:
        raise ValueError("reviewed transcript contains no timed segments")
    transcript_text = "\n".join(
        " ".join(str(segment.get("text") or "").split())
        for segment in transcript_segments if isinstance(segment, dict)
    )
    recomputed_text_hash = hashlib.sha256(transcript_text.encode("utf-8")).hexdigest()
    transcript_hash = str(transcript.get("text_sha256") or "").lower()
    if transcript_hash != recomputed_text_hash:
        raise ValueError("transcript normalized-text hash does not match its segments")
    if not re.fullmatch(r"[0-9a-f]{64}", transcript_hash):
        raise ValueError("transcript has no valid normalized-text SHA-256")
    if str(payload.get("transcript_text_sha256") or "").lower() != transcript_hash:
        raise ValueError("review artifact identifies a different transcript")
    if (manifest.get("audio_sha256") != actual_source_hash
            or manifest.get("source_path") != str(source_path)
            or manifest.get("transcript_text_sha256") != transcript_hash
            or manifest.get("source_stable_during_run") is not True
            or manifest.get("transcript_json_sha256") != sha256_file(transcript_path)):
        raise ValueError("transcript manifest is not bound to this exact stable source audio")
    try:
        manifest_duration = float(manifest.get("duration_seconds"))
    except (TypeError, ValueError):
        raise ValueError("transcript manifest has no valid duration") from None
    if abs(manifest_duration * 1000 - int(duration_ms)) > 10:
        raise ValueError("transcript manifest duration does not match reviewed source duration")
    if manifest.get("segment_count") != len(transcript_segments):
        raise ValueError("transcript segment count does not match its manifest")
    previous_start = -1.0
    timecoded_count = 0
    for index, segment in enumerate(transcript_segments, 1):
        if not isinstance(segment, dict) or segment.get("timecode_available") is not True:
            raise ValueError(f"transcript segment {index} has no verified timecode")
        start = segment.get("start_seconds")
        end = segment.get("end_seconds")
        if (isinstance(start, bool) or not isinstance(start, (int, float))
                or start < previous_start or start < 0 or start >= manifest_duration):
            raise ValueError(f"transcript segment {index} has invalid or unordered timing")
        if (isinstance(end, bool) or not isinstance(end, (int, float))
                or end <= start or end > manifest_duration + 0.25):
            raise ValueError(f"transcript segment {index} has invalid end timing")
        previous_start = float(start)
        timecoded_count += 1
    if manifest.get("timecoded_segment_count") != timecoded_count:
        raise ValueError("timed transcript segment count does not match its manifest")
    if abs(float(manifest.get("first_start_seconds") or 0) -
           float(transcript_segments[0]["start_seconds"])) > 0.01:
        raise ValueError("first transcript timestamp does not match its manifest")
    if abs(float(manifest.get("last_end_seconds") or 0) -
           float(transcript_segments[-1]["end_seconds"])) > 0.01:
        raise ValueError("last transcript timestamp does not match its manifest")
    segments = transcript_segments

    chapters = payload.get("chapters")
    if not isinstance(chapters, list) or not 4 <= len(chapters) <= 10:
        raise ValueError("approved review must contain 4 to 10 meaningful chapters")
    normalized = []
    previous = -1
    for index, item in enumerate(chapters, 1):
        if not isinstance(item, dict):
            raise ValueError(f"review chapter {index} is malformed")
        start = item.get("start_ms")
        title = " ".join(str(item.get("title") or "").split())
        if isinstance(start, bool) or not isinstance(start, int):
            raise ValueError(f"review chapter {index} has non-integer start_ms")
        if not title or not title.endswith("*"):
            raise ValueError(
                f"review chapter {index} must retain the generated-title asterisk"
            )
        if start < 0 or start <= previous or start >= duration_ms:
            raise ValueError(f"review chapter {index} has invalid title or boundary")
        if index > 1 and start - previous < 120_000:
            raise ValueError(f"review chapter {index} is less than two minutes after the prior boundary")
        if index == 1 and start != 0:
            raise ValueError("reviewed chapters must begin at 00:00")
        normalized.append({"start_ms": start, "title": title})
        previous = start

    checks = payload.get("boundary_checks")
    expected_boundaries = [item["start_ms"] for item in normalized[1:]]
    if not isinstance(checks, list) or len(checks) != len(expected_boundaries):
        raise ValueError("every non-opening chapter boundary requires an individual review")
    by_time = {}
    for check in checks:
        if not isinstance(check, dict):
            raise ValueError("chapter boundary review entry is malformed")
        at = check.get("start_ms")
        if isinstance(at, bool) or not isinstance(at, int) or at in by_time:
            raise ValueError("chapter boundary review has invalid or duplicate timing")
        if check.get("audio_confirmed") is not True:
            raise ValueError(f"audio boundary at {at}ms was not confirmed by a listener")
        if check.get("transcript_confirmed") is not True:
            raise ValueError(f"transcript boundary at {at}ms was not confirmed")
        note = " ".join(str(check.get("reviewer_note") or "").split())
        if len(note) < 8:
            raise ValueError(f"chapter boundary at {at}ms has no meaningful review note")
        # A transcript segment must exist within 30 seconds of each proposed boundary.
        nearby = any(
            isinstance(segment, dict)
            and isinstance(segment.get("start_seconds"), (int, float))
            and abs(float(segment["start_seconds"]) * 1000 - at) <= 30_000
            for segment in segments
        )
        if not nearby:
            raise ValueError(f"no transcript evidence near chapter boundary {at}ms")
        by_time[at] = note
    if sorted(by_time) != expected_boundaries:
        raise ValueError("boundary reviews do not exactly match the approved chapter starts")

    normalized_payload = {
        "schema_version": 1,
        "status": "APPROVED",
        "reviewer": reviewer,
        "reviewed_at": reviewed_at,
        "source_audio_path": str(source_path),
        "source_audio_sha256": actual_source_hash,
        "transcript_text_sha256": transcript_hash,
        "duration_ms": int(duration_ms),
        "chapters": normalized,
        "boundary_checks": [
            {"start_ms": at, "reviewer_note": by_time[at],
             "audio_confirmed": True, "transcript_confirmed": True}
            for at in expected_boundaries
        ],
    }
    review_hash = hashlib.sha256(
        json.dumps(normalized_payload, ensure_ascii=False, sort_keys=True,
                   separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    intervals = []
    for index, item in enumerate(normalized):
        end = normalized[index + 1]["start_ms"] if index + 1 < len(normalized) else duration_ms
        intervals.append((item["start_ms"], end, item["title"]))
    return {
        "status": "VALIDATED_HUMAN_REVIEW",
        "artifact_provenance": "user_verified_transcript_alignment",
        "review_artifact_sha256": review_hash,
        "transcript_text_sha256": transcript_hash,
        "reviewer": reviewer,
        "reviewed_at": reviewed_at,
        "chapters": intervals,
        "chapter_count": len(intervals),
    }
