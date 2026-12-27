import collections, json, os, re, sys, time, urllib.parse, urllib.request
from pathlib import Path
H = Path.home(); C = H / ".cache/pod2m4b"; sys.path.insert(0, str(H)); sys.dont_write_bytecode = True
import bundle_show
REL = Path(re.search(r'"([^"]+/releases/[^"/]+)/pod2m4b"', Path(os.environ["PREFIX"], "bin/pod2m4b").read_text()).group(1))
print("RELEASE", REL.name, flush=True)
E = bundle_show.load_engine(REL)
import chapter_discovery_run as R
import youtube_episode_search
D = R.discovery
ledger = json.loads((C / "ledger.json").read_text())
DONE = C / "searched.json"
done = set(json.loads(DONE.read_text())) if DONE.exists() else set()
todo = collections.defaultdict(list)
for path, r in ledger.items():
    if r.get("status") in ("NOT_SEARCHED", "SEARCH_INCOMPLETE") and f"{r['show']}|{r['title']}" not in done and Path(path).is_file():
        todo[r["show"]].append((path, r["title"]))
total, count = sum(map(len, todo.values())), 0
plain = lambda t: re.sub(r"[^a-z0-9]", "", str(t).casefold())
original = D.discover_one
def progress(row, *a, **k):
    global count
    count += 1
    print(f".. {count}/{total} {row['show']} | {row['episode_title'][:50]}", flush=True)
    result = original(row, *a, **k)
    if result["status"] == "CHAPTERS_FOUND":
        print("FOUND", row["show"], "|", row["episode_title"], flush=True)
    return result
D.discover_one = progress
def complete(e):
    return e["status"] == "CHAPTERS_FOUND" or (not e.get("errors") and
        {"official_episode_page", "automatic_youtube_search"} <= set(e.get("attempted_sources", [])))
for number, (show, items) in enumerate(sorted(todo.items(), key=lambda x: -len(x[1])), 1):
    try:
        url = "https://itunes.apple.com/search?" + urllib.parse.urlencode(
            {"media": "podcast", "limit": 10, "term": show.replace("_", " ")})
        with urllib.request.urlopen(url, timeout=30) as response:
            results = json.load(response)["results"]
        feeds = [x for x in results if x.get("feedUrl")]
        exact = sorted({x["feedUrl"] for x in feeds if plain(x.get("collectionName")) == plain(show)})
        explicit = {show: exact[0]} if len(exact) == 1 else {}
        candidates = {"shows": [{"show": show, "candidates": [
            {"podcast_title": x.get("collectionName"), "feed_url": x["feedUrl"]} for x in feeds]}]}
        rows = []
        for path, title in items:
            info = E.probe(Path(path))
            found = E.publication_dates.resolve_publication_date(
                tags=E.tagmap(info), title=title, show=show, explicit_feed_url=explicit.get(show, ""))
            rows.append({"show": show, "episode_title": title, "duration_seconds": E.duration_ms(info) / 1000,
                         "publication_date": found.get("date", "") if found.get("status") == "VERIFIED" else "",
                         "status": "NEEDS_PUBLIC_DISCOVERY"})
        coverage = C / "search-coverage.json"
        coverage.write_text(json.dumps({"episodes": rows}))
        report = R.run(coverage, explicit, candidates, set(explicit), C / "search-cache.jsonl", len(rows), 45, False)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        (C / f"ranked-chapter-recovery-{stamp}-s{number:03d}.json").write_text(json.dumps(report))
        done.update(f"{e['show']}|{e['episode_title']}" for e in report["episodes"] if complete(e))
        DONE.write_text(json.dumps(sorted(done)))
        print("SHOW", show, report["counts"], "feed_verified=", not report["episodes_without_verified_feed"], flush=True)
    except Exception as exc:
        print("ERROR", show, str(exc)[:200], flush=True)
print("SEARCH_DONE", count, "of", total)
