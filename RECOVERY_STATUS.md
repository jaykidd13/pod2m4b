# POD2M4B Recovery Status

Updated: 2026-12-24

## Verified release and code state
- Repository: https://github.com/jaykidd13/pod2m4b
- Current main at recovery update: `017eddad4fbfe636ecbab66199f9edc4a284024a`.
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
- A fast Termux runner and an exact seven-chapter Ringer regression test are being added in branch `fix/fast-notes-smoke-20261224`; merge only after CI passes.
- The focused runner is read-only: no source audio scan, media writes, downloads, FFmpeg, or conversion.

## Open work and guarded PRs
- #63: read-only batch chapter coverage scanner; open draft and reported merge conflicts. Review/rebase before considering merge.
- #57: live FFmpeg progress/stall warnings; open draft against older release branch. Keep separate until rebased and tested.
- #56: GitHub-side feed discovery; open, not yet exercised against the held-show batch. Do not add unverified feeds to production catalog.
- #51: six-episode test cap; open against older release branch and not present on main. Reconcile against current CLI/Termux wrapper before porting.
- Issue #62 acceptance remains a separate end-to-end coverage milestone; the Ringer regression does not establish full-library completion.

## Safety invariants
- Source audio is read-only.
- Never overwrite an existing M4B or companion TXT.
- Never delete an original source audio file.
- Never remove a live or unverified lock.
- No paid APIs, subscriptions, trials, or purchases.
- Keep all test and temporary work under the project cache; never use `/tmp`.

## Next milestone
Merge the focused fast-notes regression runner after CI passes, then reconcile the six-episode cap and other useful open PRs against current main without importing stale branch state wholesale.
