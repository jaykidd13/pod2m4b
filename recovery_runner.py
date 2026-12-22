#!/usr/bin/env python3
"""Authoritative, path-preserving Pod2M4B recovery manifest builder.

Read-only with respect to media. It never converts, renames, deletes, or overwrites
audio. Matching requires exact normalized embedded episode title, same show
directory, and compatible duration; filenames alone are never sufficient.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import shutil
import subprocess
import publication_dates
import sys
from pathlib import Path

DEFAULT_SOURCE = Path("/storage/emulated/0/Android/media/com.bambuna.podcastaddict/podcast")
DEFAULT_OUTPUT = Path("/sdcard/Download/AUDIOS")
AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wav", ".wma", ".mp4", ".m4b"}
DATE_KEYS = ("date", "creation_time", "published", "published_date", "publication_date", "release_date", "originaldate", "releasedate")
FEED_KEYS = ("feed_url", "rss_url", "podcast_feed_url", "feed")
GUID_KEYS = ("guid", "id", "episode_id")
ENCLOSURE_KEYS = ("enclosure_url", "enclosure", "file_url", "audio_url")


def norm(value: str) -> str:
    value = str(value or "").casefold()
    value = re.sub(r"[\W_]+", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def parse_date(tags: dict) -> tuple[str, str]:
    """Use the production resolver's strict full-date parser for embedded evidence."""
    evidence = publication_dates.embedded_date(tags)
    if not evidence:
        return "", ""
    return evidence["date"], f'{evidence["source"]}:{evidence["raw"]}'


def chapter_details(info: dict) -> list[dict]:
    """Preserve the actual source/output chapter timeline in the manifest."""
    result = []
    for chapter in info.get("chapters") or []:
        try:
            start = float(chapter.get("start_time"))
            end = float(chapter.get("end_time"))
        except (TypeError, ValueError):
            continue
        title = str((chapter.get("tags") or {}).get("title") or "").strip()
        result.append({
            "start_seconds": round(start, 3),
            "end_seconds": round(end, 3),
            "title": title,
        })
    return result


