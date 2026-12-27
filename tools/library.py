import collections, json, os, re, sys, tempfile
from pathlib import Path
H = Path.home(); C = H / ".cache/pod2m4b"; sys.path.insert(0, str(H)); sys.dont_write_bytecode = True
import bundle_show
REL = Path(re.search(r'"([^"]+/releases/[^"/]+)/pod2m4b"', Path(os.environ["PREFIX"], "bin/pod2m4b").read_text()).group(1))
E = bundle_show.load_engine(REL)
BUILD = "--build" in sys.argv
LEDGER = C / "ledger.json"
ledger = json.loads(LEDGER.read_text()) if LEDGER.exists() else {}

web = {}
for f in sorted(C.glob("ranked-chapter-recovery-*.json")) + sorted(C.glob("feed-check-*-current.json")):
    data = json.loads(f.read_text())
    for e in data if isinstance(data, list) else data.get("episodes", []):
        w = web.setdefault((e.get("show"), e.get("episode_title")), {"tried": set(), "chapters": [], "status": "", "url": ""})
        w["tried"] |= set(e.get("attempted_sources", []))
        if e.get("status") == "CHAPTERS_FOUND":
            w.update(status="CHAPTERS_FOUND", chapters=e.get("chapters", []), url=(e.get("source") or {}).get("url", ""))
        elif w["status"] != "CHAPTERS_FOUND":
            w["status"] = e.get("status", "")

def written(title):
    f = E.OUT / "Transcripts" / (E._pod2m4b_safe_stem(title, 180) + ".chapters.txt")
    marks = {}
    if f.is_file():
        for t, label in re.findall(r"^\[?(\d+(?::\d\d){1,2})\]?\s+(.+)$", f.read_text(), re.M):
            seconds = 0
            for part in t.split(":"):
                seconds = seconds * 60 + int(part)
            marks[seconds * 1000] = label.strip()
    return marks

def build(src, info, show, title, ms, marks, out, origin, plain):
    out.parent.mkdir(parents=True, exist_ok=True)
    meta, chapters, _ = E.ffmeta_text(title, [{"title": title, "duration_ms": ms, "subchapters": sorted(marks.items())}], 0)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".work.") as tmp:
        work = Path(tmp); (work / "c.ffmeta").write_text(meta, encoding="utf-8")
        cover = E._pod2m4b_extract_attached_cover(src, info, work)
        if cover:
            E.run(["ffmpeg", "-nostdin", "-v", "error", "-i", cover, "-frames:v", "1", "-vf", "scale='min(500,iw)':-2",
                   "-pix_fmt", "yuvj420p", "-q:v", "4", work / "cover500.jpg"])
            cover = work / "cover500.jpg"
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", src, "-f", "ffmetadata", "-i", work / "c.ffmeta"]
        if cover:
            cmd += ["-i", cover]
        cmd += ["-map", "0:a:0"] + (["-map", "2:v:0", "-c:v", "copy", "-disposition:v:0", "attached_pic"] if cover else [])
        cmd += ["-map_metadata", "1", "-map_chapters", "1", "-metadata", f"title={title}", "-metadata", f"album={title}",
                "-metadata", f"artist={show}", "-c:a", "aac", "-b:a", "96k", "-ar", "44100", "-ac", "2",
                "-movflags", "+faststart", "-f", "ipod", work / "o.m4b"]
        E.run(cmd)
        check = E.probe(work / "o.m4b")
        E._pod2m4b_validate_chapters(check.get("chapters", []), chapters)
        if abs(E.duration_ms(check) - ms) > 5000:
            raise RuntimeError("duration mismatch")
        with out.open("xb"):
            pass
        try:
            os.replace(work / "o.m4b", out)
        except BaseException:
            out.unlink()
            raise
    out.with_suffix(".txt").exists() or out.with_suffix(".txt").write_text(f"Timestamps: {origin}\n\n{plain}\n", encoding="utf-8")
    return len(chapters)

