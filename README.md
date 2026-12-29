# pod2m4b

A Termux/Android Python utility for building audiobook-style M4B files
from Podcast Addict downloads.

## Release status

The production queue uses the complete 26-show cumulative-listening
priority configuration in `listening_priority.json` and four readiness tiers:
recently downloaded priority shows with usable timestamps; other timestamped
episodes; priority shows needing chapter recovery; and all remaining recovery
work. Within priority-show groups, shows follow cumulative listening time and
episodes follow verified publication date newest-first. Download timestamps
are never substituted for publication dates.

Every new M4B requires a complete, contiguous, timestamped chapter artifact
bound to the exact source audio SHA-256. Chapter count alone cannot satisfy the
gate. Imported public chapter sidecars require an approved companion manifest
that binds show, episode, source path/hash, duration, sidecar hash, and chapter
timeline. Both single and batch conversion enforce the same gate.

Local Whisper transcription now uses deterministic five-minute FFmpeg chunks.
Each completed chunk has source/model/Whisper/FFmpeg identity and SHA-256-verified
SRT/TXT artifacts. The temporary PCM WAV is discarded after transcription to
avoid a large persistent cache. A restart reuses only complete, hash-verified
chunks and retranscribes only missing, incomplete, or corrupted chunks. A
per-source file lock prevents concurrent workers from racing on the same cache.
The original episode file remains read-only.

Transcript topic chapters are generated as review-only candidates. They remain
`UNVERIFIED` and cannot satisfy the production gate. Use
`prepare_chapter_review.py` to create a review template, listen to the source
audio at every boundary, and explicitly attest each boundary before approval.
The approved review artifact must match the exact source path/hash, transcript
JSON/hash, stable-transcription manifest, and duration. Generated chapter titles
retain the required trailing `*`.

Each batch selects no more than 10 episodes (default 6), previews the exact
selection, and requires interactive `CONVERT` confirmation before conversion.
The Termux executable may still be on an earlier release; run the safe installer
below to stage and verify the current main branch. A GitHub merge alone is not
a device install.

### Read-only chapter recovery preview

After producing an audit JSON and confirming the correct RSS feed URL for each
show, preview exact-match notes and validate timestamp markers against the
audited source duration. This writes JSON to stdout only; it does not modify
media, notes, or sidecars:

```sh
python rss_chapter_preview.py "$HOME/.cache/pod2m4b/audit.json" \
  --feed "Show One=https://example.com/show-one.xml" \
  --feed "Show Two=https://example.com/show-two.xml" \
  > "$HOME/.cache/pod2m4b/chapter-preview.json"
```

Review every `REVIEW_REQUIRED`, `UNMATCHED_OR_AMBIGUOUS`, and
`PREVIEW_ERROR` row. A validated preview is evidence for review, not
authorization to apply notes. The batch converter performs its own exact-title
feed scan and actual-duration timestamp validation before writing any M4B.


## Publisher-first chapter and public transcript recovery

The production source order is deliberately cost-ordered:

1. Timestamped chapters already embedded in the local audio or notes.
2. Exact publisher RSS show notes and structured Podcasting 2.0 / Podlove chapters.
3. Official publisher episode pages and timestamped publisher descriptions.
4. Exact mapped official YouTube descriptions and chaptered videos.
5. Public transcript indexes, only after publisher chapter sources have been checked.
6. Local Whisper or another local transcription engine, only after public-source exhaustion is recorded.

The public transcript adapter uses the documented, no-key, read-only
PodcastTranscript.ai library endpoints. It does not submit audio, invoke paid
transcription, consume credits, or scrape transcript HTML. Search results are
matched by exact episode title and show identity; when the index omits a show
name, the result's audio URL must match the exact publisher RSS enclosure.
Available duration is checked against the local recording.

If the index mirrors timestamped publisher notes, those notes are reused
directly before the full transcript is downloaded. Trailing parenthesized
timestamps are supported; narrative summaries containing several timestamps
are ignored in favor of the clean chapter list. The mirrored source URL and
provenance are retained. If no usable timestamped notes exist, the full public
transcript is parsed by the existing `podcast_transcripts.py` parser and
remains review-only. A transcript segment extending beyond the exact local
audio duration is rejected.

Discovery evidence is cached in the existing append-only JSONL cache:
positive chapter/transcript results expire after 30 days; complete negative
searches expire after 7 days; transient source errors are not cached. Expired
negative searches are retried automatically. A missing transcript never
authorizes Whisper by itself.

