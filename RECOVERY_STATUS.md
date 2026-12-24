# POD2M4B Recovery Status

Updated: 2026-12-24

## Verified milestones
- PR #77 "Preserve timestamped show notes while creating chapters" is merged.
- Merge commit: 20100870d7611173b8e5221044427b4384ffe6b1.
- PR head: 6900b1aebde1a4d81c5a4e15ac408d5d981db5e0.
- CI run #873 completed successfully (6/6 jobs).
- The merged implementation extracts chapter markers while retaining the same sanitized publisher text for readable notes.
- Device inspection confirms the target source exists at `The Ringer Fantasy Football Show/GLT1243407156_881943.mp3`.
- The source MP3 retains the original publisher HTML in `lyrics-eng`, including all seven verified timestamp/title pairs and descriptive text.
- Source duration: 7722.553 seconds; all seven timestamps are within duration.
- The installed launcher points to release `main-20261224-091309`, commit `3b4c7cdeea3fb7c5c4a0b2bc1f33c9836ebfd242`. This is not the merged PR #77 commit and must not be used for the corrected conversion.
- Latest device inspection confirms the POD2M4B lock directory is absent.
- A recursive inventory of the configured output directory `/sdcard/Download/AUDIOS` returned zero M4Bs and zero companion TXT files. This conflicts with earlier reported inventories and remains unresolved; do not infer that no M4Bs exist elsewhere.
- Prior benchmark attempt produced zero successful conversions because its only attempt was rejected by a live lock (PID 12981). Its elapsed time is invalid and is not a benchmark result.
- No source audio or existing audiobook output was modified by these inspections.

## Target episode
Source: `The Ringer Fantasy Football Show/GLT1243407156_881943.mp3`
Title: Devito Outduels Mahomes, Power Ranking the Fantasy Pops and Flops of 2026, Stupid Court, Miss Piggy Personhood Revisited, and Christmas Songs We Irrationally Hate
Verified duration: 7722.553 seconds
Verified chapters:
- 00:00 Intro
- 02:00 MNF Recap: Patriots 23, Chiefs 20
- 08:52 Most Underrated Players of the Week
- 32:22 Power Ranking the Best and Worst Waddle Model Players
- 01:20:11 Fantasy Court
- 01:23:58 Stupid Court
- 02:01:37 Thank you, Lorne!

## Outstanding
1. Install the current verified `main` snapshot, then confirm its embedded Git commit includes merge commit 20100870d7611173b8e5221044427b4384ffe6b1 and that the installed code contains the notes-preservation fix.
2. Establish the real output inventory and reconcile earlier 93 chapters/eight M4Bs versus 84 chapters/seven named shows.
3. Run one isolated corrected Ringer conversion to a collision-free new filename; validate all seven chapters, complete embedded publisher notes and companion TXT, AAC codec/128 kbps/44.1 kHz/stereo, duration, and full decode.
4. Confirm source and all pre-existing outputs remain unchanged.
5. Complete three genuine isolated 15/45/90-minute benchmark conversions and record actual elapsed times and validated output sizes.

## Safety
- Source downloads are read-only; never overwrite or delete source audio, existing M4Bs, or existing TXT files.
- Never remove a live or unverified lock.
- No conversion benchmark has yet passed.
- Use free sources and existing tools only; no subscriptions, trials, paid APIs, or purchases.

## Next action
Run the repository's safe staged Termux installer from current `main`; it backs up the existing launcher and does not scan or modify media. Verify the installed commit before conversion.
