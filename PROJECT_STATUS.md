# POD2M4B Project Status

Updated: 2026-12-29

## Current repository and device release

- Feature integration commit: `9de8fb2f18987476a806543bbc42b082a371021d` (PR #116).
- PR #116 merged the user-verified *If Books Could Kill — Expecting Better* 14-chapter recovery index, regression coverage, recovery summary improvements, Android-portable tests, and a self-bootstrapping read-only coverage runner.
- PR #117 merged the local-only Whisper transcription runner and Termux clipboard wrapper as `7ce71bc861534b31479e3655a52b74217746f254`.
- PR #116's full Python regression matrix passed on Python 3.11, 3.12, 3.13, and 3.14. The Sam Tallent RSS, mirrored-description, and combined Sam/Nate read-only acceptance jobs passed.
- Last user-reported installed release: `2fc23e4d7b4da9d60443e61d4ace68e797b51897` (2026-12-28). The merged `9de8fb2` release is not yet confirmed installed on the device.
- The staged Termux installer remains the supported install path. It creates a versioned release, verifies imports and CLI startup, backs up the launcher, and does not touch media.

## Recently completed

- **Publisher notes preservation:** timestamped show notes remain intact while chapter timestamps are extracted.
- **Publisher transcript parsers:** standard-library-only support for SRT, WebVTT, Podcasting 2.0 JSON, HTML, and timestamp-prefixed text.
- **Transcript chapter candidates:** read-only, review-required candidates; no automatic title/boundary approval and no padding to hit a target count.
- **Local Whisper runner:** uses an already-installed `whisper.cpp` executable/model; saves complete SRT/TXT, parsed JSON, audio/transcript hashes, manifest, and logs under the project cache. It never downloads a model, writes media, or creates chapters. Alignment remains `UNVERIFIED`.
- **Recovery overrides:** exact show/title matching, at least four chronological chapters, local-duration bounds, and separate `.chapters-recovered.m4b` output when an existing M4B is unverified.
- **Expecting Better:** 14 user-confirmed chapter starts and exact titles are now in `chapter_recovery_overrides.json`; the titles retain the required `*` generated marker. The override is ready for the next production build when the source audio is present. No media was changed by the repository work.
- **Ranked chapter recovery:** public source evidence is the primary rank; configured listening priority breaks ties. Summaries now distinguish newly queued episodes from prior-report reuse and show terminal-state/source-registry totals.
- **Read-only whole-library coverage:** the Termux runner can bootstrap a shallow current-`main` checkout in the private project cache, stops on failed audit/classification, and copies the actionable report to the clipboard.
- **Termux test portability:** tests now account for Android's device-timezone fallback when Python tzdata is unavailable, and optional `yt-dlp` no longer changes configured-source test expectations.

## Latest device evidence

- The latest corrected source scan reported **267 episodes and zero orphan candidates**. This is the last device inventory evidence available here; it has not been rerun against merged commit `9de8fb2`.
- Cinephobe source `GLSS3527563792_882008.mp3` was reported as 7,342.340756 seconds (2:02:22).
- The local Whisper.cpp executable and `ggml-base.en.bin` model were found. Model initialization reported GPU and flash attention enabled. The supplied output did **not** establish that transcription completed or that a full transcript was saved.
- Do not treat transcript timing or duration alone as proof of transcript/audio alignment. Transcript-derived chapter candidates remain review-required.

## Remaining milestones and current boundaries

1. **Install merged main on Termux.** Then run the read-only whole-library coverage inventory from the installed release. Do not convert as part of this acceptance step.
2. **Run local transcription.** After installing PR #117, run `termux_transcribe_local.sh` on the Cinephobe source. Preserve the full SRT/TXT and manifest under the project cache. Check transcript coverage and exact source identity; keep alignment `UNVERIFIED` until human review.
3. **Human chapter review.** For episodes without publisher timestamps, create 4–10 meaningful chapters; for episodes around an hour or longer, aim for at least 10 when justified. Do not pad or invent boundaries. Mark generated titles with `*`.
4. **Existing-output identity reconciliation.** Match existing M4Bs to source episodes using exact identifiers where available, show/title, and duration. Do not overwrite or delete existing outputs.
5. **Public source discovery.** Exercise candidate RSS/official-page sources against held episodes; only exact, independently verified show/episode matches may become trusted evidence.
6. **Performance benchmark.** The prior attempt that produced zero conversions is not a valid benchmark. Run isolated 15/45/90-minute measurements only after confirming no active conversion lock and fixing output detection/exit-code accounting.
7. **Conversion feedback.** PR #57's FFmpeg progress/stall reporter remains unintegrated; port only after review and runtime tests on current `main`.

## Not yet production-integrated

- Listening priority influences ranked read-only chapter recovery, but it does not replace the production converter's verified-publication-date-first ordering.
- Transcript chapter candidate generation does not automatically create sidecars or M4Bs. Alignment must be explicitly verified and a human must review boundaries/titles.
- The separate PR #96 phone-recovery tools are still under review. In particular, no automatic transcript-to-M4B path should bypass the editorial chapter review gate.
- PR #56's GitHub-side feed discovery remains unexercised against the held-show batch; candidate feeds are not trusted merely because a directory lists them.

## Safe Termux install

After authenticating `gh` in Termux, the supported installer command is:

```sh
gh api 'repos/jaykidd13/pod2m4b/contents/termux_install.sh?ref=main' --jq .content | base64 -d | bash
```

Then run the non-destructive production preview:

```sh
pod2m4b --dry-run
```

For the full read-only chapter coverage inventory:

```sh
RELEASE="$(ls -1dt "$HOME/.local/share/pod2m4b/releases"/main-* 2>/dev/null | head -n 1)"
bash "$RELEASE/termux_batch_chapter_coverage.sh"
```

This selects the newest timestamped `main-*` release directory created by the installer.

## Safety invariants

- Source MP3s remain read-only.
- Existing M4Bs and companion TXT files are never overwritten.
- Recovery of an unverified existing M4B writes a separate `.chapters-recovered.m4b`; the original remains intact.
- No automatic source deletion, output deletion, or destructive cleanup.
- No paid APIs, subscriptions, trials, cloud transcription, or automatic model downloads.
- No invented publication dates or chapter boundaries.
- Keep reports, transcripts, caches, logs, and backups under `$HOME/.cache/pod2m4b` or the documented release/backup directories; do not use `/tmp`.
