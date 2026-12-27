import collections, html, json, os, re, sqlite3, zipfile
from pathlib import Path
C = Path.home() / ".cache/pod2m4b"
found = []
for root, dirs, files in os.walk("/sdcard"):
    if root.count("/") > 4 or root.endswith("Android/data"):
        dirs[:] = []
    found += [Path(root, f) for f in files if f.endswith(".backup") and "odcast" in f]
if not found:
    raise SystemExit("NO_BACKUP_FOUND")
backup = max(found, key=lambda p: p.stat().st_mtime)
print("BACKUP", backup)
with zipfile.ZipFile(backup) as z:
    name = next(n for n in z.namelist() if n.endswith(".db"))
    (C / "pa.db").write_bytes(z.read(name))
db = sqlite3.connect(C / "pa.db"); db.row_factory = sqlite3.Row
db.text_factory = lambda b: b.decode("utf-8", "replace")
tables = [r[0] for r in db.execute("select name from sqlite_master where type='table'")]
cols = {t: [r[1] for r in db.execute(f'pragma table_info("{t}")')] for t in tables}
for t in tables:
    if re.search("episode|podcast|chapter|transcript", t, re.I):
        print("TABLE", t, cols[t])
ledger = json.loads((C / "ledger.json").read_text())
want = {Path(p).name: p for p, r in ledger.items() if r.get("status") != "BUILT"}
pods = {r["_id"]: dict(r) for r in db.execute("select * from podcasts")}
chapters = collections.defaultdict(list)
for t in tables:
    key = next((c for c in cols[t] if re.sub("_", "", c).lower() == "episodeid"), None)
    if "chapter" in t.lower() and key:
        for r in db.execute(f'select * from "{t}"'):
            chapters[r[key]].append(dict(r))
out, n = {}, collections.Counter()
for row in db.execute("select * from episodes"):
    e = dict(row)
    name = next((Path(v).name for v in e.values() if isinstance(v, str) and Path(v[-300:]).name in want), None)
    if not name:
        continue
    text = max((v for v in e.values() if isinstance(v, str)), key=len, default="")
    lines = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"(?i)<br\s*/?>|</p>|</li>", "\n", text)))
    stamps = re.findall(r"(?m)^\s*[\(\[]?(\d{1,2}(?::\d\d){1,2})[\)\]]?\s*[-–—:|]?\s+\S.*$", lines)
    links = [v for k, v in e.items() if "transcript" in k.lower() and v]
    feed = pods.get(e.get("podcast_id"), {}).get("feed_url", "")
    ch = chapters.get(e.get("_id"), [])
    n["matched"] += 1; n["feed_url"] += bool(feed); n["notes_with_3plus_stamps"] += len(stamps) >= 3
    n["app_chapters_2plus"] += len(ch) >= 2; n["transcript_link"] += bool(links)
    out[want[name]] = {"feed": feed, "notes": lines, "chapters": ch, "transcripts": links}
(C / "pa-match.json").write_text(json.dumps(out, default=str))
print("UNRESOLVED", len(want), dict(n))
