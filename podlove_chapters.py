#!/usr/bin/env python3
"""Strict, dependency-free Podlove Simple Chapters (PSC) feed parser.

The format rules follow the Podlove Simple Chapters specification. The
validation model was cross-checked against podcast-chapter-tools (Apache-2.0),
without importing its runtime dependencies.
"""
from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree

PSC_NAMESPACE = "http://podlove.org/simple-chapters"
PSC = "{" + PSC_NAMESPACE + "}"
ATOM = "{http://www.w3.org/2005/Atom}"
PSC_REL = PSC_NAMESPACE
_SPACE = re.compile(r"\s+")


def identity(value: object) -> str:
    """Normalize exact feed-title comparisons without fuzzy matching."""
    return _SPACE.sub(" ", str(value or "")).strip().casefold()


def parse_npt(value: object) -> float:
    """Parse Podlove Normal Play Time as seconds, retaining fractions."""
    if isinstance(value, bool):
        raise ValueError("boolean is not a chapter timestamp")
    if isinstance(value, (int, float, Decimal)):
        try:
            seconds = Decimal(str(value))
        except InvalidOperation as exc:
            raise ValueError(f"invalid NPT timestamp: {value!r}") from exc
    else:
        raw = str(value or "").strip()
        if raw.lower().startswith("npt="):
            raw = raw[4:].strip()
        parts = raw.split(":")
        if not 1 <= len(parts) <= 3 or any(not part for part in parts):
            raise ValueError(f"invalid NPT timestamp: {value!r}")
        try:
            numbers = [Decimal(part) for part in parts]
        except InvalidOperation as exc:
            raise ValueError(f"invalid NPT timestamp: {value!r}") from exc
        if any(not number.is_finite() or number < 0 for number in numbers):
            raise ValueError(f"invalid NPT timestamp: {value!r}")
        if len(numbers) == 1:
            seconds = numbers[0]
        elif len(numbers) == 2:
            minutes, second_part = numbers
            if second_part >= 60:
                raise ValueError(f"invalid NPT seconds: {value!r}")
            seconds = minutes * 60 + second_part
        else:
            hours, minutes, second_part = numbers
            if minutes >= 60 or second_part >= 60:
                raise ValueError(f"invalid NPT component: {value!r}")
            seconds = hours * 3600 + minutes * 60 + second_part
    if not seconds.is_finite() or seconds < 0:
        raise ValueError(f"invalid NPT timestamp: {value!r}")
    result = float(seconds)
    if not math.isfinite(result):
        raise ValueError(f"invalid NPT timestamp: {value!r}")
    return result


def _chapter_elements(container: ElementTree.Element) -> list[dict]:
    entries = []
    for element in list(container):
        if element.tag != PSC + "chapter":
            continue
        title = _SPACE.sub(" ", str(element.attrib.get("title") or "")).strip()
        start_raw = element.attrib.get("start")
        if start_raw is None or not title:
            raise ValueError("PSC chapter requires start and title attributes")
        chapter = {
            "start_seconds": parse_npt(start_raw),
            "title": title,
        }
        href = str(element.attrib.get("href") or "").strip()
        image = str(element.attrib.get("image") or "").strip()
        if href:
            chapter["url"] = href
        if image:
            chapter["image"] = image
        entries.append(chapter)
    return entries


def validate_chapters(chapters: list[dict], duration_seconds: float) -> list[dict]:
    """Validate and chronologically normalize PSC chapters against local audio."""
    if (isinstance(duration_seconds, bool)
            or not isinstance(duration_seconds, (int, float))
            or not math.isfinite(float(duration_seconds))
            or float(duration_seconds) <= 0):
        raise ValueError("local audio duration must be finite and positive")
    if len(chapters) < 2:
        raise ValueError("PSC requires at least two usable chapters")
    ordered = sorted(chapters, key=lambda item: item["start_seconds"])
    previous = -1.0
    for index, chapter in enumerate(ordered, 1):
        start = float(chapter["start_seconds"])
        if not math.isfinite(start) or start < 0 or start >= duration_seconds - 0.25:
            raise ValueError(f"PSC chapter {index} is outside local audio duration")
        if start <= previous:
            raise ValueError("PSC chapter timestamps must be unique")
        previous = start
    if ordered[0]["start_seconds"] != 0:
        raise ValueError("first PSC chapter must start at zero")
    return ordered


