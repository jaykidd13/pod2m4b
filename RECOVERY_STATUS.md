# POD2M4B Recovery Status

Updated: 2026-12-24

## Verified release and code state
- Repository: https://github.com/jaykidd13/pod2m4b
- Current main at recovery update: `a2459ccf7debcee052447ba466848797899f3056`.
- Timestamp-preservation fix merged in PR #77; merge commit: `20100870d7611173b8e5221044427b4384ffe6b1`.
- PR #77 CI passed 6/6 jobs.
- Current installed Termux release: `main-20261224-100356`, commit `cfb4699761f3b30fa8da76870ce01847e6f9f7bb`.
- GitHub Actions regression workflow passed on main commit `017eddad4fbfe636ecbab66199f9edc4a284024a` (run `51610784605`).

## Verified Ringer Fantasy Football rebuild
- Source: `The Ringer Fantasy Football Show/GLT1243407156_881943.mp3`.
- Source SHA256 before conversion: `411d12d972c0b5edf2f06bee4403a27edcdb6292b20d9289467cadc4295ac87e`.
- Source publication date: 2026-12-23; duration: 7722.553 seconds.
- Production batch path used; standalone `--single-source` path was not used.
- Result: one M4B, companion TXT, and source-identity record created.
- M4B validation: AAC audio, one audio stream, 7 chapters, full decode passed.
- Album metadata: `The Ringer Fantasy Football Show`.
- Companion TXT: 2348 bytes.
- M4B: 124,837,890 bytes.
- All seven publisher chapter markers verified:
  - 00:00 Intro
  - 02:00 MNF Recap: Patriots 23, Chiefs 20
  - 08:52 Most Underrated Players of the Week
  - 32:22 Power Ranking the Best and Worst Waddle Model Players
  - 01:20:11 Fantasy Court
  - 01:23:58 Stupid Court
  - 02:01:37 Thank you, Lorne!
- Source audio unchanged; no existing M4B overwrite.
- Conversion and verification exit codes: 0.
- Device report: `$HOME/.cache/pod2m4b/ringer-rebuild-20261224-100728.log`.

## Testing policy
- Keep production encoding at the verified production setting; do not lower the quality of the user's audiobook library to make tests faster.
- Use short synthetic fixtures and focused metadata/chapter unit tests for rapid iteration.
- Full-length decode and production validation remain required for release acceptance.
- PR #78 merged as `a2459ccf7debcee052447ba466848797899f3056`; CI passed 7/7 jobs. Device staged runner passed 31 notes tests and 13 timestamp tests (including the exact seven-chapter Ringer regression), with no media writes.
- The focused runner is read-only: no source audio scan, media writes, downloads, FFmpeg, or conversion.

## Open work and guarded PRs
- #63: original scanner PR is stale/conflicting; replacement is being reconciled against current main with embedded-source-chapter evidence and a read-only Termux inventory runner.
- #57: live FFmpeg progress/stall warnings; open draft against older release branch. Keep separate until rebased and tested.
- #56: GitHub-side feed discovery; open, not yet exercised against the held-show batch. Do not add unverified feeds to production catalog.
- #51: six-episode test cap remains stale on an older release branch; do not import until its effect on normal production defaults is explicitly reconciled.
- Issue #62 acceptance remains a separate end-to-end coverage milestone; the Ringer regression does not establish full-library completion.

## Safety invariants
- Source audio is read-only.
- Never overwrite an existing M4B or companion TXT.
- Never delete an original source audio file.
- Never remove a live or unverified lock.
- No paid APIs, subscriptions, trials, or purchases.
- Keep all test and temporary work under the project cache; never use `/tmp`.

## Next milestone
Complete a read-only whole-library chapter-coverage inventory using current-main code, then use its NEEDS_PUBLIC_DISCOVERY rows to prioritize verified free public-source recovery. No production conversion until coverage evidence is reviewed.
