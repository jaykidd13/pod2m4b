#!/data/data/com.termux/files/usr/bin/bash
# Read-only whole-library chapter coverage inventory.
set +e
umask 077

CACHE="$HOME/.cache/pod2m4b"
STAMP="$(date +%Y%m%d-%H%M%S)"
CHECKOUT="$CACHE/checkouts/main-$STAMP"
REPO="${POD2M4B_REPO:-$CHECKOUT}"
SRC="/sdcard/Android/media/com.bambuna.podcastaddict/podcast"
OUT="/sdcard/Download/AUDIOS"
LOG="$CACHE/batch-chapter-coverage-$STAMP.log"
AUDIT="$CACHE/batch-chapter-audit-$STAMP.json"
REPORT="$CACHE/batch-chapter-coverage-$STAMP.json"
SUMMARY="$CACHE/batch-chapter-coverage-$STAMP-summary.txt"
RC=0
CLIPBOARD_STATUS=UNAVAILABLE

mkdir -p "$CACHE" "$CACHE/checkouts" || exit 2
exec > >(tee -a "$LOG") 2>&1

finish() {
  {
    echo
    echo "MEDIA_MODIFIED=NO"
    echo "SIDECARS_WRITTEN=NO"
    echo "DISCOVERY_CACHE_WRITTEN=NO"
    echo "PRODUCTION_CONVERSION=NO"
    echo "SOURCE_AUDIO_DELETED=NO"
    echo "EXISTING_M4B_OVERWRITTEN=NO"
    echo "COMMAND_EXIT_CODE=$RC"
    echo "SUMMARY=$SUMMARY"
    echo "AUDIT=$AUDIT"
    echo "REPORT=$REPORT"
    echo "LOG=$LOG"
  } >> "$SUMMARY"
  if command -v termux-clipboard-set >/dev/null 2>&1; then
    if termux-clipboard-set < "$SUMMARY"; then CLIPBOARD_STATUS=COPIED; else CLIPBOARD_STATUS=FAILED; fi
  fi
  echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS" >> "$SUMMARY"
  if [ "$CLIPBOARD_STATUS" = COPIED ]; then
    termux-clipboard-set < "$SUMMARY" || CLIPBOARD_STATUS=FAILED
  fi
  cat "$SUMMARY"
  echo "COMMAND_EXIT_CODE=$RC"
  echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS"
  echo "SUMMARY=$SUMMARY"
  exit "$RC"
}

{
  echo "POD2M4B READ-ONLY BATCH CHAPTER COVERAGE"
  echo "DATE=$STAMP"
  echo "REPO=$REPO"
  echo "SOURCE=$SRC"
  echo "OUTPUT=$OUT"
  echo "AUDIT=$AUDIT"
  echo "REPORT=$REPORT"
  echo "SUMMARY=$SUMMARY"
  echo "LOG=$LOG"
} | tee "$SUMMARY"

if [ ! -f "$REPO/pod2m4b" ] || [ ! -f "$REPO/chapter_batch_coverage.py" ]; then
  if [ -n "${POD2M4B_REPO:-}" ]; then
    echo "ERROR=POD2M4B_REPO does not contain current checkout files"
    RC=2
    finish
  fi
  if ! command -v git >/dev/null 2>&1; then
    echo "ERROR=git is required to fetch public current main"
    RC=2
    finish
  fi
  echo "STEP=Clone current public main into isolated project cache"
  git clone --quiet --depth 1 --branch main https://github.com/jaykidd13/pod2m4b.git "$CHECKOUT"
  CLONE_RC=$?
  if [ "$CLONE_RC" -ne 0 ] || [ ! -f "$CHECKOUT/pod2m4b" ] || [ ! -f "$CHECKOUT/chapter_batch_coverage.py" ]; then
    echo "ERROR=Could not prepare current main checkout"
    RC=2
    finish
  fi
  REPO="$CHECKOUT"
  echo "REPO=$REPO"
  echo "REPO_COMMIT=$(git -C "$REPO" rev-parse HEAD)"
fi

if [ ! -d "$SRC" ] || [ ! -d "$OUT" ]; then
  echo "ERROR=Source or output directory missing"
  RC=2
  finish