def parse_psc_document(payload: bytes | str, duration_seconds: float) -> list[dict]:
    """Parse an external PSC XML document, without performing network I/O."""
    try:
        root = ElementTree.fromstring(payload)
    except ElementTree.ParseError as exc:
        raise ValueError(f"invalid PSC XML: {exc}") from exc
    if root.tag != PSC + "chapters":
        raise ValueError("external chapter document is not a PSC chapters element")
    return validate_chapters(_chapter_elements(root), duration_seconds)


def _feed_items(root: ElementTree.Element) -> list[ElementTree.Element]:
    return [
        element for element in root.iter()
        if element.tag.rsplit("}", 1)[-1].casefold() in {"item", "entry"}
    ]


def parse_feed_episode(
    feed_payload: bytes | str,
    episode_title: str,
    duration_seconds: float,
    *,
    expected_guid: str = "",
) -> dict | None:
    """Return strict inline PSC chapters for one unique exact-title feed item.

    Duplicate exact titles are held. If expected_guid is supplied, the item
    must expose the same GUID/ID; title-only fallback is not allowed.
    """
    try:
        root = ElementTree.fromstring(feed_payload)
    except ElementTree.ParseError as exc:
        raise ValueError(f"invalid podcast feed XML: {exc}") from exc
    wanted = identity(episode_title)
    if not wanted:
        raise ValueError("episode title is required")
    items = [
        item for item in _feed_items(root)
        if identity(next((child.text for child in item
                          if child.tag.rsplit("}", 1)[-1].casefold() == "title"), "")) == wanted
    ]
    if len(items) > 1:
        raise ValueError("duplicate exact episode titles in feed")
    if not items:
        return None
    item = items[0]
    guid = next((str(child.text or "").strip() for child in item
                 if child.tag.rsplit("}", 1)[-1].casefold() in {"guid", "id"}), "")
    if expected_guid and guid != expected_guid:
        raise ValueError("episode GUID does not match the requested identity")
    containers = [child for child in item if child.tag == PSC + "chapters"]
    if len(containers) > 1:
        raise ValueError("multiple PSC chapters containers on one episode")
    if not containers:
        return None
    chapters = validate_chapters(
        _chapter_elements(containers[0]), duration_seconds
    )
    return {
        "episode_title": str(episode_title).strip(),
        "guid": guid,
        "chapters": chapters,
        "chapter_count": len(chapters),
        "match_method": "unique_exact_episode_title_and_guid" if expected_guid
                        else "unique_exact_episode_title",
        "source_type": "Podlove Simple Chapters (PSC)",
    }


def external_psc_url(feed_payload: bytes | str) -> str | None:
    """Find a feed-level external PSC link only for single-item feeds.

    PSC's external-link relation is feed/channel scoped rather than episode
    scoped. A multi-item feed cannot safely assign one such file to an episode.
    """
    try:
        root = ElementTree.fromstring(feed_payload)
    except ElementTree.ParseError as exc:
        raise ValueError(f"invalid podcast feed XML: {exc}") from exc
    if len(_feed_items(root)) != 1:
        return None
    links = [
        element for element in root.iter()
        if element.tag == ATOM + "link"
        and element.attrib.get("rel") == PSC_REL
    ]
    if len(links) > 1:
        raise ValueError("multiple external PSC links in single-item feed")
    if not links:
        return None
    href = str(links[0].attrib.get("href") or "").strip()
    if not href.lower().startswith("https://"):
        raise ValueError("external PSC URL must use HTTPS")
    return href