def probe(path: Path) -> dict:
    command = ["ffprobe", "-v", "error", "-show_format", "-show_streams",
               "-show_chapters", "-of", "json", str(path)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise RuntimeError((result.stderr or "ffprobe failed")[-1500:])
    return json.loads(result.stdout)


def inspect_file(path: Path, kind: str) -> dict:
    st = path.stat()
    info = probe(path)
    fmt = info.get("format") or {}
    tags = {str(k).casefold(): str(v) for k, v in (fmt.get("tags") or {}).items()}
    for stream in info.get("streams", []):
        if stream.get("codec_type") == "audio":
            for k, v in (stream.get("tags") or {}).items():
                tags.setdefault(str(k).casefold(), str(v))
    audio = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    duration = float(fmt.get("duration") or 0)
    if not duration and audio:
        duration = max(float(s.get("duration") or 0) for s in audio)
    title = tags.get("title", "").strip()
    show = path.parent.name
    pubdate, date_evidence = parse_date(tags)
    return {
        "kind": kind, "path": str(path.resolve()), "show": show,
        "title": title, "identity": norm(title), "duration_seconds": round(duration, 3),
        "size_bytes": st.st_size, "mtime": dt.datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(),
        "format": fmt.get("format_name", ""), "audio_streams": len(audio),
        "audio_codecs": ",".join(sorted({s.get("codec_name", "") for s in audio})),
        "sample_rates": ",".join(sorted({str(s.get("sample_rate", "")) for s in audio})),
        "bit_rates": ",".join(sorted({str(s.get("bit_rate", "")) for s in audio})),
        "chapters": len(info.get("chapters") or []),
        "chapter_details": chapter_details(info),
        "publication_date": pubdate, "date_evidence": date_evidence,
        "date_tags": {k: v for k, v in tags.items() if k in DATE_KEYS or k in FEED_KEYS or k in GUID_KEYS or k in ENCLOSURE_KEYS},
        "probe_error": "",
    }


def duration_compatible(a: dict, b: dict) -> bool:
    x, y = a["duration_seconds"], b["duration_seconds"]
    if x <= 0 or y <= 0:
        return False
    return abs(x-y) <= max(5.0, min(x, y) * 0.005)


def candidate_matches(source: dict, outputs: list[dict]) -> list[dict]:
    """Only same-show, exact embedded title, duration-compatible matches."""
    return [o for o in outputs
            if source["identity"] and source["identity"] == o["identity"]
            and norm(source["show"]) == norm(o["show"])
            and duration_compatible(source, o)]


def discover(root: Path, kind: str) -> tuple[list[dict], list[dict]]:
    rows, errors = [], []
    if not root.is_dir():
        return rows, [{"path": str(root), "error": "ROOT_NOT_FOUND"}]
    paths = sorted((p for p in root.rglob("*") if p.is_file()
                    and p.suffix.casefold() in AUDIO_EXTS
                    and (kind == "source" or p.suffix.casefold() == ".m4b")),
                   key=lambda p: str(p).casefold())
    for i, path in enumerate(paths, 1):
        print(f"PROBING_{kind.upper()} [{i}/{len(paths)}]: {path}")
        try:
            rows.append(inspect_file(path, kind))
        except Exception as exc:
            errors.append({"path": str(path.resolve()), "error": str(exc)})
    return rows, errors


def reconcile(sources: list[dict], outputs: list[dict]) -> tuple[list[dict], list[dict]]:
    # Build both directions before assigning anything. This prevents one existing
    # M4B from being silently matched to multiple duplicate source downloads.
    candidates = [candidate_matches(src, outputs) for src in sources]
    reverse = {}
    for source_index, matches in enumerate(candidates):
        for output in matches:
            reverse.setdefault(output["path"], []).append(source_index)

    result = []
    used = set()
    for source_index, src in enumerate(sources):
        matches = candidates[source_index]
        row = dict(src)
        row.update({"output_path": "", "output_duration_seconds": "",
                    "output_size_bytes": "", "output_chapters": "",
                    "output_publication_date": "", "output_date_evidence": "",
                    "output_chapter_details": [],
                    "matching_method": "", "matching_confidence": "",
                    "disposition": ""})
        shared = [o for o in matches if len(reverse.get(o["path"], [])) > 1]
        if shared:
            row.update(disposition="REVIEW", matching_method="exact_title+same_show+duration",
                       matching_confidence="OUTPUT_CANDIDATE_SHARED_BY_MULTIPLE_SOURCES")
        elif len(matches) > 1:
            row.update(disposition="REVIEW", matching_method="exact_title+same_show+duration",
                       matching_confidence="AMBIGUOUS_MULTIPLE_CANDIDATES")
        elif len(matches) == 1:
            out = matches[0]
            used.add(out["path"])
            row.update(output_path=out["path"], output_duration_seconds=out["duration_seconds"],
                       output_size_bytes=out["size_bytes"], output_chapters=out["chapters"],
                       output_publication_date=out["publication_date"],
                       output_date_evidence=out["date_evidence"],
                       output_chapter_details=out["chapter_details"],
                       matching_method="exact_embedded_title+same_show+duration",
                       matching_confidence="HIGH")
            row["disposition"] = "REVIEW"  # requires output-level date/chapter verification
        else:
            same_title = [o for o in outputs if src["identity"] and src["identity"] == o["identity"]
                          and norm(src["show"]) == norm(o["show"])]
            if same_title:
                row.update(disposition="REVIEW", matching_method="exact_title+same_show",
                           matching_confidence="DURATION_MISMATCH")
            elif not src["identity"]:
                row.update(disposition="REVIEW", matching_method="none",
                           matching_confidence="SOURCE_TITLE_MISSING")
            else:
                row.update(disposition="UNMATCHED", matching_method="none",
                           matching_confidence="NO_EXACT_IDENTITY_MATCH")
        if not row["publication_date"]:
            row["disposition"] = "BLOCKED" if row["disposition"] == "UNMATCHED" else "REVIEW"
            row["date_status"] = "MISSING_VERIFIABLE_DATE"
        else:
            row["date_status"] = "EMBEDDED_DATE_EVIDENCE"
        row["chapter_status"] = "EXISTING_CHAPTERS_PRESENT" if src["chapters"] else "NO_EMBEDDED_CHAPTERS"
        result.append(row)
    return result, [o for o in outputs if o["path"] not in used]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    ap.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    ap.add_argument("--report-dir", type=Path)
    ap.add_argument("--resolve-rss", action="store_true", help="Resolve missing dates by exact episode identity, fetching each show feed once")
    args = ap.parse_args()
    if not shutil.which("ffprobe"):
        print("BLOCKED: ffprobe is not installed", file=sys.stderr)
        return 2
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    report_dir = args.report_dir or Path.home()/".cache"/"pod2m4b"/f"authoritative-manifest-{stamp}"
    report_dir.mkdir(parents=True, exist_ok=True)
    print("POD2M4B AUTHORITATIVE RECOVERY RUNNER")
    print("MODE=READ_ONLY_MEDIA")
    print(f"SOURCE_ROOT={args.source.resolve()}")
    print(f"OUTPUT_ROOT={args.output.resolve()}")
    sources, source_errors = discover(args.source, "source")
    outputs, output_errors = discover(args.output, "output")
    rss_stats = {"shows_attempted": 0, "dates_recovered": 0, "show_errors": []}
    if args.resolve_rss:
        by_show = {}
        for source in sources:
            if not source.get("publication_date") and source.get("title"):
                by_show.setdefault(source["show"], []).append(source)
        for show, episodes in sorted(by_show.items(), key=lambda item: item[0].casefold()):
            rss_stats["shows_attempted"] += 1
            explicit_feeds = sorted({
                str(ep.get("date_tags", {}).get(key, "")).strip()
                for ep in episodes for key in FEED_KEYS
                if str(ep.get("date_tags", {}).get(key, "")).strip()
            })
            try:
                if len(explicit_feeds) > 1:
                    raise RuntimeError("multiple conflicting embedded RSS feed URLs for this show")
                feed_url = explicit_feeds[0] if explicit_feeds else publication_dates._apple_feed_for_show(show)
                for ep in episodes:
                    evidence = publication_dates.resolve_publication_date(
                        tags=ep.get("date_tags", {}),
                        title=ep["title"],
                        show=show,
                        explicit_feed_url=feed_url or "",
                    )
                    if evidence and evidence.get("status") == "VERIFIED":
                        ep["publication_date"] = evidence["date"]
                        ep["date_evidence"] = "rss:{}:{}:{}:{}".format(
                            evidence.get("source", ""),
                            evidence.get("match", ""),
                            evidence.get("url", ""),
                            evidence.get("raw", ""),
                        )
                        rss_stats["dates_recovered"] += 1
                    else:
                        rss_stats["show_errors"].append({
                            "show": show, "episode": ep["title"],
                            "status": "NO_EXACT_VERIFIED_DATE",
                        })
            except Exception as exc:
                rss_stats["show_errors"].append({
                    "show": show, "status": "RSS_LOOKUP_ERROR", "error": str(exc)
                })
    rows, orphan_outputs = reconcile(sources, outputs)
    for row in rows:
        if row["disposition"] in ("READY", "REVIEW", "BLOCKED", "UNMATCHED"):
            print(f'{row["disposition"]}: {row["show"]} / {row["title"] or Path(row["path"]).name} | {row["matching_confidence"]} | {row["path"]}')
    manifest = {
        "schema_version": 2, "generated_at": dt.datetime.now().astimezone().isoformat(),
        "mode": "READ_ONLY_MEDIA", "matching_policy": "exact embedded title + same show directory + duration tolerance max(5s, 0.5%); filename-only matches prohibited",
        "source_root": str(args.source.resolve()), "output_root": str(args.output.resolve()),
        "source_count": len(sources), "output_count": len(outputs), "source_probe_errors": source_errors,
        "output_probe_errors": output_errors, "rss_date_resolution": rss_stats, "orphan_outputs": orphan_outputs, "episodes": rows,
    }
    json_path = report_dir/"AUTHORITATIVE_MANIFEST.json"
    csv_path = report_dir/"AUTHORITATIVE_MANIFEST.csv"
    json_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    fields = sorted({k for row in rows for k in row})
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    counts = {k: sum(r["disposition"] == k for r in rows) for k in ("READY","REVIEW","UNMATCHED","BLOCKED")}
    print("\n=== AUTHORITATIVE MANIFEST SUMMARY ===")
    print(f"SOURCE_FILES={len(sources)}")
    print(f"M4B_OUTPUTS={len(outputs)}")
    print(f"MATCHED_EXISTING={sum(bool(r['output_path']) for r in rows)}")
    print(f"ORPHAN_OUTPUTS={len(orphan_outputs)}")
    for k,v in counts.items(): print(f"{k}={v}")
    print(f"SOURCE_PROBE_ERRORS={len(source_errors)}")
    print(f"OUTPUT_PROBE_ERRORS={len(output_errors)}")
    print(f"RSS_SHOWS_ATTEMPTED={rss_stats['shows_attempted']}")
    print(f"RSS_DATES_RECOVERED={rss_stats['dates_recovered']}")
    print(f"RSS_SHOW_ERRORS={len(rss_stats['show_errors'])}")
    print(f"JSON_MANIFEST={json_path}")
    print(f"CSV_MANIFEST={csv_path}")
    print("MEDIA_MODIFIED=NO")
    print("CONVERSION_QUEUE=NOT_EXECUTED (manifest/reconciliation stage only)")
    return 1 if source_errors or output_errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
