#!/usr/bin/env python3
"""Dependency-free parser for publisher-posted podcast transcript formats.

Supports Podcasting 2.0 transcript payloads: WebVTT, SubRip/SRT, JSON
segments, HTML transcripts, and timestamp-prefixed plain text. This module
parses publisher content only; it does not create chapters or modify media.
"""
from __future__ import annotations

import hashlib
import html
import json
import math
import re
from html.parser import HTMLParser

MAX_TRANSCRIPT_BYTES = 16 * 1024 * 1024
_TIME = re.compile(
    r"^(?:(?P<h>\d{1,3}):)?(?P<m>\d{1,2}):"
    r"(?P<s>\d{2})(?:[.,](?P<ms>\d{1,3}))?$"
)
_ARROW = re.compile(
    r"^\s*(\d{1,3}:)?\d{1,2}:\d{2}[.,]\d{1,3}"
    r"\s*-->\s*(?:(?:\d{1,3}:)?\d{1,2}:\d{2}[.,]\d{1,3})"
)
_INLINE_TIME = re.compile(
    r"^\s*((?:\d{1,3}:)?\d{1,2}:\d{2}(?:[.,]\d{1,3})?)"
    r"\s*(?:[-–—|:]\s*|\s+)(.+?)\s*$"
)
_TAGS = re.compile(r"<[^>]*>")


def parse_timestamp(value: object) -> float:
    """Parse VTT/SRT/HTML transcript timecodes into seconds."""
    raw = str(value or "").strip()
    match = _TIME.fullmatch(raw)
    if not match:
        raise ValueError(f"invalid transcript timestamp: {value!r}")
    hours = int(match.group("h") or 0)
    minutes = int(match.group("m"))
    seconds = int(match.group("s"))
    milliseconds = (match.group("ms") or "").ljust(3, "0")
    if seconds >= 60 or (match.group("h") is not None and minutes >= 60):
        raise ValueError(f"invalid transcript timestamp component: {value!r}")
    result = hours * 3600 + minutes * 60 + seconds
    if milliseconds:
        result += int(milliseconds) / 1000
    return float(result)


def _clean_text(value: str) -> str:
    value = _TAGS.sub(" ", value)
    return " ".join(html.unescape(value).split())


def _validate_segments(segments: list[dict], duration_seconds: float | None) -> list[dict]:
    cleaned = []
    previous_start = -1.0
    for index, item in enumerate(segments, 1):
        start = item.get("start_seconds")
        end = item.get("end_seconds")
        text = _clean_text(str(item.get("text") or ""))
        if start is None or not text:
            continue
        if isinstance(start, bool) or not isinstance(start, (int, float)) or not math.isfinite(float(start)) or start < 0:
            raise ValueError(f"transcript segment {index} has invalid start time")
        start = float(start)
        if start < previous_start:
            raise ValueError("transcript segment starts are not chronological")
        if end is not None:
            if isinstance(end, bool) or not isinstance(end, (int, float)) or not math.isfinite(float(end)) or end <= start:
                raise ValueError(f"transcript segment {index} has invalid end time")
            end = float(end)
        if duration_seconds is not None:
            if (not math.isfinite(float(duration_seconds)) or duration_seconds <= 0
                    or start >= duration_seconds + 0.25
                    or (end is not None and end > duration_seconds + 0.25)):
                raise ValueError(f"transcript segment {index} exceeds local audio duration")
        cleaned.append({
            "start_seconds": start,
            "end_seconds": end,
            "text": text,
            "speaker": str(item.get("speaker") or "").strip(),
            "timecode_available": bool(item.get("timecode_available", True)),
        })
        previous_start = start
    return cleaned


def _parse_caption_blocks(text: str) -> list[dict]:
    segments = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("\r", "\n")):
        lines = [line.strip("\ufeff ") for line in block.split("\n") if line.strip()]
        if not lines or lines[0].startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
            continue
        timing_index = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if timing_index is None:
            continue
        timing = lines[timing_index].split("-->", 1)
        if len(timing) != 2:
            raise ValueError("malformed transcript cue timing")
        start = parse_timestamp(timing[0].strip().split()[0])
        end = parse_timestamp(timing[1].strip().split()[0])
        if end <= start:
            raise ValueError("transcript cue end must follow its start")
        body = " ".join(lines[timing_index + 1:])
        speaker = ""
        voice = re.match(r"<v(?:\.[^ >]+)?\s+([^>]+)>", body, re.IGNORECASE)
        if voice:
            speaker = voice.group(1).strip()
        segments.append({
            "start_seconds": start, "end_seconds": end,
            "text": body, "speaker": speaker,
        })
    return segments


