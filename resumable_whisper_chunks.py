"""Crash-resumable, file-backed Whisper transcription in deterministic chunks.

Each completed chunk is committed with its WAV, SRT, TXT and a hash manifest.
Only a complete, hash-verified chunk is reusable after interruption. No network
access or source-media writes are performed.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import fcntl
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from typing import Callable

import podcast_transcripts


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _atomic_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix="." + path.name + ".",
                                        suffix=".tmp", dir=str(path.parent))
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(value)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def _fsync_directory(path: Path) -> None:
    try:
        descriptor = os.open(str(path), os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    except OSError:
        return
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix="." + path.name + ".", suffix=".tmp",
                                        dir=str(path.parent))
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _timestamp(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d},{millis:03d}"


def _valid_cached_chunk(directory: Path, expected: dict) -> dict | None:
    manifest_path = directory / "chunk.json"
    wav = directory / "audio.wav"
    srt = directory / "transcript.srt"
    txt = directory / "transcript.txt"
    if directory.is_symlink() or not directory.is_dir():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("status") != "COMPLETE":
            return None
        for key, value in expected.items():
            if manifest.get(key) != value:
                return None
        if any(p.is_symlink() or not p.is_file() for p in (srt, txt)):
            return None
        if wav.exists() or wav.is_symlink():
            if wav.is_symlink() or not wav.is_file() or manifest.get("wav_sha256") != sha256_file(wav):
                return None
        elif manifest.get("wav_retained") is not False:
            return None
        if (manifest.get("srt_sha256") != sha256_file(srt)
                or manifest.get("txt_sha256") != sha256_file(txt)):
            return None
        parsed = podcast_transcripts.parse_transcript(
            srt.read_bytes(), "application/x-subrip",
            duration_seconds=float(expected["duration_seconds"]) + 0.25,
        )
        if not parsed["segments"] or not parsed["timecoded_segment_count"]:
            return None
        return {"directory": str(directory), "manifest": manifest,
                "segments": parsed["segments"], "text": txt.read_text(encoding="utf-8")}
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _transcribe_unlocked(
    source: Path,
    *,
    executable: Path,
    model: Path,
    cache_dir: Path,
    output_dir: Path,
    duration_seconds: float,
    language: str = "en",
    threads: int | None = None,
    chunk_seconds: int = 300,
    progress_callback: Callable[[dict], None] | None = None,
    runner=None,
) -> dict:
    """Transcribe fixed-duration chunks and reuse only verified completed chunks."""
    source = Path(source).resolve()
    executable = Path(executable).resolve()
    model = Path(model).resolve()
    cache_dir = Path(cache_dir).resolve()
    output_dir = Path(output_dir).resolve()
    duration = float(duration_seconds)
    if not source.is_file() or not executable.is_file() or not model.is_file():
        raise FileNotFoundError("source, whisper executable and model must exist")
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("duration_seconds must be finite and positive")
    if isinstance(chunk_seconds, bool) or chunk_seconds < 60:
        raise ValueError("chunk_seconds must be at least 60")
    if threads is not None and threads < 1:
        raise ValueError("threads must be positive")
    run = runner or subprocess.run
    transcription_started = time.monotonic()
    source_hash = sha256_file(source)
    model_hash = sha256_file(model)
    executable_hash = sha256_file(executable)
    ffmpeg_path = shutil.which("ffmpeg")
    if not ffmpeg_path:
        raise FileNotFoundError("ffmpeg executable is required for chunk extraction")
    ffmpeg_hash = sha256_file(Path(ffmpeg_path))
    config = {
        "schema_version": 2,
        "source_sha256": source_hash,
        "model_sha256": model_hash,
        "executable_sha256": executable_hash,
        "ffmpeg_sha256": ffmpeg_hash,
        "language": language,
        "threads": threads,
        "chunk_seconds": int(chunk_seconds),
        "sample_rate": 16000,
        "channels": 1,
        "whisper_args_version": 1,
    }
    config_hash = hashlib.sha256(
        json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    root = cache_dir / source_hash / config_hash
    root.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    all_segments = []
    all_text = []
    chunks = []
    count = math.ceil(duration / chunk_seconds)
    # Avoid tiny tail chunks that Whisper often cannot decode meaningfully.
    # Fold a remainder under 60 seconds into the preceding chunk (maximum 6 min).
    remainder = duration - (count - 1) * chunk_seconds
    if count > 1 and remainder < 60:
        count -= 1
    for index in range(count):
        start = index * chunk_seconds
        length = (
            duration - start if index == count - 1
            else float(chunk_seconds)
        )
        chunk_dir = root / f"chunk-{index:05d}"
        expected = {
            "schema_version": 2,
            "status": "COMPLETE",
            "index": index,
            "start_seconds": start,
            "duration_seconds": round(length, 3),
            **config,
        }
        cached = _valid_cached_chunk(chunk_dir, expected)
        cache_hit = cached is not None
        if cached is None:
            if chunk_dir.exists() or chunk_dir.is_symlink():
                if chunk_dir.is_symlink() or not chunk_dir.is_dir():
                    raise RuntimeError(f"unsafe chunk cache path: {chunk_dir}")
                shutil.rmtree(chunk_dir)
            temporary = Path(tempfile.mkdtemp(
                prefix=f".chunk-{index:05d}.", dir=str(root)
            ))
            try:
                wav = temporary / "audio.wav"
                ffmpeg = [
                    str(ffmpeg_path), "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-ss", str(start), "-i", str(source), "-t", f"{length:.3f}",
                    "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                    "-y", str(wav),
                ]
                extracted = run(ffmpeg, capture_output=True, text=True, check=False)
                if extracted.returncode != 0 or not wav.is_file() or wav.stat().st_size <= 44:
                    raise RuntimeError(
                        f"ffmpeg chunk extraction failed at {start}s: "
                        f"{getattr(extracted, 'stderr', '')[-800:]}"
                    )
                prefix = temporary / "transcript"
                command = [
                    str(executable), "-m", str(model), "-f", str(wav),
                    "-of", str(prefix), "-osrt", "-otxt", "-l", language,
                ]
                if threads is not None:
                    command.extend(["-t", str(threads)])
                started = time.monotonic()
                transcribed = run(command, capture_output=True, text=True, check=False)
                if transcribed.returncode != 0:
                    raise RuntimeError(
                        f"whisper-cli chunk {index} exited {transcribed.returncode}: "
                        f"{getattr(transcribed, 'stderr', '')[-1000:]}"
                    )
                srt = prefix.with_suffix(".srt")
                txt = prefix.with_suffix(".txt")
                if not srt.is_file() or not txt.is_file() or not srt.stat().st_size or not txt.stat().st_size:
                    raise RuntimeError(f"whisper-cli chunk {index} produced incomplete outputs")
                parsed = podcast_transcripts.parse_transcript(
                    srt.read_bytes(), "application/x-subrip",
                    duration_seconds=length + 0.25,
                )
                if not parsed["segments"] or not parsed["timecoded_segment_count"]:
                    raise RuntimeError(f"whisper-cli chunk {index} has no timed transcript")
                # Flush every payload before the completion marker and atomic directory rename.
                for durable_file in (wav, srt, txt):
                    with durable_file.open("rb+") as handle:
                        os.fsync(handle.fileno())
                _fsync_directory(temporary)
                wav_hash = sha256_file(wav)
                srt_hash = sha256_file(srt)
                txt_hash = sha256_file(txt)
                wav.unlink()
                _fsync_directory(temporary)
                manifest = {
                    **expected,
                    "wav_sha256": wav_hash,
                    "wav_retained": False,
                    "srt_sha256": srt_hash,
                    "txt_sha256": txt_hash,
                    "completed_at_unix": int(time.time()),
                    "elapsed_seconds": round(time.monotonic() - started, 3),
                }
                _atomic_json(temporary / "chunk.json", manifest)
                os.replace(temporary, chunk_dir)
                _fsync_directory(root)
                cached = _valid_cached_chunk(chunk_dir, expected)
                if cached is None:
                    raise RuntimeError(f"newly committed chunk {index} failed cache verification")
            except BaseException:
                # Leave incomplete temp artifacts for diagnosis; they are never reusable.
                raise
        chunks.append({
            "index": index, "start_seconds": start,
            "duration_seconds": round(length, 3),
            "cache_dir": str(chunk_dir), "cache_hit": cache_hit,
        })
        for segment in cached["segments"]:
            absolute_start = float(segment["start_seconds"]) + start
            raw_end = segment.get("end_seconds")
            absolute_end = (float(raw_end) + start) if raw_end is not None else None
            if absolute_start >= duration:
                continue
            if absolute_end is not None:
                absolute_end = min(absolute_end, duration)
                if absolute_end <= absolute_start:
                    continue
            all_segments.append({
                **segment, "start_seconds": absolute_start,
                "end_seconds": absolute_end,
            })
        all_text.append(cached["text"].strip())
        if progress_callback is not None:
            progress_callback({
                "status": "CHUNK_COMPLETE", "chunk_index": index,
                "chunk_count": count, "cache_hit": chunks[-1]["cache_hit"],
                "completed_chunks": index + 1,
            })

    after_hash = sha256_file(source)
    if after_hash != source_hash:
        raise RuntimeError("source audio changed during chunk transcription")
    all_segments.sort(key=lambda item: (item["start_seconds"], item.get("end_seconds") or 0))
    srt_lines = []
    for index, segment in enumerate(all_segments, 1):
        start = float(segment["start_seconds"])
        end = segment.get("end_seconds")
        if end is None or float(end) <= start:
            end = min(duration, start + 1.0)
        srt_lines.extend([
            str(index),
            f"{_timestamp(start)} --> {_timestamp(float(end))}",
            str(segment["text"]),
            "",
        ])
    combined_srt = output_dir / "transcript.srt"
    combined_txt = output_dir / "transcript.txt"
    _atomic_text(combined_srt, "\n".join(srt_lines))
    _atomic_text(combined_txt, "\n\n".join(part for part in all_text if part) + "\n")
    return {
        "srt_path": str(combined_srt), "txt_path": str(combined_txt),
        "chunks": chunks, "chunk_count": count,
        "cache_hits": sum(1 for item in chunks if item["cache_hit"]),
        "cache_misses": sum(1 for item in chunks if not item["cache_hit"]),
        "chunk_cache_root": str(root), "chunk_config_sha256": config_hash,
        "source_sha256": source_hash, "model_sha256": model_hash,
        "executable_sha256": executable_hash,
        "ffmpeg_sha256": ffmpeg_hash,
        "elapsed_seconds": round(time.monotonic() - transcription_started, 3),
        "transcript_segment_count": len(all_segments),
    }
def transcribe(
    source: Path,
    *,
    executable: Path,
    model: Path,
    cache_dir: Path,
    output_dir: Path,
    duration_seconds: float,
    language: str = "en",
    threads: int | None = None,
    chunk_seconds: int = 300,
    progress_callback: Callable[[dict], None] | None = None,
    runner=None,
) -> dict:
    """Serialize workers for the same source hash; distinct episodes may run in parallel."""
    source = Path(source).resolve()
    cache_dir = Path(cache_dir).expanduser().resolve()
    cache_dir.mkdir(parents=True, exist_ok=True)
    source_hash = sha256_file(source)
    lock_path = cache_dir / (source_hash + ".lock")
    with lock_path.open("a+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            return _transcribe_unlocked(
                source, executable=executable, model=model, cache_dir=cache_dir,
                output_dir=output_dir, duration_seconds=duration_seconds,
                language=language, threads=threads, chunk_seconds=chunk_seconds,
                progress_callback=progress_callback, runner=runner,
            )
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

