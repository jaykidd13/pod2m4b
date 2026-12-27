import json, re, subprocess, urllib.request
from pathlib import Path
C = Path.home() / ".cache/pod2m4b"
ledger = json.loads((C / "ledger.json").read_text())
links = {}
paths = {(r.get("show"), r.get("title")): p for p, r in ledger.items()}
for h in json.loads((C / "feedscan.json").read_text()):
    p = paths.get((h["show"], h["title"]))
    if p:
        links.setdefault(p, []).extend(u for u, _ in h["transcripts"])
for p, d in json.loads((C / "pa-match.json").read_text()).items():
    links.setdefault(p, []).extend(u for u in d["transcripts"] if str(u).startswith("http"))
good = []
for path, urls in links.items():
    r = ledger.get(path)
    if not r or r.get("status") == "BUILT" or not Path(path).is_file():
        continue
    length = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                                  capture_output=True, text=True).stdout or 0)
    for url in dict.fromkeys(urls):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "pod2m4b/1.0"})
            with urllib.request.urlopen(req, timeout=45) as resp:
                raw = resp.read(20_000_000).decode("utf-8-sig", "replace").replace("\r", "")
        except Exception:
            continue
        cues = [(int(h or 0) * 3600 + int(m) * 60 + int(s), " ".join(t.split())) for h, m, s, t in
                re.findall(r"(?:(\d+):)?(\d\d):(\d\d)[.,]\d{3}\s*-->[^\n]*\n(.*?)(?=\n\s*\n|\Z)", raw, re.S)]
        if cues:
            gap = length - cues[-1][0]
            print(f"CHECK gap={gap:.0f}s | {r['show']} | {r['title'][:60]}", flush=True)
            if -30 <= gap <= 45:
                good.append((r["show"], r["title"], cues))
            break
print(f"MATCHING={len(good)}")
for show, title, cues in good[:3]:
    print(f"\n=== {show} | {title}")
    blocks = {}
    for s, t in cues:
        blocks.setdefault(s // 90, []).append((s, t))
    for _, b in sorted(blocks.items()):
        s = b[0][0]
        print(f"{s//3600}:{s//60%60:02d}:{s%60:02d} {' '.join(t for _, t in b)[:200]}")
for show, title, _ in good[3:]:
    print("LATER", show, "|", title)
