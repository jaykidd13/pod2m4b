#!/data/data/com.termux/files/usr/bin/bash
# Run local Whisper transcription and copy the complete run summary to clipboard.
set +e
umask 077
STAMP="$(date +%Y%m%d-%H%M%S)"
CACHE="$HOME/.cache/pod2m4b"
LOG="$CACHE/local-transcription-$STAMP.log"
SUMMARY="$CACHE/local-transcription-$STAMP-summary.txt"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$(command -v python 2>/dev/null)"
mkdir -p "$CACHE" || exit 2

if [ -z "$PYTHON" ] || [ ! -x "$PYTHON" ]; then
  echo "ERROR=Python is unavailable"
  echo "COMMAND_EXIT_CODE=2"
  echo "CLIPBOARD_STATUS=UNAVAILABLE"
  exit 2
fi

"$PYTHON" "$SCRIPT_DIR/local_transcription.py" "$@" 2>&1 | tee "$LOG"
RC=${PIPESTATUS[0]}

{
  cat "$LOG"
  echo "COMMAND_EXIT_CODE=$RC"
  echo "CLIPBOARD_STATUS=PENDING"
  echo "SUMMARY=$SUMMARY"
} > "$SUMMARY"

CLIPBOARD_STATUS=UNAVAILABLE
if command -v termux-clipboard-set >/dev/null 2>&1; then
  if termux-clipboard-set < "$SUMMARY"; then
    CLIPBOARD_STATUS=COPIED
    {
      cat "$LOG"
      echo "COMMAND_EXIT_CODE=$RC"
      echo "CLIPBOARD_STATUS=COPIED"
      echo "SUMMARY=$SUMMARY"
    } > "$SUMMARY"
    termux-clipboard-set < "$SUMMARY" || CLIPBOARD_STATUS=FAILED
  else
    CLIPBOARD_STATUS=FAILED
  fi
fi

cat "$SUMMARY"
echo "COMMAND_EXIT_CODE=$RC"
echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS"
echo "SUMMARY=$SUMMARY"
exit "$RC"
