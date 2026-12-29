"""Live FFmpeg progress reporting for long podcast conversions.

Progress is observational only: a stall warning never kills FFmpeg. stderr is
written to a per-episode log so stdout can be consumed safely without pipe
deadlocks. The caller's temporary output and validation/publication flow remain
unchanged.
"""
from __future__ import annotations

import os
import selectors
import subprocess
import time
from pathlib import Path


def _timestamp_seconds(value: str) -> float | None:
    """Parse FFmpeg's HH:MM:SS.microseconds out_time field."""
    try:
        hours, minutes, seconds = value.strip().split(":")
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except (AttributeError, TypeError, ValueError):
        return None


def _progress_seconds(fields: dict[str, str]) -> float | None:
    value = fields.get("out_time")
    if value and value != "N/A":
        parsed = _timestamp_seconds(value)
        if parsed is not None:
            return parsed
    # FFmpeg documents out_time_ms as microseconds despite the field name.
    raw = fields.get("out_time_ms")
    try:
        return int(raw) / 1_000_000 if raw not in (None, "", "N/A") else None
    except (TypeError, ValueError):
        return None


def _completion_summary(
    episode_label: str,
    elapsed_seconds: float,
    audio_seconds: float,
    *,
    success: bool,
    return_code: int = 0,
) -> str:
    elapsed = max(0.0, float(elapsed_seconds))
    audio = max(0.0, float(audio_seconds))
    speed = audio / elapsed if elapsed > 0 and audio > 0 else 0.0
    state = "FFMPEG_COMPLETE" if success else "FFMPEG_FAILED"
    suffix = "" if success else f" | return_code={int(return_code)}"
    return (
        f"{state}: {episode_label} | elapsed={elapsed:.1f}s "
        f"| audio_duration={audio:.1f}s | speed={speed:.2f}x{suffix}"
    )


def run_with_progress(
    cmd,
    *,
    duration_ms: int,
    episode_label: str,
    log_path: str | Path,
    heartbeat_seconds: int = 15,
    stall_seconds: int = 120,
) -> None:
    """Run FFmpeg, print measurable audio progress, and warn (never kill) on stalls."""
    command = [str(part) for part in cmd]
    if command[0] != "ffmpeg":
        raise ValueError("progress runner only accepts an ffmpeg command")
    command = command[:-1] + ["-progress", "pipe:1", "-nostats", command[-1]]
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"FFMPEG_STDERR_LOG={log_path}", flush=True)
    duration_seconds = max(0.001, duration_ms / 1000)
    started = time.monotonic()
    last_advance = started
    last_report = 0.0
    last_seconds = -1.0
    warned_stall = False
    fields: dict[str, str] = {}

    with log_path.open("w", encoding="utf-8") as stderr_log:
        process = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=stderr_log,
            text=False, bufsize=0,
        )
        assert process.stdout is not None
        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ)
        pending = b""
        try:
            while True:
                events = selector.select(timeout=1.0)
                now = time.monotonic()
                for key, _ in events:
                    chunk = os.read(key.fileobj.fileno(), 65536)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    pending += chunk
                    while b"\n" in pending:
                        raw, pending = pending.split(b"\n", 1)
                        line = raw.decode("utf-8", errors="replace").strip()
                        if "=" not in line:
                            continue
                        name, value = line.split("=", 1)
                        fields[name] = value
                        if name == "progress":
                            current = _progress_seconds(fields)
                            if current is not None and current > last_seconds:
                                last_seconds = current
                                last_advance = now
                                warned_stall = False
                            if now - last_report >= heartbeat_seconds:
                                elapsed = now - started
                                if current is not None:
                                    pct = min(100.0, max(0.0, current / duration_seconds * 100))
                                    print(
                                        f"PROGRESS: {episode_label} | "
                                        f"{pct:5.1f}% | {current/60:.1f}/{duration_seconds/60:.1f} min "
                                        f"| elapsed={elapsed:.0f}s",
                                        flush=True,
                                    )
                                else:
                                    print(
                                        f"HEARTBEAT: {episode_label} | "
                                        f"FFmpeg active | elapsed={elapsed:.0f}s",
                                        flush=True,
                                    )
                                last_report = now
                            fields = {}
                if process.poll() is not None and not events:
                    # Drain any final bytes already buffered by the pipe.
                    tail = process.stdout.read()
                    if tail:
                        pending += tail
                        for raw in pending.splitlines():
                            line = raw.decode("utf-8", errors="replace").strip()
                            if "=" in line:
                                name, value = line.split("=", 1)
                                fields[name] = value
                    break
                if (process.poll() is None and not warned_stall
                        and now - last_advance >= stall_seconds):
                    print(
                        f"POSSIBLE_STALL: {episode_label} | no FFmpeg timestamp "
                        f"advance for {stall_seconds}s; process left running",
                        flush=True,
                    )
                    warned_stall = True
        except BaseException:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            raise
        finally:
            selector.close()
            process.stdout.close()
        return_code = process.wait()

    elapsed_seconds = max(0.0, time.monotonic() - started)
    audio_seconds = max(0.0, last_seconds)
    print(
        _completion_summary(
            episode_label, elapsed_seconds, audio_seconds,
            success=(return_code == 0), return_code=return_code,
        ),
        flush=True,
    )
    if return_code:
        detail = log_path.read_text(encoding="utf-8", errors="replace")[-2000:]
        raise subprocess.CalledProcessError(return_code, command, stderr=detail)
