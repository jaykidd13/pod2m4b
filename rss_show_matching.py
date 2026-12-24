"""Small, conservative helpers for Apple podcast show matching."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher


def normalize_show_name(value: object) -> str:
    """Normalize punctuation and common filename underscore apostrophes once."""
    text = unicodedata.normalize("NFKD", str(value or "")).casefold()
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("&", " and ")
    # Filename-safe titles commonly encode contractions as can_t / stavvy_s.
    text = re.sub(r"(?<=[a-z])_([st])\b", r"\1", text)
    text = re.sub(r"['’‘`]", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    text = " ".join(text.split())
    if text.startswith("the "):
        text = text[4:]
    for suffix in (" podcast", " podcasts", " show", " radio"):
        if text.endswith(suffix):
            text = text[:-len(suffix)].strip()
            break
    return text


def search_queries(show: str) -> list[str]:
    """Build the primary normalized query and up to two useful fallbacks."""
    raw = " ".join(str(show or "").split()).strip()
    primary = normalize_show_name(raw)
    if not primary:
        return []
    queries = [primary]
    # A subtitle can obscure a distinctive show name in Apple's search.
    phrase = re.split(r"\s*[:|–—-]\s*", raw, maxsplit=1)[0]
    phrase = normalize_show_name(phrase)
    if len(phrase.split()) >= 2 and phrase != primary:
        queries.append(phrase)
    # Only use a host query when the host is explicitly present in the name.
    host = re.search(r"\bwith\s+(.+)$", raw, flags=re.I)
    if host:
        base = normalize_show_name(raw[:host.start()])
        host_name = normalize_show_name(host.group(1))
        query = " ".join(part for part in (base, host_name) if part)
        if query and query not in queries:
            queries.append(query)
    return queries[:3]


def score_candidate(show: str, candidate: dict) -> dict:
    target = normalize_show_name(show)
    title = normalize_show_name(candidate.get("podcast_title", ""))
    exact = bool(target and title and target == title)
    similarity = SequenceMatcher(None, target, title).ratio() if target and title else 0.0
    target_words = set(target.split())
    artist_words = set(normalize_show_name(candidate.get("artist", "")).split())
    artist_match = bool(target_words and artist_words and
                        (target_words <= artist_words or
                         len(target_words & artist_words) >= 2))
    return {
        "exact_title_match": exact,
        "title_similarity": round(similarity, 4),
        "artist_match": artist_match,
        "verification_required": True,
    }


def rank_candidates(candidates: list[dict]) -> list[dict]:
    """Rank title identity first; artist then episode count break ties."""
    def key(item: dict):
        try:
            count = int(item.get("track_count"))
        except (TypeError, ValueError):
            count = -1
        return (
            not bool(item.get("exact_title_match")),
            -float(item.get("title_similarity", 0)),
            not bool(item.get("artist_match")),
            -count,
            str(item.get("podcast_title", "")).casefold(),
            str(item.get("feed_url", "")),
        )
    return sorted(candidates, key=key)


def needs_fallback_search(candidates: list[dict]) -> bool:
    """Search again only if the primary results are weak or genuinely tied."""
    ranked = rank_candidates(candidates)
    if not ranked:
        return True
    exact = [item for item in ranked if item.get("exact_title_match")]
    if exact:
        return len({item.get("feed_url") for item in exact}) > 1
    top = ranked[0]
    second = ranked[1] if len(ranked) > 1 else None
    convincing = (float(top.get("title_similarity", 0)) >= 0.86 and
                  bool(top.get("artist_match")))
    ambiguous = (second is not None and
                 abs(float(top.get("title_similarity", 0)) -
                     float(second.get("title_similarity", 0))) < 0.08)
    return not convincing or ambiguous
