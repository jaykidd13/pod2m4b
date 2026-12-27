# POD2M4B Project Status

Updated: 2026-12-27
Current main: `bbc398386df316b2be85a36a86e9e2f12bb857b3`
Last user-installed release reported: `main-20261227-150258`, commit
`c8fc54e1b281eaafb3866d965a48820afcaccc16`.

## Current release state

- The production converter and safe staged Termux installer are available on `main`.
- PR #97 merged the Innioasis Y2 cover-art compatibility fix. User-confirmed Test C (stream-copy audio, resized JPEG cover, retained metadata/chapters) played perfectly.
- PR #98 merged: standard-library-only Podlove Simple Chapters parser.
- PR #99 merged: standard-library-only publisher transcript parser for SRT, WebVTT, Podcasting 2.0 JSON, HTML, and timestamp-prefixed plain text.
- PR #99 regression suite passed on Python 3.11, 3.12, 3.13, and 3.14, plus the existing read-only discovery jobs.
- The Termux installer now verifies both publisher parser modules during staging and smoke tests. A GitHub merge is not a device install; run the installer below.
- Parser support is a foundation only. Publisher transcript-to-chapter segmentation and publisher-only batch integration are not yet enabled in the production runner. No automatic chapter timestamps are fabricated.

## Verified device inventory — 2026-12-27

Latest source audit:
- Episodes scanned: 261
- READY: 3
- NEEDS_REVIEW: 113
- NO_SHOW_NOTES: 145
- INVALID_SOURCE: 0

Latest chapter coverage:
- NEEDS_PUBLIC_DISCOVERY: 255
- SOURCE_CHAPTERS_AVAILABLE: 6
- ALREADY_CHAPTERED: 0
- NEEDS_REVIEW: 0
- FAILED_OR_BLOCKED: 0
- Existing M4B files inspected: 18
- M4B probe errors: 0

The coverage scanner matches an existing M4B to a source episode only by exact show, exact title, and duration within tolerance. The 18 successfully probed M4Bs were not necessarily matched to their source episodes; therefore `ALREADY_CHAPTERED=0` is not proof that the existing M4Bs have no chapters. Fix identity matching before treating those outputs as missing or rebuilding them.

## Publisher transcript cache — no redownload needed

Eleven publisher transcript files already exist in the device cache: eight timed SRT files and three HTML transcripts. All 11 feed transcript references returned successful downloads previously. Current local filename/title matching yields nine candidates, one ambiguous match, and one unresolved match; these are candidates only, not verified alignments. No transcript/audio internal alignment has been approved. Ad insertion can cause timeline drift, so duration similarity alone is insufficient.

The existing Podcast Addict backup is a ZIP containing a valid, unencrypted SQLite database member:
`podcastAddict.db` (1,815,966,569 bytes uncompressed). The member has not yet been extracted and queried. The safe next step is extraction into the private project cache, followed by read-only SQLite queries for exact episode GUID, local filename, duration, transcript URL, and chapter URL. Never edit the backup or live Podcast Addict database.

## Priority and execution order

1. **Install current main safely.** The installer stages a versioned release, verifies imports, backs up the launcher, and does not touch media.
2. **Resolve existing-output identity.** Compare all 18 probed M4Bs with the 261 source episodes using exact Podcast Addict identifiers where available; do not overwrite or delete any existing M4B.
3. **Map the 11 cached transcripts.** Use the backup's episode identity/local filename fields; preserve ambiguous and unresolved cases for review.
4. **Run the new parsers read-only.** Parse cached publisher transcripts and scan verified RSS/Atom feeds for inline Podlove Simple Chapters. Keep external feed-level PSC links restricted to single-item feeds.
5. **Validate timeline alignment.** Check exact episode identity, cue coverage, first/last timestamps, duration, and internal transcript/audio alignment. Hold any likely ad-drift or partial transcript.
6. **Generate chapter candidates only after validation.** Aim for meaningful chapter counts based on actual topic transitions; do not pad. Mark generated chapter titles with `*`; keep publisher-supplied titles unmarked.
7. **Preview sidecars and conversion separately.** Preserve all source MP3s and existing M4Bs. No sidecar write or conversion occurs during parser scans.

## Listening priorities

The merged listening-priority data contains 26 show entries with cumulative listening-time weights and aliases. The planner exists on main, but runner integration remains a separate milestone; do not rebuild the priority dataset. Integrate it only after output identity and publisher-source evidence are reliable. Listening priority should order otherwise eligible work, not override safety holds, ambiguous identity, or missing publication evidence.

## Device installation

After authenticating `gh` in Termux:

```sh
gh api 'repos/jaykidd13/pod2m4b/contents/termux_install.sh?ref=main' --jq .content | base64 -d | bash
```

Then run the non-destructive production preview:

```sh
pod2m4b --dry-run
```

Both commands leave source audio and existing M4Bs unchanged. The dry-run is a preview only; it does not activate transcript-to-chapter generation.

## Safety invariants

- Source MP3s remain read-only.
- Existing M4Bs are never overwritten.
- No destructive cleanup without explicit approval and verified identity.
- No paid APIs, subscriptions, or cloud transcription.
- No chapter timestamps invented from untimed HTML/text transcripts.
- Preserve logs, reports, backups, and cache data under `$HOME/.cache/pod2m4b` or the documented backup/release directories.
