# POD2M4B Recovery Status

Updated: 2026-12-24

## Verified repository and CI state
- Repository: https://github.com/jaykidd13/pod2m4b
- Current main commit: `2b33c7ced29752290784b2fb3308030f13e3e432`.
- PR #77 merged: timestamped publisher notes are preserved while chapter timestamps are extracted; merge commit `20100870d7611173b8e5221044427b4384ffe6b1`; required CI passed 6/6.
- PR #78 merged: focused seven-chapter Ringer regression test and staged read-only Termux notes-first runner; merge commit `a2459ccf7debcee052447ba466848797899f3056`.
- PR #80 merged: six-episode default, configurable positive `--limit N`, current-main download-first runner, and corrected notes-preservation documentation; merge commit `2b33c7ced29752290784b2fb3308030f13e3e432`.
- PR #80 CI run #910 passed all seven jobs: Python 3.11, 3.12, 3.13, 3.14, Sam RSS discovery, Sam mirrored-description discovery, and combined Sam/Nate read-only chapter validation.
- Old PR #51 was closed as superseded by merged PR #80; its branch targeted a diverged release line.
- Focused runner: `termux_fast_notes_tests.sh`. It performs no media scan, download, FFmpeg operation, conversion, or media write.

## Verified Ringer Fantasy Football rebuild
- Source: `The Ringer Fantasy Football Show/GLT1243407156_881943.mp3`.
- Source SHA256 before conversion: `411d12d972c0b5edf2f06bee4403a27edcdb6292b20d9289467cadc4295ac87e`.
- Publication date: 2026-12-23; duration: 7722.553 seconds.
- Production batch path used; standalone `--single-source` path was not used.
- One corrected M4B, companion TXT, and source-identity record created.
- M4B: 124,837,890 bytes; AAC, one audio stream, seven chapters; full audio decode passed.
- Companion TXT: 2,348 bytes.
- All seven publisher chapter markers verified in the rebuilt output:
  - 00:00 Intro
  - 02:00 MNF Recap: Patriots 23, Chiefs 20
  - 08:52 Most Underrated Players of the Week
  - 32:22 Power Ranking the Best and Worst Waddle Model Players
  - 01:20:11 Fantasy Court
  - 01:23:58 Stupid Court
  - 02:01:37 Thank you, Lorne!
- Source audio unchanged; no existing M4B overwritten.
- Conversion and verification exit codes: 0.
- Device report: `$HOME/.cache/pod2m4b/ringer-rebuild-20261224-100728.log`.

## Current batch behavior on main
- Default conversion cap is six episodes globally, after complete candidate probing and verified publication-date resolution.
- The queue remains newest verified publication date first across all shows; download timestamps never determine priority.
- `--limit N` explicitly overrides the cap; e.g. `--limit 100` for a larger batch.
- The cap limits conversion work, not the full-library preflight needed to preserve correct global ordering.
- Primary Termux runner now clones current public `main` directly and does not require GitHub CLI authentication once fetched.

## Device installation
- Last verified installed release: `main-20261224-100356`, commit `cfb4699761f3b30fa8da76870ce01847e6f9f7bb`.
- This device installation predates PR #78 and PR #80. The new regression runner and six-episode default have not yet been confirmed on the device.
- Do not equate GitHub main being updated with the Termux installation being updated.

## Current next work
1. Update `termux_issue62_acceptance.sh` to clone current `main`, not the already-merged feature branch. Then run the read-only fast notes gate and Issue #62 acceptance on the device.
2. Issue #62 must prove Sam/Nate coverage and discovery behavior against the actual local files, while fingerprinting source MP3s and existing M4Bs before/after. It must not write media, sidecars, or discovery cache during acceptance.
3. Reconcile the existing audiobook inventory against current device files; the older 93-chapter/eight-M4B audit and the seven named-podcast/84-chapter list were not a complete matching inventory.
4. Treat PR #63 as potentially superseded: its coverage scanner files are also included in merged PR #64. Compare exact contents before doing duplicate work; keep the stale draft guarded unless it has unique changes.
5. Exercise PR #56's GitHub-side feed discovery against actual held-show cases before adopting any candidate feeds. Candidate feeds must remain unverified until exact episode identity is proven.
6. Review PR #57's FFmpeg progress/stall warnings separately; do not mix it into timestamp, device acceptance, or queue-limit changes.
7. Complete genuine isolated 15/45/90-minute conversion benchmarks only after verifying no active conversion lock exists and correcting the benchmark exit-code/output-detection defects. The earlier attempt produced zero conversions and is not a valid benchmark.

## Known constraints and safety
- Downloaded audio files define the processing queue; OPML is not required.
- Verified publication dates determine newest-first priority; download timestamps do not.
- Never invent publication dates or silently promote unknown dates.
- Exhaust high-yield free public show-note sources before giving up, but avoid redundant low-yield retries.
- For multipart work, preserve every source boundary and offset subsequent chapter timestamps by cumulative preceding source duration.
- Source audio is read-only.
- Never overwrite an existing M4B or companion TXT.
- Never delete source audio or existing audiobooks automatically.
- Never interfere with a live or unverified conversion lock.
- Keep temporary work and logs under `$HOME/.cache/pod2m4b`; never use `/tmp`.
- No paid APIs, subscriptions, trials, or purchases.

## Next milestone
Run `termux_batch_chapter_coverage.sh` on the device and review the complete read-only inventory. Use its `NEEDS_PUBLIC_DISCOVERY` rows to prioritize verified free public chapter recovery. Keep Issue #62 acceptance and performance benchmarking separate; do not convert until coverage evidence is reviewed.


## Read-only batch chapter coverage milestone

- Adds validated embedded source chapter starts/titles to the existing read-only audit JSON.
- Keeps embedded source chapters separate from timestamped notes.
- Adds a read-only Termux runner to classify existing M4Bs, embedded source chapters, note timestamps, public-discovery candidates, review rows, and blocked sources.
- PR #83 merged as `b88d6e4d49c5dceeb5463a2bff41d73c3f9ec387`; required CI run #51669674219 passed all seven jobs: Python 3.11–3.14 and the read-only Sam RSS, Sam mirrored-description, and combined Sam/Nate validations.
- Device inventory remains pending.
- Safety: no downloads, network discovery, sidecar creation, conversion, renaming, deletion, or media writes.
