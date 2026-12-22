from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def prune_deleted_sources(source_root: Path, output_root: Path, apply: bool = False) -> int:
    source_root = source_root.expanduser().resolve()
    output_root = output_root.expanduser().resolve()
    if not source_root.is_dir():
        raise RuntimeError(f"source root unavailable; refusing cleanup: {source_root}")
    if not output_root.is_dir():
        print("ORPHAN_CLEANUP: no output directory; nothing to do")
        return 0
    extensions = {'.mp3', '.m4a', '.m4b', '.aac', '.ogg', '.opus', '.flac', '.wav', '.wma'}
    source_hashes = {}
    def scan_error(exc):
        raise RuntimeError(f"source scan incomplete: {exc}; refusing cleanup")
    for directory, _dirs, files in os.walk(source_root, onerror=scan_error):
        for filename in files:
            path = Path(directory) / filename
            if path.suffix.lower() not in extensions:
                continue
            try:
                digest = sha256_file(path)
            except OSError as exc:
                raise RuntimeError(f"source scan incomplete ({path}): {exc}; refusing cleanup")
            source_hashes.setdefault(digest, []).append(path.resolve())
    candidates = []
    recorded = 0
    for sidecar in output_root.rglob('*.source.json'):
        try:
            record = json.loads(sidecar.read_text(encoding='utf-8'))
            recorded_path = Path(record['source_path']).expanduser()
            digest = record['source_sha256']
            output_digest = record['output_sha256']
            recorded_output = Path(record['output_path']).expanduser().resolve()
            if not isinstance(digest, str) or len(digest) != 64 or not isinstance(output_digest, str) or len(output_digest) != 64:
                continue
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise RuntimeError(f"invalid source identity record {sidecar}: {exc}; refusing cleanup")
        recorded += 1
        output = sidecar.with_name(sidecar.name[:-len('.source.json')] + '.m4b')
        if not output.is_file():
            continue
        if recorded_output != output.resolve():
            print(f"HOLD_OUTPUT_PATH_MISMATCH: {output}")
            continue
        try:
            current_output_digest = sha256_file(output)
        except OSError as exc:
            raise RuntimeError(f"cannot verify output {output}: {exc}; refusing cleanup")
        if current_output_digest != output_digest:
            print(f"HOLD_OUTPUT_CHANGED: {output}")
            continue
        source = recorded_path.resolve()
        try:
            source.relative_to(source_root)
        except ValueError:
            continue
        if source.is_file():
            try:
                current = sha256_file(source)
            except OSError as exc:
                raise RuntimeError(f"cannot verify source {source}: {exc}; refusing cleanup")
            if current != digest:
                print(f"HOLD_SOURCE_CHANGED: {output} | {source}")
            continue
        if source_hashes.get(digest):
            print(f"HOLD_SOURCE_MOVED: {output} | matching source found elsewhere")
            continue
        candidates.append((output, sidecar, source))
    print(f"ORPHAN_CLEANUP_RECORDED_OUTPUTS={recorded}")
    print(f"ORPHAN_CLEANUP_CANDIDATES={len(candidates)}")
    for output, sidecar, source in candidates:
        print(f"{'DELETE' if apply else 'WOULD_DELETE'}_M4B: {output} | missing source: {source}")
    if not apply:
        print("ORPHAN_CLEANUP_MODE=PREVIEW (use --confirm-prune to apply)")
        return 0
    deleted = 0
    for output, sidecar, source in candidates:
        if source.exists():
            print(f"HOLD_SOURCE_REAPPEARED: {output} | {source}")
            continue
        output.unlink()
        if sidecar.exists():
            sidecar.unlink()
        deleted += 1
        print(f"DELETED_ORPHAN_M4B: {output}")
    print(f"ORPHAN_CLEANUP_DELETED={deleted}")
    return 0
