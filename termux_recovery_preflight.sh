#!/data/data/com.termux/files/usr/bin/bash
# Read-only POD2M4B intake: isolated update, source audit, OPML map, preview.
set +e
umask 077
STAMP="$(date +%Y%m%d-%H%M%S)"
BASE="$HOME/.cache/pod2m4b"
APP="$BASE/release-main"
SRC="/sdcard/Android/media/com.bambuna.podcastaddict/podcast"
OUT="/sdcard/Download/AUDIOS"
OPML1="/sdcard/Podcasts/PodcastAddict_OPML_export_20261211_100455.opml"
OPML2="/sdcard/Podcasts/PodcastAddict_OPML_export_20261211_100340.opml"
LOG="$BASE/termux-recovery-$STAMP.log"
AUDIT="$BASE/audit-$STAMP.json"
DISC="$BASE/rss-candidates-$STAMP.json"
MAP="$BASE/opml-feed-map-$STAMP.json"
PREVIEW="$BASE/chapter-preview-$STAMP.json"
BATCH="$BASE/batch-preflight-$STAMP.txt"
SUMMARY="$BASE/summary-$STAMP.txt"
RC=0
mkdir -p "$BASE" || exit 1
exec > >(tee -a "$LOG") 2>&1
finish() {
  cat > "$SUMMARY" <<EOF
POD2M4B READ-ONLY INTAKE
AUDIT=$AUDIT
RSS_CANDIDATES=$DISC
OPML_FEED_MAP=$MAP
CHAPTER_PREVIEW=$PREVIEW
BATCH_PREFLIGHT=$BATCH
FULL_LOG=$LOG
No conversion was run; source audio, M4Bs, and sidecars were not modified.
COMMAND_EXIT_CODE=$RC
EOF
  cat "$SUMMARY"
  CLIPBOARD_STATUS="UNAVAILABLE"
  if command -v termux-clipboard-set >/dev/null 2>&1; then
    termux-clipboard-set < "$SUMMARY"
    [ "$?" -eq 0 ] && CLIPBOARD_STATUS="COPIED" || CLIPBOARD_STATUS="FAILED"
  fi
  echo "COMMAND_EXIT_CODE=$RC"
  echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS"
  exit "$RC"
}
fail() { echo "BLOCKED: $1"; RC=1; finish; }
echo "========== POD2M4B READ-ONLY RECOVERY INTAKE =========="
for c in gh git python ffmpeg ffprobe; do command -v "$c" >/dev/null 2>&1 || fail "Missing command: $c"; done
gh auth status >/dev/null 2>&1 || fail "GitHub CLI not authenticated."
python -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,11) else 1)' || fail "Python 3.11+ required."
[ -d "$SRC" ] || fail "Podcast Addict source folder inaccessible: $SRC"
if [ -f "$OPML1" ]; then OPML="$OPML1"; elif [ -f "$OPML2" ]; then OPML="$OPML2"; else OPML=""; fi
echo "SOURCE=$SRC"
echo "OPML=$OPML"
# Never touch the user's existing checkout; use a clean isolated clone.
if [ -d "$APP/.git" ]; then
  ORIGIN="$(git -C "$APP" remote get-url origin 2>/dev/null)"
  case "$ORIGIN" in *github.com/jaykidd13/pod2m4b*) ;; *) fail "Unexpected isolated checkout origin: $ORIGIN";; esac
  [ -z "$(git -C "$APP" status --porcelain)" ] || fail "Isolated checkout dirty; preserving it."
  git -C "$APP" fetch origin main || fail "Git fetch failed."
  if git -C "$APP" show-ref --verify --quiet refs/heads/main; then
    git -C "$APP" switch main || fail "Cannot switch to main."
  else
    git -C "$APP" switch -c main --track origin/main || fail "Cannot create main branch."
  fi
  git -C "$APP" pull --ff-only origin main || fail "Fast-forward update failed."
elif [ -e "$APP" ]; then
  fail "Isolated checkout path exists but is not a Git repo."
else
  gh repo clone jaykidd13/pod2m4b "$APP" || fail "Private repository clone failed."
fi
echo "MAIN_COMMIT=$(git -C "$APP" rev-parse HEAD)"
python "$APP/pod2m4b" --help >/dev/null || fail "Converter CLI check failed."
python "$APP/rss_chapter_preview.py" --help >/dev/null || fail "Preview CLI check failed."

echo "========== READ-ONLY SOURCE AUDIT =========="
python "$APP/pod2m4b" --source "$SRC" --audit-json > "$AUDIT"
AUDIT_RC=$?
python - "$AUDIT" <<'PY'
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
print("EPISODES_SCANNED:",d.get("episodes_scanned"))
print("AUDIT_COUNTS:",json.dumps(d.get("counts",{}),sort_keys=True))
PY
[ "$?" -eq 0 ] || fail "Audit JSON invalid."
if [ "$AUDIT_RC" -ne 0 ]; then echo "WARNING: invalid/unreadable source rows reported."; RC=1; fi

