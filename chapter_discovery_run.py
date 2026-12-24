#!/usr/bin/env python3
"""One-command chapter discovery built on chapter_batch_discovery.

Adds, without changing existing modules:
- each feed URL is downloaded at most once per run (temporary disk cache);
- feeds up to 64 MiB (the default 8 MiB limit rejects long-running shows);
- Podcasting 2.0 chapter JSON, tried before timestamped show notes;
- channel-title check before a feed is trusted;
- tallied failure reasons and full tracebacks.

Writes only a report and the success cache. Never writes sidecars or media.
"""
from __future__ import annotations

import argparse
import contextlib
import functools
import hashlib
import json
import re
import sys
import tempfile
import traceback
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import chapter_batch_discovery as discovery

MAX_FEED_BYTES = 64 * 1024 * 1024
_original_discover_rss = discovery.discover_rss


def _engine():
    return discovery.rss_chapter_preview.pod2m4b


@contextlib.contextmanager
def fetch_cache(max_bytes: int = MAX_FEED_BYTES):
    """Cache urlopen bodies (and failures) on disk and raise feed limits."""
    engine = _engine()
    real_open = urllib.request.urlopen
    saved = {}
    failures: dict[str, Exception] = {}
    with tempfile.TemporaryDirectory(prefix="pod2m4b.feeds.") as folder:
        def cached_open(request, *args, **kwargs):
            url = getattr(request, "full_url", request)
            if url in failures:
                raise RuntimeError(f"fetch already failed this run: {failures[url]}")
            path = Path(folder) / hashlib.sha256(url.encode("utf-8")).hexdigest()
            if not path.exists():
                partial = path.with_suffix(".partial")
                try:
                    size = 0
                    with real_open(request, *args, **kwargs) as response, partial.open("wb") as out:
                        while size <= max_bytes:
                            chunk = response.read(64 * 1024)
                            if not chunk:
                                break
                            out.write(chunk)
                            size += len(chunk)
                    partial.replace(path)
                except Exception as exc:
                    failures[url] = exc
                    raise
            return path.open("rb")

        overrides = {
            "_pod2m4b_preview_rss_matches": "max_bytes",
            "_pod2m4b_fetch_rss_notes": "max_bytes",
            "_pod2m4b_fetch_rss_chapter_text": "max_feed_bytes",
        }
        try:
            for name, keyword in overrides.items():
                saved[name] = getattr(engine, name)
                setattr(engine, name, functools.partial(saved[name], **{keyword: max_bytes}))
            urllib.request.urlopen = cached_open
            yield
        finally:
            urllib.request.urlopen = real_open
            for name, function in saved.items():
                setattr(engine, name, function)


def discover_rss(row: dict, feed_url: str, timeout: int) -> dict | None:
    """Use publisher chapter JSON when present, else timestamped show notes."""
    engine = _engine()
    title = str(row.get("episode_title") or row.get("title") or "").strip()
    preview = engine._pod2m4b_preview_rss_matches(feed_url, [title], timeout=timeout)
    matched = preview.get("matched", [])
    if (preview.get("complete") and not preview.get("ambiguous")
            and len(matched) == 1 and matched[0].get("has_chapters")):
        rss_date = str(matched[0].get("publication_date") or "").strip()
        audit_date = str(row.get("publication_date") or "").strip()
        if audit_date.casefold() in {"", "unknown date", "unknown", "none"}:
            audit_date = ""
        if audit_date and rss_date and rss_date != audit_date:
            raise RuntimeError(
                f"RSS publication date mismatch: audit={audit_date!r}, feed={rss_date!r}"
            )
        duration = float(row["duration_seconds"])
        try:
            text = engine._pod2m4b_fetch_rss_chapter_text(
                feed_url, title, duration, timeout=timeout
            )
            items = engine.timestamp_items(text, duration)
        except Exception as exc:
            print(f"CHAPTER_JSON_FAILED: {title}: {exc}", file=sys.stderr)
            items = []
        if len(items) >= 2 and items[0][0] == 0:
            return {
                "status": "CHAPTERS_FOUND",
                "show": str(row.get("show") or "").strip(),
                "episode_title": title,
                "duration_seconds": duration,
                "local_duration_seconds": duration,
                "source": {
                    "type": "RSS Podcasting 2.0 chapters JSON",
                    "url": feed_url,
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                    "match_method": "unique_exact_rss_episode_title",
                    "duration_basis": "timestamps_checked_against_verified_local_audio_duration",
                },
                "chapters": [
                    {"start_seconds": ms / 1000, "title": label} for ms, label in items
                ],
                "chapter_count": len(items),
                "review_required": True,
                "sidecar_written": False,
            }
    return _original_discover_rss(row, feed_url, timeout)