fi
if ! command -v python >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
  echo "ERROR=Python or ffprobe missing"
  RC=2
  finish
fi

echo "STEP=Read-only source audit"
python "$REPO/pod2m4b" --source "$SRC" --audit-json > "$AUDIT"
AUDIT_RC=$?
echo "AUDIT_EXIT_CODE=$AUDIT_RC"
if [ "$AUDIT_RC" -ne 0 ] || [ ! -s "$AUDIT" ]; then
  echo "ERROR=Source audit failed or produced no JSON"
  RC=1
  finish
fi

echo "STEP=Classify source chapters, timestamped notes and existing M4Bs"
python "$REPO/chapter_batch_coverage.py" "$AUDIT" --output-dir "$OUT" > "$REPORT"
SCANNER_RC=$?
echo "SCANNER_EXIT_CODE=$SCANNER_RC"
if [ "$SCANNER_RC" -ne 0 ] || [ ! -s "$REPORT" ]; then
  echo "ERROR=Coverage classification failed or produced no JSON"
  RC=1
  finish
fi

echo "STEP=Build actionable read-only triage summary"
python - "$REPORT" "$SUMMARY" <<'PY'
import json, sys
from pathlib import Path
report_path, summary_path = map(Path, sys.argv[1:])
data = json.loads(report_path.read_text(encoding="utf-8"))
rows = data["episodes"]
with summary_path.open("a", encoding="utf-8") as out:
    out.write("\n===== INVENTORY COUNTS =====\n")
    out.write(f"EPISODES_SCANNED={data['episodes_scanned']}\n")
    out.write(f"M4B_FILES_INSPECTED={data['m4b_files_inspected']}\n")
    for key, value in data["counts"].items():
        out.write(f"{key}={value}\n")
    out.write(f"M4B_PROBE_ERRORS={len(data['m4b_probe_errors'])}\n")
    out.write("\n===== NEEDS PUBLIC DISCOVERY =====\n")
    pending = [r for r in rows if r["status"] == "NEEDS_PUBLIC_DISCOVERY"]
    for r in pending:
        out.write(
            f"{r['show']} | {r['episode_title']} | date={r['publication_date']} "
            f"| embedded={r['source_chapter_count']} "
            f"| note_timestamps={r['note_timestamp_count']}\n"
        )
    out.write(f"NEEDS_PUBLIC_DISCOVERY_ROWS={len(pending)}\n")
    out.write("\n===== NEEDS REVIEW / BLOCKED =====\n")
    review = [r for r in rows if r["status"] in ("NEEDS_REVIEW", "FAILED_OR_BLOCKED")]
    for r in review:
        out.write(
            f"{r['status']} | {r['show']} | {r['episode_title']} "
            f"| issues={'; '.join(r['issues'])}\n"
        )
    out.write(f"REVIEW_OR_BLOCKED_ROWS={len(review)}\n")
    out.write("\n===== M4B PROBE ERRORS =====\n")
    for error in data["m4b_probe_errors"]:
        out.write(f"{error['path']} | {error['error']}\n")
    out.write("\n===== SAFETY ASSERTIONS FROM SCANNER =====\n")
    out.write(f"READ_ONLY={str(data['read_only']).upper()}\n")
    out.write(f"MEDIA_MODIFIED={str(data['media_modified']).upper()}\n")
    out.write(f"SIDECARS_WRITTEN={str(data['sidecars_written']).upper()}\n")
print("SUMMARY_ROWS=" + str(len(rows)))
print("NEEDS_PUBLIC_DISCOVERY_ROWS=" + str(len(pending)))
print("REVIEW_OR_BLOCKED_ROWS=" + str(len(review)))
print("M4B_PROBE_ERRORS=" + str(len(data["m4b_probe_errors"])))
PY
SUMMARY_RC=$?
if [ "$SUMMARY_RC" -ne 0 ]; then
  echo "ERROR=Could not build triage summary"
  RC=1
  finish
fi

# The JSON report retains every row; clipboard receives the complete actionable summary.
echo "STEP=Inventory complete; no public discovery or conversion was run"
RC=0
finish