class _TranscriptHTML(HTMLParser):
    """Extract Podcasting 2.0 HTML transcript time/cite/p structures."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.pending_time: float | None = None
        self.pending_speaker = ""
        self.current_tag = ""
        self.current_parts: list[str] = []
        self.segments: list[dict] = []
        self.all_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"time", "cite", "p"}:
            self.current_tag = tag
            self.current_parts = []

    def handle_data(self, data: str) -> None:
        self.all_text.append(data)
        if self.current_tag:
            self.current_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag != self.current_tag:
            return
        value = " ".join(" ".join(self.current_parts).split())
        if tag == "time" and value:
            try:
                self.pending_time = parse_timestamp(value)
            except ValueError:
                self.pending_time = None
        elif tag == "cite":
            self.pending_speaker = _clean_text(value).rstrip(":")
        elif tag == "p" and value:
            if self.pending_time is not None:
                self.segments.append({
                    "start_seconds": self.pending_time,
                    "end_seconds": None,
                    "text": value,
                    "speaker": self.pending_speaker,
                    "timecode_available": True,
                })
            self.pending_time = None
            self.pending_speaker = ""
        self.current_tag = ""
        self.current_parts = []


def _parse_json_transcript(text: str) -> list[dict]:
    payload = json.loads(text)
    rows = payload.get("segments") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError("JSON transcript must contain a segments array")
    result = []
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f"JSON transcript segment {index} is not an object")
        start = row.get("startTime", row.get("start_time", row.get("start")))
        if start is None:
            raise ValueError(f"JSON transcript segment {index} has no startTime")
        if isinstance(start, str):
            start = parse_timestamp(start)
        if isinstance(start, bool) or not isinstance(start, (int, float)):
            raise ValueError(f"JSON transcript segment {index} has invalid startTime")
        end = row.get("endTime", row.get("end_time", row.get("end")))
        if isinstance(end, str):
            end = parse_timestamp(end)
        result.append({
            "start_seconds": float(start),
            "end_seconds": float(end) if end is not None else None,
            "text": row.get("body", row.get("text", "")),
            "speaker": row.get("speaker", ""),
        })
    return result


def parse_transcript(
    payload: bytes | str,
    content_type: str,
    *,
    duration_seconds: float | None = None,
) -> dict:
    """Parse one already-downloaded publisher transcript without writing files."""
    if isinstance(payload, bytes):
        if len(payload) > MAX_TRANSCRIPT_BYTES:
            raise ValueError(f"transcript exceeds {MAX_TRANSCRIPT_BYTES} byte limit")
        raw = payload.decode("utf-8-sig", "replace")
    else:
        raw = str(payload)
        if len(raw.encode("utf-8")) > MAX_TRANSCRIPT_BYTES:
            raise ValueError(f"transcript exceeds {MAX_TRANSCRIPT_BYTES} byte limit")
    mime = str(content_type or "").split(";", 1)[0].strip().casefold()
    if mime in {"text/vtt", "application/vtt", "application/x-subrip", "application/srt", "text/srt"}:
        kind = "WEBVTT" if mime in {"text/vtt", "application/vtt"} else "SRT"
        segments = _parse_caption_blocks(raw)
    elif mime == "application/json":
        kind = "JSON"
        segments = _parse_json_transcript(raw)
    elif mime in {"text/html", "application/xhtml+xml"}:
        kind = "HTML"
        parser = _TranscriptHTML()
        parser.feed(raw)
        parser.close()
        segments = parser.segments
        if not segments:
            # Retain a useful text-only transcript result, but do not invent times.
            plain = _clean_text(" ".join(parser.all_text))
            segments = ([{"start_seconds": 0.0, "end_seconds": None,
                          "text": plain, "speaker": "", "timecode_available": False}] if plain else [])
    else:
        # Some publishers label valid SRT/VTT payloads as text/plain.
        if raw.lstrip("\\ufeff").startswith("WEBVTT") or re.search(
            r"(?m)^\\s*(?:\\d{1,3}:)?\\d{1,2}:\\d{2}[.,]\\d{1,3}\\s*-->",
            raw,
        ):
            kind = "WEBVTT" if raw.lstrip("\\ufeff").startswith("WEBVTT") else "SRT"
            segments = _parse_caption_blocks(raw)
        else:
            kind = "TEXT"
            segments = []
            for line in raw.splitlines():
                match = _INLINE_TIME.match(line)
                if match:
                    segments.append({
                        "start_seconds": parse_timestamp(match.group(1)),
                        "end_seconds": None,
                        "text": match.group(2),
                        "speaker": "",
                    })
            if not segments:
                plain = _clean_text(raw)
                if plain:
                    segments = [{"start_seconds": 0.0, "end_seconds": None,
                                 "text": plain, "speaker": "", "timecode_available": False}]
    segments = _validate_segments(segments, duration_seconds)
    transcript_text = "\n".join(item["text"] for item in segments)
    timed = [item for item in segments if item["timecode_available"]]
    return {
        "format": kind,
        "segment_count": len(segments),
        "timecoded_segment_count": len(timed),
        "word_count": len(transcript_text.split()),
        "first_start_seconds": timed[0]["start_seconds"] if timed else None,
        "last_end_seconds": max((item["end_seconds"] for item in timed\n                                 if item["end_seconds"] is not None), default=None),
        "text_sha256": hashlib.sha256(transcript_text.encode("utf-8")).hexdigest(),
        "segments": segments,
    }