## Resumable transcription and human chapter review

The local transcription cache lives under
`~/.cache/pod2m4b/transcripts/chunk-cache`. Each chunk is five minutes by
default; its cache identity includes the source audio SHA-256, Whisper model and
executable hashes, FFmpeg hash, language, thread count, and chunk boundaries.
Only compact transcript outputs and their manifests remain in the completed
cache. A partial chunk is never marked complete.

After a transcript queue run, locate the episode's
`chapter_candidates.json` in its transcript run directory. Generate a review
template:

```sh
python prepare_chapter_review.py "/path/to/chapter_candidates.json"
```

Edit the adjacent `chapter_review.json`:
- Set `reviewer` and timezone-aware ISO-8601 `reviewed_at`.
- Listen to the original MP3 at every listed boundary.
- Confirm both `audio_confirmed` and `transcript_confirmed` for every boundary.
- Add a meaningful `reviewer_note` for each boundary.
- Correct chapter starts/titles as needed, retaining the trailing `*`.
- Set `status` to `APPROVED` only after completing the checks.

The review artifact requires 4–10 chapters, begins at zero, and enforces a
minimum two-minute gap between boundaries. It is not cryptographically signed:
the reviewer fields are a human attestation, not proof that a listener actually
performed the review.

After approval, copy the JSON to
`~/.cache/pod2m4b/reviewed-chapters/<source_audio_sha256>.json`. The converter
checks this exact filename automatically; an alternate directory can be
provided with `--reviewed-chapters-dir`. A missing, unapproved, mismatched, or
tampered review artifact leaves the episode blocked. Publisher timestamps and
approved public sidecars remain preferred when available.

For a controlled transcription performance comparison on one episode, run:

```sh
python benchmark_whisper_chunks.py "/path/to/episode.mp3" \
  --duration-seconds 3600 --threads 4
```

This compares direct Whisper with cold chunked transcription and a warm cache
resume, records real-time factors and transcript similarity, and verifies that
the source hash did not change. It performs no M4B conversion. The baseline and
chunk cache consume CPU and disk, so run it on one representative episode
rather than the whole library.

## Legacy M4B replacement and crash recovery

An existing M4B is successful only when its source identity, chapter artifact,
metadata, stream structure, duration, and full decode all validate. A playable
legacy file without a valid chapter artifact is incomplete. Valid M4Bs are
preserved. Invalid legacy M4Bs are backed up and replaced only after a new
source-bound artifact and replacement M4B pass validation. Publication uses a
durable transaction journal; after interruption, the next non-dry-run
conversion either finalizes a fully published replacement or restores the
verified backups. A malformed journal or damaged backup blocks recovery rather
than risking the only copy.

## Safe Termux installation

Install the complete release instead of copying only the `pod2m4b` Python
script into `$PREFIX/bin`:

```sh
set +e
POD2M4B_COMMIT="$(gh api repos/jaykidd13/pod2m4b/commits/main --jq .sha)" || exit 1
[ "${#POD2M4B_COMMIT}" -eq 40 ] || exit 1
gh api "repos/jaykidd13/pod2m4b/contents/termux_install.sh?ref=$POD2M4B_COMMIT" --jq .content \
  | base64 -d \
  | POD2M4B_COMMIT="$POD2M4B_COMMIT" bash
```

The installer fetches only the pinned 40-character commit from `main` under
`~/.local/share/pod2m4b/releases`, verifies the CLI and companion-module
imports from outside the checkout, checks both Termux runner scripts with
`bash -n`, backs up any existing launcher, and atomically installs a small
launcher that points to the staged release.
It does not scan, convert, rename, or modify podcast media. The previous
launcher backup is kept under `~/.local/backups/pod2m4b`. Each release remains
available for rollback.

## Download-first Termux runner (primary workflow)

After authenticating GitHub CLI in Termux and granting storage access, run:

```sh
gh api 'repos/jaykidd13/pod2m4b/contents/termux_download_first.sh?ref=main' --jq .content | base64 -d | bash
```

This runs the production converter against the downloaded Podcast Addict audio
folder. **Downloaded files—not OPML subscriptions—define the queue.** The
converter probes candidates, resolves verified publication dates, and applies
the four queue tiers:

1. Priority shows downloaded within the configured recent-download window
   (30 days by default) with usable timestamped chapters.
