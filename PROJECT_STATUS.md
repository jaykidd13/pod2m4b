# POD2M4B Project Status

Updated: 2026-12-23
Repository baseline: main, expected installed commit `823e51f0c99251c53cd988a8798524c05fc4de9a`

## Current verified state

- Installed release reported by user: `main-20261223-233700`.
- Eight episodes classified as `SOURCE_CHAPTERS_AVAILABLE`.
- User-provided read-only extraction output contains all eight expected episode identities and 92 actual timestamp/title markers.
- All eight episode extraction blocks report `EPISODE_STATUS=EXTRACTED`.
- All eight displayed timelines are increasing by timestamp.
- All displayed timestamps are within the corresponding episode duration reported in the earlier coverage output.
- Extraction output reports `EXTRACTION_COMPLETE=YES` and `EPISODES_WITH_CHAPTERS=8`.
- Extraction output reports read-only mode, no media modifications, no sidecars, and no conversion.

## Extracted chapter counts

| Show | Markers |
|---|---:|
| Cinephobe | 29 |
| Higher Learning with Van Lathan and Rachel Lindsay | 2 |
| Ringer Tailgate | 7 |
| SubwayTakes with Kareem Rahma | 29 |
| The Ringer Fantasy Football Show | 7 |
| The Ringer NFL Show | 4 |
| The Ringer-Verse | 6 |
| We Might Be Drunk | 8 |
| **Total** | **92** |

## QA findings requiring attention

1. We Might Be Drunk has no marker at 0 seconds; its first extracted marker is at 378 seconds. The project policy requires the source opening to be represented. Resolve this before sidecar import.
2. SubwayTakes labels appear in playback order as Take 8, Take 6, Take 7 near the end. Timestamps are increasing, but verify that labels are faithfully preserved and do not reorder markers based on their wording.
3. The extraction output supplied in chat does not include `COMMAND_EXIT_CODE`. The script reached its final report, but shell-level exit status is not yet confirmed.
4. Gemini independent QA verdict has not yet been received.

## Safety state

- No sidecars were written by the extraction.
- No audio files were modified.
- No conversion was run.
- No destructive action is authorized by this status record.

## Acceptance status

**EXTRACTION CONTENT: PASS (based on complete displayed output).**

**EXTRACTION PROCESS EXIT STATUS: PENDING.**

**INDEPENDENT QA: PENDING.**

**SIDE-CAR IMPORT / CONVERSION: NOT AUTHORIZED YET.**

## Next action

Obtain the shell exit code for the completed extraction run if available, then submit the 92-marker evidence and this status record to Gemini for an independent PASS / FAIL / INSUFFICIENT EVIDENCE verdict. Review the two noted chapter-data concerns before creating any sidecars.
