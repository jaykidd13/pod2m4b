#!/usr/bin/env python3
"""Atomic, source-hash keyed completion ledger for moved or consumed episodes."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 1
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def ledger_path() -> Path:
    """Return the persistent user-cache location, not Termux's volatile tmp."""
    return Path.home() / ".cache" / "pod2m4b" / "completion-ledger.json"


def _identity_key(source_sha256: str, show: str, title: str, source_path: str) -> str:
    digest = str(source_sha256 or "").lower()
    if not _SHA256.fullmatch(digest):
        raise ValueError("source_sha256 must be a lowercase or uppercase SHA-256")
    if not str(show or "").strip() or not str(title or "").strip():
        raise ValueError("show and title are required for completion record metadata")
    resolved_source = str(Path(source_path).expanduser().resolve())
    if not resolved_source:
        raise ValueError("source_path is required for a stable completion identity")
    # Source bytes plus the stable Podcast Addict source path distinguish
    # byte-identical episodes without depending on mutable output names.
    material = digest + "\0" + resolved_source
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def load(path: Path | None = None) -> dict:
    """Load and strictly validate the ledger; corruption fails closed."""
    target = Path(path) if path is not None else ledger_path()
    if not target.exists():
        return {"schema_version": SCHEMA_VERSION, "records": {}}
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"completion ledger cannot be read safely: {target}: {exc}") from exc
    if (not isinstance(payload, dict)
            or payload.get("schema_version") != SCHEMA_VERSION
            or not isinstance(payload.get("records"), dict)):
        raise RuntimeError(f"completion ledger has an unsupported or malformed schema: {target}")
    for key, record in payload["records"].items():
        if (not isinstance(key, str) or not _SHA256.fullmatch(key)
                or not isinstance(record, dict)
                or record.get("status") not in {"completed", "consumed"}
                or not _SHA256.fullmatch(str(record.get("source_sha256") or "").lower())
                or not str(record.get("show") or "").strip()
                or not str(record.get("title") or "").strip()
                or not str(record.get("source_path") or "").strip()
                or key != _identity_key(
                    record.get("source_sha256"), record.get("show"),
                    record.get("title"), record.get("source_path")
                )):
            raise RuntimeError(f"completion ledger contains an invalid record: {key!r}")
    return payload


def get_record(source_sha256: str, show: str, title: str, source_path: str,
               path: Path | None = None) -> dict | None:
    payload = load(path)
    key = _identity_key(source_sha256, show, title, source_path)
    record = payload["records"].get(key)
    return dict(record) if record else None


def _write(payload: dict, path: Path | None = None) -> None:
    target = Path(path) if path is not None else ledger_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    backup = target.with_suffix(target.suffix + ".bak")
    if target.exists():
        # Preserve the previous known-good ledger before replacing it.
        shutil.copy2(target, backup)
    fd, name = tempfile.mkstemp(
        prefix="." + target.name + ".", suffix=".partial", dir=str(target.parent)
    )
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
        try:
            directory_fd = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            pass
    finally:
        temporary.unlink(missing_ok=True)


def record_completed(
    source_sha256: str, show: str, title: str, *,
    source_path: str, output_path: str, output_sha256: str,
    chapter_count: int, allow_consumed_reset: bool = False,
    path: Path | None = None,
) -> dict:
    """Record only a validated published output; never downgrade consumed state."""
    key = _identity_key(source_sha256, show, title, source_path)
    if not _SHA256.fullmatch(str(output_sha256 or "").lower()):
        raise ValueError("output_sha256 must be a valid SHA-256")
    if not isinstance(chapter_count, int) or isinstance(chapter_count, bool) or chapter_count < 1:
        raise ValueError("chapter_count must be a positive integer")
    payload = load(path)
    previous = payload["records"].get(key, {})
    if previous.get("status") == "consumed" and not allow_consumed_reset:
        return dict(previous)
    record = {
        "status": "completed",
        "source_sha256": str(source_sha256).lower(),
        "show": str(show).strip(),
        "title": str(title).strip(),
        "source_path": str(Path(source_path).expanduser().resolve()),
        "output_path": str(output_path),
        "output_sha256": str(output_sha256).lower(),
        "chapter_count": chapter_count,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    payload["records"][key] = record
    _write(payload, path)
    return dict(record)


def mark_consumed(
    source_sha256: str, show: str, title: str, *,
    source_path: str, path: Path | None = None,
) -> dict:
    """Persist the user's explicit instruction that an episode was consumed."""
    key = _identity_key(source_sha256, show, title, source_path)
    payload = load(path)
    previous = payload["records"].get(key, {})
    record = {
        **previous,
        "status": "consumed",
        "source_sha256": str(source_sha256).lower(),
        "show": str(show).strip(),
        "title": str(title).strip(),
        "source_path": str(Path(source_path).expanduser().resolve()),
        "consumed_at": datetime.now(timezone.utc).isoformat(),
    }
    payload["records"][key] = record
    _write(payload, path)
    return dict(record)