2. All other episodes with usable timestamped chapters.
3. Priority shows that need publisher timestamp recovery or chapter generation.
4. All remaining episodes that need recovery or generation.

Within tiers 1 and 3, shows are ordered by cumulative listening time, highest
first, with each show's episodes ordered by verified publication date newest
first. Tiers 2 and 4 use verified publication date newest-first. Download mtime
is used only to identify recent downloads for tier 1; it is never a publication
date and never replaces missing publication-date evidence. Episodes without a
verified full publication date are held, not guessed.

A batch selects at most **10 episodes** (default 6); `--limit N` accepts only
1–10. The complete selected show/episode/date/tier preview is printed before
conversion. An interactive run waits for you to type `CONVERT`; the download-first
runner explicitly routes that prompt through `/dev/tty` because its documented
installation command pipes the script into Bash. A noninteractive run fails
closed. `--dry-run` prints the same preview without conversion.
Valid existing M4Bs are preserved; invalid legacy outputs are backed up and
replaced only after the replacement passes the source-bound chapter and media
validation gates. Source downloads remain read-only. The full candidate library
is probed before the batch is selected so dates and priority tiers are
established before the cap is applied.

The default invocation previews the batch and then requests confirmation before
performing conversion. Outputs go through the source-bound chapter artifact
gate and media/chapter validation.

To preview without writing M4Bs, pass the option through Bash:
```sh
gh api repos/jaykidd13/pod2m4b/contents/termux_download_first.sh --jq .content | base64 -d | bash -s -- --dry-run --limit 10
```

To refresh the isolated checkout and display the current Detroit clock without
scanning downloads or requiring FFmpeg:
```sh
gh api repos/jaykidd13/pod2m4b/contents/termux_download_first.sh --jq .content | base64 -d | bash -s -- --system-status
```
This status-only mode does not modify media. Logs and a compact clipboard
summary are saved under `~/.cache/pod2m4b`.

OPML is optional reference material only. It is not read by this runner and
does not filter downloads. Publication date—not download time, OPML order, or
show-folder order—determines processing priority. RSS discovery and exact
episode matching can provide publication-date evidence and show-notes recovery.



## Read-only chapter recovery priority plan

The coverage report can be ranked before a discovery limit is applied. Supply
priority shows explicitly with `--priority-show` or a local JSON file containing
`{"priority_shows":["Show One","Show Two"]}`. No listening history or local
inventory is uploaded or committed. The planner reports all episodes, skips
already-chaptered outputs when selecting work, reuses exact show/title/duration
cache hits, and keeps filesystem modification time separate from publication
date. It performs no network requests and writes only the requested report.

```sh
python chapter_priority_plan.py "$HOME/.cache/pod2m4b/batch-chapter-coverage.json" \
  --priority-shows-file "$HOME/.config/pod2m4b/priority-shows.json" \
  --cache "$HOME/.cache/pod2m4b/chapter-discovery-cache.jsonl" \
  --limit 40 \
  --report "$HOME/.cache/pod2m4b/chapter-priority-plan.json"
```

Use repeated `--priority-show "Show Name"` arguments instead of the JSON file
when appropriate. The priority plan is a read-only queue proposal; it does not
start discovery, transcription, sidecar creation, or conversion.

## Persistent completion ledger

The production converter keeps a versioned ledger at
`~/.cache/pod2m4b/completion-ledger.json`, keyed by the SHA-256 of the exact
source audio bytes. This survives output renames and moves because completion
is no longer inferred only from the expected output filename. If a completed
M4B is no longer at its recorded path, the default converter reports the
missing/relocated output and skips rebuilding it. It never assumes that a
missing output was listened to; it only preserves the completion fact.

When an episode has been listened to and its M4B intentionally deleted, mark
that exact source as consumed so it is not recreated:

```sh
pod2m4b --mark-consumed --episode-source "/sdcard/Android/media/com.bambuna.podcastaddict/podcast/SHOW/EPISODE.mp3"
```

To intentionally rebuild an episode recorded as completed or consumed, use
`--rebuild-completed`. This does not overwrite an existing M4B; the normal
no-overwrite validation still applies. Ledger writes are atomic, keep a prior
`.bak` copy, and fail closed on malformed or unsupported ledger data. The
ledger records only validated published outputs; it does not alter or delete
source media or audiobooks.

## Runtime

- Python 3
- FFmpeg tools: ffmpeg and ffprobe
- Designed for Termux on Android

