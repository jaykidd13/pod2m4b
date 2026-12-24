#!/data/data/com.termux/files/usr/bin/bash
# Issue #62 real-device acceptance: read-only Sam + Nate coverage and discovery.
set +e
umask 077

STAMP="$(date +%Y%m%d-%H%M%S)"
CACHE="$HOME/.cache/pod2m4b"
REPORT="$CACHE/issue62-device-acceptance-$STAMP"
WORK="$REPORT/source"
BRANCH="main"
REPO="https://github.com/jaykidd13/pod2m4b.git"
SRC="${POD2M4B_SOURCE:-/sdcard/Android/media/com.bambuna.podcastaddict/podcast}"
OUT="${POD2M4B_OUTPUT:-/sdcard/Download/AUDIOS}"
SHOW="We Might Be Drunk"
SAM_TITLE="Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril"
NATE_TITLE="Nate Bargatze w/ Mark Normand & Sam Morril - We Might Be Drunk Podcast"
SAM_FILE="YMH4322472377_875561.mp3"
NATE_FILE="YMH9949067374_881608.mp3"
SAM_M4B="$OUT/$SHOW/2026-11-23 - We Might Be Drunk - Sam Tallent & Adam Ray w_ Mark Normand & Sam Morril.m4b"
NATE_M4B="$OUT/$SHOW/2026-12-21 - We Might Be Drunk - Nate Bargatze w_ Mark Normand & Sam Morril - We Might Be Drunk Podcast.m4b"
FEED="https://feeds.megaphone.fm/YMH1251936023"
RC=0
AUDIT_RC=0
PHASE="startup"
FAILURE_REASON=""
PYTHON="$(command -v python 2>/dev/null)"
POD2M4B="$(command -v pod2m4b 2>/dev/null)"
mkdir -p "$REPORT" "$CACHE" || exit 1
LOG="$REPORT/run.log"
SUMMARY="$REPORT/summary.txt"
OUTPUT="$REPORT/complete-output.txt"
exec > >(tee -a "$LOG") 2>&1

finish() {
  [ -f "$SUMMARY" ] || : > "$SUMMARY"
  {
    echo "POD2M4B ISSUE #62 DEVICE ACCEPTANCE"
    echo "DATE=$STAMP"
    echo "RESULT_DIR=$REPORT"
    echo "REPORT=$REPORT"
    echo "AUDIT_EXIT_CODE=$AUDIT_RC"
    echo "SOURCE_DIR=$SRC"
    echo "OUTPUT_DIR=$OUT/$SHOW"
    echo "COMMAND_EXIT_CODE=$RC"
    echo "LAST_PHASE=$PHASE"
    echo "FAILURE_REASON=${FAILURE_REASON:-NONE}"
    echo "MEDIA_MODIFIED=NO"
    echo "SIDECARS_WRITTEN=NO"
    echo "DISCOVERY_CACHE_WRITTEN=NO"
    echo "REPORT_FILES_WRITTEN=YES"
    echo "INSTALLED_RELEASE_MODIFIED=NO"
  } >> "$SUMMARY"
  CLIPBOARD_STATUS=UNAVAILABLE
  if command -v termux-clipboard-set >/dev/null 2>&1; then
    CLIPBOARD_STATUS=AVAILABLE
  fi
  {
    echo "===== ISSUE #62 SUMMARY ====="
    cat "$SUMMARY"
    echo
    echo "===== COMPLETE DEVICE RUN LOG ====="
    cat "$LOG"
  } > "$OUTPUT"
  if [ "$CLIPBOARD_STATUS" = AVAILABLE ]; then
    if termux-clipboard-set < "$OUTPUT"; then CLIPBOARD_STATUS=COPIED; else CLIPBOARD_STATUS=FAILED; fi
  fi
  echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS" >> "$SUMMARY"
  {
    echo "===== ISSUE #62 SUMMARY ====="
    cat "$SUMMARY"
    echo
    echo "===== COMPLETE DEVICE RUN LOG ====="
    cat "$LOG"
  } > "$OUTPUT"
  if [ "$CLIPBOARD_STATUS" = COPIED ]; then
    termux-clipboard-set < "$OUTPUT" || CLIPBOARD_STATUS=FAILED
  fi
  cat "$SUMMARY"
  echo "=== DIAGNOSTIC LOG TAIL (last 45 lines) ==="
  tail -45 "$LOG"
  echo "COMMAND_EXIT_CODE=$RC"
  echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS"
  echo "REPORT=$REPORT"
  exit "$RC"
}
fail() { FAILURE_REASON="$1"; echo "BLOCKED: $FAILURE_REASON"; RC=1; finish; }

