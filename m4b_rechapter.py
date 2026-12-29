#!/usr/bin/env python3
"""Write new chapters to a copy of an M4B. The original is never modified.

Usage: m4b_rechapter.py BOOK.m4b CHAPTERS.txt [--apply]
CHAPTERS.txt has one "H:MM:SS Title" (or "MM:SS Title") per line, starting at 0.
Without --apply the copy is built, checked and then discarded.
"""
import json, os, re, subprocess, sys, tempfile
from pathlib import Path


def run(*cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def probe(path):
    return json.loads(run("ffprobe", "-v", "error", "-of", "json",
                          "-show_format", "-show_streams", "-show_chapters", str(path)))


def parse(text, duration):
    chapters = []
    for line in text.splitlines():
        if not line.strip():
            continue
        m = re.fullmatch(r"\s*(?:(\d+):)?(\d{1,2}):(\d{2})\s+(\S.*?)\s*", line)
        if not m or int(m[3]) > 59:
            raise ValueError(f"bad chapter line: {line!r}")
        chapters.append((int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3]), m[4]))
    starts = [s for s, _ in chapters]
    if len(starts) < 2 or starts[0] != 0:
        raise ValueError("need at least 2 chapters, the first at 0:00")
    if any(b <= a for a, b in zip(starts, starts[1:])) or starts[-1] >= duration:
        raise ValueError("starts must increase and fall inside the audio")
    return chapters


def metadata(chapters, duration):
    out = [";FFMETADATA1"]
    ends = [s for s, _ in chapters[1:]] + [duration]
    for (start, title), end in zip(chapters, ends):
        title = re.sub(r"([=;#\\])", r"\\\1", title)
        out += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={int(start * 1000)}",
                f"END={int(end * 1000)}", f"title={title}"]
    return "\n".join(out) + "\n"


def stream_md5(path, spec):
    return run("ffmpeg", "-v", "error", "-i", str(path), "-map", spec, "-c", "copy", "-f", "md5", "-")


def rechapter(book, listing, apply=False):
    book = Path(book)
    out = book.with_name(f"{book.stem} [chapters].m4b")
    if out.exists():
        raise ValueError(f"already exists, not overwriting: {out}")
    before = probe(book)
    duration = float(before["format"]["duration"])
    chapters = parse(Path(listing).read_text(encoding="utf-8"), duration)
    cover = any(s["codec_type"] == "video" for s in before["streams"])
    with tempfile.TemporaryDirectory(dir=book.parent, prefix=".rechapter-") as work:
        meta, tmp = Path(work, "meta.txt"), Path(work, "new.m4b")
        meta.write_text(metadata(chapters, duration), encoding="utf-8")
        cmd = ["ffmpeg", "-v", "error", "-i", str(book), "-i", str(meta), "-map", "0:a:0"]
        if cover:
            cmd += ["-map", "0:v", "-disposition:v:0", "attached_pic"]
        # A large auto-chosen timescale overflows long chapters on FFmpeg 9.
        run(*cmd, "-map_metadata", "0", "-map_chapters", "1", "-c", "copy",
            "-movie_timescale", "1000", str(tmp))
        got = probe(tmp)["chapters"]
        if len(got) != len(chapters) or any(
                abs(float(g["start_time"]) - s) > 0.01 or g.get("tags", {}).get("title") != t
                for g, (s, t) in zip(got, chapters)):
            raise ValueError("chapters in the new file do not match the list")
        run("ffmpeg", "-v", "error", "-xerror", "-i", str(tmp), "-map", "0:a", "-f", "null", "-")
        for spec in ["0:a:0"] + (["0:v"] if cover else []):
            if stream_md5(book, spec) != stream_md5(tmp, spec):
                raise ValueError(f"stream {spec} differs from the original")
        if not apply:
            return f"ALL_CHECKS=PASS chapters={len(chapters)}\nDRY_RUN: nothing published"
        if out.exists():
            raise ValueError(f"already exists, not overwriting: {out}")
        os.rename(tmp, out)
    return f"ALL_CHECKS=PASS chapters={len(chapters)}\nPUBLISHED={out}"


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--apply"]
    if len(args) != 2:
        sys.exit(__doc__)
    try:
        print(rechapter(args[0], args[1], "--apply" in sys.argv))
    except subprocess.CalledProcessError as e:
        sys.exit(f"STOP: {e.cmd[0]} failed: {e.stderr.strip()[-400:]}")
    except (ValueError, OSError) as e:
        sys.exit(f"STOP: {e}")