## System clock and local date

POD2M4B uses one timezone-aware runtime clock: the IANA timezone
`America/Detroit`. The device system clock supplies the current instant;
Python's `zoneinfo` database converts that instant to Detroit local time,
including daylight-saving transitions. Runtime timestamps and displayed
download times use this shared clock rather than the device's implicit local
timezone or a fixed UTC offset.

Show the live system status without scanning or changing media:

```sh
python pod2m4b --system-status
```

The status panel displays the current Detroit date and time, UTC offset,
daylight-saving state, timezone identifier, and clock source. The local date
is calculated at runtime; it is never a hardcoded release date. Episode
publication dates remain separate metadata: an unavailable publication date
stays unknown and is not replaced with today's date or a fabricated date.

## Current default paths

- Input: `/sdcard/Android/media/com.bambuna.podcastaddict/podcast`
- Output: `/sdcard/Download/AUDIOS`

These are the original implementation defaults, not portable configuration.
Review and parameterize paths in a later, separately tested change.

## Safety

Do not commit podcast downloads, audiobook media, personal inventories,
credentials, or private device data.

## Chapter-first conversion (released)

The default conversion mode creates **one M4B per episode**, grouped into
one folder per show:

```text
AUDIOS/
  Show Name/
    YYYY-MM-DD - Show Name - Episode One.m4b
    YYYY-MM-DD - Show Name - Episode One.txt
    YYYY-MM-DD - Show Name - Episode Two.m4b
    YYYY-MM-DD - Show Name - Episode Two.txt
```

This keeps every episode's timestamp markers on that episode's own timeline.
Episodes are selected by the four cumulative-listening/readiness tiers described
above, with verified publication dates newest-first within the applicable
groups. Each run selects no more than 10 episodes (default 6), previews the
complete selection, and requires interactive confirmation before conversion.
Episodes without verified full publication dates are held. There is no
show-compilation mode: each supported source audio file always produces its own
M4B. Episodes are never concatenated with other episodes from the same show.
Probe failures are counted in the final failure summary and produce a nonzero
exit status rather than being silently treated as a clean run.

**No M4B is created without a validated timestamped chapter artifact for that
exact source audio.** Publisher timestamps in source notes or embedded chapter
metadata are validated against the source duration and SHA-256. Imported public
chapter sidecars are accepted only with their companion `.ffmeta.json` manifest,
created by the reviewed chapter-import workflow; the manifest binds exact
show/title, source path and hash, duration, sidecar hash, and chapter timeline.
Legacy sidecars without that manifest fail closed. Transcript-derived chapters
must have verified transcript/audio alignment and a source-bound artifact;
automatic transcript-to-chapter generation is not yet enabled in production.

Timestamped headings found in embedded description/comment/synopsis/summary
metadata and external HTML show notes are converted into M4B chapters. Podcast
Addict's `lyrics-eng` metadata is supported, including the timestamp formats
verified with the 60 Songs and Cinephobe acceptance samples. The companion text
file retains descriptive show notes and links. Timestamped publisher note lines
are retained in the embedded description/comment and companion TXT while also
being converted into M4B chapters. The complete readable publisher notes are
preserved; chapter extraction does not remove their timestamp lines.

External HTML note lookup supports:
- `AUDIOS/Podcast-Notes/Show Name.html` (used when the show folder has one episode)
- `AUDIOS/Podcast-Notes/Show Name/EpisodeFileStem.html`
- `AUDIOS/Podcast-Notes/EpisodeFileStem.html`

Episode-specific HTML takes precedence in multi-episode shows; a single
show-level HTML file is not blindly applied to every episode's local timeline.
If two episodes have the same title, their output filenames include the source
filename stem to prevent one episode from hiding or replacing the other.

External FFmetadata chapter sidecars are episode-specific and require a
matching source-bound validation manifest:
- `AUDIOS/Podcast-Notes/Show Name/EpisodeFileStem.ffmeta`
- `AUDIOS/Podcast-Notes/Show Name/EpisodeFileStem.ffmeta.json`

The reviewed importer writes both files after explicit `--approve --apply`.
A bare legacy `.ffmeta` sidecar is not sufficient authorization to convert.

Safety: source downloads are read-only and existing M4B files are never
replaced. The former `--force` override has been removed. Every new M4B is
checked for one audio stream, expected chapter count, actual chapter
start/end boundaries, duration, and full audio decode before publication.