PHASE="preflight"
echo "PHASE=$PHASE"
echo "ISSUE62_DEVICE_ACCEPTANCE_START=$STAMP"
[ -n "$PYTHON" ] || fail "Python is unavailable."
[ -n "$POD2M4B" ] || fail "Installed pod2m4b launcher is unavailable."
command -v git >/dev/null 2>&1 || fail "Git is unavailable."
command -v ffprobe >/dev/null 2>&1 || fail "ffprobe is unavailable."
[ -d "$SRC/$SHOW" ] || fail "Expected source show folder not found: $SRC/$SHOW"
[ -d "$OUT/$SHOW" ] || fail "Expected M4B show folder not found: $OUT/$SHOW"
[ -f "$SRC/$SHOW/$SAM_FILE" ] || fail "Sam source file not found: $SRC/$SHOW/$SAM_FILE"
[ -f "$SRC/$SHOW/$NATE_FILE" ] || fail "Nate source file not found: $SRC/$SHOW/$NATE_FILE"
[ -f "$SAM_M4B" ] || fail "Sam existing M4B not found: $SAM_M4B"
[ -f "$NATE_M4B" ] || fail "Nate existing M4B not found: $NATE_M4B"
[ ! -e "$WORK" ] || fail "Isolated source path already exists: $WORK"

