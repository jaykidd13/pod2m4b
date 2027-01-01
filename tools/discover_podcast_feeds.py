#!/usr/bin/env python3
"""Discover Apple-listed podcast RSS candidates and verify exact episode matches.

Input is a small JSON manifest supplied by the user. No audio or local paths are
read. Candidate feeds are never added to the production catalog automatically.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.parse
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import publication_dates as dates


def _apple_candidates(show: str) -> list[dict]:
    query = urllib.parse.urlencode({"term": show, "entity": "podcast", "limit": 25})
    payload = json.loads(dates._fetch("https://itunes.apple.com/search?" + query))
    candidates = []
    seen = set()
    for item in payload.get("results", []):
        feed = str(item.get("feedUrl") or "").strip()
        if not feed or feed in seen:
            continue
        seen.add(feed)
        candidates.append({
            "feed_url": feed,
            "podcast_title": str(item.get("collectionName") or ""),
            "artist": str(item.get("artistName") or ""),
        })
    return candidates



class _RSSLinkParser(HTMLParser):
    """Collect standard RSS/Atom autodiscovery links from publisher pages."""
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag.casefold() != "link":
            return
        attrs = {str(k).casefold(): str(v or "") for k, v in attrs}
        rel = {part.casefold() for part in attrs.get("rel", "").split()}
        media_type = attrs.get("type", "").casefold()
        href = attrs.get("href", "").strip()
        if ("alternate" in rel and href and
                media_type in ("application/rss+xml", "application/atom+xml", "application/xml")):
            self.links.append(href)


def _publisher_candidates(website_url: str) -> list[dict]:
    """Discover RSS feeds directly from the show's/publisher's own website."""
    if not website_url:
        return []
    page = dates._fetch(website_url).decode("utf-8", errors="replace")
    parser = _RSSLinkParser()
    parser.feed(page)
    candidates = []
    seen = set()
    for href in parser.links:
        feed = urllib.parse.urljoin(website_url, href)
        if not feed.startswith("https://") or feed in seen:
            continue
        seen.add(feed)
        candidates.append({
            "feed_url": feed,
            "podcast_title": "Publisher website RSS autodiscovery",
            "artist": "",
            "discovery_source": "publisher_website",
        })
    return candidates


def analyze_show(show_entry: dict) -> dict:
    show = str(show_entry.get("show") or "").strip()
    episodes = show_entry.get("episodes")
    if not show or not isinstance(episodes, list) or not episodes:
        raise ValueError("each show requires a non-empty show name and episodes array")
    normalized_episodes = []
    for episode in episodes:
        if not isinstance(episode, dict) or not str(episode.get("title") or "").strip():
            raise ValueError(f"{show}: each episode requires a title")
        normalized_episodes.append({
            "title": str(episode["title"]).strip(),
            "guid": str(episode.get("guid") or "").strip(),
            "enclosure_url": str(episode.get("enclosure_url") or "").strip(),
        })

    result = {"show": show, "status": "NO_MATCH", "candidates": []}
    candidates = []
    discovery_errors = []
    # Start with the broad public directory; use the publisher's own site
    # as the only additional discovery source when a URL is supplied.
    try:
        candidates.extend(_apple_candidates(show))
    except Exception as exc:
        discovery_errors.append({"source": "apple_search", "error": type(exc).__name__})
    website_url = str(show_entry.get("website_url") or "").strip()
    if website_url:
        try:
            candidates.extend(_publisher_candidates(website_url))
        except Exception as exc:
            discovery_errors.append({"source": "publisher_website", "error": type(exc).__name__})
    unique = {}
    for candidate in candidates:
        unique.setdefault(candidate["feed_url"], candidate)
    candidates = list(unique.values())
    if not candidates and discovery_errors:
        result["status"] = "LOOKUP_ERROR"
        result["discovery_errors"] = discovery_errors
        return result

    for candidate in candidates:
        item = {**candidate, "status": "CANDIDATE_ONLY", "matches": [], "unmatched": []}
        try:
            feed_items = dates._rss_feed_items(candidate["feed_url"])
            for episode_index, episode in enumerate(normalized_episodes):
                match = dates._match_rss_item(
                    feed_items, episode["title"], guid=episode["guid"],
                    enclosure_url=episode["enclosure_url"],
                )
                if match:
                    item["matches"].append({
                        "episode_index": episode_index,
                        "episode_title": episode["title"],
                        "guid": episode["guid"],
                        "enclosure_url": episode["enclosure_url"],
                        "publication_date": match["date"],
                        "raw_publication_date": match["raw"],
                        "identity_match": match["match"],
                    })
                else:
                    same_title = [
                        row for row in feed_items
                        if dates.normalize_title(row.get("title")) ==
                           dates.normalize_title(episode["title"])
                    ]
                    item["unmatched"].append({
                        "episode_index": episode_index,
                        "episode_title": episode["title"],
                        "guid": episode["guid"],
                        "enclosure_url": episode["enclosure_url"],
                        "status": "AMBIGUOUS" if len(same_title) > 1 else "NO_MATCH",
                    })
            if item["matches"]:
                item["status"] = "VERIFIED"
                result["status"] = "VERIFIED"
        except Exception as exc:
            item["status"] = "LOOKUP_ERROR"
            item["error"] = type(exc).__name__
        result["candidates"].append(item)

    # Aggregate episode outcomes across all candidate feeds. A single match
    # must never make a multi-episode show look completely verified.
    matched_indices = {
        match["episode_index"]
        for candidate in result["candidates"]
        for match in candidate["matches"]
    }
    unmatched_indices = [
        index for index in range(len(normalized_episodes))
        if index not in matched_indices
    ]
    unmatched = [normalized_episodes[index]["title"] for index in unmatched_indices]
    # Preserve stable per-episode identity in the machine-readable report.
    # The legacy title-only list remains for existing consumers.
    result["unmatched_episode_records"] = [
        {
            "episode_index": index,
            "episode_title": normalized_episodes[index]["title"],
            "guid": normalized_episodes[index]["guid"],
            "enclosure_url": normalized_episodes[index]["enclosure_url"],
        }
        for index in unmatched_indices
    ]
    result["verified_episode_count"] = len(matched_indices)
    result["total_episode_count"] = len(normalized_episodes)
    result["unmatched_episodes"] = unmatched
    if not candidates:
        result["status"] = "LOOKUP_ERROR" if discovery_errors else "NO_CANDIDATE_FEEDS"
    elif len(matched_indices) == len(normalized_episodes):
        result["status"] = "VERIFIED"
    elif matched_indices:
        result["status"] = "PARTIAL_MATCH"
    else:
        result["status"] = "NO_MATCH"
    if discovery_errors:
        result["discovery_errors"] = discovery_errors
    return result


def _safe_identity_reference(value: str) -> str:
    """Render a stable host/path hint without leaking URL credentials or query tokens."""
    value = str(value or "").strip()
    if not value:
        return "(missing)"
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme and parsed.netloc:
        host = parsed.hostname or "(unknown-host)"
        if parsed.port:
            host = f"{host}:{parsed.port}"
        return host + (parsed.path or "/")
    return value[:160]


def format_held_episode(record: dict) -> str:
    """Compact identity line for unmatched episodes; never print signed URL queries."""
    index = record.get("episode_index", "?")
    title = str(record.get("episode_title") or "(untitled)")
    guid = _safe_identity_reference(record.get("guid", ""))
    enclosure = _safe_identity_reference(record.get("enclosure_url", ""))
    return f"HELD[{index}]: {title} | guid={guid} | enclosure={enclosure}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, help="JSON file with show and episode titles/identifiers")
    parser.add_argument("--output", default="feed-discovery-report.json")
    args = parser.parse_args()
    with open(args.manifest, encoding="utf-8") as handle:
        manifest = json.load(handle)
    shows = manifest.get("shows") if isinstance(manifest, dict) else None
    if not isinstance(shows, list) or not shows:
        parser.error("manifest must contain a non-empty 'shows' array")

    report = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "policy": "Exact GUID/enclosure/unique-title matches only; no automatic catalog updates.",
        "shows": [analyze_show(entry) for entry in shows],
    }
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False)
        handle.write("\n")

    for show in report["shows"]:
        verified = sum(len(c["matches"]) for c in show["candidates"])
        print(f'{show["status"]}: {show["show"]} | candidate_feeds={len(show["candidates"])} | verified_episode_matches={verified}')
        for candidate in show["candidates"]:
            print(f'  {candidate["status"]}: {candidate["podcast_title"] or "(untitled)"} | {candidate["feed_url"]}')
            for match in candidate["matches"]:
                print(f'    VERIFIED: {match["episode_title"]} | {match["publication_date"]} | {match["identity_match"]}')
        for record in show.get("unmatched_episode_records", []):
            print("  " + format_held_episode(record))
    print(f"REPORT={args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
