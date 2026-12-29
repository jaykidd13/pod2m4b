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
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from urllib.parse import urlsplit

import listening_priority_planner
import podcast_transcripts

API_BASE = "https://backend.podcasttranscript.ai/api/v1"
PUBLIC_BASE = "https://podcasttranscript.ai"
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_FEED_BYTES = 32 * 1024 * 1024
USER_AGENT = "pod2m4b/1.0 (+https://github.com/jaykidd13/pod2m4b)"


class PublicTranscriptError(RuntimeError):
    """A public transcript lookup failed or returned unusable evidence."""


def _request_bytes(url: str, timeout: int, limit: int, accept: str) -> bytes:
    request = urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": accept,
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read(limit + 1)
    if len(payload) > limit:
        raise PublicTranscriptError(f"public source response exceeds {limit} byte limit")
    return payload


def _request_json(url: str, timeout: int = 20) -> dict:
    payload = _request_bytes(url, timeout, MAX_RESPONSE_BYTES, "application/json")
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
    return value / 1000 if value > 100000 else value


def _record_id(item: dict) -> str:
    return str(_first(item, "id", "transcription_id", "transcript_id") or "").strip()


def _record_slug(item: dict) -> str:
    return str(_first(item, "slug", "url_slug") or "").strip()


def _url_identity(value: str):
    parsed = urlsplit(str(value or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    return (
        parsed.scheme.casefold(),
        parsed.netloc.casefold(),
        parsed.path.rstrip("/"),
        parsed.query,
    )


def _rss_enclosure(feed_url: str, title: str, timeout: int) -> str:
    parsed = urlsplit(str(feed_url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    payload = _request_bytes(feed_url, timeout, MAX_FEED_BYTES,
                             "application/rss+xml, application/atom+xml, application/xml, text/xml")
    try:
        root = ET.fromstring(payload)
    except ET.ParseError as exc:
        raise PublicTranscriptError(f"publisher RSS is not valid XML: {exc}") from exc
    wanted = listening_priority_planner.normalize_show(title)
    matches = []
    for item in root.iter():
        local = item.tag.rsplit("}", 1)[-1].split(":")[-1].casefold()
        if local not in {"item", "entry"}:
            continue
        item_title = next((
            " ".join("".join(child.itertext()).split())
            for child in item
            if child.tag.rsplit("}", 1)[-1].split(":")[-1].casefold() == "title"
        ), "")
        if listening_priority_planner.normalize_show(item_title) != wanted:
            continue
        enclosure = ""
        for child in item:
            child_name = child.tag.rsplit("}", 1)[-1].split(":")[-1].casefold()
            if child_name == "enclosure" and child.attrib.get("url"):
                enclosure = child.attrib["url"].strip()
                break
            if (child_name == "link" and child.attrib.get("href")
                    and child.attrib.get("rel", "").casefold() == "enclosure"):
                enclosure = child.attrib["href"].strip()
                break
        if enclosure:
            matches.append(enclosure)
    if len(matches) > 1:
        raise PublicTranscriptError("publisher RSS has duplicate exact-title items")
    return matches[0] if matches else ""


def search_candidate(
    row: dict,
    timeout: int = 20,
    duration_tolerance: float = 90.0,
    *,
    feed_url: str = "",
    rss_enclosure_url: str = "",
) -> dict | None:
    """Find an exact public transcript record, without downloading its full text.

    The library's public search records do not always expose a show-name field.
    In that case, an exact episode title plus exact match to the publisher RSS
    enclosure URL establishes the show/episode identity.
    """
    show = str(row.get("show") or "").strip()
    title = str(row.get("episode_title") or row.get("title") or "").strip()
    duration = row.get("duration_seconds")
    if not show or not title:
        raise ValueError("exact show and episode title are required")
    if (isinstance(duration, bool) or not isinstance(duration, (int, float))
            or not math.isfinite(float(duration)) or float(duration) <= 0):
        raise ValueError("verified local episode duration is required")
    if not math.isfinite(float(duration_tolerance)) or duration_tolerance < 0:
        raise ValueError("duration tolerance must be finite and non-negative")

    enclosure = str(rss_enclosure_url or "").strip()
    query = " ".join(title.split()[:5])
    search_url = API_BASE + "/transcriptions?" + urllib.parse.urlencode({
        "q": query, "limit": 100, "page": 1,
    })
    search_data = _request_json(search_url, timeout)
    rows = _rows(search_data)
    candidates = []
    for item in rows:
        if listening_priority_planner.normalize_show(_episode_title(item)) != (
            listening_priority_planner.normalize_show(title)
        ):
            continue
        provider_show = _show_name(item)
        show_match = bool(provider_show) and (
            listening_priority_planner.normalize_show(provider_show)
            == listening_priority_planner.normalize_show(show)
        )
        if provider_show and not show_match:
            continue
        source_duration = _duration_seconds(item)
        if (source_duration is not None
                and abs(source_duration - float(duration)) > duration_tolerance):
            continue
        audio_urls = [
            str(item.get(key) or "").strip()
            for key in ("audio_url", "original_url")
            if str(item.get(key) or "").strip()
        ]
        audio_url = audio_urls[0] if audio_urls else ""
        if not enclosure and feed_url and not provider_show:
            enclosure = _rss_enclosure(feed_url, title, timeout)
        audio_match = bool(enclosure and any(
            _url_identity(enclosure) == _url_identity(value)
            for value in audio_urls
        ))
        if enclosure and audio_urls and not audio_match:
            continue
        if not show_match and not audio_match:
            continue
        candidates.append((item, source_duration, audio_url, audio_match, show_match))

    if not candidates:
        return None
    if len(candidates) > 1:
        raise PublicTranscriptError(
            f"ambiguous public transcript results: {len(candidates)} exact identity matches"
        )
    item, source_duration, audio_url, audio_match, show_match = candidates[0]
    record_id = _record_id(item)
    slug = _record_slug(item)
    if not record_id and not slug:
        raise PublicTranscriptError("exact transcript result has neither a stable id nor a slug")
    if audio_match:
        match_method = "exact_episode_title_and_publisher_rss_enclosure"
    else:
        match_method = "exact_show_and_episode_title"
    if source_duration is None:
        match_method += "_duration_unavailable"
    return {
        "id": record_id,
        "slug": slug,
        "title": _episode_title(item),
        "show": show,
        "duration_seconds": source_duration,
        "audio_url": audio_url,
        "description": str(item.get("description") or ""),
        "source_url": (
            PUBLIC_BASE + "/library/" + urllib.parse.quote(slug, safe="-_")
            if slug else API_BASE + "/transcriptions/" + urllib.parse.quote(record_id, safe="")
        ),
        "api_search_url": search_url,
        "match_method": match_method,
        "rss_enclosure_url": enclosure,
        "show_identity_matched": show_match,
        "audio_identity_matched": audio_match,
    }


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


def fetch_transcript(candidate: dict, row: dict, timeout: int = 20) -> dict:
    """Retrieve and parse the full transcript for one already-verified search result."""
    duration = float(row["duration_seconds"])
    record_id = str(candidate.get("id") or "").strip()
    slug = str(candidate.get("slug") or "").strip()
    if record_id:
        detail_url = f"{API_BASE}/transcriptions/{urllib.parse.quote(record_id, safe='')}?include=segments"
    elif slug:
        detail_url = f"{API_BASE}/transcriptions/by-slug/{urllib.parse.quote(slug, safe='')}?include=segments"
    else:
        raise PublicTranscriptError("verified transcript result has no stable id or slug")
    detail_data = _request_json(detail_url, timeout)
    if isinstance(detail_data, dict) and isinstance(detail_data.get("transcription"), dict):
        detail = detail_data["transcription"]
    elif isinstance(detail_data, dict):
        detail = detail_data
    else:
        raise PublicTranscriptError("transcript detail has an unsupported shape")

    detail_title = _episode_title(detail)
    if detail_title and listening_priority_planner.normalize_show(detail_title) != (
        listening_priority_planner.normalize_show(str(row.get("episode_title") or row.get("title") or ""))
    ):
        raise PublicTranscriptError("transcript detail episode title differs from exact search match")
    detail_duration = _duration_seconds(detail)
    if (detail_duration is not None
            and abs(detail_duration - duration) > 90.0):
        raise PublicTranscriptError("transcript detail duration differs from local audio")

    try:
        parsed = _segment_payload(detail, duration)
    except ValueError as exc:
        if "exceeds" in str(exc).casefold() and "duration" in str(exc).casefold():
            return {
                "status": "TRANSCRIPT_REJECTED_DURATION_MISMATCH",
                "show": str(row.get("show") or ""),
                "episode_title": str(row.get("episode_title") or row.get("title") or ""),
                "duration_seconds": duration,
                "reason": str(exc),
                "source": {
                    "type": "PodcastTranscript.ai public transcript library",
                    "url": str(candidate.get("source_url") or ""),
                    "api_url": detail_url,
                    "record_id": record_id,
                    "slug": slug,
                    "match_method": str(candidate.get("match_method") or ""),
                    "rss_enclosure_url": str(candidate.get("rss_enclosure_url") or ""),
                },
                "review_required": True,
                "chapter_artifact_created": False,
                "sidecar_written": False,
                "media_modified": False,
            }
        raise
    if parsed["segment_count"] < 1:
        raise PublicTranscriptError("retrieved transcript contains no usable text")
    transcript_text = "\n".join(segment["text"] for segment in parsed["segments"])
    return {
        "status": "TRANSCRIPT_FOUND_REVIEW_REQUIRED",
        "show": str(row.get("show") or ""),
        "episode_title": str(row.get("episode_title") or row.get("title") or ""),
        "duration_seconds": duration,
        "transcript_format": parsed["format"],
        "segment_count": parsed["segment_count"],
        "timecoded_segment_count": parsed["timecoded_segment_count"],
        "word_count": parsed["word_count"],
        "transcript_text_sha256": parsed["text_sha256"],
        "transcript_text": transcript_text,
        "segments": parsed["segments"],
        "source": {
            "type": "PodcastTranscript.ai public transcript library",
            "url": str(candidate.get("source_url") or ""),
            "api_url": detail_url,
            "record_id": record_id,
            "slug": slug,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "match_method": str(candidate.get("match_method") or ""),
            "rss_enclosure_url": str(candidate.get("rss_enclosure_url") or ""),
        },
        "review_required": True,
        "chapter_artifact_created": False,
        "sidecar_written": False,
        "media_modified": False,
    }


def discover(
    row: dict,
    timeout: int = 20,
    duration_tolerance: float = 90.0,
    *,
    feed_url: str = "",
    rss_enclosure_url: str = "",
) -> dict | None:
    """Convenience wrapper: exact public search followed by full transcript retrieval."""
    candidate = search_candidate(
        row, timeout, duration_tolerance,
        feed_url=feed_url, rss_enclosure_url=rss_enclosure_url,
    )
    if candidate is None:
        return None
    return fetch_transcript(candidate, row, timeout)