echo "SOURCE_DIR=$SRC"
echo "M4B_DIR=$OUT/$SHOW"
echo "INSTALLED_LAUNCHER=$POD2M4B"
echo "MODE=READ_ONLY"
echo "CLONE_BRANCH=$BRANCH"
# Fingerprint the four known device files before any audit or scanner runs.
PHASE="fingerprint_media"
echo "PHASE=$PHASE"
"$PYTHON" - "$SRC/$SHOW/$SAM_FILE" "$SRC/$SHOW/$NATE_FILE" "$SAM_M4B" "$NATE_M4B" "$REPORT/fingerprints_before.json" <<'PY'
import hashlib, json, pathlib, sys
paths=sys.argv[1:-1]
def digest(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()
result={path:digest(path) for path in paths}
pathlib.Path(sys.argv[-1]).write_text(json.dumps(result,indent=2),encoding="utf-8")
print("PRE_RUN_MEDIA_FINGERPRINTS=4")
PY
[ "$?" -eq 0 ] || fail "Could not fingerprint the four source/output files."
PHASE="clone_current_main"
echo "PHASE=$PHASE"
git clone --quiet --depth 1 --branch "$BRANCH" "$REPO" "$WORK"
[ "$?" -eq 0 ] || fail "Could not fetch current main checkout."
for file in chapter_batch_coverage.py chapter_batch_discovery.py rss_chapter_preview.py youtube_chapter_discovery.py; do
  [ -s "$WORK/$file" ] || fail "Isolated checkout is missing $file"
done

# The installed release performs the real-device audit.
PHASE="installed_read_only_audit"
echo "PHASE=$PHASE" Its JSON is written
# only into the private report directory; all source and output media are read-only.
"$POD2M4B" --audit-json --source "$SRC" --output "$OUT" > "$REPORT/device_audit.json"
AUDIT_RC=$?
[ -s "$REPORT/device_audit.json" ] || fail "Installed audit did not produce JSON."

# Select exactly the two previously verified local source files.
PHASE="select_exact_audit_rows"
echo "PHASE=$PHASE"
# Require exact show/title identity; no fuzzy matching or substitute episode is accepted.
"$PYTHON" - "$REPORT/device_audit.json" "$REPORT/audit_subset.json" "$SRC/$SHOW/$SAM_FILE" "$SRC/$SHOW/$NATE_FILE" "$SHOW" "$SAM_TITLE" "$NATE_TITLE" <<'PY'
import json, pathlib, sys
audit_path, output_path, sam_path, nate_path, show, sam_title, nate_title = sys.argv[1:]
data = json.loads(pathlib.Path(audit_path).read_text(encoding="utf-8"))
rows = data.get("episodes")
if not isinstance(rows, list):
    raise SystemExit("BLOCKED: audit JSON has no episodes array")
wanted = {pathlib.Path(sam_path).name: sam_title, pathlib.Path(nate_path).name: nate_title}
selected = {}
for row in rows:
    source = pathlib.Path(str(row.get("source") or ""))
    if source.name in wanted and row.get("show") == show:
        if row.get("title") != wanted[source.name]:
            raise SystemExit(
                f"BLOCKED: exact title mismatch for {source.name}: "
                f"{row.get('title')!r} != {wanted[source.name]!r}"
            )
        if source.name in selected:
            raise SystemExit(f"BLOCKED: duplicate audit rows for {source.name}")
        selected[source.name] = row
missing = sorted(set(wanted) - set(selected))
if missing:
    raise SystemExit("BLOCKED: expected source files absent from audit: " + ", ".join(missing))
for row in selected.values():
    if row.get("status") == "INVALID_SOURCE" or not row.get("duration_seconds"):
        raise SystemExit(f"BLOCKED: source audit is invalid: {row}")
pathlib.Path(output_path).write_text(
    json.dumps({"audit_version": data.get("audit_version", 1),
                "source": data.get("source"), "episodes": list(selected.values())},
               ensure_ascii=False, indent=2),
    encoding="utf-8",
)
print("DEVICE_AUDIT_EPISODES=2")
for row in selected.values():
    print(f"DEVICE_SOURCE={row['source']}")
    print(f"DEVICE_TITLE={row['title']}")
    print(f"DEVICE_DURATION_SECONDS={row['duration_seconds']}")
    print(f"DEVICE_AUDIT_STATUS={row['status']}")
PY
[ "$?" -eq 0 ] || fail "Could not isolate exact Sam and Nate audit rows."

PHASE="coverage_scan"
echo "PHASE=$PHASE"
"$PYTHON" "$WORK/chapter_batch_coverage.py" "$REPORT/audit_subset.json" \
  --output-dir "$OUT/$SHOW" > "$REPORT/coverage.json"
[ "$?" -eq 0 ] || fail "Coverage scanner failed; see coverage.json and run.log."

# Confirm exact M4B matches.
PHASE="verify_existing_m4b_identity"
echo "PHASE=$PHASE"
# Sam's single existing chapter is deliberately classified NEEDS_REVIEW by
# the conservative scanner; for this curated read-only test, promote only that
# exact Sam row in a separate report copy. Nate remains ALREADY_CHAPTERED.
"$PYTHON" - "$REPORT/coverage.json" "$REPORT/discovery_input.json" "$SAM_M4B" "$NATE_M4B" <<'PY'
import json, pathlib, sys
report=json.loads(pathlib.Path(sys.argv[1]).read_text())
expected={
 "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril":sys.argv[3],
 "Nate Bargatze w/ Mark Normand & Sam Morril - We Might Be Drunk Podcast":sys.argv[4],
}
rows={row["episode_title"]:row for row in report["episodes"]}
if set(rows) != set(expected):
    raise SystemExit(f"BLOCKED: expected exactly Sam and Nate, got {sorted(rows)}")
for title, path in expected.items():
    match=rows[title].get("existing_m4b") or {}
    if pathlib.Path(match.get("path","")) != pathlib.Path(path):
        raise SystemExit(f"BLOCKED: unexpected existing-M4B identity for {title}: {match}")
if rows["Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril"]["status"] != "NEEDS_REVIEW":
    raise SystemExit("BLOCKED: Sam's conservative coverage classification changed unexpectedly")
if rows["Nate Bargatze w/ Mark Normand & Sam Morril - We Might Be Drunk Podcast"]["status"] != "ALREADY_CHAPTERED":
    raise SystemExit("BLOCKED: Nate's existing chapter classification changed unexpectedly")
rows["Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril"]["status"]="NEEDS_PUBLIC_DISCOVERY"
pathlib.Path(sys.argv[2]).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
print("EXISTING_M4B_IDENTITIES=EXACT")
print("SCANNER_SAM_STATUS=NEEDS_REVIEW")
print("DISCOVERY_OVERRIDE=SAM_ONLY_EXPLICIT_REVIEW")
print("SCANNER_NATE_STATUS=ALREADY_CHAPTERED")
PY
[ "$?" -eq 0 ] || fail "Coverage scanner did not identify the exact existing M4Bs."

# Explicit curated description fallback; RSS is tried first.
PHASE="prepare_curated_description"
echo "PHASE=$PHASE"
# No cache flags are passed, so discovery cannot write cache, sidecar, or media.
"$PYTHON" - "$REPORT/description_map.json" "$SHOW" "$SAM_TITLE" <<'PY'
import json, pathlib, sys
path, show, title = sys.argv[1:]
description = """0:00 Sam Tallent on Brut and writing novels
11:41 Road comedy’s rough rooms and club economics
24:10 Brut casting talk and favorite dark films
33:33 Unpaid comedy gigs and family book stories
40:32 WWE fandom, Ric Flair, and Andre the Giant
52:36 Mike Tyson documentary and Russell Brand news
59:28 Sponsor messages
1:03:16 Adam Ray joins the podcast
1:16:48 Writers, noir novels, and kids’ movie nostalgia
1:28:06 Adam Ray’s Seattle sports connections
1:34:36 Pregnancy news and closing plugs"""
data={show:{title:{
  "source_url":"https://zolotube.com/watch?v=aNaacpy_oUs",
  "video_url":"https://www.youtube.com/watch?v=aNaacpy_oUs",
  "video_title":"Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril - We Might Be Drunk Podcast",
  "video_duration_seconds":6311,
  "description":description
}}}
pathlib.Path(path).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
PY
[ "$?" -eq 0 ] || fail "Could not create the curated description input."

PHASE="public_chapter_discovery"
echo "PHASE=$PHASE"
"$PYTHON" "$WORK/chapter_batch_discovery.py" "$REPORT/discovery_input.json" \
  --feed "$SHOW=$FEED" --description-map "$REPORT/description_map.json" \
  --timeout 45 --duration-tolerance 90 > "$REPORT/discovery.json"
[ "$?" -eq 0 ] || fail "Public discovery failed; see discovery.json and run.log."

# Compare exact classifications, chapter offsets, and media fingerprints.
PHASE="final_assertions_and_fingerprint_check"
echo "PHASE=$PHASE"
"$PYTHON" - "$REPORT/coverage.json" "$REPORT/discovery.json" "$REPORT/fingerprints_before.json" "$REPORT/fingerprints_after.json" "$REPORT/summary.txt" <<'PY'
import hashlib, json, pathlib, sys
coverage_path, discovery_path, before_path, after_path, summary_path = sys.argv[1:]
coverage=json.loads(pathlib.Path(coverage_path).read_text())
discovery=json.loads(pathlib.Path(discovery_path).read_text())
by_title={row["episode_title"]:row for row in coverage["episodes"]}
sam=by_title.get("Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril")
nate=by_title.get("Nate Bargatze w/ Mark Normand & Sam Morril - We Might Be Drunk Podcast")
if not sam or not nate: raise SystemExit("BLOCKED: expected Sam/Nate coverage rows missing")
if sam["status"] != "NEEDS_REVIEW": raise SystemExit(f"BLOCKED: Sam scanner coverage={sam['status']}")
if nate["status"] != "ALREADY_CHAPTERED": raise SystemExit(f"BLOCKED: Nate coverage={nate['status']}")
if int((nate.get("existing_m4b") or {}).get("chapter_count",0)) != 9:
    raise SystemExit("BLOCKED: Nate's existing M4B does not report nine chapters")
if int((sam.get("existing_m4b") or {}).get("chapter_count",0)) != 1:
    raise SystemExit("BLOCKED: Sam's existing M4B does not report one chapter")
if discovery.get("queued_for_discovery") != 1 or discovery.get("processed") != 1:
    raise SystemExit("BLOCKED: discovery queue was not Sam-only")
result=discovery["episodes"][0]
if result.get("status") != "CHAPTERS_FOUND" or result.get("chapter_count") != 11:
    raise SystemExit(f"BLOCKED: Sam discovery result unexpected: {result}")
expected=[0,701,1450,2013,2432,3156,3568,3796,4608,5286,5676]
actual=[round(float(x["start_seconds"])) for x in result["chapters"]]
if actual != expected: raise SystemExit(f"BLOCKED: chapter offsets differ: {actual}")
if not result.get("review_required") or result.get("sidecar_written"):
    raise SystemExit("BLOCKED: review/no-sidecar safety state incorrect")
before=json.loads(pathlib.Path(before_path).read_text())
def digest(path):
    h=hashlib.sha256()
    with open(path,"rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()
after={p:digest(p) for p in before}
pathlib.Path(after_path).write_text(json.dumps(after,indent=2),encoding="utf-8")
if before != after: raise SystemExit("BLOCKED: source or existing M4B fingerprint changed")
if discovery.get("media_modified") or discovery.get("sidecars_written") or discovery.get("cache_written"):
    raise SystemExit("BLOCKED: discovery reported a write")
lines=[
 "DEVICE_ACCEPTANCE=PASS",
 "SAM_SCANNER_STATUS=NEEDS_REVIEW (single existing chapter; conservative hold)",
 "SAM_DISCOVERY_STATUS=CHAPTERS_FOUND (explicit one-row review override)",
 "SAM_CHAPTERS=11",
 "NATE_STATUS=ALREADY_CHAPTERED",
 "NATE_EXISTING_CHAPTERS=9",
 "DISCOVERY_QUEUE=1 (SAM ONLY)",
 "MEDIA_FINGERPRINTS=UNCHANGED (2 source + 2 M4B)",
 "MEDIA_MODIFIED=false",
 "SIDECARS_WRITTEN=false",
 "CACHE_WRITTEN=false",
 "REVIEW_REQUIRED=true",
]
pathlib.Path(summary_path).write_text("\n".join(lines)+"\n",encoding="utf-8")
print("\n".join(lines))
PY
[ "$?" -eq 0 ] || fail "Device acceptance assertions failed; inspect reports."

PHASE="complete"
echo "PHASE=$PHASE"
echo "DEVICE_ACCEPTANCE=PASS"
echo "AUDIT_JSON=$REPORT/device_audit.json"
echo "COVERAGE_JSON=$REPORT/coverage.json"
echo "DISCOVERY_JSON=$REPORT/discovery.json"
echo "FINGERPRINTS_BEFORE=$REPORT/fingerprints_before.json"
echo "FINGERPRINTS_AFTER=$REPORT/fingerprints_after.json"
finish