On each full-library conversion run, Pod2M4B reconciles outputs against
identity records written at conversion time. If the original source has been
removed from the library, the matching M4B is removed on the next full run.
This requires both a matching source SHA-256 identity record and an unchanged
output SHA-256; moved sources are retained by hash, changed outputs are held,
and incomplete source scans abort cleanup. Dry-runs only preview candidates.
Targeted show/episode runs never prune unrelated outputs. Legacy M4Bs without
identity records are never eligible for automatic cleanup. Chapter boundaries are
compared with a one-second tolerance; a file with collapsed or shifted chapters
is rejected before publication.

Companion TXT files are written by default when embedded or external notes are
available. Empty TXT files are omitted. Use `--no-txt` to suppress companion
TXT output even when notes are present; this does not remove or replace an
existing TXT file. The M4B conversion and chapter metadata are still produced.

The converter also retains source metadata in the M4B where the input format
and FFmpeg muxer support it. Player support for fields such as Podcast Addict's
`lyrics-eng` is inconsistent, so the companion TXT is the portable notes
fallback when notes are available.

The batch lock records its owner PID. A lock is recovered only when its recorded
process is verifiably gone; missing or unverifiable lock ownership is left for
manual inspection. Clearly named partial files older than 24 hours are eligible
for cleanup after the converter has acquired its lock. Other files are never
removed as part of recovery. Existing M4Bs are checked for stream, duration,
chapter boundaries, and full audio decode before being treated as completed
resume skips.

Forced replacement keeps timestamped backups and rolls back if publishing the
M4B and notes file fails.

To omit companion TXT output:

```sh
python pod2m4b --no-txt
```

A dry run can preview the default episode-first output without converting audio:

```sh
python pod2m4b --dry-run
```


## Date-first filenames for new builds

New M4B outputs use:

```text
YYYY-MM-DD - Podcast Name - Episode Title.m4b
```

The date prefix represents the verified podcast publication date. Publication
date is resolved from supported embedded and external evidence; an unavailable
or ambiguous date is held for review rather than replaced with download time,
today's date, or a fabricated date. The original download date remains separate
provenance metadata and does not determine queue priority. Names are
sanitized and length-limited. Duplicate episode titles receive a short stable
hash of the source path. This applies only to new conversions: existing M4B
files are not renamed by the converter.

## Read-only library audit

Preview the source library without converting, renaming, or modifying media:

```sh
python pod2m4b --audit
python pod2m4b --audit-json
```

The audit reports source readability, audio streams, duration, embedded tags,
date provenance, show-note availability, parsed chapter timestamps, timestamp
warnings, and a per-episode status: `READY`, `NEEDS_REVIEW`,
`NO_SHOW_NOTES`, or `INVALID_SOURCE`. JSON mode emits a machine-readable
report. An invalid source produces a nonzero exit status. The audit scans
supported audio files one folder below the configured source directory and
does not write to the source or output library.

## Read-only RSS recovery preview

After creating an audit JSON report, discover candidate feeds and compare exact
episode titles without changing any audio or metadata:

```sh
python pod2m4b --preview-rss-matches-from-audit /path/to/audit.json \
  --rss-preview-shows 2 --rss-preview-candidates 2
```

The preview checks the highest-priority shows first. It scans each candidate
feed once with a byte ceiling, requires a complete valid feed, and reports
unique exact-title matches, unmatched titles, and duplicate-title ambiguities.
A title match is only evidence for manual review; no show notes are applied.
Candidate feed identity and episode suitability still require human verification.
Feeds that are malformed, too large, or unavailable are reported as preview
errors rather than treated as matches.

## Exact RSS show-notes recovery

When an episode has no embedded notes, an exact RSS item can be supplied:

```sh
python pod2m4b --dry-run --episode-source "/path/to/episode.mp3" \
  --rss-feed-url "https://example.com/feed.xml" \
  --rss-item-title "Exact episode title"
```

RSS is read incrementally with bounded chunks and a maximum scan size. Only an
exact episode-title match is eligible; neighboring episode notes are never
used. Network lookup has a timeout and URL validation. If the requested item
cannot be recovered within the configured scan ceiling, no guessed chapter
metadata is generated. RSS recovery is only attempted when the source audio
does not already provide show notes. Remove `--dry-run` only when the preview
is correct and you intend to build the M4B.


## Read-only RSS feed discovery