def show_key(name: object) -> str:
    text = str(name or "").casefold().replace("'", "").replace("\u2019", "")
    words = re.sub(r"[^a-z0-9]+", " ", text).split()
    if words[:1] == ["the"]:
        words = words[1:]
    if words[-1:] == ["podcast"]:
        words = words[:-1]
    return "".join(words)


def channel_title(feed_url: str, timeout: int) -> str:
    request = urllib.request.Request(feed_url, headers={"User-Agent": "pod2m4b/1.0"})
    stack: list[str] = []
    with urllib.request.urlopen(request, timeout=timeout) as response:
        for event, element in ET.iterparse(response, events=("start", "end")):
            name = element.tag.rsplit("}", 1)[-1].casefold()
            if event == "start":
                if name in ("item", "entry"):
                    break
                stack.append(name)
                continue
            stack.pop()
            if name == "title" and stack[-1:] in (["channel"], ["feed"]):
                return str(element.text or "").strip()
    return ""


def select_feeds(shows: list[str], explicit: dict[str, str], candidates: dict,
                 accepted: set[str], timeout: int) -> tuple[dict, list]:
    by_show = {}
    for item in candidates.get("shows", []):
        by_show[item.get("show")] = [c.get("feed_url") for c in item.get("candidates", [])]
    feeds, log = {}, []
    for show in shows:
        urls = [explicit[show]] if show in explicit else by_show.get(show, [])
        if not urls:
            log.append({"show": show, "status": "NO_FEED_SUPPLIED"})
        for url in filter(None, urls):
            try:
                title = channel_title(url, timeout)
            except Exception as exc:
                log.append({"show": show, "url": url, "status": "FEED_ERROR", "error": str(exc)})
                continue
            if show in accepted or (show_key(title) and show_key(title) == show_key(show)):
                feeds[show] = url
                log.append({"show": show, "url": url, "status": "ACCEPTED", "channel_title": title})
                break
            log.append({"show": show, "url": url, "status": "TITLE_MISMATCH", "channel_title": title})
    return feeds, log


def run(coverage: Path, explicit: dict, candidates: dict, accepted: set[str],
        cache: Path, limit: int, timeout: int) -> dict:
    rows = discovery.load_coverage(coverage)
    shows = sorted({r["show"] for r in rows if r.get("status") == "NEEDS_PUBLIC_DISCOVERY"})
    unknown = sorted(set(explicit) - set(shows))
    if unknown:
        raise ValueError(f"--feed show names not in the discovery queue: {unknown}")
    previous = discovery.discover_rss
    with fetch_cache():
        try:
            discovery.discover_rss = discover_rss
            feeds, log = select_feeds(shows, explicit, candidates, accepted, timeout)
            report = discovery.build_report(
                coverage, feeds, {}, cache, True, False, limit, "yt-dlp", timeout, 90.0
            )
        finally:
            discovery.discover_rss = previous
    report["feeds"] = log
    return report


def summarize(report: dict) -> str:
    lines = [f"QUEUED={report['queued_for_discovery']} PROCESSED={report['processed']}"]
    lines += [f"{status}={count}" for status, count in sorted(report["counts"].items())]
    for item in report["feeds"]:
        detail = item.get("channel_title") or item.get("error") or ""
        lines.append(f"FEED {item['status']}: {item['show']} | {detail}")
    reasons = Counter(
        error["error"].split(":")[0][:90]
        for row in report["episodes"] for error in row.get("errors", [])
    )
    lines += [f"REASON x{count}: {reason}" for reason, count in reasons.most_common(12)]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("coverage_json", type=Path)
    parser.add_argument("--candidates", type=Path,
                        help="JSON from pod2m4b --discover-rss-from-audit")
    parser.add_argument("--feed", action="append", default=[], metavar="SHOW=URL")
    parser.add_argument("--accept-title", action="append", default=[], metavar="SHOW",
                        help="trust this show's feed despite a different channel title")
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--timeout", type=int, default=45)
    args = parser.parse_args(argv)
    try:
        protected = {args.coverage_json.resolve(), args.cache.resolve()}
        if args.candidates:
            protected.add(args.candidates.resolve())
        if args.report.resolve() in protected:
            raise ValueError("--report must differ from the input and cache files")
        candidates = (json.loads(args.candidates.read_text(encoding="utf-8"))
                      if args.candidates else {})
        report = run(args.coverage_json, discovery.parse_feeds(args.feed), candidates,
                     set(args.accept_title), args.cache, args.limit, args.timeout)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(summarize(report))
        print(f"REPORT={args.report}")
        return 0
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
