#!/usr/bin/env python3
"""One-command chapter discovery built on chapter_batch_discovery.

Adds, without changing existing modules:
- each feed URL is downloaded at most once per run (temporary disk cache);
- feeds up to 64 MiB (the default 8 MiB limit rejects long-running shows);
- strictly validated Podcasting 2.0 chapter JSON, then timestamped show notes;
- a feed is trusted only when exactly one URL matches the show;
- tallied results and failure reasons.

Writes only a report, plus the success cache when --save-cache is given.
Never writes sidecars or media.
"""
from __future__ import annotations

import argparse
import contextlib
import functools
import hashlib
import json
import math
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
JSON_SOURCE = "RSS Podcasting 2.0 chapters JSON"
_original_discover_rss = discovery.discover_rss
_opened: list[str] = []
# Exact episode descriptions already inspected and proven to contain no
# timestamp lines. Keep checking structured RSS chapters and linked publisher
# pages, but do not parse the same ordinary RSS description again.
KNOWN_NO_RSS_TIMESTAMPS: set[tuple[str, str]] = set()



class FeedTooLarge(RuntimeError):
    pass


def _engine():
    return discovery.rss_chapter_preview.pod2m4b


@contextlib.contextmanager
def fetch_cache(max_bytes: int = MAX_FEED_BYTES):
    """Cache complete downloads for this run and raise the engine's feed limits.

    A failed URL is not retried until the next run. Partial files are removed.
    """
    engine = _engine()
    real_open = urllib.request.urlopen
    saved = {}
    failures: dict[str, str] = {}
    cache_root = Path.home() / ".cache" / "pod2m4b"
    cache_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="pod2m4b.feeds.", dir=str(cache_root)
    ) as folder:
        def cached_open(request, *args, **kwargs):
            url = getattr(request, "full_url", request)
            _opened.append(url)
            if url in failures:
                raise RuntimeError(f"fetch already failed this run: {failures[url]}")
            path = Path(folder) / hashlib.sha256(url.encode("utf-8")).hexdigest()
            if not path.exists():
                partial = path.with_suffix(".partial")
                try:
                    size = 0
                    with real_open(request, *args, **kwargs) as response, partial.open("wb") as out:
                        while True:
                            chunk = response.read(min(64 * 1024, max_bytes - size + 1))
                            if not chunk:
                                break
                            size += len(chunk)
                            if size > max_bytes:
                                raise FeedTooLarge(f"download exceeds {max_bytes} bytes")
                            out.write(chunk)
                    partial.replace(path)
                except Exception as exc:
                    partial.unlink(missing_ok=True)
                    failures[url] = str(exc)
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
                # One byte of headroom: the engine treats reaching its limit as failure.
                setattr(engine, name, functools.partial(saved[name], **{keyword: max_bytes + 1}))
            urllib.request.urlopen = cached_open
            yield
        finally:
            urllib.request.urlopen = real_open
            for name, function in saved.items():
                setattr(engine, name, function)
            _opened.clear()


def strict_chapters(payload: bytes, duration: float) -> list[dict]:
    """Reject the whole chapter file if any entry is wrong."""
    data = json.loads(payload.decode("utf-8"))
    entries = data.get("chapters") if isinstance(data, dict) else None
    if not isinstance(entries, list) or len(entries) < 2:
        raise ValueError("fewer than two chapters")
    chapters, previous = [], -1
    for entry in entries:
        start = entry.get("startTime") if isinstance(entry, dict) else None
        title = " ".join(str(entry.get("title") or "").split()) if isinstance(entry, dict) else ""
        if (not isinstance(start, (int, float)) or isinstance(start, bool)
                or not math.isfinite(start) or start < 0 or start >= duration - 0.25):
            raise ValueError(f"invalid or out-of-range startTime: {start!r}")
        if not title:
            raise ValueError("empty chapter title")
        milliseconds = round(start * 1000)
        if milliseconds <= previous:
            raise ValueError("timestamps are not strictly increasing")
        previous = milliseconds
        chapters.append({"start_seconds": milliseconds / 1000, "title": title})
    if chapters[0]["start_seconds"] != 0:
        raise ValueError("first chapter does not start at zero")
    return chapters


