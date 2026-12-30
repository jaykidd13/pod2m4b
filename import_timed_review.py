#!/usr/bin/env python3
"""Bring an existing timed SRT and a chapter list into the reviewed-chapter gate.

prepare:  import_timed_review.py prepare AUDIO SRT CHAPTERS
approve:  import_timed_review.py approve AUDIO --reviewer NAME

CHAPTERS has one "H:MM:SS Title*" line per chapter. prepare never approves.
approve asks a listener about every boundary and writes nothing unless each
answer is yes. reviewed_chapter_artifacts does the final validation.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import reviewed_chapter_artifacts as reviewed

CACHE = Path.home() / ".cache/pod2m4b"
STAMP = r"(\d+):(\d\d):(\d\d)[,.](\d{3})"


def probe_duration(audio):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(audio)],
        check=True, capture_output=True, text=True).stdout
    return float(out.strip())


def seconds(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def parse_srt(text, duration):
    segments = []
    for block in re.split(r"\r?\n\s*\r?\n", text.strip()):
        lines = block.splitlines()
        for index, line in enumerate(lines):
            match = re.match(rf"\s*{STAMP}\s*-->\s*{STAMP}", line)
            if not match:
                continue
            start = seconds(*match.groups()[:4])
            end = min(seconds(*match.groups()[4:]), duration)
            words = " ".join(" ".join(lines[index + 1:]).split())
            if words and end > start:
                segments.append({"start_seconds": start, "end_seconds": end,
                                 "text": words, "timecode_available": True})
            break
    segments.sort(key=lambda item: item["start_seconds"])
    if not segments or segments[-1]["end_seconds"] < duration * 0.9:
        raise ValueError("SRT does not cover at least 90% of this audio")
    return segments


def parse_chapters(text):
    chapters = []
    for line in filter(str.strip, text.splitlines()):
        match = re.fullmatch(r"\s*(?:(\d+):)?(\d{1,2}):(\d\d)\s+(.+?\*)\s*", line)
        if not match:
            raise ValueError(f"bad chapter line (title must end in *): {line!r}")
        h, m, s, title = match.groups()
        chapters.append({"start_ms": (int(h or 0) * 3600 + int(m) * 60 + int(s)) * 1000,
                         "title": title})
    starts = [item["start_ms"] for item in chapters]
    if not 4 <= len(starts) <= 10 or starts[0] != 0:
        raise ValueError("need 4 to 10 chapters, the first at 0:00")
    if any(b - a < 120_000 for a, b in zip(starts, starts[1:])):
        raise ValueError("chapters must be at least two minutes apart")
    return chapters


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def prepare(audio, srt, listing, cache=CACHE):
    audio = Path(audio).expanduser().resolve()
    digest = reviewed.sha256_file(audio)
    duration = probe_duration(audio)
    segments = parse_srt(Path(srt).read_text(encoding="utf-8-sig"), duration)
    chapters = parse_chapters(Path(listing).read_text(encoding="utf-8"))
    if chapters[-1]["start_ms"] >= round(duration * 1000):
        raise ValueError("a chapter starts after the audio ends")
    text_hash = hashlib.sha256(
        "\n".join(item["text"] for item in segments).encode("utf-8")).hexdigest()
    work = Path(cache) / "imported-transcripts" / digest
    transcript, manifest = work / "transcript.json", work / "manifest.json"
    write_json(transcript, {"text_sha256": text_hash, "segments": segments,
                            "source": "imported_srt"})
    write_json(manifest, {
        "audio_sha256": digest, "source_path": str(audio),
        "transcript_text_sha256": text_hash,
        "transcript_json_sha256": reviewed.sha256_file(transcript),
        "source_stable_during_run": reviewed.sha256_file(audio) == digest,
        "duration_seconds": duration, "segment_count": len(segments),
        "timecoded_segment_count": len(segments),
        "first_start_seconds": segments[0]["start_seconds"],
        "last_end_seconds": segments[-1]["end_seconds"],
        "imported_from": str(Path(srt).resolve())})
    write_json(work / "pending_review.json", {
        "schema_version": 1, "status": "REVIEW_REQUIRED",
        "source_audio_path": str(audio), "source_audio_sha256": digest,
        "duration_ms": round(duration * 1000), "transcript_path": str(transcript),
        "transcript_manifest_path": str(manifest),
        "transcript_text_sha256": text_hash, "chapters": chapters})
    return work / "pending_review.json"


def clock(ms):
    total = ms // 1000
    return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"


def approve(audio, reviewer, cache=CACHE, ask=input):
    audio = Path(audio).expanduser().resolve()
    digest = reviewed.sha256_file(audio)
    payload = json.loads((Path(cache) / "imported-transcripts" / digest /
                          "pending_review.json").read_text(encoding="utf-8"))
    target = Path(cache) / "reviewed-chapters" / f"{digest}.json"
    if target.exists():
        raise ValueError(f"already approved, not overwriting: {target}")
    segments = json.loads(Path(payload["transcript_path"]).read_text(encoding="utf-8"))["segments"]
    checks = []
    for chapter in payload["chapters"][1:]:
        at = chapter["start_ms"]
        near = min(segments, key=lambda s: abs(s["start_seconds"] * 1000 - at))
        print(f"\n{clock(at)}  {chapter['title']}\nTranscript: {near['text'][:160]}")
        if ask("Did you listen here, and do audio and transcript match? [y/N] ").strip().lower() != "y":
            raise ValueError(f"boundary at {clock(at)} not confirmed; nothing approved")
        checks.append({"start_ms": at, "audio_confirmed": True, "transcript_confirmed": True,
                       "reviewer_note": "listener answered yes at this boundary"})
    payload.update(status="APPROVED", reviewer=reviewer, boundary_checks=checks,
                   reviewed_at=datetime.now(timezone.utc).isoformat())
    draft = target.with_suffix(".draft")
    write_json(draft, payload)
    try:
        reviewed.load_approved_review(draft, source_path=audio, source_sha256=digest,
                                      duration_ms=payload["duration_ms"])
        draft.rename(target)
    finally:
        draft.unlink(missing_ok=True)
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    first = sub.add_parser("prepare")
    for name in ("audio", "srt", "chapters"):
        first.add_argument(name)
    second = sub.add_parser("approve")
    second.add_argument("audio")
    second.add_argument("--reviewer", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            print(f"PENDING_REVIEW={prepare(args.audio, args.srt, args.chapters)}\nAPPROVED=NO")
        else:
            print(f"APPROVED_REVIEW={approve(args.audio, args.reviewer)}")
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"STOP: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
