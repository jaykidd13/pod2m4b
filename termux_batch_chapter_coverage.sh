#!/data/data/com.termux/files/usr/bin/bash
set +e
umask 077

REPO="${POD2M4B_REPO:-$HOME/pod2m4b-migration}"
SRC="/sdcard/Android/media/com.bambuna.podcastaddict/podcast"
OUT="/sdcard/Download/AUDIOS"
CACHE="$HOME/.cache/pod2m4b"
STAMP="$(date +%Y%m%d-%H%M%S)"
LOG="$CACHE/batch-chapter-coverage-$STAMP.log"
AUDIT="$CACHE/batch-chapter-audit-$STAMP.json"
REPORT="$CACHE/batch-chapter-coverage-$STAMP.json"

mkdir -p "$CACHE" || exit 2
exec > >(tee -a "$LOG") 2>&1

echo "POD2M4B READ-ONLY BATCH CHAPTER COVERAGE"
echo "REPO=$REPO"
echo "SOURCE=$SRC"
echo "OUTPUT=$OUT"
echo "AUDIT=$AUDIT"
echo "REPORT=$REPORT"

if [ ! -f "$REPO/pod2m4b" ] || [ ! -f "$REPO/chapter_batch_coverage.py" ]; then
  echo "ERROR=Repository or scanner files missing"
  RC=2
elif [ ! -d "$SRC" ] || [ ! -d "$OUT" ]; then
  echo "ERROR=Source or output directory missing"
  RC=2
elif ! command -v python >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
  echo "ERROR=Python or ffprobe missing"
  RC=2
else
  echo "STEP=Read-only source audit"
  python "$REPO/pod2m4b" --source "$SRC" --audit-json > "$AUDIT"
  AUDIT_RC=$?
  echo "AUDIT_EXIT_CODE=$AUDIT_RC"
  if [ ! -s "$AUDIT" ]; then
    echo "ERROR=Audit JSON was not created"
    RC=1
  else
    echo "STEP=Classify source chapters, notes and existing M4Bs"
    python "$REPO/chapter_batch_coverage.py" "$AUDIT" --output-dir "$OUT" > "$REPORT"
    RC=$?
    echo "SCANNER_EXIT_CODE=$RC"
    if [ -s "$REPORT" ]; then
      python - "$REPORT" <<'PY'
import json, sys
with open(sys.argv[1], encoding="utf-8") as handle:
    report = json.load(handle)
print("EPISODES_SCANNED=" + str(report["episodes_scanned"]))
print("M4B_FILES_INSPECTED=" + str(report["m4b_files_inspected"]))
for key, value in report["counts"].items():
    print(f"{key}={value}")
print("M4B_PROBE_ERRORS=" + str(len(report["m4b_probe_errors"])))
print("MEDIA_MODIFIED=" + str(report["media_modified"]).upper())
print("SIDECARS_WRITTEN=" + str(report["sidecars_written"]).upper())
PY
    fi
  fi
fi

echo "MEDIA_MODIFIED=NO"
echo "SIDECARS_WRITTEN=NO"
echo "PRODUCTION_CONVERSION=NO"
echo "REPORT=$REPORT"
echo "LOG=$LOG"
echo "COMMAND_EXIT_CODE=$RC"
echo "CLIPBOARD_STATUS=PENDING"
if command -v termux-clipboard-set >/dev/null 2>&1 && termux-clipboard-set < "$LOG"; then
  CLIP=COPIED
else
  CLIP=FAILED
fi
echo "CLIPBOARD_STATUS=$CLIP"
if [ "$CLIP" = "COPIED" ]; then
  termux-clipboard-set < "$LOG" || CLIP=FAILED
fi
if [ "$CLIP" != "COPIED" ]; then
  echo "CLIPBOARD_STATUS=FAILED"
fi
exit "$RC"