def discover_rss(row: dict, feed_url: str, timeout: int) -> dict | None:
    """Use publisher chapter JSON when valid, else timestamped show notes."""
    key = (
        discovery.identity(row.get("show")),
        discovery.identity(row.get("episode_title", row.get("title"))),
    )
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
            _opened.clear()
            engine._pod2m4b_fetch_rss_chapter_text(feed_url, title, duration, timeout=timeout)
            urls = [url for url in _opened if url != feed_url]
            if not urls:
                raise ValueError("no chapter file URL")
            with urllib.request.urlopen(urllib.request.Request(urls[-1]), timeout=timeout) as response:
                chapters = strict_chapters(response.read(), duration)
        except Exception as exc:
            print(f"CHAPTER_JSON_REJECTED: {title}: {exc}", file=sys.stderr)
        else:
            return {
                "status": "CHAPTERS_FOUND",
                "show": str(row.get("show") or "").strip(),
                "episode_title": title,
                "duration_seconds": duration,
                "local_duration_seconds": duration,
                "source": {
                    "type": JSON_SOURCE,
                    "url": feed_url,
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                    "match_method": "unique_exact_rss_episode_title",
                    "duration_basis": "timestamps_checked_against_verified_local_audio_duration",
                },
                "chapters": chapters,
                "chapter_count": len(chapters),
                "review_required": True,
                "sidecar_written": False,
            }
    # Skip only the ordinary description parse, never the structured check above.
    if key in KNOWN_NO_RSS_TIMESTAMPS:
        return None
    return _original_discover_rss(row, feed_url, timeout)


def show_key(name: object) -> str:
    """Share the same canonicalization used for Apple catalog matching."""
    from rss_show_matching import normalize_show_name
    return normalize_show_name(name)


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
                 accepted: set[str], timeout: int, cached: dict | None = None) -> tuple[dict, list]:
    by_show = {}
    for item in candidates.get("shows", []):
        by_show[item.get("show")] = list(item.get("candidates", []))
    feeds, log = {}, []
    cached = cached or {}
    for show in shows:
        # A prior successful chapter-cache record proves this feed matched an
        # exact episode title and publication date. Reuse the mapping, while
        # discover_rss still verifies each newly processed episode.
        if show in cached and show not in explicit:
            feeds[show] = cached[show]
            log.append({"show": show, "url": cached[show],
                        "status": "CACHED_VERIFIED_MAPPING"})
            continue
        candidate_items = by_show.get(show, [])
        # Apple already supplies the catalog title. Prefer those exact-title
        # candidates before opening feed URLs; if none are exact, retain the
        # full candidate set and let the feed's own channel title decide.
        exact_catalog = [
            item for item in candidate_items
            if show_key(item.get("podcast_title", "")) == show_key(show)
        ]
        if exact_catalog:
            # Check every exact-title feed so duplicate catalog entries remain
            # explicitly ambiguous; avoid downloading every weak substring hit.
            candidate_items = exact_catalog
        else:
            candidate_items = candidate_items[:3]
        candidate_urls = [item.get("feed_url") for item in candidate_items]
        urls = [explicit[show]] if show in explicit else candidate_urls
        urls = list(dict.fromkeys(url for url in urls if url))
        if not urls:
            log.append({"show": show, "status": "NO_FEED_SUPPLIED"})
            continue
        matches, readable = [], []
        for url in urls:
            try:
                title = channel_title(url, timeout)
            except Exception as exc:
                log.append({"show": show, "url": url, "status": "FEED_ERROR", "error": str(exc)})
                continue
            readable.append((url, title))
            if show_key(title) and show_key(title) == show_key(show):
                matches.append((url, title))
        # An alternate-title approval applies only when there is a single URL.
        if not matches and show in accepted and len(urls) == 1:
            matches = readable
        if len(matches) == 1:
            url, title = matches[0]
            feeds[show] = url
            log.append({"show": show, "url": url, "status": "ACCEPTED", "channel_title": title})
        elif matches:
            log.append({"show": show, "status": "AMBIGUOUS_FEED",
                        "urls": [url for url, _title in matches]})
        else:
            for url, title in readable:
                log.append({"show": show, "url": url, "status": "TITLE_MISMATCH",
                            "channel_title": title})
    return feeds, log


