# POD2M4B Recovery Status

Updated: 2026-12-24

## Verified repository and CI state
- Repository: https://github.com/jaykidd13/pod2m4b
- Current main commit: `a2459ccf7debcee052447ba466848797899f3056`.
- PR #77 merged: timestamped publisher notes are preserved while chapter timestamps are extracted; merge commit `20100870d7611173b8e5221044427b4384ffe6b1`; required CI passed 6/6.
- PR #78 merged: focused seven-chapter Ringer regression test and staged read-only Termux notes-first runner; merge commit `a2459ccf7debcee052447ba466848797899f3056`.
- Post-merge Python regression runs #889 and #890 both completed successfully. Run #890 includes Python 3.11, 3.12, 3.13, and 3.14 plus read-only Sam/Nate discovery validations.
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

## Device installation
- Last verified installed release: `main-20261224-100356`, commit `cfb4699761f3b30fa8da76870ce01847e6f9f7bb`.
- This device installation predates PR #78. The new fast regression runner is in GitHub main but has not yet been confirmed run on the device.
- Do not equate GitHub main being updated with the Termux installation being updated.

## Current next work
1. Run `termux_fast_notes_tests.sh` on the device from a clean checkout of current main. This is read-only and should be the quick local regression gate.
2. Complete Issue #62's real-device read-only Sam/Nate coverage and discovery acceptance. The script `termux_issue62_acceptance.sh` exists; it fingerprints both MP3s and M4Bs before/after and must prove no media, sidecar, or discovery-cache writes. It expects the exact We Might Be Drunk source/output files to exist.
3. Reconcile PR #51's six-episode default against current main. Current main still uses a 100-episode default in `_pod2m4b_select_publication_queue` and the primary Termux wrapper. PR #51 proposes default 6 plus configurable `--limit`, but it must not be merged blindly: add regression tests for the six-item default, explicit overrides, newest-first selection, deferred count, and CLI validation; verify the primary wrapper uses the intended release source and passes the option correctly.
4. Treat PR #63 as potentially superseded: its coverage scanner files are also included in merged PR #64. Compare exact contents before doing duplicate work; keep the stale draft guarded unless it has unique changes.
5. Exercise PR #56's GitHub-side feed discovery against actual held-show cases before adopting any candidate feeds. Candidate feeds must remain unverified until exact episode identity is proven.
6. Review PR #57's FFmpeg progress/stall warnings separately; do not mix it into timestamp or queue-limit changes.
7. Complete genuine isolated 15/45/90-minute conversion benchmarks only after verifying no active conversion lock exists. The earlier attempt produced zero conversions and is not a valid benchmark.

## Known constraints and safety
- Downloaded audio files define the processing queue; OPML is not required.
- Verified publication dates determine newest-first priority; download timestamps do not.
- Never invent publication dates or silently promote unknown dates.
- For multipart work, preserve each source boundary and offset subsequent chapter timestamps by cumulative preceding source duration.
- Exhaust high-yield free public show-note sources before giving up, but avoid redundant low-yield retries.
- Source audio is read-only.
- Never overwrite an existing M4B or companion TXT.
- Never delete source audio or existing audiobooks automatically.
- Never interfere with a live or unverified conversion lock.
- Keep temporary work and logs under `$HOME/.cache/pod2m4b`; never use `/tmp`.
- No paid APIs, subscriptions, trials, or purchases.

## Next milestone
Complete the device-side fast regression gate and Issue #62 acceptance, then deliver the six-episode default as a focused, tested change against current main. Do not start performance benchmarking until the active-lock check and benchmark exit-code/output-detection fixes are verified.


## PR #79 — read-only batch chapter coverage inventory

- Adds validated embedded source chapter starts/titles to the existing read-only audit JSON.
- Keeps embedded source chapters separate from timestamped notes.
- Adds a read-only Termux runner to classify existing M4Bs, embedded source chapters, note timestamps, public-discovery candidates, review rows, and blocked sources.
- CI validation is required before merge; device inventory remains pending.
- Safety: no downloads, network discovery, sidecar creation, conversion, renaming, deletion, or media writes.
