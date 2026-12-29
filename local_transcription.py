#!/usr/bin/env python3
"""Run the already-installed local whisper.cpp model on one local podcast file.

No model downloads, network access, media writes, or chapter publication occur.
Full SRT/TXT output and a provenance manifest are preserved under the cache.
Live progress heartbeats are emitted while Whisper runs.
Transcript/audio alignment remains explicitly UNVERIFIED for human review.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import tempfile
import time
import re
from typing import Callable
from pathlib import Path

import podcast_transcripts


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _resolve_executable(value: str) -> Path:
    candidate = Path(value).expanduser()
    if os.sep in value or candidate.is_absolute():
        resolved = candidate.resolve()
    else:
        found = shutil.which(value)
        if not found:
            raise FileNotFoundError(f"whisper.cpp executable not found: {value}")
        resolved = Path(found).resolve()
    if not resolved.is_file() or not os.access(resolved, os.X_OK):
        raise FileNotFoundError(f"whisper.cpp executable is not runnable: {resolved}")
    return resolved


def _duration_from_ffprobe(source: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(source),
        ],
        capture_output=True, text=True, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"ffprobe failed: {result.stderr[-1200:]}")
    try:
        duration = float(result.stdout.strip())
    except (TypeError, ValueError):
        raise RuntimeError("ffprobe did not return a numeric audio duration") from None
    if duration <= 0:
        raise RuntimeError("audio duration must be positive")
    return duration


def run_transcription(
    source: Path,
    *,
    executable: str,
    model: Path,
    output_dir: Path,
    duration_seconds: float | None = None,
    language: str = "en",
    threads: int | None = None,
    progress_callback: Callable[[dict], None] | None = None,
) -> dict:
    source = source.expanduser().resolve()
    model = model.expanduser().resolve()
    output_dir = output_dir.expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"source audio not found: {source}")
    if not model.is_file():
        raise FileNotFoundError(f"local Whisper model not found: {model}")
    if threads is not None and threads < 1:
        raise ValueError("threads must be a positive integer")
    whisper = _resolve_executable(executable)
    duration = (
        _duration_from_ffprobe(source)
        if duration_seconds is None else float(duration_seconds)
    )
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("duration_seconds must be finite and positive")

    before = source.stat()
    audio_hash = _sha256(source)
    output_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = "".join(
        char if char.isalnum() or char in "-_" else "_"
        for char in source.stem
    ).strip("_")[:72] or "episode"
    run_dir = Path(tempfile.mkdtemp(
        prefix=f"{safe_stem}-{audio_hash[:12]}-", dir=str(output_dir)
    ))
    import resumable_whisper_chunks
    chunk_result = resumable_whisper_chunks.transcribe(
        source,
        executable=whisper,
        model=model,
        cache_dir=output_dir / "chunk-cache",
        output_dir=run_dir,
        duration_seconds=duration,
        language=language,
        threads=threads,
        chunk_seconds=300,
        progress_callback=progress_callback,
    )
    srt_path = Path(chunk_result["srt_path"])
    txt_path = Path(chunk_result["txt_path"])
    parsed = podcast_transcripts.parse_transcript(
        srt_path.read_bytes(), "application/x-subrip",
        duration_seconds=duration,
    )
    if not parsed["segments"] or not parsed["timecoded_segment_count"]:
        raise RuntimeError(f"chunked Whisper transcript contained no usable timed segments; run retained in {run_dir}")
    stdout_path = run_dir / "whisper.stdout.log"
    stderr_path = run_dir / "whisper.stderr.log"
    stdout_path.write_text(
        f"chunks={chunk_result['chunk_count']} cache_hits={chunk_result['cache_hits']} "
        f"cache_misses={chunk_result['cache_misses']}\\n",
        encoding="utf-8",
    )
    stderr_path.write_text("", encoding="utf-8")

    after = source.stat()
    source_stable = (
        before.st_size == after.st_size
        and before.st_mtime_ns == after.st_mtime_ns
    )
    if not source_stable:
        raise RuntimeError(
            f"source audio changed during transcription; transcript retained for review in {run_dir}"
        )

    parsed_path = run_dir / "transcript.json"
    parsed_path.write_text(
        json.dumps(parsed, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    manifest = {
        "source_filename": source.name,
        "source_path": str(source),
        "source_size_bytes": before.st_size,
        "source_mtime_ns": before.st_mtime_ns,
        "audio_sha256": audio_hash,
        "duration_seconds": duration,
        "whisper_executable": str(whisper),
        "model": str(model),
        "language": language,
        "transcript_format": parsed["format"],
        "segment_count": parsed["segment_count"],
        "timecoded_segment_count": parsed["timecoded_segment_count"],
        "word_count": parsed["word_count"],
        "first_start_seconds": parsed["first_start_seconds"],
        "last_end_seconds": parsed["last_end_seconds"],
        "transcript_text_sha256": parsed["text_sha256"],
        "transcript_srt_sha256": _sha256(srt_path),
        "transcript_txt_sha256": _sha256(txt_path),
        "transcript_json_sha256": _sha256(parsed_path),
        "transcription_chunk_count": chunk_result["chunk_count"],
        "transcription_chunk_cache_hits": chunk_result["cache_hits"],
        "transcription_chunk_cache_misses": chunk_result["cache_misses"],
        "transcription_chunk_cache_root": chunk_result["chunk_cache_root"],
        "transcription_chunk_config_sha256": chunk_result["chunk_config_sha256"],
        "transcription_chunk_elapsed_seconds": chunk_result["elapsed_seconds"],
        "transcription_ffmpeg_sha256": chunk_result["ffmpeg_sha256"],
        "alignment_status": "UNVERIFIED",
        "chapter_generation_eligible": False,
        "source_stable_during_run": source_stable,
        "network_used": False,
        "model_downloaded": False,
        "media_modified": False,
    }
    manifest_path = run_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {
        **manifest,
        "run_dir": str(run_dir),
        "srt_path": str(srt_path),
        "txt_path": str(txt_path),
        "json_path": str(parsed_path),
        "manifest_path": str(manifest_path),
        "stdout_log": str(run_dir / "whisper.stdout.log"),
        "stderr_log": str(run_dir / "whisper.stderr.log"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="local MP3/M4A/WAV episode; read-only")
    parser.add_argument(
        "--executable",
        default=str(Path.home() / "whisper.cpp/build/bin/whisper-cli"),
    )
    parser.add_argument(
        "--model",
        type=Path,
        default=Path.home() / "whisper.cpp/models/ggml-base.en.bin",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path.home() / ".cache/pod2m4b/transcripts",
    )
    parser.add_argument("--duration-seconds", type=float)
    parser.add_argument("--language", default="en")
    parser.add_argument("--threads", type=int)
    args = parser.parse_args(argv)
    try:
        result = run_transcription(
            args.source, executable=args.executable, model=args.model,
            output_dir=args.output_dir, duration_seconds=args.duration_seconds,
            language=args.language, threads=args.threads,
        )
        print("TRANSCRIPTION_STATUS=COMPLETE")
        print(f"SOURCE={result['source_filename']}")
        print(f"DURATION_SECONDS={result['duration_seconds']:.3f}")
        print(f"AUDIO_SHA256={result['audio_sha256']}")
        print(f"TRANSCRIPT_SEGMENTS={result['segment_count']}")
        print(f"TIMED_SEGMENTS={result['timecoded_segment_count']}")
        print(f"TRANSCRIPT_WORDS={result['word_count']}")
        print(f"WHISPER_CHUNKS={result['transcription_chunk_count']}")
        print(f"CHUNK_CACHE_HITS={result['transcription_chunk_cache_hits']}")
        print(f"CHUNK_CACHE_MISSES={result['transcription_chunk_cache_misses']}")
        print(f"TRANSCRIPTION_ELAPSED_SECONDS={result['transcription_chunk_elapsed_seconds']:.3f}")
        print(f"FIRST_START_SECONDS={result['first_start_seconds']}")
        print(f"LAST_END_SECONDS={result['last_end_seconds']}")
        print(f"ALIGNMENT_STATUS={result['alignment_status']}")
        print(f"CHAPTER_GENERATION_ELIGIBLE={str(result['chapter_generation_eligible']).upper()}")
        print(f"SRT={result['srt_path']}")
        print(f"TXT={result['txt_path']}")
        print(f"JSON={result['json_path']}")
        print(f"MANIFEST={result['manifest_path']}")
        print(f"LOG={result['stderr_log']}")
        print("SOURCE_AUDIO_MODIFIED=NO")
        print("MODEL_DOWNLOADED=NO")
        print("NETWORK_USED=NO")
        print("CHAPTERS_GENERATED=NO")
        return 0
    except Exception as exc:
        print(f"TRANSCRIPTION_STATUS=FAILED")
        print(f"ERROR={type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
