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
- User clarified that they intentionally deleted the previous audiobook inventory under `/sdcard/Download/AUDIOS` because those outputs lacked show notes. The zero-file inventory is therefore expected; treat those outputs as intentionally removed, not unexplained loss.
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
1. Device installer completed successfully at 2026-12-24 10:03:56; installed commit is `cfb4699761f3b30fa8da76870ce01847e6f9f7bb`. The installed source contains the PR #77 timestamp-preservation implementation.
2. The standalone `--single-source` conversion path has a hardcoded `album=Cinephobe` and does not create the production companion TXT or source-identity record. Do not use it for the Ringer recovery without correcting that path.
3. Use the production exact-episode batch path (`--show` plus `--episode-source`) because it creates the show-folder M4B, companion TXT, and identity record; first dry-run it to establish verified publication-date eligibility and the exact output name.
4. Run the isolated corrected Ringer conversion only after the dry-run confirms it will process the exact source and its output/sidecar names are collision-free. Validate all seven chapters, complete embedded publisher notes and companion TXT, AAC codec/128 kbps/44.1 kHz/stereo, duration, and full decode.
5. Confirm source remains unchanged; the previous outputs were intentionally deleted by the user.
6. Complete three genuine isolated 15/45/90-minute benchmark conversions and record actual elapsed times and validated output sizes.

## Safety
- Source downloads are read-only; never overwrite or delete source audio, existing M4Bs, or existing TXT files.
- Never remove a live or unverified lock.
- No conversion benchmark has yet passed.
- Use free sources and existing tools only; no subscriptions, trials, paid APIs, or purchases.

## Next action
Run a read-only exact-source dry-run through the production batch path. The installer has already verified current `main`; never use the standalone path until its metadata/TXT limitations are fixed.