def run(coverage: Path, explicit: dict, candidates: dict, accepted: set[str],
        cache: Path, limit: int, timeout: int, save_cache: bool = False,
        youtube_map: dict | None = None,
        public_descriptions: dict | None = None) -> dict:
    rows = discovery.load_coverage(coverage)
    queue = discovery.prioritize_discovery_rows(
        [r for r in rows if r.get("status") == "NEEDS_PUBLIC_DISCOVERY"], coverage
    )
    all_shows = {r["show"] for r in queue}
    unknown = sorted(set(explicit) - all_shows)
    if unknown:
        raise ValueError(f"--feed show names not in the discovery queue: {unknown}")
    # Feed preflight must respect the same episode limit as discovery. Otherwise
    # a 10-episode smoke test can still download candidate feeds for every show.
    selected_queue = queue[:limit]
    shows = sorted({r["show"] for r in selected_queue})
    previous = discovery.discover_rss
    cached_url_sets: dict[str, set[str]] = {}
    for result in discovery.load_cache(cache).values():
        source = result.get("source") or {}
        show = str(result.get("show") or "").strip()
        url = str(source.get("url") or "").strip()
        source_type = str(source.get("type") or "")
        if (show in shows and url.startswith(("http://", "https://"))
                and source_type.startswith("RSS")):
            cached_url_sets.setdefault(show, set()).add(url)
    # Reuse only an unambiguous previously successful feed mapping.
    cached_feeds = {
        show: next(iter(urls)) for show, urls in cached_url_sets.items()
        if len(urls) == 1
    }
    with fetch_cache():
        try:
            discovery.discover_rss = discover_rss
            feeds, log = select_feeds(shows, explicit, candidates, accepted, timeout,
                                      cached_feeds)
            report = discovery.build_report(
                coverage, feeds, youtube_map or {}, cache, save_cache, False,
                limit, "yt-dlp", timeout, 90.0, public_descriptions or {},
            )
        finally:
            discovery.discover_rss = previous
    report["feeds"] = log
    report["episodes_without_verified_feed"] = sum(r["show"] not in feeds for r in selected_queue)
    return report


def summarize(report: dict) -> str:
    episodes = report["episodes"]
    new_records = sum(
        report["cache_mode"] == "READ_WRITE" and e["status"] == "CHAPTERS_FOUND"
        and e["cache_status"] == "MISS" for e in episodes
    )
    lines = [
        f"CACHE_MODE={report['cache_mode']}",
        f"QUEUED={report['queued_for_discovery']} PROCESSED={report['processed']} "
        f"DEFERRED={report['deferred_for_resume']}",
        f"CACHE_HITS={sum(e['cache_status'] == 'HIT' for e in episodes)} "
        f"NEW_CACHE_RECORDS={new_records}",
        f"EPISODES_WITHOUT_VERIFIED_FEED={report['episodes_without_verified_feed']}",
        "SIDECARS_WRITTEN=0 MEDIA_MODIFIED=0",
    ]
    lines += [f"{status}={count}" for status, count in sorted(report["counts"].items())]
    sources = Counter(e["source"]["type"] for e in episodes if e["status"] == "CHAPTERS_FOUND")
    lines += [f"SOURCE x{count}: {name}" for name, count in sources.most_common()]
    for item in report["feeds"]:
        detail = item.get("channel_title") or item.get("error") or ""
        lines.append(f"FEED {item['status']}: {item['show']} | {detail}")
    reasons = Counter(
        error["error"].split(":")[0][:90] for e in episodes for error in e.get("errors", [])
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
                        help="trust a single feed URL despite a different channel title")
    parser.add_argument("--youtube-map", type=Path,
                        help="JSON: exact show -> exact episode title -> {url, video_title}")
    parser.add_argument("--description-map", type=Path,
                        help="JSON: curated public descriptions keyed by exact show and episode title")
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--save-cache", action="store_true",
                        help="append found chapters to --cache; default is read-only")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--timeout", type=int, default=45)
    args = parser.parse_args(argv)
    try:
        protected = {args.coverage_json.resolve(), args.cache.resolve()}
        if args.youtube_map:
            protected.add(args.youtube_map.resolve())
        if args.description_map:
            protected.add(args.description_map.resolve())
        if args.candidates:
            protected.add(args.candidates.resolve())
        if args.report.resolve() in protected:
            raise ValueError("--report must differ from the input and cache files")
        candidates = (json.loads(args.candidates.read_text(encoding="utf-8"))
                      if args.candidates else {})
        youtube_map = discovery.load_youtube_map(args.youtube_map)
        public_descriptions = discovery.load_public_description_map(args.description_map)
        report = run(args.coverage_json, discovery.parse_feeds(args.feed), candidates,
                     set(args.accept_title), args.cache, args.limit, args.timeout,
                     args.save_cache, youtube_map, public_descriptions)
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
