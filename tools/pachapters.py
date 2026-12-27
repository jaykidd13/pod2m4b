import json, re, time
from pathlib import Path
C = Path.home() / ".cache/pod2m4b"
ledger = json.loads((C / "ledger.json").read_text())
found = []
for path, d in json.loads((C / "pa-match.json").read_text()).items():
    r = ledger.get(path)
    if not r or r.get("status") == "BUILT":
        continue
    rows = [c for c in d["chapters"] if str(c.get("customBookmark")) not in ("1", "True") and str(c.get("name") or "").strip()]
    starts = [float(c["start"]) for c in rows if float(c["start"]) >= 0]
    scale = 1000 if starts and max(starts) > 100000 else 1
    marks = {float(c["start"]) / scale: str(c["name"]).strip() for c in rows if float(c["start"]) >= 0}
    if len(marks) < 2:
        marks = {}
        for t, label in re.findall(r"(?m)^\s*[\(\[]?(\d{1,2}(?::\d\d){1,2})[\)\]]?\s*[-–—:|]?\s+(\S.*)$", d["notes"]):
            s = 0
            for part in t.split(":"):
                s = s * 60 + int(part)
            marks[s] = label.strip()
        if len(marks) < 3:
            continue
    found.append({"show": r["show"], "episode_title": r["title"], "status": "CHAPTERS_FOUND", "attempted_sources": [],
                  "source": {"url": "Podcast Addict app database"},
                  "chapters": [{"start_seconds": s, "title": t} for s, t in sorted(marks.items())]})
    print("APP_CHAPTERS", len(marks), r["show"], "|", r["title"][:60])
(C / f"ranked-chapter-recovery-{time.strftime('%Y%m%d-%H%M%S')}-pa.json").write_text(json.dumps({"episodes": found}))
print("PREPARED", len(found))