def handle(src, show, old):
    st = src.stat(); same = old.get("size") == st.st_size and old.get("mtime") == int(st.st_mtime)
    title = old.get("title") if same else None
    if same and old.get("status") == "BUILT" and Path(old.get("output", "")).is_file():
        return old
    info = None
    if not title or old.get("local", 0) >= 2:
        info = E.probe(src); title = E._pod2m4b_episode_title(E.tagmap(info), src)
    w, mine = web.get((show, title), {}), written(title)
    rec = {"show": show, "title": title, "size": st.st_size, "mtime": int(st.st_mtime), "local": old.get("local", 0) if same else 0,
           "tried": sorted(w.get("tried", []))}
    base = E.OUT / "Timestamped" / E._pod2m4b_safe_stem(show) / (E._pod2m4b_safe_stem(title, 180) + ".m4b")
    out = base.with_name(base.stem + " (generated).m4b") if mine else base
    if out.is_file():
        n = len(E.probe(out).get("chapters", []))
        return dict(rec, status="BUILT" if n >= 3 else "WEAK", chapters=n, output=str(out))
    marks, origin, plain, ms = {}, "", "", 0
    if info or mine or w.get("chapters"):
        info = info or E.probe(src); tags = E.tagmap(info); ms = E.duration_ms(info)
        stamps, plain = E._pod2m4b_split_timestamped_notes("\n\n".join(v for _, v in E.extract_notes(tags)[0]), ms / 1000)
        marks = dict(E._pod2m4b_embedded_chapter_items(info, ms / 1000))
        for start, label in stamps:
            marks.setdefault(start, label)
        rec["local"] = len(marks); origin = "from the downloaded file"
        if len(marks) < 3 and len(w.get("chapters", [])) > len(marks):
            marks = {round(float(x["start_seconds"]) * 1000): x["title"] for x in w["chapters"]}
            origin = "recovered online: " + w["url"]
        if mine:
            marks, origin = mine, "GENERATED from a transcript"
        marks = {k: v for k, v in marks.items() if 0 <= k < ms - 250}
    if len(marks) >= 2:
        if not BUILD:
            return dict(rec, status="PENDING_BUILD")
        print("BUILDING", show, "|", title, flush=True)
        n = build(src, info, show, title, ms, marks, out, origin, plain)
        print("BUILT", n, "chapters |", title, "|", origin, flush=True)
        return dict(rec, status="BUILT" if n >= 3 else "WEAK", chapters=n, output=str(out))
    tried = set(rec["tried"])
    if w.get("status") == "NEEDS_REVIEW" or w.get("status") == "REVIEW_REQUIRED":
        status = "REVIEW"
    elif {"official_episode_page", "automatic_youtube_search"} <= tried:
        status = "SEARCHED_NONE"
    else:
        status = "SEARCH_INCOMPLETE" if tried else "NOT_SEARCHED"
    return dict(rec, status=status)

seen = {}
for folder in sorted(E.SRC.iterdir()):
    if not folder.is_dir():
        continue
    for src in sorted(folder.iterdir()):
        if src.suffix.lower() not in E.EXTS or src.name.startswith("."):
            continue
        try:
            seen[str(src)] = handle(src, folder.name, ledger.get(str(src), {}))
        except Exception as exc:
            seen[str(src)] = {"show": folder.name, "status": "ERROR", "error": str(exc)[:200]}
            print("ERROR", folder.name, src.name, str(exc)[:200], flush=True)
        ledger[str(src)] = seen[str(src)]
        (C / "ledger.tmp").write_text(json.dumps(ledger, indent=1)); os.replace(C / "ledger.tmp", LEDGER)
print("\nEPISODES", len(seen), dict(collections.Counter(r["status"] for r in seen.values())))
for r in seen.values():
    if r["status"] == "WEAK":
        print("WEAK", r["show"], "|", r["title"])
todo = collections.Counter(r["show"] for r in seen.values() if r["status"] in ("NOT_SEARCHED", "SEARCH_INCOMPLETE"))
print("STILL_TO_SEARCH", sum(todo.values()), todo.most_common(10))
