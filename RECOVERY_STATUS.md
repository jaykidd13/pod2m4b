# POD2M4B Recovery Status

Updated: 2026-12-24

## Verified milestone
- PR #77 "Preserve timestamped show notes while creating chapters" merged.
- Merge commit: 20100870d7611173b8e5221044427b4384ffe6b1.
- PR head: 6900b1aebde1a4d81c5a4e15ac408d5d981db5e0.
- CI run #873: 6/6 jobs completed successfully.
- Python regression matrix: 3.11, 3.12, 3.13, 3.14 all passed.
- Additional read-only Sam Tallent RSS/mirror discovery and combined Sam/Nate chapter validation passed.
- Change preserves sanitized original publisher notes while extracting timestamp chapters from the same text. Regression assertions cover timestamp-only, mixed notes, RSS companion TXT, and HTML timestamp parsing.
- Main contains the merged implementation (pod2m4b blob e6332d3d281def36139db1f791ad0aa27da3ed52).

## Not yet verified
- Android/Termux installation of the merged main commit.
- End-to-end conversion on the device with embedded timestamped description and companion TXT.
- Recovery and corrected separate audiobook for The Ringer Fantasy Football Show episode "Devito Outduels Mahomes…", expected source filename GLT1243407156_881943.mp3. Filename/title identity, original publisher notes, seven timestamp/title pairs, duration, output decode, and before/after inventory all require device evidence.
- Public publisher/independent listing found a likely matching December 23 episode with seven timestamp pairs: 00:00 Intro; 02:00 MNF Recap; 08:52 Most Underrated Players of the Week; 32:22 Power Ranking the Best and Worst Waddle Model Players; 1:20:11 Fantasy Court; 1:23:58 Stupid Court; 2:01:37 Thank you, Lorne! Approximate runtime 2:05. This is a candidate only until the device source metadata and publication date confirm it is the exact target.
- Existing audiobook inventory discrepancy: 93 chapters/eight M4Bs versus 84 chapters/seven named shows remains unreconciled.
- Genuine 15/45/90-minute conversion benchmark remains outstanding; previous attempt was invalid due to lock ownership.
- No GitHub release is currently published.

## Safety
- No production device files were accessed or modified in this session.
- No existing M4B was overwritten or deleted.
- No conversion benchmark was claimed.
- Do not install from an unverified artifact or replace production files without a backup and verification.

## Next actions
1. On device, inspect current process/lock, installation, source metadata, output inventory, target MP3 metadata, existing M4B and notes/cache/log evidence (read-only).
2. Install exact merged main commit using the project's supported safe installer after validating its source and release/install path.
3. Re-run timestamp-preservation regression against a real isolated conversion.
4. Recover exact Ringer Fantasy Football episode notes from cache, publisher RSS/page, then free mirrors; verify all seven timestamp/title pairs against actual duration.
5. Create a separate corrected audiobook and validate full decode, chapters, embedded notes, companion TXT, and unchanged originals.
6. Reconcile inventory, then run three isolated genuine benchmarks only after proving no active lock.
