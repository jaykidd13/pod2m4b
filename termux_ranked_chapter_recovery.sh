#!/data/data/com.termux/files/usr/bin/bash
set +e

STAMP="$(date +%Y%m%d-%H%M%S)"
CACHE="$HOME/.cache/pod2m4b"
WORK="$CACHE/ranked-recovery-$STAMP"
REPO_DIR="$WORK/repo"
LOG="$CACHE/ranked-chapter-recovery-$STAMP.log"
REPORT="$CACHE/ranked-chapter-recovery-$STAMP.json"
OUTPUT="$CACHE/ranked-chapter-recovery-$STAMP.complete.txt"
DISCOVERY_CACHE="${POD2M4B_DISCOVERY_CACHE:-$CACHE/chapter-discovery-cache.jsonl}"
BRANCH="feat/ranked-read-only-recovery-pipeline-20261225"
REPO_URL="https://github.com/jaykidd13/pod2m4b.git"

mkdir -p "$CACHE" "$WORK"
if [ "$?" -ne 0 ]; then
  echo "ERROR=Unable to create project cache work directory"
  exit 2
fi

latest_file() {
  pattern="$1"
  ls -t "$CACHE"/$pattern 2>/dev/null | head -n 1
}

COVERAGE="${POD2M4B_COVERAGE:-$(latest_file 'batch-chapter-coverage-*.json')}"
CANDIDATES="${POD2M4B_RSS_CANDIDATES:-$(latest_file 'rss-candidates-*.json')}"
RSS_PREVIEW="${POD2M4B_RSS_PREVIEW:-$(latest_file 'rss-exact-preview-*.json')}"
RSS_REVIEW="${POD2M4B_RSS_REVIEW:-$(latest_file 'rss-notes-content-review-*.json')}"

{
  echo "============================================================"
  echo "POD2M4B — RANKED READ-ONLY CHAPTER RECOVERY"
  echo "============================================================"
  echo "BRANCH=$BRANCH"
  echo "WORK=$WORK"
  echo "COVERAGE=$COVERAGE"
  echo "CANDIDATES=$CANDIDATES"
  echo "RSS_PREVIEW=$RSS_PREVIEW"
  echo "RSS_REVIEW=$RSS_REVIEW"
  echo "DISCOVERY_CACHE=$DISCOVERY_CACHE"
  echo "REPORT=$REPORT"
  echo "MEDIA_WRITE_POLICY=FORBIDDEN"
  echo "SIDECAR_WRITE_POLICY=FORBIDDEN"
  echo "CACHE_WRITE_POLICY=FORBIDDEN"
  echo
} | tee "$LOG"

fail() {
  code="$1"
  message="$2"
  echo "ERROR=$message" | tee -a "$LOG"
  echo "COMMAND_EXIT_CODE=$code" | tee -a "$LOG"
  {
    cat "$LOG"
    echo "CLIPBOARD_STATUS=PENDING"
  } > "$OUTPUT"
  CLIPBOARD_STATUS=UNAVAILABLE
  if command -v termux-clipboard-set >/dev/null 2>&1; then
    if termux-clipboard-set < "$OUTPUT"; then CLIPBOARD_STATUS=COPIED; else CLIPBOARD_STATUS=FAILED; fi
  fi
  sed "s/CLIPBOARD_STATUS=PENDING/CLIPBOARD_STATUS=$CLIPBOARD_STATUS/" "$OUTPUT" > "$OUTPUT.final"
  mv "$OUTPUT.final" "$OUTPUT"
  if [ "$CLIPBOARD_STATUS" = COPIED ]; then termux-clipboard-set < "$OUTPUT" >/dev/null 2>&1 || true; fi
  echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS" | tee -a "$LOG"
  exit "$code"
}

[ -s "$COVERAGE" ] || fail 2 "Coverage JSON not found; run the read-only coverage inventory first"
[ -s "$CANDIDATES" ] || fail 2 "RSS candidate JSON not found"
[ -s "$RSS_PREVIEW" ] || fail 2 "Exact RSS preview JSON not found"
[ -s "$RSS_REVIEW" ] || fail 2 "RSS content review JSON not found"

git clone --quiet --depth 1 --branch "$BRANCH" "$REPO_URL" "$REPO_DIR" >>"$LOG" 2>&1
GIT_RC=$?
[ "$GIT_RC" -eq 0 ] || fail "$GIT_RC" "Unable to fetch isolated recovery pipeline branch"

cd "$REPO_DIR" || fail 2 "Unable to enter isolated recovery checkout"

python chapter_recovery_pipeline.py "$COVERAGE" \
  --candidates "$CANDIDATES" \
  --rss-preview "$RSS_PREVIEW" \
  --rss-review "$RSS_REVIEW" \
  --cache "$DISCOVERY_CACHE" \
  --report "$REPORT" \
  --limit "${POD2M4B_RECOVERY_LIMIT:-50}" \
  --timeout "${POD2M4B_RECOVERY_TIMEOUT:-45}" 2>&1 | tee -a "$LOG"
PIPE_RC=${PIPESTATUS[0]}
echo "PIPELINE_EXIT_CODE=$PIPE_RC" | tee -a "$LOG"
echo "MEDIA_MODIFIED=NO" | tee -a "$LOG"
echo "SIDECARS_WRITTEN=NO" | tee -a "$LOG"
echo "PODCAST_MEDIA_DOWNLOADED=NO" | tee -a "$LOG"
echo "DISCOVERY_CACHE_WRITTEN=NO" | tee -a "$LOG"
echo "REPORT_WRITTEN=YES" | tee -a "$LOG"

{
  cat "$LOG"
  echo
  echo "COMMAND_EXIT_CODE=$PIPE_RC"
  echo "CLIPBOARD_STATUS=PENDING"
} > "$OUTPUT"

CLIPBOARD_STATUS=UNAVAILABLE
if command -v termux-clipboard-set >/dev/null 2>&1; then
  if termux-clipboard-set < "$OUTPUT"; then CLIPBOARD_STATUS=COPIED; else CLIPBOARD_STATUS=FAILED; fi
fi
sed "s/CLIPBOARD_STATUS=PENDING/CLIPBOARD_STATUS=$CLIPBOARD_STATUS/" "$OUTPUT" > "$OUTPUT.final"
mv "$OUTPUT.final" "$OUTPUT"
if [ "$CLIPBOARD_STATUS" = COPIED ]; then termux-clipboard-set < "$OUTPUT" >/dev/null 2>&1 || true; fi
echo "CLIPBOARD_STATUS=$CLIPBOARD_STATUS" | tee -a "$LOG"
echo "COMMAND_EXIT_CODE=$PIPE_RC" | tee -a "$LOG"
echo "COMPLETE_OUTPUT=$OUTPUT" | tee -a "$LOG"
echo "REPORT=$REPORT" | tee -a "$LOG"
exit "$PIPE_RC"
