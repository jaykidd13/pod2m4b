"""Conservative show-name normalization and Apple podcast candidate ranking."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

_GENERIC = {"a", "an", "and", "of", "the", "in", "on", "for", "to", "with",
            "podcast", "podcasts", "show", "radio"}
_PREFIXES = ("the ",)
_SUFFIXES = (" podcast", " podcasts", " show", " radio")


def normalize_show_name(value: object) -> str:
    """Normalize Unicode, punctuation, apostrophes and separators for matching."""
    text = unicodedata.normalize("NFKD", str(value or "")).casefold()
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("&", " and ")
    text = re.sub(r"['’‘`]", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    text = " ".join(text.split())
    changed = True
    while changed:
        changed = False
        for prefix in _PREFIXES:
            if text.startswith(prefix):
                text = text[len(prefix):]
                changed = True
        for suffix in _SUFFIXES:
            if text.endswith(suffix):
                text = text[:-len(suffix)].strip()
                changed = True
    return text


def search_queries(show: str) -> list[str]:
    """Return at most three distinct useful queries, in priority order."""
    raw = " ".join(str(show or "").split()).strip()
    normalized = normalize_show_name(raw)
    if not raw or not normalized:
        return []
    queries = [normalized]
    # Strip only a trailing descriptive subtitle after a colon/dash when the
    # leading phrase is substantial; keep the full normalized title first.
    phrase = re.split(r"\s+(?::|[-–—|])\s+", raw, maxsplit=1)[0].strip()
    phrase_norm = normalize_show_name(phrase)
    if len(phrase_norm.split()) >= 2 and phrase_norm != normalized:
        queries.append(phrase_norm)
    # When the original title explicitly names a host, search the distinctive
    # show phrase plus that host. Do not invent artist names.
    match = re.search(r"\bwith\s+(.+)$", raw, flags=re.I)
    if match:
        host = normalize_show_name(match.group(1))
        base = normalize_show_name(raw[:match.start()])
        host_query = " ".join(part for part in (base, host) if part)
        if host_query and host_query not in queries:
            queries.append(host_query)
    # For underscore/punctuation variants the normalized query is sufficient;
    # retain the literal raw title as a fallback when materially different.
    if len(queries) < 3 and raw.casefold() != normalized.casefold():
        if raw not in queries:
            queries.append(raw)
    return queries[:3]


def score_candidate(show: str, candidate: dict) -> dict:
    target = normalize_show_name(show)
    title = normalize_show_name(candidate.get("podcast_title", ""))
    target_tokens = set(target.split()) - _GENERIC
    title_tokens = set(title.split()) - _GENERIC
    exact = bool(target and title and target == title)
    if not target or not title:
        similarity = overlap = 0.0
    else:
        similarity = SequenceMatcher(None, target, title).ratio()
        overlap = (len(target_tokens & title_tokens) / len(target_tokens | title_tokens)
                   if target_tokens | title_tokens else 0.0)
    artist = normalize_show_name(candidate.get("artist", ""))
    artist_tokens = set(artist.split()) - _GENERIC
    artist_match = bool(target_tokens and artist_tokens and
                        (target_tokens <= artist_tokens or
                         len(target_tokens & artist_tokens) >= 2))
    # Artist and catalog size are tie-breakers, never enough to create a match.
    score = 1.0 if exact else (0.72 * similarity + 0.28 * overlap)
    if artist_match:
        score = min(0.99, score + 0.08)
    tier = ("EXACT" if exact else "STRONG_REVIEW" if score >= 0.78
            else "POSSIBLE_REVIEW" if score >= 0.48 else "WEAK_REVIEW")
    return {
        "match_score": round(score, 4),
        "match_tier": tier,
        "title_similarity": round(similarity, 4),
        "token_overlap": round(overlap, 4),
        "artist_match": artist_match,
        "verification_required": True,
    }


def rank_candidates(candidates: list[dict]) -> list[dict]:
    """Sort by confidence, using track count only as a deterministic tie-break."""
    def key(item: dict):
        count = item.get("track_count")
        try:
            count = int(count)
        except (TypeError, ValueError):
            count = -1
        return (-float(item.get("match_score", 0)), -count,
                str(item.get("podcast_title", "")).casefold(),
                str(item.get("feed_url", "")))
    return sorted(candidates, key=key)
