from __future__ import annotations
import hashlib
import re
from pathlib import Path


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
    for path in source_root.rglob('*'):
        if not path.is_file() or path.suffix.lower() not in extensions:
            continue
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError as exc:
            raise RuntimeError(f"source scan incomplete ({path}): {exc}; refusing cleanup")
        source_hashes.setdefault(digest, []).append(path.resolve())
    candidates = []
    recorded = 0
    for sidecar in output_root.rglob('*.txt'):
        try:
            content = sidecar.read_text(encoding='utf-8', errors='replace')
        except OSError as exc:
            raise RuntimeError(f"cannot read sidecar {sidecar}: {exc}; refusing cleanup")
        p = re.search(r'(?m)^Source identity path: (.+)$', content)
        h = re.search(r'(?m)^Source identity sha256: ([0-9a-f]{64})$', content)
        if not p or not h:
            continue
        recorded += 1
        output = sidecar.with_suffix('.m4b')
        if not output.is_file():
            continue
        source = Path(p.group(1)).expanduser().resolve()
        try:
            source.relative_to(source_root)
        except ValueError:
            continue
        digest = h.group(1)
        if source.is_file():
            try:
                current = hashlib.sha256(source.read_bytes()).hexdigest()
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
