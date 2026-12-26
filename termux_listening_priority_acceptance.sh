#!/data/data/com.termux/files/usr/bin/bash
# Read-only real-device acceptance run for the listening-priority planner.
set +e
umask 077

CACHE="$HOME/.cache/pod2m4b"
STAMP="$(date +%Y%m%d-%H%M%S)"
WORK="$CACHE/listening-priority-acceptance-$STAMP"
SRC="/sdcard/Android/media/com.bambuna.podcastaddict/podcast"
OUT="/sdcard/Download/AUDIOS"
LOG="$WORK/run.log"
AUDIT="$WORK/audit.json"
COVERAGE="$WORK/coverage.json"
PLAN="$WORK/plan.json"
MERGED_CACHE="$WORK/cache-merged.jsonl"
RC=0
CLIPBOARD_STATUS=UNAVAILABLE

mkdir -p "$WORK" || exit 2
run() {
  {
    echo "POD2M4B LISTENING-PRIORITY REAL-DEVICE ACCEPTANCE"
    echo "DATE=$STAMP"
    echo "WORK=$WORK"
    echo "SOURCE=$SRC"
    echo "OUTPUT=$OUT"
    echo "MODE=READ_ONLY"
    echo "STEP=Validate prerequisites"
    command -v pod2m4b >/dev/null 2>&1 || { echo "ERROR=pod2m4b launcher unavailable"; return 2; }
    command -v python >/dev/null 2>&1 || { echo "ERROR=python unavailable"; return 2; }
    command -v ffprobe >/dev/null 2>&1 || { echo "ERROR=ffprobe unavailable"; return 2; }
    command -v gh >/dev/null 2>&1 || { echo "ERROR=GitHub CLI unavailable"; return 2; }
    [ -d "$SRC" ] || { echo "ERROR=Podcast Addict source folder unavailable"; return 2; }
    [ -d "$OUT" ] || { echo "ERROR=audio output folder unavailable"; return 2; }
    gh auth status >/dev/null 2>&1 || { echo "ERROR=GitHub CLI authentication unavailable"; return 2; }

    echo "STEP=Pin planner branch head"
    PLANNER_SHA="$(gh api repos/jaykidd13/pod2m4b/git/ref/heads/feat/listening-priority-planner --jq .object.sha 2>/dev/null)"
    [ -n "$PLANNER_SHA" ] || { echo "ERROR=Could not resolve planner branch head"; return 2; }
    echo "PLANNER_SHA=$PLANNER_SHA"

    echo "STEP=Fetch exact planner, production config and read-only coverage scanner"
    for FILE in listening_priority_planner.py listening_priority.json chapter_batch_coverage.py; do
      gh api "repos/jaykidd13/pod2m4b/contents/$FILE?ref=$PLANNER_SHA" --jq .content 2>/dev/null | base64 -d > "$WORK/$FILE"
      if [ ! -s "$WORK/$FILE" ]; then echo "ERROR=Could not fetch $FILE"; return 2; fi
    done
    python -m py_compile "$WORK/listening_priority_planner.py" "$WORK/chapter_batch_coverage.py" || {
      echo "ERROR=Planner or coverage scanner failed compilation"; return 2;
    }

    echo "STEP=Generate fresh read-only audit using the currently installed production launcher"
    pod2m4b --source "$SRC" --audit-json > "$AUDIT"
    AUDIT_RC=$?
    echo "AUDIT_EXIT_CODE=$AUDIT_RC"
    [ "$AUDIT_RC" -eq 0 ] || { echo "ERROR=Source audit returned nonzero; refusing partial inventory"; return 1; }
    [ -s "$AUDIT" ] || { echo "ERROR=Audit JSON missing"; return 1; }
    python - "$AUDIT" <<'PY'
import json,sys
from pathlib import Path
p=json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
rows=p.get("episodes") if isinstance(p,dict) else None
if not isinstance(rows,list): raise SystemExit("ERROR=audit has no episodes array")
print("AUDIT_EPISODES="+str(len(rows)))
print("AUDIT_INVALID_ROWS="+str(sum(not isinstance(r,dict) for r in rows)))
PY
    [ "$?" -eq 0 ] || { echo "ERROR=Audit schema validation failed"; return 1; }

    echo "STEP=Classify source chapters and existing M4Bs without changing media"
    python "$WORK/chapter_batch_coverage.py" "$AUDIT" --output-dir "$OUT" > "$COVERAGE"
    COVERAGE_RC=$?
    echo "COVERAGE_EXIT_CODE=$COVERAGE_RC"
    [ -s "$COVERAGE" ] || { echo "ERROR=Coverage report missing"; return 1; }
    python - "$COVERAGE" <<'PY'
import json,sys
from pathlib import Path
p=json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
errors=p.get("m4b_probe_errors") or []
print("M4B_PROBE_ERRORS="+str(len(errors)))
for row in errors: print("M4B_PROBE_ERROR="+str(row.get("path",""))+" | "+str(row.get("error","")))
if errors:
    raise SystemExit("ERROR=Existing-output inventory incomplete; planner run blocked")
PY
    [ "$?" -eq 0 ] || { echo "ERROR=Cannot safely rank with incomplete existing-M4B inventory"; return 1; }

    echo "STEP=Collect unique validated chapter-cache records from project cache"
    python - "$CACHE" "$MERGED_CACHE" <<'PY'
import json,sys
from pathlib import Path
root,out=Path(sys.argv[1]),Path(sys.argv[2])
seen=set(); kept=0; files=0
for path in root.rglob("*.jsonl"):
    if out == path or "listening-priority-acceptance-" in str(path):
        continue
    try:
        lines=path.read_text(encoding="utf-8").splitlines()
    except (OSError,UnicodeError):
        continue
    accepted=[]
    for line in lines:
        try: row=json.loads(line)
        except (TypeError,ValueError): continue
        result=row.get("result") if isinstance(row,dict) else None
        if not (isinstance(row,dict) and row.get("cache_version")==1 and
                isinstance(result,dict) and result.get("status")=="CHAPTERS_FOUND"):
            continue
        canonical=json.dumps(row,sort_keys=True,separators=(",",":"),ensure_ascii=False)
        if canonical not in seen:
            seen.add(canonical); accepted.append(canonical)
    if accepted:
        files+=1; kept+=len(accepted)
with out.open("w",encoding="utf-8") as f:
    for line in sorted(seen): f.write(line+"\n")
print("CACHE_FILES_WITH_VALID_RECORDS="+str(files))
print("CACHE_RECORDS_UNIQUE="+str(kept))
print("CACHE_MERGED_PATH="+str(out))
PY
    [ "$?" -eq 0 ] || { echo "ERROR=Cache collection failed"; return 1; }

    echo "STEP=Run planner against this device's fresh coverage report and cache"
    python "$WORK/listening_priority_planner.py" "$COVERAGE" \
      --priority-config "$WORK/listening_priority.json" \
      --cache "$MERGED_CACHE" --report "$PLAN" > "$WORK/planner.stdout"
    PLAN_RC=$?
    echo "PLANNER_EXIT_CODE=$PLAN_RC"
    [ -s "$PLAN" ] || { cat "$WORK/planner.stdout"; echo "ERROR=Planner report missing"; return 1; }

    echo "STEP=Summarize actual-device ordering"
    python - "$PLAN" <<'PY'
import json,sys
from pathlib import Path
p=json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
episodes=p.get("episodes") or []
holds={"OUTPUT_REVIEW_HOLD","SOURCE_REVIEW_HOLD"}
first_hold=next((i for i,row in enumerate(episodes) if row.get("tier_name") in holds),len(episodes))
if any(row.get("tier_name") not in holds for row in episodes[first_hold:]):
    raise SystemExit("ERROR=Review holds are interleaved ahead of actionable work")
if any(row.get("tier_name") in holds and row.get("next_action") != "HOLD_FOR_REVIEW" for row in episodes):
    raise SystemExit("ERROR=Review hold has an unsafe action")
print("REVIEW_HOLDS_LAST=PASS")
print("ACTIONABLE_BEFORE_HOLDS="+str(first_hold))
print("PLANNER_VERSION="+str(p.get("planner_version")))
print("EPISODES_SCANNED="+str(p.get("episodes_scanned")))
print("SELECTED="+str(p.get("selected")))
print("DEFERRED="+str(p.get("deferred")))
for name,count in p.get("counts",{}).items(): print(name+"="+str(count))
for i,row in enumerate(p.get("episodes",[])[:30],1):
    print(f"QUEUE_{i:02d}=T{row['tier']} | {row['tier_name']} | {row['show']} | {row['episode_title']} | action={row['next_action']} | cache={row['cached_chapters']} | timestamps={row['published_timestamp_count']} | download={row['download_timestamp']}")
print("READ_ONLY="+str(p.get("read_only")).upper())
print("MEDIA_MODIFIED="+str(p.get("media_modified")).upper())
print("SIDECARS_WRITTEN="+str(p.get("sidecars_written")).upper())
print("CACHE_WRITTEN="+str(p.get("cache_written")).upper())
PY
    [ "$?" -eq 0 ] || { echo "ERROR=Planner summary failed"; return 1; }
    echo "AUDIT=$AUDIT"
    echo "COVERAGE=$COVERAGE"
    echo "PLAN=$PLAN"
    echo "LOG=$LOG"
    echo "NOTE=This run only inventories and ranks. It does not run discovery, transcription, sidecar creation, conversion, deletion or overwrite."
    return 0
  } > "$LOG" 2>&1
  return $?
}

run
RC=$?
{
  echo
  echo "SOURCE_AUDIO_CHANGED=NO"
  echo "EXISTING_M4BS_CHANGED=NO"
  echo "DISCOVERY_RUN=NO"
  echo "TRANSCRIPTION_RUN=NO"
  echo "CONVERSION_RUN=NO"
  echo "COMMAND_EXIT_CODE=$RC"
} >> "$LOG"

if command -v termux-clipboard-set >/dev/null 2>&1; then
  CLIPBOARD_STATUS=COPIED
else
  CLIPBOARD_STATUS=UNAVAILABLE
fi
echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS" >> "$LOG"
if [ "$CLIPBOARD_STATUS" = COPIED ]; then
  if ! termux-clipboard-set < "$LOG"; then
    CLIPBOARD_STATUS=FAILED
    echo "CLIPBOARD_STATUS=FAILED" >> "$LOG"
  fi
fi
cat "$LOG"
echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS"
echo "COMMAND_EXIT_CODE=$RC"
exit "$RC"
