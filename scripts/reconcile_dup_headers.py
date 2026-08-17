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
import shutil
import sys
from pathlib import Path

import yaml


def _fingerprint(item) -> str:
    """Stable identity for dedup (canonical, sorted-key dump)."""
    return yaml.safe_dump(item, sort_keys=True, allow_unicode=True, default_flow_style=False)


def reconcile_duplicate_headers(path, key: str = "learnings", dry_run: bool = False) -> dict:
    """Merge duplicate ``key:`` blocks into one. Returns a report dict.

    Report keys: changed, headers_before, blocks_merged, unioned_items,
    safe_load_before, safe_load_after.
    """
    p = Path(path)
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
        fresh header. Raises the original error if salvage yields nothing."""
        body = [ln for ln in seg.splitlines() if not ln.startswith(f"{key}:")]
        if not any(ln.strip() for ln in body):
            raise ValueError(f"salvage found no item lines in: {seg[:80]!r}")
        indents = [len(ln) - len(ln.lstrip()) for ln in body if ln.strip()]
        base = min(indents)
        text = f"{key}:\n" + "\n".join(
            (ln[base:] if ln.strip() else "") for ln in body
        )
        return (yaml.safe_load(text) or {}).get(key) or []

    blocks = []
    for bi, start in enumerate(hidx):
        end = hidx[bi + 1] if bi + 1 < len(hidx) else len(lines)
        seg = "\n".join(lines[start:end])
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

    if not dry_run:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(p, p.with_suffix(p.suffix + f".bak-reconcile-{stamp}"))
        p.write_text(
            yaml.safe_dump({key: merged}, sort_keys=False, allow_unicode=True, default_flow_style=False),
            encoding="utf-8",
        )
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

    rep = reconcile_duplicate_headers(a.file, a.key, a.dry_run)
    print(rep)
    if rep["changed"] and not a.dry_run and rep["safe_load_after"] <= max(rep["safe_load_before"], 0):
        print("WARNING: no net recovery — investigate before trusting", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
