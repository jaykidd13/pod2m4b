# pod2m4b

A Termux/Android Python utility for building audiobook-style M4B files
from Podcast Addict downloads.

## Release status

The episode-first converter and reliability improvements are merged into
`main`. The production Termux executable was updated on 2026-12-20 and
verified against the released source blob
`d090c1616ca0d113503cc137e57686d80d0030ad`. The previous executable was
backed up before installation. The installed CLI help check passed and all
46 post-install unit tests passed.

## Runtime

- Python 3
- FFmpeg tools: ffmpeg and ffprobe
- Designed for Termux on Android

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
    Episode One.m4b
    Episode One.txt
    Episode Two.m4b
    Episode Two.txt
```

This keeps every episode's timestamp markers on that episode's own timeline.
Episodes are processed in one **library-wide newest-download-first queue**
across all show folders. Ordering uses each original audio file's filesystem
modification timestamp (the available local download-time proxy), not podcast
publication dates or alphabetical show order. Equal timestamps use show and
filename as deterministic tie-breakers. If files were copied or restored in a
way that reset their modification times, the order may reflect that copy time.
The legacy `--combine-show` mode remains grouped by show, but now orders
episodes newest-download-first within each compilation and processes show
compilations by the newest source download in each show. The scan reports each
show as it is inspected. Probe failures are counted in the final failure
summary and produce a nonzero exit status rather than being silently treated
as a clean run.
Timestamped headings found in embedded description/comment/synopsis/summary
metadata and external HTML show notes are converted into M4B chapters. Podcast
Addict's `lyrics-eng` metadata is supported, including the timestamp formats
verified with the 60 Songs and Cinephobe acceptance samples. External episode
FFmetadata sidecars can contribute additional chapter entries; their
timestamps are merged with timestamp markers from show notes. The companion
text file retains embedded notes, extracted HTML text, and links.

External HTML note lookup supports:
- `AUDIOS/Podcast-Notes/Show Name.html` (used when the show folder has one episode)
- `AUDIOS/Podcast-Notes/Show Name/EpisodeFileStem.html`
- `AUDIOS/Podcast-Notes/EpisodeFileStem.html`

Episode-specific HTML takes precedence in multi-episode shows; a single
show-level HTML file is not blindly applied to every episode's local timeline.
If two episodes have the same title, their output filenames include the source
filename stem to prevent one episode from hiding or replacing the other.

External FFmetadata chapter sidecars are episode-specific:
- `AUDIOS/Podcast-Notes/Show Name/EpisodeFileStem.ffmeta`
- `AUDIOS/Podcast-Notes/EpisodeFileStem.ffmeta`

The legacy one-file-per-show compilation remains available with
`--combine-show`. Its sidecar format and behavior remain separate from the
episode-first default.

Safety remains unchanged: source downloads are read-only, existing outputs are
not overwritten unless `--force` is supplied, and each new M4B is checked for
one audio stream, expected chapter count, actual chapter start/end boundaries,
duration, and full audio decode before publication. Chapter boundaries are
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
