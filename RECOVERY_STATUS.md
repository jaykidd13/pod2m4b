# POD2M4B Recovery Status

Updated: 2026-12-24

## Verified milestones
- PR #77 "Preserve timestamped show notes while creating chapters" is merged.
- Merge commit: 20100870d7611173b8e5221044427b4384ffe6b1.
- PR head: 6900b1aebde1a4d81c5a4e15ac408d5d981db5e0.
- CI run #873 completed successfully (6/6 jobs).
- The merged implementation extracts chapter markers while retaining the same sanitized publisher text for readable notes.
- Device inspection on 2026-12-24 confirms the target source exists at `The Ringer Fantasy Football Show/GLT1243407156_881943.mp3`.
- Embedded MP3 title confirms the episode is "Devito Outduels Mahomes, Power Ranking the Fantasy Pops and Flops of 2026, Stupid Court, Miss Piggy Personhood Revisited, and Christmas Songs We Irrationally Hate".
- The original publisher HTML is still present in the source MP3 `lyrics-eng` metadata. It includes descriptive opening, publisher sections/links, hosts/producers, and all seven timestamp/title pairs:
  - 00:00 Intro
  - 02:00 MNF Recap: Patriots 23, Chiefs 20
  - 08:52 Most Underrated Players of the Week
  - 32:22 Power Ranking the Best and Worst Waddle Model Players
  - 01:20:11 Fantasy Court
  - 01:23:58 Stupid Court
  - 02:01:37 Thank you, Lorne!
- Source duration is 7722.553 seconds (2:08:42.553); all seven timestamps are within duration.
- Device inspection reports no active processes. A lock directory exists; its ownership/content has not yet been verified.
- Device inspection reports launcher currently points to release directory `main-20261224-091309`. This timestamp predates the PR merge; the installed release's embedded commit has not yet been verified.
- Source audio and existing outputs were not modified by the read-only inspection.

## Outstanding verification
- Verify the installed release commit and safely install the exact merged main commit if needed.
- Verify lock contents/ownership; never remove a live or unverified lock.
- Capture a before-inventory of all M4Bs, sizes, mtimes, embedded chapters, and corresponding companion TXT files; reconcile 93 chapters/eight M4Bs against 84 chapters/seven named shows.
- Run an isolated real conversion of the exact Ringer source to a new, collision-free output; verify all seven chapters, complete embedded publisher notes, complete companion TXT, audio streams/codec/bitrate/sample rate/channels, and full decode.
- Confirm source and all pre-existing outputs remain unchanged.
- Complete three genuine isolated 15/45/90-minute conversions with verified outputs and machine-readable timing results.

## Safety
- No production audio or existing M4B has been modified in this recovery.
- Do not overwrite or delete source audio, existing M4Bs, or existing TXT files.
- Do not remove the existing lock unless its stale ownership is conclusively established.
- No conversion benchmark has been claimed.

## Next action
Inspect the release's embedded Git commit, lock PID/content, existing output inventory, and exact target's current output-name derivation. Then perform the corrected isolated conversion using the merged code and a new output path, after confirming no conflicting active conversion.
