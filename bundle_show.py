#!/usr/bin/env python3
"""Build one M4B for one show, one chapter per episode, oldest first.

Sources are only read. Existing outputs are never overwritten and nothing is
deleted except this run's own temporary files. Any episode that cannot be
probed, dated or fully decoded stops the whole run.
"""
from __future__ import annotations

import argparse
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RATE = 44100
BYTES_PER_SECOND = RATE * 2 * 2  # 16-bit stereo PCM


def load_engine(folder):
    path = Path(folder).expanduser().resolve() / "pod2m4b"
    if not path.is_file():
        raise RuntimeError(f"pod2m4b engine not found: {path}")
    sys.path.insert(0, str(path.parent))
    loader = importlib.machinery.SourceFileLoader("pod2m4b_engine", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def collect(engine, folder, show, feed):
    """Return every episode in chronological order, or raise."""
    files = sorted(
        p for p in folder.iterdir()
        if p.suffix.lower() in engine.EXTS and not p.name.startswith(".")
    )
    if not files:
        raise RuntimeError(f"no audio files in {folder}")
    episodes, undated = [], []
    for index, path in enumerate(files, 1):
        print(f"CHECKING {index}/{len(files)}: {path.name}", flush=True)
        if path.is_symlink() or not path.is_file():
            raise RuntimeError(f"not a regular file: {path}")
        info = engine.probe(path)
        if not any(s.get("codec_type") == "audio" for s in info.get("streams", [])):
            raise RuntimeError(f"no audio stream: {path.name}")
        tags = engine.tagmap(info)
        title = engine._pod2m4b_episode_title(tags, path)
        found = engine.publication_dates.resolve_publication_date(
            tags=tags, title=title, show=show, explicit_feed_url=feed
        )
        date = engine.publication_dates.parse_full_date(found.get("date"))
        if found.get("status") != "VERIFIED" or not date:
            undated.append(path.name)
            continue
        episodes.append({"path": path, "title": title, "date": date,
                         "ms": engine.duration_ms(info)})
    if undated:
        for name in undated:
            print(f"NO_VERIFIED_DATE: {name}")
        raise RuntimeError(
            f"{len(undated)} of {len(files)} episodes have no verified publication "
            "date; nothing written (try --feed with the show's RSS URL)"
        )
    episodes.sort(key=lambda e: (e["date"], e["path"].name.casefold()))
    return episodes


def encode(episodes, target, bitrate, log_dir):
    """Stream every episode into one AAC encoder; return decoded byte counts."""
    sizes = []
    encoder_log = log_dir / "encoder.log"
    with encoder_log.open("wb") as errors:
        encoder = subprocess.Popen(
            ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y",
             "-f", "s16le", "-ar", str(RATE), "-ac", "2", "-i", "pipe:0",
             "-c:a", "aac", "-b:a", f"{bitrate}k", "-f", "ipod", str(target)],
            stdin=subprocess.PIPE, stderr=errors)
        try:
            for index, episode in enumerate(episodes, 1):
                name = episode["path"].name
                print(f"ENCODING {index}/{len(episodes)}: {episode['date']} {name}",
                      flush=True)
                size = 0
                decoder_log = log_dir / "decoder.log"
                with decoder_log.open("wb") as decoder_errors:
                    decoder = subprocess.Popen(
                        ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error",
                         "-i", str(episode["path"]), "-map", "0:a:0",
                         "-f", "s16le", "-ar", str(RATE), "-ac", "2", "pipe:1"],
                        stdout=subprocess.PIPE, stderr=decoder_errors)
                    try:
                        while chunk := decoder.stdout.read(1024 * 1024):
                            encoder.stdin.write(chunk)
                            size += len(chunk)
                    finally:
                        decoder.stdout.close()
                        if decoder.poll() is None and sys.exc_info()[0]:
                            decoder.kill()
                        decoder.wait()
                seconds = size / BYTES_PER_SECOND
                if decoder.returncode or abs(seconds - episode["ms"] / 1000) > 5:
                    detail = decoder_log.read_text(errors="replace")[-800:]
                    raise RuntimeError(
                        f"decode failed or truncated: {name} "
                        f"(got {seconds:.0f}s of {episode['ms'] / 1000:.0f}s) {detail}")
                sizes.append(size)
            encoder.stdin.close()
            if encoder.wait():
                raise RuntimeError(
                    "encoder failed: " + encoder_log.read_text(errors="replace")[-800:])
        finally:
            if encoder.poll() is None:
                encoder.kill()
                encoder.wait()
    return sizes


