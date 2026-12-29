#!/usr/bin/env python3
"""Free, read-only retrieval from the PodcastTranscript.ai public transcript library.

Only documented GET endpoints are used. This module never submits audio for
transcription, consumes credits, writes files, or creates chapter artifacts.
"""
from __future__ import annotations

import json
import math
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import listening_priority_planner
import podcast_transcripts

API_BASE = "https://backend.podcasttranscript.ai/api/v1"
PUBLIC_BASE = "https://podcasttranscript.ai"
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
USER_AGENT = "pod2m4b/1.0 (+https://github.com/jaykidd13/pod2m4b)"


class PublicTranscriptError(RuntimeError):
    """A public transcript lookup failed or returned unusable evidence."""


def _request_json(url: str, timeout: int = 20) -> dict:
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read(MAX_RESPONSE_BYTES + 1)
    if len(payload) > MAX_RESPONSE_BYTES:
        raise PublicTranscriptError("public transcript response exceeds 16 MiB")
    try:
        value = json.loads(payload.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise PublicTranscriptError(f"public transcript response is not valid JSON: {exc}") from exc
    if not isinstance(value, dict):
        raise PublicTranscriptError("public transcript response must be a JSON object")
    if value.get("ok") is False:
        error = value.get("error") or {}
        raise PublicTranscriptError(
            f"PodcastTranscript.ai API error: {error.get('type', 'unknown')}: "
            f"{error.get('message', 'no detail')}"
        )
    return value.get("data", value)


def _rows(data) -> list[dict]:
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        rows = None
        for key in ("transcriptions", "items", "results", "episodes"):
            value = data.get(key)
            if isinstance(value, list):
                rows = value
                break
        if rows is None:
            rows = [data] if any(key in data for key in ("title", "episode_title", "slug")) else []
    else:
        raise PublicTranscriptError("transcript search data has an unsupported shape")
    if any(not isinstance(item, dict) for item in rows):
        raise PublicTranscriptError("transcript search returned a non-object result")
    return rows


def _first(item: dict, *keys):
    for key in keys:
        value = item.get(key)
        if value not in (None, ""):
            return value
    return None


def _nested_name(value):
    if isinstance(value, dict):
        return _first(value, "title", "name", "podcast_title", "show_title")
    if isinstance(value, str):
        return value
    return None


def _episode_title(item: dict) -> str:
    return str(_first(item, "title", "episode_title", "name") or "").strip()


def _show_name(item: dict) -> str:
    direct = _first(item, "podcast_title", "show_title", "podcast_name", "show")
    if direct:
        return str(_nested_name(direct) or direct).strip()
    return str(_nested_name(item.get("podcast")) or "").strip()


def _duration_seconds(item: dict):
    raw = _first(item, "duration_seconds", "duration", "length_seconds")
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    # Some feeds serialize duration in milliseconds; ordinary podcast durations
    # are seconds, so only normalize values that cannot plausibly be seconds.
    return value / 1000 if value > 100000 else value


def _record_id(item: dict) -> str:
    return str(_first(item, "id", "transcription_id", "transcript_id") or "").strip()


def _record_slug(item: dict) -> str:
    return str(_first(item, "slug", "url_slug") or "").strip()


def _segment_payload(detail: dict, duration_seconds: float) -> dict:
    raw_segments = detail.get("segments")
    if not isinstance(raw_segments, list):
        raw_segments = detail.get("transcript") if isinstance(detail.get("transcript"), list) else None

    normalized = []
    plain_parts = []
    if isinstance(raw_segments, list):
        for item in raw_segments:
            if not isinstance(item, dict):
                continue
            text = str(_first(item, "text", "body", "content") or "").strip()
            if not text:
                continue
            plain_parts.append(text)
            start = _first(item, "startTime", "start_time", "start", "location", "timestamp")
            end = _first(item, "endTime", "end_time", "end")
            if start is None:
                continue
            if isinstance(start, str):
                try:
                    start = podcast_transcripts.parse_timestamp(start)
                except ValueError:
                    try:
                        start = float(start)
                    except ValueError:
                        continue
            if isinstance(end, str):
                try:
                    end = podcast_transcripts.parse_timestamp(end)
                except ValueError:
                    try:
                        end = float(end)
                    except ValueError:
                        end = None
            normalized.append({
                "startTime": start,
                "endTime": end,
                "body": text,
                "speaker": str(item.get("speaker") or item.get("speaker_name") or ""),
            })

    if normalized:
        return podcast_transcripts.parse_transcript(
            json.dumps({"segments": normalized}, ensure_ascii=False),
            "application/json",
            duration_seconds=duration_seconds,
        )

    transcript_text = _first(detail, "transcript_text", "text", "content")
    if transcript_text is None and isinstance(detail.get("transcript"), str):
        transcript_text = detail["transcript"]
    if transcript_text is None and plain_parts:
        transcript_text = "\n".join(plain_parts)
    if not isinstance(transcript_text, str) or not transcript_text.strip():
        raise PublicTranscriptError("matched transcript record contains no readable transcript")
    return podcast_transcripts.parse_transcript(
        transcript_text, "text/plain", duration_seconds=duration_seconds
    )


def discover(row: dict, timeout: int = 20, duration_tolerance: float = 90.0) -> dict | None:
    """Retrieve one exact show/episode transcript from the free public library.

    Search results are not trusted by title alone: show identity is also
    required, duplicate exact matches are held, and any available duration is
    checked against the local-audio duration before the transcript is fetched.
    """
    show = str(row.get("show") or "").strip()
    title = str(row.get("episode_title") or row.get("title") or "").strip()
    duration = row.get("duration_seconds")
    if not show or not title:
        raise ValueError("exact show and episode title are required")
    if (isinstance(duration, bool) or not isinstance(duration, (int, float))
            or not math.isfinite(float(duration)) or float(duration) <= 0):
        raise ValueError("verified local episode duration is required")

    query = urllib.parse.urlencode({"q": title, "limit": 100, "page": 1})
    search_url = API_BASE + "/transcriptions?" + query
    search_data = _request_json(search_url, timeout)
    candidates = []
    for item in _rows(search_data):
        if listening_priority_planner.normalize_show(_episode_title(item)) != (
            listening_priority_planner.normalize_show(title)
        ):
            continue
        if listening_priority_planner.normalize_show(_show_name(item)) != (
            listening_priority_planner.normalize_show(show)
        ):
            continue
        source_duration = _duration_seconds(item)
        if (source_duration is not None
                and abs(source_duration - float(duration)) > duration_tolerance):
            continue
        candidates.append((item, source_duration))

    if not candidates:
        return None
    if len(candidates) > 1:
        raise PublicTranscriptError(
            f"ambiguous public transcript results: {len(candidates)} exact show/title matches"
        )

    item, source_duration = candidates[0]
    record_id = _record_id(item)
    slug = _record_slug(item)
    if record_id:
        detail_url = f"{API_BASE}/transcriptions/{urllib.parse.quote(record_id, safe='')}?include=segments"
    elif slug:
        detail_url = f"{API_BASE}/transcriptions/by-slug/{urllib.parse.quote(slug, safe='')}?include=segments"
    else:
        raise PublicTranscriptError("exact transcript result has neither a stable id nor a slug")

    detail_data = _request_json(detail_url, timeout)
    if isinstance(detail_data, dict) and isinstance(detail_data.get("transcription"), dict):
        detail = detail_data["transcription"]
    elif isinstance(detail_data, dict):
        detail = detail_data
    else:
        raise PublicTranscriptError("transcript detail has an unsupported shape")

    detail_title = _episode_title(detail)
    detail_show = _show_name(detail)
    if detail_title and listening_priority_planner.normalize_show(detail_title) != (
        listening_priority_planner.normalize_show(title)
    ):
        raise PublicTranscriptError("transcript detail episode title differs from exact search match")
    if detail_show and listening_priority_planner.normalize_show(detail_show) != (
        listening_priority_planner.normalize_show(show)
    ):
        raise PublicTranscriptError("transcript detail show differs from exact search match")
    detail_duration = _duration_seconds(detail)
    if (detail_duration is not None
            and abs(detail_duration - float(duration)) > duration_tolerance):
        raise PublicTranscriptError("transcript detail duration differs from local audio")

    parsed = _segment_payload(detail, float(duration))
    if parsed["segment_count"] < 1:
        raise PublicTranscriptError("retrieved transcript contains no usable text")
    public_url = (
        PUBLIC_BASE + "/library/" + urllib.parse.quote(slug, safe="-_")
        if slug else detail_url
    )
    transcript_text = "\n".join(segment["text"] for segment in parsed["segments"])
    return {
        "status": "TRANSCRIPT_FOUND_REVIEW_REQUIRED",
        "show": show,
        "episode_title": title,
        "duration_seconds": float(duration),
        "transcript_format": parsed["format"],
        "segment_count": parsed["segment_count"],
        "timecoded_segment_count": parsed["timecoded_segment_count"],
        "word_count": parsed["word_count"],
        "transcript_text_sha256": parsed["text_sha256"],
        "transcript_text": transcript_text,
        "segments": parsed["segments"],
        "source": {
            "type": "PodcastTranscript.ai public transcript library",
            "url": public_url,
            "api_url": detail_url,
            "record_id": record_id,
            "slug": slug,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "match_method": (
                "exact_normalized_show_title_and_episode_title_and_duration"
                if source_duration is not None
                else "exact_normalized_show_title_and_episode_title_duration_unavailable"
            ),
            "duration_match_seconds": (
                round(abs(source_duration - float(duration)), 3)
                if source_duration is not None else None
            ),
        },
        "review_required": True,
        "chapter_artifact_created": False,
        "sidecar_written": False,
        "media_modified": False,
    }