After generating an audit JSON report, discover candidate podcast RSS feeds for
shows with missing embedded show notes:

```sh
pod2m4b --discover-rss-from-audit "$HOME/.cache/pod2m4b/audit-datefix-YYYYMMDD-HHMMSS.json" \
  --rss-discovery-limit 10 > "$HOME/.cache/pod2m4b/rss-candidates.json"
```

This uses Apple's iTunes Search API to suggest candidate feeds, prioritizing
shows with the most `NO_SHOW_NOTES` episodes. It does **not** prove that a
candidate feed belongs to a show, does not yet verify episode-title matches,
and never downloads or applies show notes. Review candidate feeds before using
them with the exact-title RSS fallback. The command is read-only with respect
to the media library.


## Batch RSS recovery into real M4B conversions

For a whole audited library, use the new batch bridge. It requires explicit,
human-reviewed show-to-feed mappings. The default command is read-only: it
scans each complete feed, accepts only unique exact episode-title matches
whose RSS item contains notes, and prints a conversion-ready preflight plan.

```sh
python rss_recover_convert.py "$HOME/.cache/pod2m4b/audit.json" \
  --source "/sdcard/Android/media/com.bambuna.podcastaddict/podcast" \
  --output "/sdcard/Download/AUDIOS" \
  --feed "Show One=https://example.com/show-one.xml" \
  --feed "Show Two=https://example.com/show-two.xml"
```

After reviewing the plan, add `--apply` to run each READY episode through the
existing `pod2m4b` converter. The bridge does not pass `--force`; existing
M4Bs are therefore never replaced. The converter re-fetches the exact RSS item,
probes the actual source duration, parses timestamps against that duration,
writes chapters into the M4B, validates the muxed chapter boundaries and full
audio decode, and writes a companion TXT only when one does not already exist.
Verified publication-date tags and download-date filenames continue through
the normal conversion path. When an exact RSS item provides Podcasting 2.0
chapter JSON, the selected episode's chapter markers can also be recovered
through the same duration-checked chapter pipeline. Failed or ambiguous
episodes are not converted, and source audio is never modified.

```sh
python rss_recover_convert.py --help
```

A complete-feed unique-title preflight is required before every batch run.
Feed URLs must be checked by the operator to ensure they belong to the intended
show. The bridge is resumable: rerun the same command after interruption;
validated completed M4Bs are skipped by the converter. Keep the original audit
JSON and review the per-episode result output.


## Public chapter-source import (preview first)

For free public chapter sources that expose timestamps (for example official
YouTube descriptions, public chapter archives, or episode maps), normalize the
result into a small JSON file and validate it before creating an episode
sidecar. This workflow does not scrape login-only pages, bypass paywalls, fetch
audio, or modify MP3/M4B files.

Example input:

```json
{
  "show": "We Might Be Drunk",
  "episode_title": "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril",
  "duration_seconds": 6338.768878,
  "source": {
    "type": "PodArticle",
    "url": "https://podarticle.com/index.html",
    "retrieved_at": "2026-12-23T06:00:00-05:00",
    "match_method": "exact_show_and_episode_title"
  },
  "chapters": [
    {"start": "00:00", "title": "Sam Tallent on Brut and writing novels"},
    {"start": "11:41", "title": "Road comedy's rough rooms and club economics"}
  ]
}
```

The example above is abbreviated; supply at least two chapters and include all
chapter starts. The first chapter must start at zero. Timestamps may be
numeric seconds or MM:SS / HH:MM:SS strings. The reported duration must be
within five seconds of the independently verified source-audio duration.

Preview (default; no file is written):

```sh
python public_chapter_import.py source-chapters.json \
  --show "We Might Be Drunk" \
  --title "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril" \
  --duration 6338.768878 \
  --output "/sdcard/Download/AUDIOS/Podcast-Notes/We Might Be Drunk/YMH4322472377_875561.ffmeta"
```

After reviewing the JSON report and FFmetadata preview, add `--apply` to
create the sidecar. Creation is exclusive: an existing file is never
overwritten. The report records source type, URL, retrieval time, and match
method. The sidecar retains source attribution in FFmetadata comments and is
compatible with the converter's existing sidecar reader. Conversion remains a
separate, explicitly invoked operation.


## Public YouTube chapter discovery (metadata only)

If the official episode has public YouTube chapters, retrieve them without
downloading the video. This optional adapter requires an existing `yt-dlp`
executable; it never installs packages. It prefers structured chapter metadata
and falls back to timestamped lines in the public description.

