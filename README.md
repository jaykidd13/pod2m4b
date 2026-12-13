# pod2m4b

A Termux/Android Python utility for building audiobook-style M4B files
from Podcast Addict downloads.

## Migration status

This repository begins with a preserved copy of the existing installed
implementation. The production executable on the Android device is not
modified by this migration.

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

The initial source is preserved as migrated. Refactoring and behavior
changes should be made in separate branches with regression tests.
