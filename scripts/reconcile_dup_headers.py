#!/usr/bin/env python3
"""Reconcile duplicate top-level mapping keys in an additive YAML file.

For every top-level ``key:`` header beyond the first, merge its item list
into the first occurrence (union, dedup by item fingerprint) and drop the
extra headers. Idempotent: a clean file is a no-op.

Generic — works on any additive YAML of shape ``{key: [items, ...]}``, not
just LeaFS ``pending.yaml``. This is the one-shot repair for Bug A
(duplicate ``learnings:`` headers → PyYAML last-key-wins data loss).

Usage:
    reconcile_dup_headers.py <file.yaml> [--key learnings] [--dry-run]

Exit codes: 0 clean / 0 repaired / 2 repaired-but-no-net-recovery (investigate).
"""

from __future__ import annotations

import argparse
import datetime
import fcntl
import os
import shutil
import sys
from contextlib import contextmanager
from pathlib import Path

import yaml


@contextmanager
def _flock(path):
    """Exclusive lock on the TARGET file's own ``<path>.lock``.

    The CLI is generic (``--key``), so we cannot reuse storage's
    pending.yaml.lock — we lock whatever file we are about to repair so a
    live session holding storage.pending_lock cannot interleave with our
    read→merge→backup→write span.
    """
    # CONVENTION: the lock file name is `<target>.lock`. When target is
    # pending.yaml this is EXACTLY storage.pending_lock's `pending.yaml.lock`
    # — the two names are intentionally equal so a live session holding
    # storage.pending_lock blocks a concurrent reconcile. DO NOT rename
    # either without renaming the other.
    fh = open(str(path) + ".lock", "a+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield
    finally:
        fh.close()  # closing releases the flock


def _fingerprint(item) -> str:
    """Stable identity for dedup (canonical, sorted-key dump)."""
    return yaml.safe_dump(item, sort_keys=True, allow_unicode=True, default_flow_style=False)


def reconcile_duplicate_headers(path, key: str = "learnings", dry_run: bool = False) -> dict:
    """Merge duplicate ``key:`` blocks into one. Returns a report dict.

    Report keys: changed, headers_before, blocks_merged, unioned_items,
    safe_load_before, safe_load_after.
    """
    p = Path(path)
    with _flock(p):
        return _reconcile_locked(p, key, dry_run)


def _reconcile_locked(p, key: str, dry_run: bool) -> dict:
    text = p.read_text(encoding="utf-8")
    # Strip a leading UTF-8 BOM (only the BOM char, not whitespace) so the
    # first `key:` header is not invisible to the column-0 matcher — mirrors
    # storage.load_pending's BOM handling. Without this, a BOM'd dup-header
    # file no-ops here while load_pending rejects it → unrecoverable loop.
    text = text.lstrip("﻿")
    lines = text.split("\n")
    hidx = [i for i, ln in enumerate(lines) if ln.startswith(f"{key}:")]
    if len(hidx) <= 1:
        # Healthy means: parses to a MAPPING carrying `key` (storage's shape).
        # Anything else — unparseable (form B), a bare top-level SEQUENCE, a
        # mapping missing `key` — must fall through to the salvage path; a
        # bare-list pending.yaml is exactly what load_pending rejects while
        # safe_load happily parses (live incident 2026-08-21).
        try:
            loaded = yaml.safe_load(text)
        except yaml.YAMLError:
            pass  # single header but unparseable (form B) — fall through to salvage
        else:
            if isinstance(loaded, dict) and key in loaded:
                return {"changed": False, "headers_before": len(hidx), "blocks_merged": 0,
                        "unioned_items": None, "safe_load_before": None, "safe_load_after": None}

    import re as _re

    def _salvage(seg: str) -> list:
        """Recover items from an unparseable block by PER-ITEM salvage.

        Live corruption 2026-08-21: mixed indentation (col-0 items followed
        by a `key:` header with deeper-indented items). A single uniform
        dedent by the whole body's min indent cannot parse items at
        different levels and loses all but the deepest block. Instead, split
        the body into chunks at every item-starter line (`^\\s*- \\S`), dedent
        each chunk by its own min indent, and parse it alone under a fresh
        header. Chunks that fail to parse are skipped (counted); raises
        ValueError only when salvage recovers nothing at all."""
        body = [ln for ln in seg.splitlines() if not ln.startswith(f"{key}:")]
        if not any(ln.strip() for ln in body):
            raise ValueError(f"salvage found no item lines in: {seg[:80]!r}")
        chunks, cur = [], []
        for ln in body:
            if _re.match(r"^\s*- \S", ln):
                if cur:
                    chunks.append(cur)
                cur = [ln]
            elif cur:
                cur.append(ln)
        if cur:
            chunks.append(cur)
        results, skipped = [], 0
        for chunk in chunks:
            indents = [len(ln) - len(ln.lstrip()) for ln in chunk if ln.strip()]
            if not indents:
                skipped += 1
                continue
            base = min(indents)
            retext = f"{key}:\n" + "\n".join(
                (ln[base:] if ln.strip() else "") for ln in chunk
            )
            try:
                loaded = yaml.safe_load(retext)
            except yaml.YAMLError:
                skipped += 1
                continue
            items = (loaded or {}).get(key) if isinstance(loaded, dict) else loaded
            if isinstance(items, list):
                results.extend(it for it in items if isinstance(it, dict))
            elif isinstance(loaded, dict):
                skipped += 1
        if not results:
            # Nothing recoverable chunk-wise; refuse as before (the caller's
            # all-unrecoverable refusal semantics rely on this ValueError).
            raise ValueError(
                f"salvage failed to re-parse any item in segment {seg[:80]!r} "
                f"({skipped} chunk(s) skipped)"
            )
        return results

    # hidx == 0 + unparseable: the WHOLE text is one salvage block (the block
    # loop below would otherwise see zero headers and silently wipe the file).
    segments = []
    if len(hidx) == 0:
        segments = [text]
    else:
        # Live corruption 2026-08-21: bare col-0 items BEFORE the first
        # `key:` header. They live outside every header segment, so without
        # a leading pre-header segment they are silently dropped. Only add
        # it when non-blank content precedes the first header (empty for
        # all healthy/legacy forms).
        if any(ln.strip() for ln in lines[: hidx[0]]):
            segments.append("\n".join(lines[: hidx[0]]))
        for bi, start in enumerate(hidx):
            end = hidx[bi + 1] if bi + 1 < len(hidx) else len(lines)
            segments.append("\n".join(lines[start:end]))

    def _parse_block(seg: str) -> list:
        try:
            loaded = yaml.safe_load(seg)
            if not isinstance(loaded, dict):
                # parses, but not the `{key: [...]}` shape (e.g. a bare item
                # list, live form 2026-08-21) — route through salvage, which
                # re-parses the dedented body under a fresh header.
                return _salvage(seg)
            items = loaded.get(key) or []
            if not isinstance(items, list):
                # non-list inline value (e.g. `key: 5`, `key: {a: 1}`) — the
                # block holds no item list, treat as empty rather than crash.
                items = []
            return items
        except yaml.YAMLError:
            return _salvage(seg)

    blocks = [_parse_block(seg) for seg in segments]

    seen, merged = set(), []
    for block in blocks:  # union in order; dedup identical items across blocks
        for it in block:
            fp = _fingerprint(it)
            if fp not in seen:
                seen.add(fp)
                merged.append(it)

    try:
        _loaded = yaml.safe_load(text)
        _before = _loaded.get(key) if isinstance(_loaded, dict) else None
        before = len(_before) if isinstance(_before, list) else -1  # non-dict/non-list == unparseable-equivalent
    except yaml.YAMLError:
        before = -1  # unparseable pre-state; the post-state check below still guards

    if before == -1 and not merged:
        raise ValueError(
            f"{p}: pre-state is unparseable and salvage recovered no items; "
            f"refusing to overwrite — file left untouched"
        )

    if not dry_run:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(p, p.with_suffix(p.suffix + f".bak-reconcile-{stamp}"))
        tmp = str(p) + ".tmp-reconcile"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(yaml.safe_dump({key: merged}, sort_keys=False, allow_unicode=True, default_flow_style=False))
        os.replace(tmp, p)
        after = len((yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get(key) or [])
    else:
        after = len(merged)

    return {"changed": True, "headers_before": len(hidx), "blocks_merged": len(hidx),
            "unioned_items": len(merged), "safe_load_before": before, "safe_load_after": after}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("file")
    ap.add_argument("--key", default="learnings")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    try:
        rep = reconcile_duplicate_headers(a.file, a.key, a.dry_run)
    except (ValueError, TypeError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(rep)
    # Salvage from an unverifiable pre-state: we cannot prove nothing was
    # lost (the pre-repair file did not parse). Warn loudly but still exit 0
    # — the repair itself succeeded.
    if rep["changed"] and not a.dry_run and rep["safe_load_before"] == -1:
        print(
            "WARNING: pre-state was unparseable — recovered-item count is "
            "unverifiable against the original; a backup of the pre-state is "
            "at the .bak-reconcile-* sibling. Inspect it before trusting.",
            file=sys.stderr,
        )
    # Warn only when data was actually LOST relative to the pre-state (before
    # is -1 for an unparseable pre-state, treated as 0). A fully successful
    # form-A repair has before == after (PyYAML last-key-wins already showed
    # all items) and must exit 0.
    if rep["changed"] and not a.dry_run and rep["safe_load_after"] < max(rep["safe_load_before"], 0):
        print("WARNING: no net recovery — investigate before trusting", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