echo "========== RSS CANDIDATE DISCOVERY =========="
python "$APP/pod2m4b" --discover-rss-from-audit "$AUDIT" --rss-discovery-limit 50 > "$DISC"
DISC_RC=$?
python - "$DISC" <<'PY'
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8")); rows=d.get("shows",[])
print("SHOWS_CONSIDERED:",d.get("shows_considered",len(rows)))
print("MISSING_EPISODES:",d.get("missing_episode_total_in_report"))
print("SHOWS_WITH_CANDIDATES:",sum(bool(x.get("candidates")) for x in rows))
print("LOOKUP_ERRORS:",sum(x.get("status")=="LOOKUP_ERROR" for x in rows))
PY
if [ "$?" -ne 0 ] || [ "$DISC_RC" -ne 0 ]; then echo "WARNING: discovery failed."; RC=1; fi

set --
FEED_COUNT=0
if [ -n "$OPML" ]; then
  echo "========== EXACT OPML SHOW MAPPING =========="
  python - "$AUDIT" "$OPML" "$MAP" <<'PY'
import json,re,sys,unicodedata,xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
audit_path,opml_path,out_path=map(Path,sys.argv[1:])
audit=json.loads(audit_path.read_text(encoding="utf-8"))
def norm(v):
    return " ".join(re.findall(r"\w+",unicodedata.normalize("NFKC",str(v or "")).casefold(),flags=re.UNICODE))
if opml_path.stat().st_size>16*1024*1024: raise SystemExit("OPML exceeds 16 MiB limit")
root=ET.parse(opml_path).getroot(); idx=defaultdict(list)
for node in root.iter():
    a={str(k).casefold():str(v).strip() for k,v in node.attrib.items()}
    feed=a.get("xmlurl","")
    if not feed.startswith(("http://","https://")): continue
    for label in {a.get("text",""),a.get("title","")}:
        key=norm(label)
        if key:
            item={"opml_title":label,"feed_url":feed}
            if item not in idx[key]: idx[key].append(item)
counts=defaultdict(int)
for row in audit.get("episodes",[]):
    if row.get("status")=="NO_SHOW_NOTES" and row.get("show"): counts[str(row["show"])]+=1
rows=[]
for show in sorted(counts,key=lambda s:(-counts[s],s.casefold())):
    matches=idx.get(norm(show),[]); urls=sorted({x["feed_url"] for x in matches})
    if len(urls)==1:
        chosen=next(x for x in matches if x["feed_url"]==urls[0])
        rows.append({"show":show,"missing_episode_count":counts[show],"status":"EXACT_OPML_TITLE_MATCH",**chosen})
    elif len(urls)>1:
        rows.append({"show":show,"missing_episode_count":counts[show],"status":"AMBIGUOUS_MULTIPLE_FEEDS","candidates":matches})
    else:
        rows.append({"show":show,"missing_episode_count":counts[show],"status":"NO_EXACT_OPML_TITLE_MATCH"})
result={"read_only":True,"automatic_fuzzy_matching":False,
"warning":"Exact normalized OPML title matches only; review show/feed identity before conversion.",
"counts":{s:sum(x["status"]==s for x in rows) for s in ("EXACT_OPML_TITLE_MATCH","AMBIGUOUS_MULTIPLE_FEEDS","NO_EXACT_OPML_TITLE_MATCH")},"shows":rows}
out_path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
print("OPML_MAPPING_COUNTS:",json.dumps(result["counts"],sort_keys=True))
PY
  [ "$?" -eq 0 ] || fail "OPML parse/mapping failed."
  while IFS= read -r -d '' arg; do
    set -- "$@" "$arg"
    [ "$arg" = "--feed" ] && FEED_COUNT=$((FEED_COUNT+1))
  done < <(python - "$MAP" <<'PY'
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
for row in [x for x in d["shows"] if x["status"]=="EXACT_OPML_TITLE_MATCH"][:5]:
    sys.stdout.buffer.write(b"--feed\0"+(row["show"]+"="+row["feed_url"]).encode("utf-8")+b"\0")
PY
)
fi
echo "EXACT_FEEDS_SELECTED_FOR_FIRST_PASS=$FEED_COUNT (maximum 5; no fuzzy matching)"
if [ "$FEED_COUNT" -gt 0 ]; then
  echo "========== TIMESTAMP / DURATION PREVIEW (READ ONLY) =========="
  python "$APP/rss_chapter_preview.py" "$AUDIT" "$@" > "$PREVIEW"
  PREVIEW_RC=$?
  python - "$PREVIEW" <<'PY'
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
print("CHAPTER_PREVIEW_COUNTS:",json.dumps(d.get("counts",{}),sort_keys=True))
PY
  if [ "$?" -ne 0 ] || [ "$PREVIEW_RC" -ne 0 ]; then echo "WARNING: chapter preview errors."; RC=1; fi
  echo "========== BATCH PREFLIGHT (NO APPLY) =========="
  python "$APP/rss_recover_convert.py" "$AUDIT" --source "$SRC" --output "$OUT" "$@" > "$BATCH"
  BATCH_RC=$?
  grep -E '"READY"|"AMBIGUOUS"|"UNMATCHED"|"MATCH_WITHOUT_NOTES"|"INVALID_AUDIT_ROW"|PREFLIGHT_ONLY|ERROR:' "$BATCH" || true
  [ "$BATCH_RC" -eq 0 ] || RC=1
else
  echo "No exact OPML title matches; no feed was guessed."
fi
echo "AUDIT=$AUDIT"
echo "RSS_CANDIDATES=$DISC"
echo "OPML_FEED_MAP=$MAP"
echo "CHAPTER_PREVIEW=$PREVIEW"
echo "BATCH_PREFLIGHT=$BATCH"
echo "FULL_LOG=$LOG"
finish
