#!/usr/bin/env python3
"""Bounded, free official episode-page timestamp discovery (read-only)."""
from __future__ import annotations
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import urlparse

# Same bound as chapter_discovery_run: long-running shows exceed 8 MiB.
MAX_FEED = 64 * 1024 * 1024
MAX_PAGE = 2 * 1024 * 1024
TS = re.compile(
    r"(?m)^[^\S\n]*(?P<t>(?:\d{1,2}:)?\d{1,2}:\d{2})"
    r"(?:[^\S\n]*[-–—|:][^\S\n]*|[^\S\n]+)"
    r"(?P<label>[^\r\n]{2,180}?)[^\S\n]*\r?$"
)
BLOCK_TAGS = {"p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "section", "tr"}
SKIP_TAGS = {"script", "style", "noscript", "template"}

class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.title_depth = 0
        self.skip_depth = 0
        self.title_parts = []
    def handle_starttag(self, tag, attrs):
        if tag in SKIP_TAGS:
            self.skip_depth += 1
        if tag == "br" or tag in BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "title":
            self.title_depth += 1
    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self.skip_depth:
            self.skip_depth -= 1
        if tag in BLOCK_TAGS or tag == "title":
            self.parts.append("\n")
        if tag == "title" and self.title_depth:
            self.title_depth -= 1
    def handle_data(self, data):
        if self.skip_depth:
            return
        self.parts.append(data)
        if self.title_depth:
            self.title_parts.append(data)

def _get(url: str, timeout: int, cap: int) -> bytes:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("source URL is not HTTP(S)")
    request = urllib.request.Request(url, headers={"User-Agent": "pod2m4b/1.0 (public chapter recovery)"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(cap + 1)
    if len(data) > cap:
        raise ValueError(f"source exceeds {cap} byte safety limit")
    return data

def _seconds(value: str) -> int:
    bits = [int(x) for x in value.split(":")]
    if any(bit >= 60 for bit in bits[1:]):
        raise ValueError(f"invalid timestamp: {value}")
    total = 0
    for bit in bits:
        total = total * 60 + bit
    return total

def _title_matches(title: str, page_title: str) -> bool:
    """Whole-phrase match, so 'Episode 1' does not accept 'Episode 10'."""
    pattern = r"(?<!\w)" + re.escape(title.casefold()) + r"(?!\w)"
    return re.search(pattern, page_title.casefold()) is not None

class OfficialPageValidationError(ValueError):
    """Typed failure with a stable machine-readable review reason."""
    def __init__(self, reason_code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.reason_code = reason_code
        self.details = details or {}


def discover(row: dict, feed_url: str, timeout: int = 15) -> dict | None:
    """Find timestamped notes on the exact RSS episode's linked official page."""
    title = " ".join(str(row.get("episode_title") or row.get("title") or "").split())
    if not title or not feed_url:
        return None
    root = ET.fromstring(_get(feed_url, timeout, MAX_FEED))
    matches = []
    for item in root.iter():
        if item.tag.rsplit("}", 1)[-1].lower() not in {"item", "entry"}:
            continue
        fields = {}
        for child in item:
            key = child.tag.rsplit("}", 1)[-1].lower()
            if key == "link":
                if child.attrib.get("rel", "alternate") != "alternate":
                    continue
                href = child.attrib.get("href") or (child.text or "").strip()
                if href:
                    fields.setdefault("link", href)
            elif key not in fields:
                fields[key] = "".join(child.itertext()).strip()
        if " ".join(fields.get("title", "").split()).casefold() == title.casefold():
            matches.append(fields)
    if len(matches) != 1:
        if len(matches) > 1:
            raise ValueError("official-page lookup blocked: duplicate exact RSS episode title")
        return None
    item = matches[0]
    page_url = item.get("link", "")
    if not page_url:
        return None
    rss_date = item.get("pubdate") or item.get("published") or item.get("updated") or ""
    audit_date = str(row.get("publication_date") or "").strip()
    if audit_date and audit_date.casefold() not in {"unknown date", "unknown", "none"}:
        # Compare calendar date only; feed date formats vary.
        try:
            feed_date = parsedate_to_datetime(rss_date).date().isoformat()
        except Exception:
            feed_date = rss_date[:10]
        if feed_date and feed_date != audit_date[:10]:
            raise ValueError(f"official-page RSS date mismatch: audit={audit_date!r}, feed={feed_date!r}")
    parser = TextExtractor()
    parser.feed(_get(page_url, timeout, MAX_PAGE).decode("utf-8", "replace"))
    parser.close()
    page_title = " ".join("".join(parser.title_parts).split())
    chapters = []
    duration = float(row["duration_seconds"])
    for match in TS.finditer("".join(parser.parts)):
        start = _seconds(match.group("t"))
        label = " ".join(match.group("label").split()).strip(" -–—|:")
        if not label:
            continue
        # Never silently drop entries: a partial or mixed list is not trustworthy.
        if start >= duration - 0.25:
            raise OfficialPageValidationError("OFFICIAL_PAGE_TIMESTAMP_OUT_OF_RANGE", "official page timestamp exceeds local audio duration", {"timestamp_seconds": start, "duration_seconds": duration, "page_url": page_url})
        if chapters and start <= chapters[-1]["start_seconds"]:
            raise OfficialPageValidationError("OFFICIAL_PAGE_TIMESTAMP_ORDER", "official page timestamps are not strictly increasing", {"previous_seconds": chapters[-1]["start_seconds"], "timestamp_seconds": start, "page_url": page_url, "candidate_chapters": chapters + [{"start_seconds": float(start), "title": label}]})
        chapters.append({"start_seconds": float(start), "title": label})
    if page_title and not _title_matches(title, page_title):
        raise OfficialPageValidationError(
            "OFFICIAL_PAGE_TITLE_MISMATCH",
            f"official episode page title mismatch: {page_title!r}",
            {"page_title": page_title, "episode_title": title,
             "page_url": page_url, "candidate_chapters": chapters},
        )
    if len(chapters) < 2 or chapters[0]["start_seconds"] != 0:
        return None
    return {
        "status": "CHAPTERS_FOUND",
        "show": str(row.get("show") or ""),
        "episode_title": title,
        "duration_seconds": duration,
        "local_duration_seconds": duration,
        "source": {
            "type": "Official publisher episode page timestamps",
            "url": page_url,
            "rss_url": feed_url,
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "match_method": "unique_exact_rss_episode_title_and_page_title",
            "duration_basis": "timestamps_checked_against_verified_local_audio_duration",
        },
        "chapters": chapters,
        "chapter_count": len(chapters),
        "review_required": True,
        "sidecar_written": False,
    }