```sh
python youtube_chapter_discovery.py "https://www.youtube.com/watch?v=VIDEO_ID" \
  --show "Show Name" \
  --title "Exact YouTube video title" \
  --audio-duration 6338.768878 \
  --duration-tolerance 90 \
  --output source-chapters.json
```

The output is a reviewable JSON payload for `public_chapter_import.py`.
The YouTube video's duration is recorded separately from the independently
verified local audio duration. The default discovery tolerance is 90 seconds
because an official video cut can differ slightly from the podcast audio;
chapters are still rejected if they fall outside the local audio. Lower the
tolerance when matching needs to be stricter.

After reviewing the JSON, validate and preview the sidecar (no sidecar is
written by discovery or by this default command):

```sh
python public_chapter_import.py source-chapters.json \
  --show "Show Name" \
  --title "Exact YouTube video title" \
  --duration 6338.768878 \
  --duration-tolerance 90 \
  --output "/path/to/Podcast-Notes/Show/audio-file.ffmeta"
```

Add `--apply` to the importer only after reviewing the preview. Existing
sidecars are never overwritten. No video/audio is downloaded, and no source
MP3 or existing M4B is modified.


## Batch chapter coverage scanner (read-only)

After a normal library audit, classify each source audio item by chapter
coverage and optionally inspect existing M4B outputs. The scanner does not
download media, write sidecars, or modify audio/M4B files:

```sh
python pod2m4b --audit-json > "$HOME/.cache/pod2m4b/audit.json"
python chapter_batch_coverage.py "$HOME/.cache/pod2m4b/audit.json" \
  --output-dir "/sdcard/Download/AUDIOS"
```

The report separates `ALREADY_CHAPTERED`,
`SOURCE_CHAPTERS_AVAILABLE`, `NEEDS_PUBLIC_DISCOVERY`,
`NEEDS_REVIEW`, and `FAILED_OR_BLOCKED`. Existing M4Bs are matched only
when episode title, available show metadata, and duration agree within the
configured tolerance. Multiple candidate outputs are held for review. Each
source audio file remains a separate timeline; the scanner never combines
episodes or offsets chapters. It is an inventory/preflight step, not an
automatic source lookup or sidecar-creation command.


## Cached, resumable public chapter discovery (preview only)

After the read-only coverage scan, batch-discover missing chapters from
free public sources. The coordinator tries a unique exact-title RSS show-notes
match, the linked official publisher episode page, an explicitly mapped public
description, and a mapped YouTube URL. If those do not produce chapters, it
runs a bounded automatic YouTube search (up to eight results) using the exact
show and episode title. Full metadata is fetched only for exact-title results;
video ID, title, duration, chapter order, and local-audio bounds are validated.
Multiple valid exact-title videos are marked for review rather than guessed.
All YouTube lookups are metadata-only: no media is downloaded.

```sh
python chapter_batch_discovery.py coverage.json \
  --feed "We Might Be Drunk=https://feeds.megaphone.fm/YMH1251936023" \
  --youtube-map youtube-map.json \
  --cache "$HOME/.cache/pod2m4b/chapter-discovery.jsonl" \
  --save-cache --limit 50
```

For a full-library run, generate the verified audit and coverage report,
search up to 200 missing-note shows in parallel through the free Apple podcast
catalog, then run the resumable coordinator. It verifies each candidate feed's
channel title and exact episode match before reading show notes; the coordinator
also follows RSS item links to official publisher pages and performs bounded
YouTube description search when `yt-dlp` is already installed:

```sh
CACHE="$HOME/.cache/pod2m4b"
mkdir -p "$CACHE"
python pod2m4b --audit-json > "$CACHE/audit.json"
python chapter_batch_coverage.py "$CACHE/audit.json" \
  --output-dir "/sdcard/Download/AUDIOS" > "$CACHE/coverage.json"
python pod2m4b --discover-rss-from-audit "$CACHE/audit.json" \
  --rss-discovery-limit 200 > "$CACHE/feed-candidates.json"
python chapter_discovery_run.py "$CACHE/coverage.json" \
  --candidates "$CACHE/feed-candidates.json" \
  --cache "$CACHE/chapter-discovery.jsonl" --save-cache \
  --report "$CACHE/chapter-discovery-report.json" --limit 200
```

