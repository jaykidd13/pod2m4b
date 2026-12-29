#!/usr/bin/env python3
"""Compare direct Whisper with resumable chunked Whisper on one local episode.

This is a controlled transcription-only benchmark. It never creates an M4B and
never writes to the source audio. The chunk cache is retained for warm-resume
measurement; baseline temporary outputs are removed automatically.
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

import podcast_transcripts
import resumable_whisper_chunks


def sha256_file(path: Path) -> str:
    return resumable_whisper_chunks.sha256_file(Path(path))


def _words(parsed: dict) -> str:
    return " ".join(
        " ".join(str(segment.get("text") or "").split()).casefold()
        for segment in parsed.get("segments", [])
    )


def run_benchmark(source: Path, executable: Path, model: Path, output_dir: Path,
                  duration_seconds: float, language: str = "en",
                  threads: int | None = None, chunk_seconds: int = 300) -> dict:
    source = Path(source).expanduser().resolve()
    executable = Path(executable).expanduser().resolve()
    model = Path(model).expanduser().resolve()
    output_dir = Path(output_dir).expanduser().resolve()
    if not source.is_file() or not executable.is_file() or not model.is_file():
        raise FileNotFoundError("source, whisper-cli and model must all exist")
    if duration_seconds <= 0:
        raise ValueError("duration-seconds must be positive")
    output_dir.mkdir(parents=True, exist_ok=True)
    source_before = sha256_file(source)

    with tempfile.TemporaryDirectory(prefix="pod2m4b-baseline-", dir=str(output_dir)) as temp:
        baseline_dir = Path(temp)
        prefix = baseline_dir / "baseline"
        command = [
            str(executable), "-m", str(model), "-f", str(source),
            "-of", str(prefix), "-osrt", "-otxt", "-l", language,
        ]
        if threads is not None:
            command.extend(["-t", str(threads)])
        started = time.monotonic()
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        baseline_elapsed = time.monotonic() - started
        if result.returncode != 0:
            raise RuntimeError(
                f"baseline Whisper failed ({result.returncode}): {result.stderr[-2000:]}"
            )
        baseline_srt = prefix.with_suffix(".srt")
        if not baseline_srt.is_file() or not baseline_srt.stat().st_size:
            raise RuntimeError("baseline Whisper produced no SRT transcript")
        baseline_parsed = podcast_transcripts.parse_transcript(
            baseline_srt.read_bytes(), "application/x-subrip",
            duration_seconds=duration_seconds,
        )

    chunk_output = output_dir / "chunked-run"
    started = time.monotonic()
    cold = resumable_whisper_chunks.transcribe(
        source, executable=executable, model=model,
        cache_dir=output_dir / "chunk-cache",
        output_dir=chunk_output,
        duration_seconds=duration_seconds, language=language,
        threads=threads, chunk_seconds=chunk_seconds,
    )
    cold_elapsed = time.monotonic() - started
    chunk_parsed = podcast_transcripts.parse_transcript(
        Path(cold["srt_path"]).read_bytes(), "application/x-subrip",
        duration_seconds=duration_seconds,
    )

    cold_srt_hash = sha256_file(Path(cold["srt_path"]))
    started = time.monotonic()
    warm = resumable_whisper_chunks.transcribe(
        source, executable=executable, model=model,
        cache_dir=output_dir / "chunk-cache",
        output_dir=output_dir / "warm-run",
        duration_seconds=duration_seconds, language=language,
        threads=threads, chunk_seconds=chunk_seconds,
    )
    warm_elapsed = time.monotonic() - started
    warm_srt_hash = sha256_file(Path(warm["srt_path"]))
    source_after = sha256_file(source)
    similarity = difflib.SequenceMatcher(
        None, _words(baseline_parsed), _words(chunk_parsed)
    ).ratio()
    if source_after != source_before:
        raise RuntimeError("source audio changed during benchmark")
    if warm["cache_hits"] != warm["chunk_count"] or warm["cache_misses"] != 0:
        raise RuntimeError("warm run did not reuse every verified completed chunk")
    if cold_srt_hash != warm_srt_hash:
        raise RuntimeError("warm cached transcript differs from cold chunked transcript")
    if not chunk_parsed["timecoded_segment_count"]:
        raise RuntimeError("chunked transcript contains no timed segments")

    duration = float(duration_seconds)
    return {
        "schema_version": 1,
        "status": "PASS",
        "source_path": str(source),
        "source_sha256": source_before,
        "duration_seconds": duration,
        "model_sha256": sha256_file(model),
        "whisper_executable_sha256": sha256_file(executable),
        "ffmpeg_sha256": cold["ffmpeg_sha256"],
        "chunk_seconds": chunk_seconds,
        "chunk_count": cold["chunk_count"],
        "cold_chunk_cache_hits": cold["cache_hits"],
        "cold_chunk_cache_misses": cold["cache_misses"],
        "warm_chunk_cache_hits": warm["cache_hits"],
        "warm_chunk_cache_misses": warm["cache_misses"],
        "baseline_elapsed_seconds": round(baseline_elapsed, 3),
        "chunked_cold_elapsed_seconds": round(cold_elapsed, 3),
        "chunked_warm_elapsed_seconds": round(warm_elapsed, 3),
        "baseline_real_time_factor": round(baseline_elapsed / duration, 4),
        "chunked_cold_real_time_factor": round(cold_elapsed / duration, 4),
        "chunked_warm_real_time_factor": round(warm_elapsed / duration, 4),
        "transcript_text_similarity": round(similarity, 5),
        "baseline_timed_segments": baseline_parsed["timecoded_segment_count"],
        "chunked_timed_segments": chunk_parsed["timecoded_segment_count"],
        "source_unchanged": True,
        "chunk_cache_root": cold["chunk_cache_root"],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--executable", type=Path,
                        default=Path.home() / "whisper.cpp/build/bin/whisper-cli")
    parser.add_argument("--model", type=Path,
                        default=Path.home() / "whisper.cpp/models/ggml-base.en.bin")
    parser.add_argument("--output-dir", type=Path,
                        default=Path.home() / ".cache/pod2m4b/benchmarks")
    parser.add_argument("--duration-seconds", type=float, required=True)
    parser.add_argument("--language", default="en")
    parser.add_argument("--threads", type=int)
    parser.add_argument("--chunk-seconds", type=int, default=300)
    args = parser.parse_args(argv)
    try:
        report = run_benchmark(
            args.source, args.executable, args.model, args.output_dir,
            args.duration_seconds, args.language, args.threads, args.chunk_seconds,
        )
        report_path = args.output_dir / (
            "whisper-benchmark-" + report["source_sha256"][:16] + ".json"
        )
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print("BENCHMARK_STATUS=PASS")
        print(f"REPORT={report_path}")
        for key in (
            "baseline_elapsed_seconds", "chunked_cold_elapsed_seconds",
            "chunked_warm_elapsed_seconds", "baseline_real_time_factor",
            "chunked_cold_real_time_factor", "transcript_text_similarity",
            "chunk_count", "warm_chunk_cache_hits",
        ):
            print(f"{key.upper()}={report[key]}")
        print("SOURCE_UNCHANGED=YES")
        return 0
    except Exception as exc:
        print("BENCHMARK_STATUS=FAIL")
        print(f"ERROR={type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
