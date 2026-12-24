#!/data/data/com.termux/files/usr/bin/bash
# Staged, read-only show-notes gate: timestamp tests run only after notes tests pass.
set +e
umask 077
ROOT="$(cd "$(dirname "$0")" && pwd)"
CACHE="$HOME/.cache/pod2m4b"
STAMP="$(date +%Y%m%d-%H%M%S)"
REPORT="$CACHE/fast-notes-$STAMP-report.txt"
NOTES_LOG="$CACHE/fast-notes-$STAMP-notes.log"
TIMESTAMP_LOG="$CACHE/fast-notes-$STAMP-timestamps.log"
mkdir -p "$CACHE" || exit 1

{
  echo "POD2M4B STAGED NOTES-FIRST TEST"
  echo "ROOT=$ROOT"
  echo "STAGE_1=RSS, metadata, HTML and sidecar notes tests"
  echo "STAGE_2=TimestampTests (runs only when stage 1 passes)"
  echo "MEDIA_READ=NO"
  echo "MEDIA_MODIFIED=NO"
  echo "FFMPEG_REQUIRED=NO"
  echo "PRODUCTION_CONVERSION=NO"
  echo
} | tee "$REPORT"

run_stage() {
  LABEL="$1"
  LOG="$2"
  shift 2
  echo "===== $LABEL =====" | tee -a "$REPORT"
  (cd "$ROOT/tests" && PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" python -m unittest -v "$@") >"$LOG" 2>&1
  STAGE_RC=$?
  cat "$LOG" | tee -a "$REPORT"
  echo "STAGE_${LABEL}_EXIT_CODE=$STAGE_RC" | tee -a "$REPORT"
  return "$STAGE_RC"
}

run_stage NOTES "$NOTES_LOG" \
  test_pod2m4b.RssNotesTests \
  test_pod2m4b.MetadataTests \
  test_pod2m4b.HtmlNotesTests \
  test_pod2m4b.SidecarTests \
  test_pod2m4b.LockAndOptionalNotesTests
NOTES_RC=$?

if [ "$NOTES_RC" -ne 0 ]; then
  echo "TIMESTAMP_STAGE=SKIPPED_NOTES_STAGE_FAILED" | tee -a "$REPORT"
  RC="$NOTES_RC"
else
  echo "NOTES_GATE=PASS; proceeding to timestamp tests" | tee -a "$REPORT"
  run_stage TIMESTAMPS "$TIMESTAMP_LOG" test_pod2m4b.TimestampTests
  RC=$?
fi

echo "MEDIA_MODIFIED=NO" | tee -a "$REPORT"
echo "PRODUCTION_CONVERSION=NO" | tee -a "$REPORT"
echo "COMMAND_EXIT_CODE=$RC" | tee -a "$REPORT"
CLIPBOARD_STATUS=UNAVAILABLE
if command -v termux-clipboard-set >/dev/null 2>&1; then
  if termux-clipboard-set <"$REPORT"; then CLIPBOARD_STATUS=COPIED; else CLIPBOARD_STATUS=FAILED; fi
fi
echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS" | tee -a "$REPORT"
if [ "$CLIPBOARD_STATUS" = COPIED ]; then
  termux-clipboard-set <"$REPORT"
  [ "$?" -eq 0 ] || CLIPBOARD_STATUS=FAILED
fi
echo "COMMAND_EXIT_CODE=$RC"
echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS"
echo "REPORT=$REPORT"
exit "$RC"
