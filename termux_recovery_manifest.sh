#!/data/data/com.termux/files/usr/bin/bash
# Read-only authoritative recovery inventory. Does not alter media.
set +e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SOURCE_ROOT="${POD2M4B_SOURCE_ROOT:-/storage/emulated/0/Android/media/com.bambuna.podcastaddict/podcast}"
OUTPUT_ROOT="${POD2M4B_OUTPUT_ROOT:-/sdcard/Download/AUDIOS}"
STAMP="$(date +%Y%m%d-%H%M%S)"
REPORT_DIR="$HOME/.cache/pod2m4b/authoritative-manifest-$STAMP"
LOG="$REPORT_DIR/TERMUX_RUN_REPORT.txt"

mkdir -p "$REPORT_DIR"
MKDIR_RC=$?
if [ "$MKDIR_RC" -ne 0 ]; then
  printf 'BLOCKED: could not create report directory: %s\n' "$REPORT_DIR"
  printf 'COMMAND_EXIT_CODE=%s\n' "$MKDIR_RC"
  printf 'CLIPBOARD_STATUS=NOT_ATTEMPTED\n'
  exit "$MKDIR_RC"
fi

printf 'POD2M4B TERMUX AUTHORITATIVE RECOVERY\n'
printf 'MODE=READ_ONLY_MEDIA\n'
printf 'SOURCE_ROOT=%s\n' "$SOURCE_ROOT"
printf 'OUTPUT_ROOT=%s\n' "$OUTPUT_ROOT"
printf 'REPORT_DIR=%s\n' "$REPORT_DIR"

if ! command -v python3 >/dev/null 2>&1; then
  printf 'BLOCKED: python3 is not installed\n' | tee "$LOG"
  RUN_RC=127
elif [ ! -f "$SCRIPT_DIR/recovery_runner.py" ]; then
  printf 'BLOCKED: recovery_runner.py not found beside this script: %s\n' "$SCRIPT_DIR" | tee "$LOG"
  RUN_RC=2
else
  python3 "$SCRIPT_DIR/recovery_runner.py" \
    --source "$SOURCE_ROOT" \
    --output "$OUTPUT_ROOT" \
    --report-dir "$REPORT_DIR" \
    --resolve-rss 2>&1 | tee "$LOG"
  RUN_RC=${PIPESTATUS[0]}
fi

printf 'RUNNER_EXIT_CODE=%s\n' "$RUN_RC" | tee -a "$LOG"
printf 'MEDIA_MODIFIED=NO\n' | tee -a "$LOG"

if command -v termux-clipboard-set >/dev/null 2>&1; then
  termux-clipboard-set < "$LOG"
  CLIP_RC=$?
  if [ "$CLIP_RC" -eq 0 ]; then
    CLIP_STATUS=OK
  else
    CLIP_STATUS="FAILED:$CLIP_RC"
  fi
else
  CLIP_STATUS=NOT_AVAILABLE
fi

printf 'CLIPBOARD_STATUS=%s\n' "$CLIP_STATUS" | tee -a "$LOG"
printf 'COMMAND_EXIT_CODE=%s\n' "$RUN_RC" | tee -a "$LOG"
# Refresh clipboard so the final status lines are included.
if command -v termux-clipboard-set >/dev/null 2>&1; then
  termux-clipboard-set < "$LOG"
  CLIP_RC_FINAL=$?
  if [ "$CLIP_RC_FINAL" -ne 0 ]; then
    printf 'CLIPBOARD_REFRESH_STATUS=FAILED:%s\n' "$CLIP_RC_FINAL"
  fi
fi
exit "$RUN_RC"
