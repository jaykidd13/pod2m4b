"""Verified podcast publication-date recovery helpers.

Network access is bounded and optional. Every web result requires an exact episode
identity match; callers must hold episodes when no authoritative date is found.
"""
from __future__ import annotations

import datetime as dt
from functools import lru_cache
import email.utils
import hashlib
import html
import json
import os
import re
import socket
import ipaddress
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

USER_AGENT = "pod2m4b/1.0 (+https://github.com/jaykidd13/pod2m4b)"
MAX_BYTES = 16 * 1024 * 1024
TIMEOUT = 12


def normalize_title(value: str) -> str:
    value = html.unescape(str(value or "")).casefold()
    value = re.sub(r"\s+", " ", value).strip()
    return value


def parse_full_date(raw):
    """Accept complete ISO/RFC dates only; reject year/month-only values."""
    value = str(raw or "").strip()
    if not value:
        return None
    candidate = value.replace("Z", "+00:00")
    try:
        parsed = dt.datetime.fromisoformat(candidate)
        return parsed.date().isoformat()
    except ValueError:
        pass
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        return parsed.date().isoformat() if parsed else None
    except (TypeError, ValueError, OverflowError):
        pass
    match = re.fullmatch(r"(\d{4})[-/]?(\d{2})[-/]?(\d{2})", value)
    if match:
        try:
            return dt.date(*map(int, match.groups())).isoformat()
        except ValueError:
            return None
    return None


def embedded_date(tags):
    keys = ("originaldate", "releasedate", "date")
    for key in keys:
        raw = str(tags.get(key, "")).strip()
        parsed = parse_full_date(raw)
        if parsed:
            return {"date": parsed, "source": "embedded:" + key,
                    "raw": raw, "url": "", "match": "audio_metadata"}
    return None

