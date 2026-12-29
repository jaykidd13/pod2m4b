#!/data/data/com.termux/files/usr/bin/bash
# Safe staged installer: installs one verified snapshot of the current main branch.
set +e
umask 077
STAMP="$(date +%Y%m%d-%H%M%S)"
BASE="$HOME/.local/share/pod2m4b"
RELEASES="$BASE/releases"
RELEASE="$RELEASES/main-$STAMP"
BACKUP="$HOME/.local/backups/pod2m4b/install-$STAMP"
LOG="$HOME/.cache/pod2m4b/install-$STAMP.log"
SUMMARY="$HOME/.cache/pod2m4b/install-summary-$STAMP.txt"
BIN_DIR="${PREFIX:-/data/data/com.termux/files/usr}/bin"
BIN="$BIN_DIR/pod2m4b"
PYTHON="$(command -v python 2>/dev/null)"
EXPECTED_COMMIT="${POD2M4B_COMMIT:-}"
RC=0
mkdir -p "$HOME/.cache/pod2m4b" "$RELEASES" "$BACKUP" "$BIN_DIR" || exit 1
exec > >(tee -a "$LOG") 2>&1
finish() {
  {
    echo "POD2M4B SAFE INSTALL"
    echo "EXPECTED_COMMIT=$EXPECTED_COMMIT"
    echo "RELEASE=$RELEASE"
    echo "INSTALLED_COMMIT=$INSTALLED_COMMIT"
    echo "LAUNCHER=$BIN"
    echo "BACKUP=$BACKUP"
    echo "LOG=$LOG"
    echo "COMMAND_EXIT_CODE=$RC"
    echo "MEDIA_MODIFIED=NO"
    echo "CONVERSION_RUN=NO"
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

echo "POD2M4B SAFE INSTALL — $STAMP"
[ -n "$PYTHON" ] || fail "Python is unavailable."
[[ "$EXPECTED_COMMIT" =~ ^[0-9a-f]{40}$ ]] || fail "POD2M4B_COMMIT must be the exact 40-character merged main SHA."
command -v git >/dev/null 2>&1 || fail "Git is unavailable."
[ -x "$PYTHON" ] || fail "Python executable is not runnable: $PYTHON"
"$PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,11) else 1)' || fail "Python 3.11+ required."
[ ! -e "$RELEASE" ] || fail "Release destination already exists: $RELEASE"

STAGE="$RELEASES/.stage-$STAMP"
git init "$STAGE" || fail "Could not initialize the staged repository."
git -C "$STAGE" remote add origin https://github.com/jaykidd13/pod2m4b.git || fail "Could not configure the repository remote."
git -C "$STAGE" fetch --depth 1 origin "$EXPECTED_COMMIT" || fail "Could not fetch the pinned commit."
git -C "$STAGE" checkout --detach FETCH_HEAD || fail "Could not check out the pinned commit."
INSTALLED_COMMIT="$(git -C "$STAGE" rev-parse HEAD 2>/dev/null)"
[ "$INSTALLED_COMMIT" = "$EXPECTED_COMMIT" ] || fail "Staged commit does not match requested SHA."
for file in pod2m4b ffmpeg_progress.py rss_show_matching.py chapter_source_registry.py clock.py publication_dates.py orphan_cleanup.py rss_chapter_preview.py youtube_chapter_discovery.py youtube_episode_search.py official_episode_page_discovery.py chapter_batch_coverage.py chapter_batch_discovery.py chapter_discovery_run.py chapter_recovery_pipeline.py public_chapter_import.py chapter_batch_import.py podlove_chapters.py podcast_transcripts.py podcast_transcript_sources.py chapter_recovery_overrides.json completion_ledger.py transcript_chapter_candidates.py local_transcription.py resumable_whisper_chunks.py reviewed_chapter_artifacts.py prepare_chapter_review.py benchmark_whisper_chunks.py transcribe_priority_queue.py termux_transcribe_local.sh termux_download_first.sh listening_priority_planner.py listening_priority.json; do
  [ -s "$STAGE/$file" ] || fail "Release is missing required file: $file"
done

(
  cd "$HOME" || exit 1
  env -u PYTHONPATH "$PYTHON" "$STAGE/pod2m4b" --help >/dev/null
  env -u PYTHONPATH "$PYTHON" "$STAGE/chapter_batch_discovery.py" --help >/dev/null
  env -u PYTHONPATH "$PYTHON" "$STAGE/chapter_discovery_run.py" --help >/dev/null
  env -u PYTHONPATH "$PYTHON" "$STAGE/chapter_batch_import.py" --help >/dev/null
  env -u PYTHONPATH "$PYTHON" "$STAGE/chapter_recovery_pipeline.py" --help >/dev/null
  env -u PYTHONPATH "$PYTHON" "$STAGE/local_transcription.py" --help >/dev/null
  env -u PYTHONPATH "$PYTHON" "$STAGE/prepare_chapter_review.py" --help >/dev/null
  env -u PYTHONPATH "$PYTHON" "$STAGE/benchmark_whisper_chunks.py" --help >/dev/null
  env -u PYTHONPATH "$PYTHON" "$STAGE/transcribe_priority_queue.py" --help >/dev/null
  bash -n "$STAGE/termux_transcribe_local.sh"
  bash -n "$STAGE/termux_download_first.sh"
) || fail "Staged CLI/import smoke test failed."

(cd "$STAGE" && env -u PYTHONPATH "$PYTHON" -c 'import podlove_chapters, podcast_transcripts, podcast_transcript_sources, completion_ledger, transcript_chapter_candidates, local_transcription, resumable_whisper_chunks, ffmpeg_progress, rss_show_matching, chapter_source_registry, reviewed_chapter_artifacts, prepare_chapter_review, listening_priority_planner, chapter_recovery_pipeline, transcribe_priority_queue') || fail "Staged publisher parser imports failed."

mv "$STAGE" "$RELEASE" || fail "Could not publish staged release directory."
if [ -e "$BIN" ] || [ -L "$BIN" ]; then
  cp -p "$BIN" "$BACKUP/pod2m4b.previous" || fail "Could not back up the existing launcher."
  echo "OLD_LAUNCHER_BACKUP=$BACKUP/pod2m4b.previous"
fi

WRAPPER_TMP="$BIN_DIR/.pod2m4b.new-$STAMP"
cat > "$WRAPPER_TMP" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
exec "$PYTHON" "$RELEASE/pod2m4b" "\$@"
EOF
chmod 700 "$WRAPPER_TMP" || fail "Could not set launcher permissions."
mv -f "$WRAPPER_TMP" "$BIN" || fail "Could not atomically install launcher."

"$BIN" --help >/dev/null
if [ "$?" -ne 0 ]; then
  echo "Launcher verification failed; rolling back."
  if [ -f "$BACKUP/pod2m4b.previous" ]; then cp -p "$BACKUP/pod2m4b.previous" "$BIN"; else rm -f "$BIN"; fi
  RC=1
  finish
fi

echo "INSTALL_STATUS=VERIFIED"
echo "RELEASE_BRANCH=detached-pinned-commit"
echo "INSTALLED_COMMIT=$INSTALLED_COMMIT"
echo "RELEASE_MODULES=pod2m4b,chapter_recovery_pipeline.py,local_transcription.py,resumable_whisper_chunks.py,reviewed_chapter_artifacts.py,prepare_chapter_review.py,benchmark_whisper_chunks.py,transcribe_priority_queue.py,termux_transcribe_local.sh,termux_download_first.sh,and required production modules"
echo "PYTHONPATH_REQUIRED=NO"
finish
