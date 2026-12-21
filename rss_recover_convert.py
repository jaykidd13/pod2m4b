#!/usr/bin/env python3
"""Batch RSS recovery through the production pod2m4b conversion workflow.

Default behavior is read-only preflight. --apply invokes the existing converter
once per uniquely matched missing-notes source episode. No force/overwrite flag
is ever passed. Source audio and audit JSON remain untouched.
"""
from __future__ import annotations

import argparse
import importlib.machinery
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
CONVERTER = ROOT / "pod2m4b"
LOADER = importlib.machinery.SourceFileLoader("pod2m4b_batch", str(CONVERTER))
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
pod2m4b = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(pod2m4b)


def parse_feed_mapping(values: list[str]) -> dict[str, str]:
    mapping = {}
    for value in values:
        show, separator, url = value.partition("=")
        show, url = show.strip(), url.strip()
        parsed = urlparse(url)
        if not separator or not show or parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("invalid --feed mapping: " + repr(value))
        if show in mapping and mapping[show] != url:
            raise ValueError("conflicting feed URLs for show: " + show)
        mapping[show] = url
    return mapping


def build_plan(audit_path: Path, feeds: dict[str, str], timeout: int = 20) -> dict:
    report = json.loads(Path(audit_path).read_text(encoding="utf-8"))
    if not isinstance(report, dict) or not isinstance(report.get("episodes"), list):
        raise ValueError("audit report must contain an episodes array")
    episodes = report["episodes"]
    plan = []
    skipped = []
    for show, feed_url in feeds.items():
        missing = [
            row for row in episodes
            if row.get("status") == "NO_SHOW_NOTES" and row.get("show") == show
        ]
        if not missing:
            skipped.append({"show": show, "reason": "no missing-notes episodes"})
            continue
        titles = [str(row.get("title") or "").strip() for row in missing]
        if any(not title for title in titles):
            raise ValueError(show + ": audit contains an episode without an exact title")
        result = pod2m4b._pod2m4b_preview_rss_matches(feed_url, titles, timeout=timeout)
        if not result.get("complete"):
            raise RuntimeError(show + ": RSS feed scan incomplete; refusing batch")
        matched = {row["episode_title"]: row for row in result.get("matched", [])}
        ambiguous = {row["episode_title"]: row for row in result.get("ambiguous", [])}
        for row in missing:
            title = str(row["title"]).strip()
            match = matched.get(title)
            item = {
                "show": show, "title": title, "source": row.get("source", ""),
                "feed_url": feed_url, "audit_duration_seconds": row.get("duration_seconds"),
            }
            if title in ambiguous:
                item.update(status="AMBIGUOUS", reason=ambiguous[title].get("reason", "ambiguous exact title"))
            elif not match:
                item.update(status="UNMATCHED", reason="no unique exact RSS title match")
            elif not match.get("publication_date"):
                item.update(status="HOLD_UNVERIFIED_RSS_DATE",
                            reason="exact RSS item has no complete publication date")
            elif not (match.get("has_notes") or match.get("has_chapters")):
                item.update(status="MATCH_WITHOUT_NOTES_OR_CHAPTERS",
                            reason="exact RSS item contains neither readable notes nor Podcasting 2.0 chapter JSON")
            elif not item["source"]:
                item.update(status="INVALID_AUDIT_ROW", reason="audit row has no source path")
            else:
                evidence = "RSS notes" if match.get("has_notes") else "Podcasting 2.0 chapter JSON"
                item.update(status="READY",
                            reason="complete feed; unique exact title; " + evidence + " available",
                            has_notes=bool(match.get("has_notes")),
                            has_chapters=bool(match.get("has_chapters")))
            plan.append(item)
    return {
        "plan_version": 1,
        "read_only": True,
        "applied": False,
        "counts": {status: sum(row["status"] == status for row in plan)
                   for status in ("READY", "AMBIGUOUS", "UNMATCHED", "HOLD_UNVERIFIED_RSS_DATE", "MATCH_WITHOUT_NOTES_OR_CHAPTERS", "INVALID_AUDIT_ROW")},
        "episodes": plan,
        "skipped_shows": skipped,
    }


def apply_plan(plan: dict, source_root: Path, output_root: Path, dry_run: bool = False) -> list[dict]:
    results = []
    for row in plan["episodes"]:
        if row["status"] != "READY":
            continue
        source = Path(row["source"]).expanduser().resolve()
        root = Path(source_root).expanduser().resolve()
        if not source.is_file() or root not in source.parents:
            results.append({"show": row["show"], "title": row["title"],
                            "status": "BLOCKED_SOURCE_PATH"})
            continue
        command = [
            sys.executable, str(CONVERTER),
            "--source", str(root),
            "--output", str(Path(output_root).expanduser()),
            "--episode-source", str(source),
            "--rss-feed-url", row["feed_url"],
            "--rss-item-title", row["title"],
        ]
        if dry_run:
            command.append("--dry-run")
        completed = subprocess.run(command, text=True, capture_output=True, check=False)
        if completed.returncode != 0:
            status = "CONVERSION_FAILED"
        elif dry_run:
            status = "DRY_RUN_OK"
        elif "SUCCESS:" in completed.stdout:
            status = "CONVERTED"
        elif "SKIP_VALIDATED:" in completed.stdout:
            status = "SKIPPED_VALIDATED"
        elif "SKIP_UNVERIFIED_EXISTING:" in completed.stdout:
            status = "SKIPPED_UNVERIFIED_EXISTING"
        else:
            status = "NO_CONFIRMED_OUTPUT"
        results.append({
            "show": row["show"], "title": row["title"],
            "status": status,
            "returncode": completed.returncode,
            "stdout": completed.stdout[-12000:],
            "stderr": completed.stderr[-4000:],
        })
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit_json", type=Path)
    parser.add_argument("--feed", action="append", default=[], metavar="SHOW=URL")
    parser.add_argument("--source", type=Path, required=True, help="source audio root used by the audit")
    parser.add_argument("--output", type=Path, required=True, help="M4B output root")
    parser.add_argument("--timeout", type=int, default=20)
    parser.add_argument("--apply", action="store_true", help="perform conversion; default is read-only preflight")
    args = parser.parse_args()
    if not 1 <= args.timeout <= 60:
        parser.error("--timeout must be between 1 and 60 seconds")
    try:
        feeds = parse_feed_mapping(args.feed)
        if not feeds:
            parser.error("supply at least one explicit --feed SHOW=URL mapping")
        audit = json.loads(args.audit_json.read_text(encoding="utf-8"))
        if Path(args.source).expanduser().resolve() != Path(audit["source"]).expanduser().resolve():
            raise ValueError("--source must exactly match the source root recorded in the audit")
        plan = build_plan(args.audit_json, feeds, timeout=args.timeout)
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        if not args.apply:
            print("PREFLIGHT_ONLY: no M4B or companion file was written")
            return 0
        outcomes = apply_plan(plan, args.source, args.output)
        print(json.dumps({"applied": True, "results": outcomes}, ensure_ascii=False, indent=2))
        acceptable = {"CONVERTED", "SKIPPED_VALIDATED"}
        return 1 if any(row["status"] not in acceptable for row in outcomes) else 0
    except Exception as exc:
        print("ERROR: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