def _with_retrieval_timestamp(result):
    """Attach an explicit UTC retrieval time to every resolver outcome."""
    result["retrieved_at"] = (
        dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )
    return result


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    """Follow HTTPS redirects only after validating every destination as public."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        safe_url = _validate_public_https_url(newurl)
        return super().redirect_request(
            req, fp, code, msg, headers, safe_url
        )


def _validate_public_https_url(url):
    parsed = urllib.parse.urlsplit(str(url))
    if (parsed.scheme.casefold() != "https" or not parsed.hostname
            or parsed.username or parsed.password or parsed.fragment):
        raise ValueError("date lookup requires a clean absolute HTTPS URL")
    host = parsed.hostname.rstrip(".").encode("idna").decode("ascii")
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
        addresses = [literal]
    except ValueError:
        try:
            addresses = [
                ipaddress.ip_address(item[4][0])
                for item in socket.getaddrinfo(
                    host, parsed.port or 443, type=socket.SOCK_STREAM
                )
            ]
        except OSError as exc:
            raise ValueError("date lookup hostname did not resolve safely") from exc
    if not addresses or any(
        not address.is_global or address.is_multicast or address.is_reserved
        for address in addresses
    ):
        raise ValueError("date lookup host resolves to a non-public address")
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, "")
    )


def _fetch(url, *, headers=None, timeout=TIMEOUT, max_bytes=MAX_BYTES):
    safe_url = _validate_public_https_url(url)
    request_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/atom+xml, application/json, text/html",
    }
    request_headers.update(headers or {})
    request = urllib.request.Request(safe_url, headers=request_headers)
    # Ignore environment proxy settings. Every redirect destination is
    # revalidated as public HTTPS before urllib is allowed to follow it.
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _SafeRedirect()
    )
    with opener.open(request, timeout=timeout) as response:
        data = response.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("response exceeded date-lookup size limit")
    return data


# Verified publisher feeds live in a data catalog so new shows do not
# require Python edits. Only reviewed, exact-episode matches belong in it.
@lru_cache(maxsize=1)
def _verified_show_feeds():
    catalog_path = os.path.join(os.path.dirname(__file__), "data", "verified_show_feeds.json")
    try:
        with open(catalog_path, encoding="utf-8") as handle:
            catalog = json.load(handle)
        feeds = catalog.get("feeds", {})
        if not isinstance(feeds, dict):
            return {}
        return {
            normalize_title(show): (
                entry.get("feed_url", "") if isinstance(entry, dict) else str(entry or "")
            )
            for show, entry in feeds.items()
            if str(show).strip()
        }
    except (OSError, ValueError, TypeError):
        # Missing or invalid catalog must never prevent local conversion;
        # it simply disables this optional date-recovery source.
        return {}


def verified_feed_for_show(show):
    """Return a publisher feed only for a previously verified exact show key."""
    return _verified_show_feeds().get(normalize_title(show))


@lru_cache(maxsize=16)
def _rss_feed_items(feed_url):
    """Fetch and normalize each RSS/Atom feed once per process run."""
    root = ET.fromstring(_fetch(
        feed_url,
        headers={"Accept": "application/rss+xml, application/atom+xml, application/xml"},
    ))
    items = []
    for item in root.iter():
        if item.tag.rsplit("}", 1)[-1].casefold() not in ("item", "entry"):
            continue
        fields = {}
        item_guid = ""
        item_enclosure = ""
        for child in item:
            key = child.tag.rsplit("}", 1)[-1].casefold()
            fields.setdefault(key, "".join(child.itertext()).strip())
            if key in ("guid", "id") and not item_guid:
                item_guid = "".join(child.itertext()).strip()
            if key == "enclosure":
                item_enclosure = child.attrib.get("url", "").strip()
            if key == "link":
                rel = child.attrib.get("rel", "alternate").casefold()
                if rel == "enclosure" and child.attrib.get("href"):
                    item_enclosure = child.attrib["href"].strip()
        raw = next((fields.get(k) for k in
                    ("pubdate", "published", "updated", "date", "dc:date")
                    if fields.get(k)), "")
        parsed = parse_full_date(raw)
        # Keep undated entries for identity/ambiguity checks. Dropping them
        # can make a duplicated title look unique and yield the wrong date.
        items.append({
            "date": parsed or "", "raw": raw, "title": fields.get("title", ""),
            "guid": item_guid, "enclosure": item_enclosure,
        })
    return items


def _match_rss_item(items, title, *, guid="", enclosure_url=""):
    wanted = normalize_title(title)
    wanted_guid = str(guid or "").strip()
    wanted_enclosure = str(enclosure_url or "").strip()
    if not wanted:
        return None
    if wanted_guid:
        identified = [item for item in items if item["guid"] == wanted_guid]
        if len(identified) == 1:
            item = identified[0]
            if not item["date"]:
                return None
            return { "date": item["date"], "source": "rss", "raw": item["raw"],
                     "url": "", "match": "exact_guid" }
        if len(identified) > 1:
            return None
    if wanted_enclosure:
        identified = [item for item in items if item["enclosure"] == wanted_enclosure]
        if len(identified) == 1:
            item = identified[0]
            if not item["date"]:
                return None
            return { "date": item["date"], "source": "rss", "raw": item["raw"],
                     "url": "", "match": "exact_enclosure" }
        if len(identified) > 1:
            return None
    matches = [item for item in items if normalize_title(item["title"]) == wanted]
    if len(matches) == 1:
        item = matches[0]
        if not item["date"]:
            return None
        return { "date": item["date"], "source": "rss", "raw": item["raw"],
                 "url": "", "match": "unique_exact_title" }
    return None


def _rss_date_for_exact_title(feed_url, title, *, guid="", enclosure_url=""):
    """Resolve one RSS/Atom episode, preferring stable GUID/enclosure identity."""
    items = _rss_feed_items(feed_url)
    result = _match_rss_item(items, title, guid=guid, enclosure_url=enclosure_url)
    if result:
        result["url"] = feed_url
    return result


def resolve_rss_dates_for_episodes(feed_url, episodes):
    """Resolve many exact episode identities from one feed download.

    Each episode is a mapping with title and optional guid/enclosure_url. Results
    preserve input order; unresolved or ambiguous episodes return None.
    """
    items = _rss_feed_items(feed_url)
    results = []
    for episode in episodes:
        result = _match_rss_item(
            items, episode.get("title", ""),
            guid=episode.get("guid", ""),
            enclosure_url=episode.get("enclosure_url", ""),
        )
        if result:
            result["url"] = feed_url
        results.append(result)
    return results


class _PageMetadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta = {}
        self.title_parts = []
        self.in_title = False
        self.jsonld = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag.casefold() == "title":
            self.in_title = True
        if tag.casefold() == "meta":
            key = (attrs.get("property") or attrs.get("name") or attrs.get("itemprop") or "").casefold()
            content = attrs.get("content", "")
            if key and content:
                self.meta.setdefault(key, content)
        if tag.casefold() == "script" and attrs.get("type", "").casefold() == "application/ld+json":
            self._in_jsonld = True
            self._jsonld_parts = []

    def handle_endtag(self, tag):
        if tag.casefold() == "title":
            self.in_title = False
        if tag.casefold() == "script" and getattr(self, "_in_jsonld", False):
            self.jsonld.append("".join(self._jsonld_parts))
            self._in_jsonld = False

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)
        if getattr(self, "_in_jsonld", False):
            self._jsonld_parts.append(data)


def _walk_jsonld(value):
    if isinstance(value, dict):
        yield value
        graph = value.get("@graph")
        if isinstance(graph, list):
            for child in graph:
                yield from _walk_jsonld(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_jsonld(child)


def _page_date(url, episode_title, *, source):
    parser = _PageMetadata()
    parser.feed(_fetch(url).decode("utf-8", errors="replace"))
    wanted = normalize_title(episode_title)
    candidates = []
    for raw_json in parser.jsonld:
        try:
            data = json.loads(raw_json)
        except (ValueError, TypeError):
            continue
        for node in _walk_jsonld(data):
            name = node.get("name") or node.get("headline")
            if normalize_title(name) == wanted:
                raw = node.get("datePublished")
                parsed = parse_full_date(raw)
                if parsed:
                    candidates.append((parsed, str(raw)))
    page_title = normalize_title(" ".join(parser.title_parts))
    # Structured data is preferred; a visible page title can establish identity
    # only when the title is an exact match, not merely a substring.
    if not candidates and page_title == wanted:
        raw = (parser.meta.get("article:published_time")
               or parser.meta.get("datepublished")
               or parser.meta.get("date"))
        parsed = parse_full_date(raw)
        if parsed:
            candidates.append((parsed, raw))
    if len(set(candidates)) == 1:
        parsed, raw = candidates[0]
        return {"date": parsed, "source": source, "raw": raw,
                "url": url, "match": "exact_episode_page"}
    return None


@lru_cache(maxsize=256)
def _apple_feed_for_show(show):
    query = urllib.parse.urlencode({"term": show, "entity": "podcast", "limit": 10})
    data = json.loads(_fetch("https://itunes.apple.com/search?" + query))
    matches = []
    wanted = normalize_title(show)
    for item in data.get("results", []):
        if normalize_title(item.get("collectionName")) == wanted and item.get("feedUrl"):
            matches.append(item["feedUrl"])
    return matches[0] if len(set(matches)) == 1 else None


def _podcast_index_date(feed_url, title, *, guid="", enclosure_url=""):
    key = os.environ.get("PODCASTINDEX_API_KEY", "").strip()
    secret = os.environ.get("PODCASTINDEX_API_SECRET", "").strip()
    if not key or not secret or not feed_url:
        return None
    now = str(int(time.time()))
    authorization = hashlib.sha1((key + secret + now).encode("utf-8")).hexdigest()
    query = urllib.parse.urlencode({"url": feed_url})
    url = "https://api.podcastindex.org/api/1.0/episodes/byfeedurl?" + query
    headers = {"X-Auth-Date": now, "X-Auth-Key": key,
               "Authorization": authorization, "User-Agent": USER_AGENT}
    data = json.loads(_fetch(url, headers=headers))
    items = []
    for item in data.get("items", []):
        raw = item.get("datePublished")
        try:
            parsed = dt.datetime.fromtimestamp(int(raw), dt.timezone.utc).date().isoformat()
        except (TypeError, ValueError, OverflowError, OSError):
            continue
        items.append({
            "date": parsed, "raw": str(raw), "title": item.get("title", ""),
            "guid": str(item.get("guid", "")).strip(),
            "enclosure": str(item.get("enclosureUrl", "")).strip(),
        })

    for identifier, field, match_name in (
        (str(guid or "").strip(), "guid", "exact_guid"),
        (str(enclosure_url or "").strip(), "enclosure", "exact_enclosure"),
    ):
        if not identifier:
            continue
        matches = [item for item in items if item[field] == identifier]
        if len(matches) == 1:
            item = matches[0]
            return {"date": item["date"], "source": "podcast_index",
                    "raw": item["raw"], "url": url, "match": match_name}
        if len(matches) > 1:
            return None

    matches = [item for item in items
               if normalize_title(item["title"]) == normalize_title(title)]
    if len(matches) == 1:
        item = matches[0]
        return {"date": item["date"], "source": "podcast_index",
                "raw": item["raw"], "url": url, "match": "unique_exact_title"}
    return None


def resolve_publication_date(*, tags, title, show, explicit_feed_url=""):
    """Try six sources in priority order; return evidence or a held status.

    Podcast Addict/publisher/Apple page URLs are used only when supplied in
    embedded link metadata. Apple Search discovers the official RSS feed.
    Podcast Index is optional and never requires credentials.
    """
    evidence = []
    found = embedded_date(tags)
    if found:
        return _with_retrieval_timestamp({**found, "status": "VERIFIED", "corroboration": evidence, "diagnostics": []})

    links = []
    for key in ("url", "purl", "website", "link", "podcast_url"):
        raw = str(tags.get(key, "")).strip()
        parsed = urllib.parse.urlparse(raw)
        if parsed.scheme.casefold() == "https" and parsed.hostname and raw not in links:
            links.append(raw)

    feed_urls = []
    explicit_feed_url = str(explicit_feed_url or "").strip()
    if explicit_feed_url:
        feed_urls.append(explicit_feed_url)
    verified_show_feed = verified_feed_for_show(show)
    if verified_show_feed and verified_show_feed not in feed_urls:
        feed_urls.append(verified_show_feed)
    for key in ("feed_url", "rss_url", "podcast_feed_url", "feed"):
        raw = str(tags.get(key, "")).strip()
        if raw.startswith("https://") and raw not in feed_urls:
            feed_urls.append(raw)
    for url in links:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        if any(blocked in host for blocked in ("podcastaddict.com", "apple.com")):
            continue
        # URL-shaped feed tags are useful even when publishers omit .xml/.rss.
        if re.search(r"\.(xml|rss)(?:$|\?)", url, re.I) and url not in feed_urls:
            feed_urls.append(url)

    # Source 2: original RSS/Atom feed.
    attempts = []
    for feed in feed_urls:
        try:
            found = _rss_date_for_exact_title(
                feed, title, guid=next((str(tags.get(k, "")).strip() for k in ("podcast_episode_guid", "episode_guid", "guid") if tags.get(k)), ""),
                enclosure_url=next((str(tags.get(k, "")).strip() for k in ("podcast_episode_url", "enclosure_url") if tags.get(k)), ""),
            )
            if found:
                return _with_retrieval_timestamp({**found, "status": "VERIFIED", "corroboration": evidence, "diagnostics": attempts})
            attempts.append({"source": "rss", "result": "no_exact_episode_match"})
        except Exception as exc:
            attempts.append({"source": "rss", "result": "lookup_error", "error": type(exc).__name__})

    # Source 3: Podcast Addict episode page.
    for url in links:
        if "podcastaddict.com" in urllib.parse.urlparse(url).hostname.lower():
            try:
                found = _page_date(url, title, source="podcast_addict")
                if found:
                    return _with_retrieval_timestamp({**found, "status": "VERIFIED", "corroboration": evidence})
            except Exception:
                continue

    # Source 4: Podcast Index (only when user has configured free API credentials).
    for feed in feed_urls:
        try:
            found = _podcast_index_date(
                feed, title, guid=next((str(tags.get(k, "")).strip() for k in ("podcast_episode_guid", "episode_guid", "guid") if tags.get(k)), ""),
                enclosure_url=next((str(tags.get(k, "")).strip() for k in ("podcast_episode_url", "enclosure_url") if tags.get(k)), ""),
            )
            if found:
                return _with_retrieval_timestamp({**found, "status": "VERIFIED", "corroboration": evidence})
        except Exception:
            continue

    # Source 5: publisher's official episode page.
    for url in links:
        host = urllib.parse.urlparse(url).hostname.lower()
        if "podcastaddict.com" in host or "apple.com" in host:
            continue
        try:
            found = _page_date(url, title, source="publisher")
            if found:
                return _with_retrieval_timestamp({**found, "status": "VERIFIED", "corroboration": evidence})
        except Exception:
            continue

    # Source 6: Apple Podcasts episode page, if the source metadata supplies one.
    for url in links:
        if "podcasts.apple.com" in urllib.parse.urlparse(url).hostname.lower():
            try:
                found = _page_date(url, title, source="apple_podcasts")
                if found:
                    return _with_retrieval_timestamp({**found, "status": "VERIFIED", "corroboration": evidence})
            except Exception:
                continue

    # Apple's show search is discovery only; its feed is then checked as RSS.
    try:
        feed = _apple_feed_for_show(show)
        if feed:
            found = _rss_date_for_exact_title(
                feed, title, guid=next((str(tags.get(k, "")).strip() for k in ("podcast_episode_guid", "episode_guid", "guid") if tags.get(k)), ""),
                enclosure_url=next((str(tags.get(k, "")).strip() for k in ("podcast_episode_url", "enclosure_url") if tags.get(k)), ""),
            )
            if found:
                return _with_retrieval_timestamp({**found, "source": "apple_discovered_rss",
                        "status": "VERIFIED", "corroboration": evidence, "diagnostics": attempts})
            attempts.append({"source": "apple_rss", "result": "no_exact_episode_match"})
        else:
            attempts.append({"source": "apple_search", "result": "exact_show_feed_not_found"})
    except Exception as exc:
        attempts.append({"source": "apple_search", "result": "lookup_error", "error": type(exc).__name__})

    if not attempts:
        attempts.append({"source": "metadata", "result": "no_usable_feed_or_episode_url"})
    outcomes = {item.get("result") for item in attempts}
    if "lookup_error" in outcomes:
        reason = "LOOKUP_ERROR"
    elif "no_exact_episode_match" in outcomes:
        reason = "NO_EXACT_EPISODE_MATCH"
    elif "exact_show_feed_not_found" in outcomes:
        reason = "APPLE_SHOW_FEED_NOT_FOUND"
    else:
        reason = "NO_USABLE_DATE_METADATA"
    return _with_retrieval_timestamp({"date": "", "source": "unavailable", "raw": "", "url": "",
            "match": "none", "status": "HOLD", "corroboration": evidence,
            "diagnostics": attempts, "diagnostic_reason": reason})