def build(engine, args, episodes, output):
    total_seconds = sum(e["ms"] for e in episodes) / 1000
    needed = int(total_seconds * args.bitrate * 1000 / 8 * 2.2)
    free = shutil.disk_usage(args.output).free
    if free < needed:
        raise RuntimeError(
            f"not enough space: need about {needed // 10**6} MB, have {free // 10**6} MB")
    with tempfile.TemporaryDirectory(prefix=".bundle.", dir=str(args.output)) as temp:
        work = Path(temp)
        audio, final = work / "audio.m4a", work / "final.m4b"
        sizes = encode(episodes, audio, args.bitrate, work)
        parts, total_bytes, previous_ms = [], 0, 0
        for episode, size in zip(episodes, sizes):
            total_bytes += size
            end_ms = round(total_bytes * 1000 / BYTES_PER_SECOND)
            parts.append({"title": episode["title"], "subchapters": [],
                          "duration_ms": end_ms - previous_ms})
            previous_ms = end_ms
        meta, chapters, total_ms = engine.ffmeta_text(args.show, parts, 0)
        (work / "chapters.ffmeta").write_text(meta, encoding="utf-8")
        print("ADDING CHAPTERS AND VERIFYING", flush=True)
        engine.run([
            "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y",
            "-i", audio, "-f", "ffmetadata", "-i", work / "chapters.ffmeta",
            "-map", "0:a:0", "-map_metadata", "1", "-map_chapters", "1",
            "-c", "copy", "-movflags", "+faststart", "-f", "ipod", final])
        check = engine.probe(final)
        streams = sum(s.get("codec_type") == "audio" for s in check.get("streams", []))
        if streams != 1 or abs(engine.duration_ms(check) - total_ms) > 5000:
            raise RuntimeError("bundle failed stream or duration validation")
        engine._pod2m4b_validate_chapters(check.get("chapters", []), chapters)
        decoded = subprocess.run(
            ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-i", str(final),
             "-map", "0:a:0", "-f", "null", "-"],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if decoded.returncode:
            raise RuntimeError("full decode failed: " + decoded.stderr[-800:])
        # Reserve the public name exclusively; this also works on Android
        # shared storage, where hard links are generally unavailable.
        try:
            reservation = output.open("xb")
        except FileExistsError:
            raise RuntimeError(f"refusing to overwrite: {output}") from None
        try:
            reservation_stat = os.fstat(reservation.fileno())
            reservation.close()
            # Replace only our empty reservation with the fully verified file.
            # This is safe against other writers that also refuse existing names;
            # a writer deliberately replacing our reservation can still race us.
            os.replace(final, output)
        except BaseException:
            try:
                current = output.stat()
                if (current.st_dev, current.st_ino) == (
                        reservation_stat.st_dev, reservation_stat.st_ino):
                    output.unlink()
            except FileNotFoundError:
                pass
            raise
        finally:
            if not reservation.closed:
                reservation.close()


def main(argv=None, engine=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("show", help="exact show folder name")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--engine-dir", type=Path, default=Path(__file__).parent)
    parser.add_argument("--feed", default="", help="RSS URL used to date episodes")
    parser.add_argument("--bitrate", type=int, default=96, help="kbps (default 96)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        engine = engine or load_engine(args.engine_dir)
        args.source = args.source or engine.SRC
        args.output = args.output or engine.OUT
        if Path(args.show).name != args.show or args.show in ("", ".", ".."):
            raise RuntimeError("show must be a plain folder name")
        folder = args.source / args.show
        if not folder.is_dir():
            raise RuntimeError(f"show folder not found: {folder}")
        output = args.output / (engine._pod2m4b_safe_stem(args.show) + " - Complete.m4b")
        if output.exists():
            raise RuntimeError(f"refusing to overwrite: {output}")
        episodes = collect(engine, folder, args.show, args.feed)
        for number, episode in enumerate(episodes, 1):
            print(f"ORDER {number}: {episode['date']} | {episode['title']}")
        dates = [e["date"] for e in episodes]
        if len(set(dates)) != len(dates):
            print("NOTE: episodes sharing a date are ordered by filename")
        hours = sum(e["ms"] for e in episodes) / 3600000
        print(f"EPISODES={len(episodes)} HOURS={hours:.1f} OUTPUT={output}")
        if args.dry_run:
            print("DRY_RUN: nothing written")
            return 0
        args.output.mkdir(parents=True, exist_ok=True)
        lock = engine.STATE / "lock"
        engine._pod2m4b_acquire_lock(lock)
        try:
            build(engine, args, episodes, output)
        finally:
            (lock / "pid").unlink(missing_ok=True)
            lock.rmdir()
        print(f"SUCCESS: {output} ({len(episodes)} chapters)")
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
