#!/data/data/com.termux/files/usr/bin/bash
# Fast, read-only timestamp/show-notes regression tests. No media or conversion.
set +e
umask 077
ROOT="$(cd "$(dirname "$0")" && pwd)"
CACHE="$HOME/.cache/pod2m4b"
STAMP="$(date +%Y%m%d-%H%M%S)"
LOG="$CACHE/fast-notes-$STAMP.log"
REPORT="$CACHE/fast-notes-$STAMP-report.txt"
mkdir -p "$CACHE" || exit 1

echo "POD2M4B FAST NOTES TEST"
echo "ROOT=$ROOT"
echo "SCOPE=TimestampTests (including Ringer seven-chapter regression)"
echo "MEDIA_READ=NO"
echo "MEDIA_MODIFIED=NO"
echo "FFMPEG_REQUIRED=NO"
echo "PRODUCTION_CONVERSION=NO"

(cd "$ROOT/tests" && PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}" python -m unittest -v test_pod2m4b.TimestampTests) >"$LOG" 2>&1
RC=$?

{
  cat "$LOG"
  echo "TEST_LOG=$LOG"
  echo "MEDIA_MODIFIED=NO"
  echo "PRODUCTION_CONVERSION=NO"
  echo "COMMAND_EXIT_CODE=$RC"
} >"$REPORT"

CLIPBOARD_STATUS=UNAVAILABLE
if command -v termux-clipboard-set >/dev/null 2>&1; then
  termux-clipboard-set <"$REPORT"
  if [ "$?" -eq 0 ]; then CLIPBOARD_STATUS=COPIED; else CLIPBOARD_STATUS=FAILED; fi
fi
echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS"
echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS" >>"$REPORT"
if [ "$CLIPBOARD_STATUS" = COPIED ]; then
  termux-clipboard-set <"$REPORT"
  [ "$?" -eq 0 ] || CLIPBOARD_STATUS=FAILED
fi
echo "COMMAND_EXIT_CODE=$RC"
echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS"
exit "$RC"
