#!/usr/bin/env python3
"""Build or run a resumable local Whisper queue for unresolved discovery episodes.

Default mode is a read-only preflight. --run invokes only an already-installed
local whisper.cpp executable/model through local_transcription; it downloads
nothing, uses no network, and never changes source audio or M4B files.
Transcript/audio alignment remains UNVERIFIED pending human review.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

import local_transcription
import transcript_chapter_candidates

UNRESOLVED = {"NEEDS_REVIEW", "NO_PUBLIC_CHAPTERS_FOUND"}


def identity(value: object) -> str:
    return " ".join(str(value or "").split()).casefold()


def load_inputs(discovery_path: Path, coverage_path: Path) -> list[dict]:
    discovery = json.loads(discovery_path.read_text(encoding="utf-8"))
    coverage = json.loads(coverage_path.read_text(encoding="utf-8"))
    results = discovery.get("episodes") if isinstance(discovery, dict) else None
    rows = coverage.get("episodes") if isinstance(coverage, dict) else None
    if not isinstance(results, list) or not isinstance(rows, list):
        raise ValueError("discovery and coverage reports must each contain an episodes array")
    selected = [item for item in results if item.get("status") in UNRESOLVED]

    # chapter_batch_discovery.build_report intentionally emits only show/title/status
    # for unresolved results. Duration and local source identity remain in the
    # original coverage rows. Pair repeated exact show/title entries by their
    # preserved report order; require a one-to-one count so same-title episodes
    # (for example two different-length Mixue files) cannot collapse together.
    coverage_by_identity: dict[tuple[str, str], list[dict]] = {}
    for row in rows:
        key = (
            identity(row.get("show")),
            identity(row.get("episode_title") or row.get("title")),
        )
        if not all(key):
            continue
        if row.get("status") not in (None, "NEEDS_PUBLIC_DISCOVERY"):
            continue
        duration = row.get("duration_seconds")
        source = str(row.get("source") or "").strip()
        if (isinstance(duration, bool) or not isinstance(duration, (int, float))
                or not math.isfinite(float(duration)) or duration <= 0 or not source):
            continue
        coverage_by_identity.setdefault(key, []).append(row)

    selected_counts: dict[tuple[str, str], int] = {}
    for item in selected:
        key = (identity(item.get("show")), identity(item.get("episode_title")))
        if not all(key):
            raise ValueError("unresolved discovery row is missing show or episode title")
        selected_counts[key] = selected_counts.get(key, 0) + 1

    for key, count in selected_counts.items():
        available = coverage_by_identity.get(key, [])
        if len(available) != count:
            raise ValueError(
                "coverage identity count mismatch for "
                f"{key[0]} / {key[1]}: discovery={count}, coverage={len(available)}; "
                "refusing ambiguous duplicate-title mapping"
            )

    queue = []
    for item in selected:
        show = identity(item.get("show"))
        title = identity(item.get("episode_title"))
        row = coverage_by_identity[(show, title)].pop(0)
        duration = float(row["duration_seconds"])
        source = str(row["source"]).strip()
        queue.append({
            "show": str(item["show"]),
            "episode_title": str(item["episode_title"]),
            "duration_seconds": duration,
            "discovery_status": item["status"],
            "source": source,
        })
    return queue


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def existing_transcript(output_dir: Path, source: Path, digest: str) -> dict | None:
    if not output_dir.is_dir():
        return None
    for manifest_path in sorted(output_dir.glob("*/manifest.json")):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            run_dir = manifest_path.parent
            if (
                manifest.get("audio_sha256") == digest
                and manifest.get("source_filename") == source.name
                and manifest.get("source_path") == str(source.resolve())
                and manifest.get("source_size_bytes") == source.stat().st_size
                and (run_dir / "transcript.json").is_file()
                and (run_dir / "transcript.srt").is_file()
                and (run_dir / "transcript.txt").is_file()
                and manifest.get("transcript_json_sha256") == sha256(run_dir / "transcript.json")
                and manifest.get("transcript_srt_sha256") == sha256(run_dir / "transcript.srt")
                and manifest.get("transcript_txt_sha256") == sha256(run_dir / "transcript.txt")
            ):
                return {
                    "run_dir": str(run_dir),
                    "json_path": str(run_dir / "transcript.json"),
                    "srt_path": str(run_dir / "transcript.srt"),
                    "txt_path": str(run_dir / "transcript.txt"),
                    "manifest_path": str(manifest_path),
                    "alignment_status": manifest.get("alignment_status", "UNVERIFIED"),
                }
        except (OSError, ValueError, TypeError):
            continue
    return None


def write_checkpoint(path: Path, report: dict) -> None:
    """Atomically persist queue progress so an interrupted batch is diagnosable."""
    path = path.expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def build_review_only_chapter_candidates(transcription: dict, source: Path,
                                          source_sha256: str,
                                          expected_duration: float) -> dict:
    """Create source-bound, explicitly non-publishable topic candidates."""
    manifest_path = Path(transcription["manifest_path"])
    transcript_path = Path(transcription["json_path"])
    if (manifest_path.is_symlink() or transcript_path.is_symlink()
            or not manifest_path.is_file() or not transcript_path.is_file()):
        raise ValueError("transcript provenance artifacts must be regular files")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
    if manifest.get("source_path") != str(source.resolve()):
        raise ValueError("transcript manifest is bound to a different source path")
    if manifest.get("audio_sha256") != source_sha256:
        raise ValueError("transcript manifest is bound to a different source audio hash")
    if manifest.get("source_path") != str(source.resolve()):
        raise ValueError("transcript manifest is bound to a different source path")
    if manifest.get("transcript_json_sha256") != sha256(transcript_path):
        raise ValueError("transcript JSON failed its manifest hash check")
    if manifest.get("source_filename") != source.name:
        raise ValueError("transcript manifest source filename does not match the queue item")
    if manifest.get("source_stable_during_run") is not True:
        raise ValueError("source audio was not confirmed stable during transcription")
    duration = float(manifest.get("duration_seconds") or 0)
    if duration <= 0 or abs(duration - float(expected_duration)) > 2.0:
        raise ValueError("transcript duration does not match the source-library duration")
    transcript_hash = str(transcript.get("text_sha256") or "").lower()
    if transcript_hash != str(manifest.get("transcript_text_sha256") or "").lower():
        raise ValueError("transcript JSON hash does not match its provenance manifest")

    candidates = transcript_chapter_candidates.generate_review_candidates(
        transcript, duration, source_sha256
    )
    run_dir = Path(transcription["run_dir"])
    artifact_path = run_dir / "chapter_candidates.json"
    temporary = artifact_path.with_name(artifact_path.name + ".tmp")
    payload = {
        "schema_version": 1,
        "status": candidates["status"],
        "review_required": True,
        "conversion_eligible": False,
        "alignment_status": "UNVERIFIED",
        "source_audio_path": str(source.resolve()),
        "source_audio_sha256": source_sha256,
        "transcript_sha256": transcript_hash,
        "duration_seconds": duration,
        "candidate_algorithm": candidates["algorithm"],
        "target_chapters": candidates["target_chapters"],
        "chapter_count": candidates["chapter_count"],
        "chapters": candidates["chapters"],
        "reason": candidates["reason"],
    }
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(artifact_path)
    if sha256(source) != source_sha256:
        artifact_path.unlink(missing_ok=True)
        raise ValueError("source audio changed while chapter candidates were generated")
    return {
        "chapter_candidates_path": str(artifact_path),
        "chapter_candidates_status": candidates["status"],
        "chapter_candidates_count": candidates["chapter_count"],
        "chapter_candidates_reason": candidates["reason"],
        "alignment_status": "UNVERIFIED",
        "chapter_generation_eligible": False,
    }


def run_queue(queue: list[dict], *, output_dir: Path, executable: str,
              model: Path, language: str = "en", threads: int | None = None,
              execute: bool = False, checkpoint_path: Path | None = None) -> dict:
    results: list[dict] = []
    checkpoint_path = checkpoint_path.expanduser() if checkpoint_path else None

    def checkpoint(current: dict | None = None) -> None:
        if checkpoint_path is None:
            return
        counts: dict[str, int] = {}
        for completed in results:
            status = completed["status"]
            counts[status] = counts.get(status, 0) + 1
        write_checkpoint(checkpoint_path, {
            "checkpoint_version": 1,
            "execution_mode": "LOCAL_WHISPER" if execute else "PREFLIGHT_ONLY",
            "queued": len(queue),
            "processed": len(results),
            "next_index": len(results) + 1 if len(results) < len(queue) else None,
            "current_episode": current,
            "counts": counts,
            "episodes": results,
        })

    checkpoint()
    for index, item in enumerate(queue, start=1):
        source = Path(item["source"]).expanduser()
        row = {**item, "status": "PLANNED"}
        if not execute:
            row["reason"] = "preflight only; pass --run to start local transcription"
            results.append(row)
            checkpoint()
            continue

        current = {
            "index": index, "show": item["show"],
            "episode_title": item["episode_title"],
            "source": item["source"], "status": "IN_PROGRESS",
        }
        checkpoint(current)
        print(
            f"EPISODE_START={index}/{len(queue)} | {item['show']} | "
            f"{item['episode_title']}", flush=True,
        )
        try:
            if not source.is_file():
                raise FileNotFoundError(f"source audio not found: {source}")
            digest = sha256(source)
            reused = existing_transcript(output_dir, source, digest)
            if reused:
                row.update({"status": "TRANSCRIPT_REUSED", **reused})
            else:
                result = local_transcription.run_transcription(
                    source, executable=executable, model=model,
                    output_dir=output_dir, duration_seconds=item["duration_seconds"],
                    language=language, threads=threads,
                    progress_callback=lambda event: checkpoint({**current, **event}),
                )
                row.update({"status": "TRANSCRIBED", **result})
            row["alignment_status"] = "UNVERIFIED"
            row["chapter_generation_eligible"] = False
            try:
                row.update(build_review_only_chapter_candidates(
                    row, source, digest, item["duration_seconds"]
                ))
            except Exception as candidate_exc:
                row["chapter_candidates_status"] = "CANDIDATE_GENERATION_FAILED"
                row["chapter_candidates_error"] = (
                    f"{type(candidate_exc).__name__}: {candidate_exc}"
                )
                row["chapter_generation_eligible"] = False
        except Exception as exc:
            row.update({"status": "FAILED", "error": f"{type(exc).__name__}: {exc}"})
        results.append(row)
        checkpoint()
        print(
            f"EPISODE_RESULT={index}/{len(queue)} | {item['episode_title']} | "
            f"{row['status']}", flush=True,
        )

    counts: dict[str, int] = {}
    for item in results:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {
        "report_version": 1,
        "execution_mode": "LOCAL_WHISPER" if execute else "PREFLIGHT_ONLY",
        "queued": len(queue),
        "processed": len(results),
        "counts": counts,
        "checkpoint_path": str(checkpoint_path) if checkpoint_path else None,
        "alignment_status": "UNVERIFIED",
        "chapter_generation_eligible": False,
        "network_used": False,
        "model_downloaded": False,
        "media_modified": False,
        "sidecars_written": False,
        "conversion_run": False,
        "episodes": results,
    }

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("discovery_report", type=Path)
    parser.add_argument("coverage_report", type=Path)
    parser.add_argument("--output-dir", type=Path,
                        default=Path.home() / ".cache/pod2m4b/transcripts")
    parser.add_argument("--executable", default=str(
        Path.home() / "whisper.cpp/build/bin/whisper-cli"))
    parser.add_argument("--model", type=Path,
                        default=Path.home() / "whisper.cpp/models/ggml-base.en.bin")
    parser.add_argument("--language", default="en")
    parser.add_argument("--threads", type=int)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--run", action="store_true",
                        help="execute local transcription; default is read-only preflight")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument(
        "--checkpoint", type=Path,
        help="atomic progress checkpoint (default: REPORT.checkpoint.json)",
    )
    args = parser.parse_args(argv)
    try:
        protected = {args.discovery_report.resolve(), args.coverage_report.resolve()}
        if args.report.resolve() in protected:
            raise ValueError("--report must differ from both input reports")
        queue = load_inputs(args.discovery_report, args.coverage_report)
        if args.limit is not None:
            if args.limit < 0:
                raise ValueError("--limit must be non-negative")
            queue = queue[:args.limit]
        checkpoint_path = args.checkpoint or args.report.with_suffix(
            args.report.suffix + ".checkpoint.json"
        )
        if checkpoint_path.resolve() in protected | {args.report.resolve()}:
            raise ValueError("--checkpoint must differ from both input reports and --report")
        report = run_queue(
            queue, output_dir=args.output_dir, executable=args.executable,
            model=args.model, language=args.language, threads=args.threads,
            execute=args.run, checkpoint_path=checkpoint_path,
        )
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
        for status, count in sorted(report["counts"].items()):
            print(f"{status}={count}")
        print("ALIGNMENT_STATUS=UNVERIFIED")
        print("CHAPTER_GENERATION_ELIGIBLE=FALSE")
        print("NETWORK_USED=NO MEDIA_MODIFIED=NO SIDECARS_WRITTEN=NO")
        print(f"REPORT={args.report}")
        print(f"CHECKPOINT={checkpoint_path}")
        return 0 if not report["counts"].get("FAILED") else 1
    except Exception as exc:
        print(f"ERROR={type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
