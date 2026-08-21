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
    lines = text.split("\n")
    hidx = [i for i, ln in enumerate(lines) if ln.startswith(f"{key}:")]
    if len(hidx) <= 1:
        try:
            yaml.safe_load(text)
            return {"changed": False, "headers_before": len(hidx), "blocks_merged": 0,
                    "unioned_items": None, "safe_load_before": None, "safe_load_after": None}
        except yaml.YAMLError:
            pass  # single header but unparseable (form B) — fall through to salvage

    def _salvage(seg: str) -> list:
        """Recover items from an unparseable block (e.g. `key: []` header with
        indented items hand-appended after it — live corruption 2026-08-16).
        Strip header line(s), dedent the body to column 0, re-parse under a
        fresh header. Raises ValueError if salvage cannot re-parse."""
        body = [ln for ln in seg.splitlines() if not ln.startswith(f"{key}:")]
        if not any(ln.strip() for ln in body):
            raise ValueError(f"salvage found no item lines in: {seg[:80]!r}")
        indents = [len(ln) - len(ln.lstrip()) for ln in body if ln.strip()]
        base = min(indents)
        retext = f"{key}:\n" + "\n".join(
            (ln[base:] if ln.strip() else "") for ln in body
        )
        try:
            return (yaml.safe_load(retext) or {}).get(key) or []
        except yaml.YAMLError as e:
            raise ValueError(
                f"salvage failed to re-parse segment {seg[:80]!r}: {e}"
            ) from e

    # hidx == 0 + unparseable: the WHOLE text is one salvage block (the block
    # loop below would otherwise see zero headers and silently wipe the file).
    segments = []
    if len(hidx) == 0:
        segments = [text]
    else:
        for bi, start in enumerate(hidx):
            end = hidx[bi + 1] if bi + 1 < len(hidx) else len(lines)
            segments.append("\n".join(lines[start:end]))

    blocks = []
    for seg in segments:
        try:
            items = (yaml.safe_load(seg) or {}).get(key) or []
        except yaml.YAMLError:
            items = _salvage(seg)
        blocks.append(items)

    seen, merged = set(), []
    for block in blocks:  # union in order; dedup identical items across blocks
        for it in block:
            fp = _fingerprint(it)
            if fp not in seen:
                seen.add(fp)
                merged.append(it)

    try:
        before = len((yaml.safe_load(text) or {}).get(key) or [])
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
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(rep)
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
