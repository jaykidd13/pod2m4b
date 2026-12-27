import json, subprocess, tempfile, os
from pathlib import Path
H = Path.home(); A = Path("/sdcard/Download/AUDIOS"); SRC = A / "Timestamped"; OUT = A / "Player ready"
def run(*a):
    return subprocess.run([str(x) for x in a], capture_output=True, text=True, check=True).stdout
def small(source, target):
    run("ffmpeg", "-nostdin", "-y", "-v", "error", "-i", source, "-map", "0:v:0", "-frames:v", "1",
        "-vf", "scale='min(500,iw)':-2", "-pix_fmt", "yuvj420p", "-q:v", "4", target)
def facts(p):
    d = json.loads(run("ffprobe", "-v", "error", "-show_streams", "-show_chapters", "-of", "json", p))
    art = any(s["codec_type"] == "video" for s in d["streams"])
    ch = [(c["start_time"], c.get("tags", {}).get("title")) for c in d["chapters"]]
    return art, ch, run("ffmpeg", "-nostdin", "-v", "error", "-i", p, "-map", "0:a", "-c", "copy", "-f", "md5", "-")
done = failed = 0
books = sorted(p for p in SRC.rglob("*.m4b") if not any(part.startswith(".") for part in p.parts))
for book in books:
    if book.with_name(book.stem + " (generated).m4b").exists():
        continue
    out = OUT / book.relative_to(SRC)
    if out.exists():
        print("EXISTS", out.name); continue
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        art, chapters, audio = facts(book)
        with tempfile.TemporaryDirectory(dir=out.parent, prefix=".work.") as tmp:
            new, cover = Path(tmp) / "o.m4b", Path(tmp) / "c.jpg"
            cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", book]
            if art:
                small(book, cover)
                cmd += ["-i", cover, "-map", "0:a:0", "-map", "1:v:0", "-disposition:v:0", "attached_pic"]
            else:
                cmd += ["-map", "0:a:0"]
            run(*cmd, "-map_metadata", "0", "-map_chapters", "0", "-c", "copy", "-movflags", "+faststart", "-f", "ipod", new)
            art2, chapters2, audio2 = facts(new)
            assert (chapters2, audio2, art2) == (chapters, audio, art), "copy does not match original"
            os.rename(new, out)
        done += 1
        print("READY", len(chapters), "chapters | cover", art, "|", out.name[:60], flush=True)
    except Exception as exc:
        failed += 1; print("ERROR", book.name[:60], str(exc)[:200], flush=True)
lib = H / "library.py"; s = lib.read_text()
line = "        cover = E._pod2m4b_extract_attached_cover(src, info, work)\n"
if "cover500" not in s:
    assert s.count(line) == 1, "library.py differs from expected"
    s = s.replace(line, line + '''        if cover:
            E.run(["ffmpeg", "-nostdin", "-v", "error", "-i", cover, "-frames:v", "1", "-vf", "scale='min(500,iw)':-2",
                   "-pix_fmt", "yuvj420p", "-q:v", "4", work / "cover500.jpg"])
            cover = work / "cover500.jpg"
''')
    compile(s, str(lib), "exec"); lib.write_text(s)
print(f"DONE ready={done} errors={failed} builder=updated")
