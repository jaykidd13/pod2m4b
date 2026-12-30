#!/data/data/com.termux/files/usr/bin/bash
# Download-first POD2M4B runner. Default: convert downloaded episodes.
set +e
umask 077
STAMP="$(date +%Y%m%d-%H%M%S)"
BASE="$HOME/.cache/pod2m4b"
RELEASE_BRANCH="main"
APP="$BASE/releases/main-$STAMP"
SRC="/sdcard/Android/media/com.bambuna.podcastaddict/podcast"
OUT="/sdcard/Download/AUDIOS"
LOG="$BASE/download-first-$STAMP.log"
SUMMARY="$BASE/download-first-summary-$STAMP.txt"
mkdir -p "$BASE/releases" || exit 1
exec > >(tee -a "$LOG") 2>&1
RC=0
BLOCKED_REASON=""
MODE=CONVERT
LIMIT=10
while [ "$#" -gt 0 ]; do
  arg="$1"
  shift
  case "$arg" in
    --dry-run) MODE=DRY_RUN ;;
    --system-status) MODE=SYSTEM_STATUS ;;
    --limit)
      [ "$#" -gt 0 ] || { RC=2; BLOCKED_REASON="--limit requires a number"; MODE=INVALID_ARGUMENT; break; }
      LIMIT="$1"
      shift
      case "$LIMIT" in *[!0-9]*|"") RC=2; BLOCKED_REASON="invalid --limit: $LIMIT"; MODE=INVALID_ARGUMENT; break ;; esac
      [ "$LIMIT" -ge 1 ] || { RC=2; BLOCKED_REASON="--limit must be at least 1"; MODE=INVALID_ARGUMENT; break; }
      [ "$LIMIT" -le 10 ] || { RC=2; BLOCKED_REASON="--limit may not exceed 10 episodes per batch"; MODE=INVALID_ARGUMENT; break; }
      ;;
    *) RC=2; BLOCKED_REASON="unsupported option $arg"; MODE=INVALID_ARGUMENT; break ;;
  esac
done
finish() {
  {
    echo "POD2M4B DOWNLOAD-FIRST RUN"
    echo "MODE=$MODE"
    echo "LIMIT=$LIMIT"
    echo "SOURCE=$SRC"
    echo "OUTPUT=$OUT"
    echo "LOG=$LOG"
    if [ -f "$LOG" ]; then
      echo
      echo "========== QUEUE AND LIFECYCLE RESULTS =========="
      grep -E '^(SUMMARY:|QUEUE_PRIORITY:|BATCH_SELECTION:|BATCH_PREVIEW|ORPHAN_CLEANUP_|WOULD_DELETE_M4B:|DELETED_ORPHAN_M4B:|HOLD_|CHAPTER_ARTIFACT_|UNTRUSTED_CHAPTER_SIDECAR_IGNORED:|CONVERTER_EXIT_CODE=|BLOCKED:|ERROR:)' "$LOG" || true
    fi
    echo
    echo "COMMAND_EXIT_CODE=$RC"
  } > "$SUMMARY"
  cat "$SUMMARY"
  CLIPBOARD_STATUS=UNAVAILABLE
  if command -v termux-clipboard-set >/dev/null 2>&1; then
    termux-clipboard-set < "$LOG"
    [ "$?" -eq 0 ] && CLIPBOARD_STATUS=COPIED || CLIPBOARD_STATUS=FAILED
  fi
  echo "COMMAND_EXIT_CODE=$RC"
  echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS"
  exit "$RC"
}
fail() { echo "BLOCKED: $1"; RC=1; finish; }
if [ "$RC" -ne 0 ]; then echo "BLOCKED: $BLOCKED_REASON"; finish; fi
echo "========== POD2M4B DOWNLOAD-FIRST =========="
echo "OPML is not used. Subscriptions do not determine the queue."
echo "Downloaded files define the queue; cumulative show listening priority sets tiers, verified publication dates order episodes."
for c in git python; do command -v "$c" >/dev/null 2>&1 || fail "Missing command: $c"; done
if [ "$MODE" != SYSTEM_STATUS ]; then
  for c in ffmpeg ffprobe; do command -v "$c" >/dev/null 2>&1 || fail "Missing command: $c"; done
  [ -d "$SRC" ] || fail "Podcast Addict download folder is inaccessible: $SRC"
fi
python -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,11) else 1)' || fail "Python 3.11+ required."
if [ -d "$APP/.git" ]; then
  ORIGIN="$(git -C "$APP" remote get-url origin 2>/dev/null)"
  case "$ORIGIN" in *github.com/jaykidd13/pod2m4b*) ;; *) fail "Unexpected isolated checkout origin: $ORIGIN" ;; esac
  [ -z "$(git -C "$APP" status --porcelain)" ] || fail "Isolated checkout is dirty; preserving it."
  git -C "$APP" fetch origin "$RELEASE_BRANCH" || fail "Git fetch failed."
  git -C "$APP" switch "$RELEASE_BRANCH" >/dev/null 2>&1 || git -C "$APP" switch -c "$RELEASE_BRANCH" --track "origin/$RELEASE_BRANCH" || fail "Cannot select main branch."
  git -C "$APP" pull --ff-only origin "$RELEASE_BRANCH" || fail "Fast-forward update failed."
elif [ -e "$APP" ]; then fail "Isolated checkout path exists but is not a Git repository."
else
  git clone --depth 1 --branch "$RELEASE_BRANCH" https://github.com/jaykidd13/pod2m4b.git "$APP" || fail "Repository clone failed."
fi
if [ "$MODE" = SYSTEM_STATUS ]; then
  echo "STATUS_ONLY=YES"
  echo "SOURCE_AUDIO_SCANNED=NO"
  echo "MEDIA_MODIFIED=NO"
  python "$APP/pod2m4b" --system-status
  RC=$?
  echo "SYSTEM_STATUS_EXIT_CODE=$RC"
  finish
fi
echo "SOURCE_AUDIO_IS_READ_ONLY=YES"
echo "EXISTING_M4B_OVERWRITE=DISABLED"
echo "QUEUE_POLICY=LISTENING_PRIORITY_TIERS_THEN_VERIFIED_PUBLICATION_DATE_NEWEST_FIRST"
echo "BATCH_HARD_MAX=10"
echo "Starting production converter: show listening-priority tiers, publication-date order, exact preview, interactive confirmation..."
if [ "$MODE" = DRY_RUN ]; then
  python "$APP/pod2m4b" --source "$SRC" --output "$OUT" --limit "$LIMIT" --dry-run
  RC=$?
else
  # This script is commonly piped into Bash from gh api, so stdin is not the
  # terminal. Route the converter's confirmation prompt explicitly through it.
  if [ -r /dev/tty ]; then
    python "$APP/pod2m4b" --source "$SRC" --output "$OUT" --limit "$LIMIT" < /dev/tty
    RC=$?
  else
    echo "BLOCKED: interactive terminal unavailable; no conversion started."
    RC=1
  fi
fi
echo "CONVERTER_EXIT_CODE=$RC"
finish
