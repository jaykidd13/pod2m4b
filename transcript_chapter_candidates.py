#!/usr/bin/env python3
"""Read-only, review-required chapter candidates from aligned timed transcripts.

This module never fetches transcripts, changes media, writes sidecars, or
publishes chapters. It accepts already-parsed timed publisher transcript
segments only after an explicit alignment attestation is supplied.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

_TOKEN = re.compile(r"[a-z][a-z0-9']{2,}", re.IGNORECASE)
_STOP = set("""
about after again also and any are around because been before being between
but can could did does doing down during each even every for from get gets
got had has have having her here him his how into its just like make many
may more most much not now off once one only other our out over own really
said same she should some still such than that the their them then there
these they thing things think this those through time too two under until
very was way well were what when where which while who why will with would
yeah yes you your youre you ve ll re s t d m
""".split())
_FILLER = set("""
welcome everybody everyone guys today podcast episode show intro outro
thanks thank subscribe follow support sponsor ad break commercial anyway
right okay alright um uh yeah like know think going gonna want got
""".split())


def _tokens(value: str) -> list[str]:
    return [
        token.casefold().replace("'", "")
        for token in _TOKEN.findall(str(value or ""))
        if token.casefold() not in _STOP and token.casefold() not in _FILLER
    ]


def _alignment_check(transcript: dict, evidence: dict) -> None:
    if not isinstance(transcript, dict) or not isinstance(evidence, dict):
        raise ValueError("parsed transcript and alignment evidence are required")
    if evidence.get("status") != "VERIFIED":
        raise ValueError("transcript/audio alignment is not verified")
    audio_hash = str(evidence.get("audio_sha256") or "").lower()
    transcript_hash = str(transcript.get("text_sha256") or "").lower()
    attested_hash = str(evidence.get("transcript_sha256") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", audio_hash):
        raise ValueError("alignment evidence needs the local audio SHA-256")
    if not re.fullmatch(r"[0-9a-f]{64}", transcript_hash):
        raise ValueError("parsed transcript has no valid text SHA-256")
    if attested_hash != transcript_hash:
        raise ValueError("alignment evidence does not identify this exact transcript")
    if len(str(evidence.get("method") or "").strip()) < 8:
        raise ValueError("alignment evidence needs a descriptive verification method")
    error = evidence.get("max_alignment_error_seconds")
    if (isinstance(error, bool) or not isinstance(error, (int, float))
            or not math.isfinite(float(error)) or float(error) < 0
            or float(error) > 2.0):
        raise ValueError("transcript alignment error must be verified at 2 seconds or less")


def _timed_segments(transcript: dict, duration: float) -> list[dict]:
    rows = transcript.get("segments")
    if not isinstance(rows, list):
        raise ValueError("transcript has no parsed segments array")
    timed = []
    for row in rows:
        if not isinstance(row, dict) or row.get("timecode_available") is False:
            continue
        start = row.get("start_seconds")
        end = row.get("end_seconds")
        text = str(row.get("text") or "").strip()
        if (isinstance(start, bool) or not isinstance(start, (int, float))
                or not math.isfinite(float(start)) or float(start) < 0
                or float(start) >= duration or not text):
            continue
        if end is not None and (
            isinstance(end, bool) or not isinstance(end, (int, float))
            or not math.isfinite(float(end)) or float(end) <= float(start)
            or float(end) > duration + 0.25
        ):
            continue
        timed.append({
            "start": float(start),
            "end": min(float(end), duration) if end is not None else None,
            "text": text,
        })
    timed.sort(key=lambda row: row["start"])
    if len(timed) < 12:
        raise ValueError("fewer than 12 usable timed transcript segments")
    first = timed[0]["start"]
    last = max(row["end"] if row["end"] is not None else row["start"]
               for row in timed)
    if first > min(120.0, duration * 0.05):
        raise ValueError("timed transcript does not cover the episode opening")
    if last < duration * 0.75:
        raise ValueError("timed transcript does not cover at least 75% of the episode")
    return timed


def _target_count(duration: float) -> int:
    if duration >= 3600:
        return 10
    if duration >= 1800:
        return min(10, max(5, math.ceil(duration / 360)))
    return min(10, max(4, math.ceil(duration / 360)))


def _idf(rows: list[dict]) -> dict[str, float]:
    docs = [set(_tokens(row["text"])) for row in rows]
    df = Counter(token for doc in docs for token in doc)
    count = max(1, len(docs))
    return {token: math.log((count + 1) / (freq + 1)) + 1.0
            for token, freq in df.items()}


def _window_tokens(rows: list[dict], start: float, end: float) -> Counter:
    counts: Counter = Counter()
    for row in rows:
        row_end = row["end"] if row["end"] is not None else row["start"] + 1.0
        if row_end >= start and row["start"] < end:
            counts.update(_tokens(row["text"]))
    return counts


def _cosine(left: Counter, right: Counter, idf: dict[str, float]) -> float:
    keys = set(left) | set(right)
    if not keys:
        return 1.0
    dot = sum(left[key] * right[key] * idf.get(key, 1.0) ** 2 for key in keys)
    norm_left = math.sqrt(sum((left[key] * idf.get(key, 1.0)) ** 2 for key in keys))
    norm_right = math.sqrt(sum((right[key] * idf.get(key, 1.0)) ** 2 for key in keys))
    if not norm_left or not norm_right:
        return 1.0
    return dot / (norm_left * norm_right)


def _boundary_score(rows: list[dict], at: float, duration: float,
                    idf: dict[str, float]) -> float:
    left = _window_tokens(rows, max(0.0, at - 150.0), at - 15.0)
    right = _window_tokens(rows, at + 15.0, min(duration, at + 150.0))
    if sum(left.values()) < 12 or sum(right.values()) < 12:
        return 0.0
    return 1.0 - _cosine(left, right, idf)


def _window_phrases(rows: list[dict], start: float, end: float) -> Counter:
    """Count contiguous distinctive two- and three-word transcript phrases."""
    counts: Counter = Counter()
    for row in rows:
        row_end = row["end"] if row["end"] is not None else row["start"] + 1.0
        if row_end < start or row["start"] >= end:
            continue
        tokens = _tokens(row["text"])
        for size in (3, 2):
            for index in range(max(0, len(tokens) - size + 1)):
                phrase = tuple(tokens[index:index + size])
                if len(set(phrase)) == size:
                    counts[phrase] += 1
    return counts


def _chapter_title(rows: list[dict], start: float, end: float,
                   idf: dict[str, float], opening: bool) -> str:
    title_end = min(end, start + 240.0)
    phrases = _window_phrases(rows, start, title_end)
    if phrases:
        ranked_phrases = sorted(
            phrases,
            key=lambda phrase: (
                -(phrases[phrase] * sum(idf.get(token, 1.0) for token in phrase)),
                -len(phrase),
                phrase,
            ),
        )
        terms = list(ranked_phrases[0])
    else:
        counts = _window_tokens(rows, start, title_end)
        ranked = sorted(
            counts,
            key=lambda token: (-(counts[token] * idf.get(token, 1.0)), token),
        )
        terms = ranked[:3]
    if len(terms) < 2:
        raise ValueError("a chapter segment has too little distinctive transcript text")
    prefix = "Opening" if opening else "Topic"
    return f"{prefix}: {' '.join(term.title() for term in terms)}*"

def generate_candidates(
    transcript: dict,
    duration_seconds: float,
    alignment_evidence: dict,
    *,
    allow_unverified: bool = False,
) -> dict[str, Any]:
    """Return reviewable chapter candidates; never silently invent boundaries.

    The caller must independently verify that this exact timed transcript is
    aligned to this exact local audio. A duration match alone is not alignment.
    """
    if (isinstance(duration_seconds, bool)
            or not isinstance(duration_seconds, (int, float))
            or not math.isfinite(float(duration_seconds))
            or float(duration_seconds) <= 0):
        raise ValueError("duration_seconds must be finite and positive")
    duration = float(duration_seconds)
    if allow_unverified:
        if not isinstance(transcript, dict) or not isinstance(alignment_evidence, dict):
            raise ValueError("parsed transcript and source identity evidence are required")
        audio_hash = str(alignment_evidence.get("audio_sha256") or "").lower()
        transcript_hash = str(transcript.get("text_sha256") or "").lower()
        if not re.fullmatch(r"[0-9a-f]{64}", audio_hash):
            raise ValueError("review candidates require the exact source audio SHA-256")
        if not re.fullmatch(r"[0-9a-f]{64}", transcript_hash):
            raise ValueError("parsed transcript has no valid text SHA-256")
        if str(alignment_evidence.get("transcript_sha256") or "").lower() != transcript_hash:
            raise ValueError("source evidence does not identify this exact transcript")
    else:
        _alignment_check(transcript, alignment_evidence)
    rows = _timed_segments(transcript, duration)
    target = _target_count(duration)
    interval = duration / target
    minimum_gap = max(120.0, interval * 0.52)
    idf = _idf(rows)

    candidates = []
    for row in rows:
        at = row["start"]
        if at < minimum_gap or at > duration - minimum_gap:
            continue
        score = _boundary_score(rows, at, duration, idf)
        if score >= 0.20:
            candidates.append({"time": at, "score": score})

    selected = []
    for slot in range(1, target):
        ideal = interval * slot
        band = interval * 0.38
        eligible = [
            item for item in candidates
            if abs(item["time"] - ideal) <= band
            and all(abs(item["time"] - prior["time"]) >= minimum_gap
                    for prior in selected)
        ]
        if not eligible:
            continue
        # Prefer strong lexical topic shifts; use proximity only as a tie-break.
        chosen = max(
            eligible,
            key=lambda item: (
                item["score"] - 0.12 * abs(item["time"] - ideal) / max(1.0, band),
                item["score"],
                -abs(item["time"] - ideal),
            ),
        )
        selected.append(chosen)
        candidates = [item for item in candidates
                      if abs(item["time"] - chosen["time"]) >= minimum_gap]
    selected.sort(key=lambda item: item["time"])

    boundaries = [0.0] + [item["time"] for item in selected] + [duration]
    chapters = []
    for index in range(len(boundaries) - 1):
        start, end = boundaries[index], boundaries[index + 1]
        if end - start < minimum_gap:
            continue
        title = _chapter_title(rows, start, end, idf, opening=(index == 0))
        chapters.append({
            "start_seconds": round(start, 3),
            "title": title,
            "generated": True,
            "evidence": "timed_transcript_topic_shift",
        })

    if len(chapters) < 4:
        return {
            "status": "INSUFFICIENT_TOPIC_BOUNDARIES",
            "review_required": True,
            "target_chapters": target,
            "chapter_count": len(chapters),
            "chapters": [],
            "reason": "fewer than four defensible topic segments; no padding applied",
        }

    return {
        "status": "CANDIDATES_READY" if len(chapters) == target else "REVIEW_REQUIRED",
        "review_required": True,
        "target_chapters": target,
        "chapter_count": len(chapters),
        "chapters": chapters,
        "reason": (
            "all target segments found; human title/boundary review still required"
            if len(chapters) == target else
            "some target topic shifts were not defensible; no arbitrary boundaries added"
        ),
    }

def generate_review_candidates(
    transcript: dict,
    duration_seconds: float,
    source_audio_sha256: str,
) -> dict[str, Any]:
    """Generate non-authoritative candidates from local ASR timestamps.

    This path proves only that the transcript artifact is tied to the exact
    source hash. It does NOT attest that ASR timestamps are accurate enough
    for publishing chapters. The result is always review-only and can never
    satisfy the production chapter gate.
    """
    transcript_hash = str(transcript.get("text_sha256") or "").lower()
    evidence = {
        "status": "UNVERIFIED",
        "audio_sha256": str(source_audio_sha256 or "").lower(),
        "transcript_sha256": transcript_hash,
    }
    result = generate_candidates(
        transcript, duration_seconds, evidence, allow_unverified=True
    )
    result.update({
        "alignment_status": "UNVERIFIED",
        "conversion_eligible": False,
        "source_audio_sha256": evidence["audio_sha256"],
        "transcript_sha256": transcript_hash,
        "algorithm": "local_timed_transcript_lexical_topic_shift_v1",
    })
    return result