This is a read-only discovery preview apart from the append-only success cache.
It does not create sidecars, download audio/video, change M4Bs, or start
conversion. Shows without a verified feed remain visible for review rather
than being silently skipped.

The YouTube map is a JSON object keyed by exact show and episode title:

```json
{
  "We Might Be Drunk": {
    "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril": {
      "url": "https://www.youtube.com/watch?v=VIDEO_ID",
      "video_title": "Exact official video title"
    }
  }
}
```

A curated public-description map uses the same exact show/title keys
and records both the mirror page and the corresponding video identity:

```json
{
  "We Might Be Drunk": {
    "Sam Tallent & Adam Ray w/ Mark Normand & Sam Morril": {
      "source_url": "https://mirror.example/watch?id=VIDEO_ID",
      "video_url": "https://www.youtube.com/watch?v=VIDEO_ID",
      "video_title": "Exact official video title",
      "video_duration_seconds": 6311,
      "description": "0:00 Opening\\n12:34 Next topic"
    }
  }
}
```

Pass it with `--description-map public-descriptions.json`. Each mapping is
validated against the YouTube video ID/title and the independently verified
local audio duration; chapter timestamps must be strictly increasing, start
at zero, and remain inside the local audio. The source URL in the report is
the public mirror page, not the YouTube URL. Curated snapshots are explicit
inputs, not an automatic mirror scraper; they remain review-required.

The append-only JSONL cache stores only successful validated discoveries.
Rerunning the same command resumes from cache; --limit defers the remaining
episodes to later runs. Cache identity includes normalized show/title, local
duration, RSS URL, YouTube URL/title, and public-description source/content,
so changing source mappings invalidates the prior cache key. Default mode is read-only; --save-cache is required to
append successful results. --refresh bypasses cached successes.

RSS and public-description chapter timestamps are checked against the
verified local audio duration; the report records the source and validation
basis. YouTube metadata is retrieved with yt-dlp metadata-only flags and its
video duration is separately checked against local audio.
Ambiguous RSS matches, malformed sources, and lookup errors are held for
review. The report is always a preview: it never writes sidecars, changes
source audio, changes M4Bs, or starts conversion. Review CHAPTERS_FOUND
results and pass approved source data through public_chapter_import.py
before any explicitly requested sidecar creation.


The coordinator also exposes `combine_source_timelines(source_items)` for
ordered multi-file episodes. It offsets every source's local chapter starts
by the cumulative duration of preceding sources and emits one boundary per
source item. When a source's first show-note marker is at zero, the boundary
and that zero-time marker are represented together in one chapter title to
avoid invalid duplicate start timestamps. This helper is preview-only and
does not write a sidecar or change media.


## Termux whole-library chapter coverage inventory

Run the read-only audit and M4B inventory from the current repository checkout:

```sh
bash termux_batch_chapter_coverage.sh
```

The runner saves the source audit JSON, coverage JSON, and complete log under
`$HOME/.cache/pod2m4b`, and copies the report to the Android clipboard. It
does not download, create sidecars, convert, rename, delete, or modify media.

## Local Whisper transcription (offline, review-required)

If a local `whisper.cpp` executable and model are already installed, transcribe
one local episode without downloading a model or sending audio anywhere. The
Termux wrapper preserves the full SRT, TXT, parsed JSON, model/audio provenance,
and Whisper logs in the private project cache. It refuses to overwrite earlier
runs by creating a unique run directory.

```sh
bash termux_transcribe_local.sh \
  "/sdcard/Android/media/com.bambuna.podcastaddict/podcast/Show/episode.mp3"
```

Defaults:
- Executable: `$HOME/whisper.cpp/build/bin/whisper-cli`
- Model: `$HOME/whisper.cpp/models/ggml-base.en.bin`
- Output: `$HOME/.cache/pod2m4b/transcripts`

Override the model or executable when needed:

```sh
bash termux_transcribe_local.sh "/path/to/episode.mp3" \
  --executable "$HOME/whisper.cpp/build/bin/whisper-cli" \
  --model "$HOME/whisper.cpp/models/ggml-base.en.bin"
```

The runner uses the existing local model only, writes no media, and does not
generate chapters. It records the audio SHA-256 and checks that source size and
modification time stayed stable during the run. Transcript/audio alignment is
always marked `UNVERIFIED`; duration or transcript timestamps alone do not
authorize chapter generation. Human review/alignment is required before the
existing transcript chapter-candidate workflow can be used.
