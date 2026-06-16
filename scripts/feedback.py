#!/usr/bin/env python3
"""
LeaFS — Feedback Agent Runner (SIA pattern 3).

Scans one or both tiers (global + project) for memory-health findings:
stale lessons, near-duplicate pairs, repeated-pattern skill candidates, and
expired-provisional learnings. Prints a report. With --apply, performs the
bounded, safe mutations (status -> stale + lineage notes) — deletion is
never performed.

Mirrors consolidate.py shape: try/except everywhere, always exits 0.

Usage:
    feedback.py [--apply] [--tier global|project|both] [--json]
"""

import json
import os
import select
import sys

# Add scripts dir to path for lib imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.storage import global_learnings_dir, project_learnings_dir
from lib.feedback import scan_tier, apply_scan


# ---------------------------------------------------------------------------
# Stdin helper
# ---------------------------------------------------------------------------

def _drain_stdin(timeout=0.0):
    """Consume piped stdin if data is ready within `timeout` seconds.

    Avoids blocking when run as a standalone CLI (no piped input). Mirrors
    consolidate.py's hook-compat stdin drain without hanging terminal runs.
    """
    try:
        if sys.stdin.isatty():
            return
        # Only read if data is actually available right now.
        ready, _, _ = select.select([sys.stdin], [], [], timeout)
        if ready:
            sys.stdin.read()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Tier resolution
# ---------------------------------------------------------------------------

def _resolve_tiers(tier):
    """Return the list of tier dirs to scan for the given --tier value."""
    dirs = []
    if tier in ("global", "both"):
        dirs.append(global_learnings_dir())
    if tier in ("project", "both"):
        pdir = project_learnings_dir()
        if pdir:
            dirs.append(pdir)
    return dirs


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------

def _parse_args(argv):
    """Parse argv. Returns (apply, tier, as_json)."""
    apply = False
    tier = "both"
    as_json = False

    args = list(argv or [])
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--apply":
            apply = True
        elif arg == "--json":
            as_json = True
        elif arg == "--tier":
            if i + 1 < len(args):
                tier = args[i + 1]
                i += 1
        elif arg.startswith("--tier="):
            tier = arg.split("=", 1)[1]
        i += 1

    return apply, tier, as_json


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def _format_text(tier_dir, scan, counts):
    """Format a human-readable report for a single tier."""
    lines = []
    lines.append("## Feedback report — {}".format(tier_dir))
    lines.append("  stale: {}".format(len(scan["stale"])))
    lines.append("  duplicates: {}".format(len(scan["duplicates"])))
    lines.append("  skill_candidates: {}".format(len(scan["skill_candidates"])))
    lines.append("  expired_provisional: {}".format(
        len(scan["expired_provisional"])))
    if counts is not None:
        lines.append("  applied:")
        lines.append("    stale: {}".format(counts["stale"]))
        lines.append("    expired_provisional: {}".format(
            counts["expired_provisional"]))
    if scan["stale"]:
        lines.append("  stale ids: " + ", ".join(scan["stale"]))
    if scan["expired_provisional"]:
        lines.append("  expired_provisional ids: " +
                     ", ".join(scan["expired_provisional"]))
    if scan["skill_candidates"]:
        names = ["{}x {}".format(c["count"], c["fingerprint"][:8])
                 for c in scan["skill_candidates"]]
        lines.append("  skill_candidates: " + " | ".join(names))
    return "\n".join(lines)


def _merge_scans(reports):
    """Merge per-tier scan dicts into one combined scan dict."""
    merged = {"stale": [], "duplicates": [], "skill_candidates": [],
              "expired_provisional": []}
    for _tier_dir, scan in reports:
        merged["stale"].extend(scan.get("stale", []))
        merged["duplicates"].extend(scan.get("duplicates", []))
        merged["skill_candidates"].extend(scan.get("skill_candidates", []))
        merged["expired_provisional"].extend(
            scan.get("expired_provisional", []))
    return merged


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main(argv=None):
    """Entry point. Accepts an explicit argv for testability.

    Returns the exit code (always 0). Callers/tests assert on the return
    value; the `__main__` block calls sys.exit() on it.
    """
    if argv is None:
        argv = sys.argv[1:]

    try:
        apply_changes, tier, as_json = _parse_args(argv)
        tier_dirs = _resolve_tiers(tier)

        # Consume stdin if piped (hook context) to avoid pipe errors.
        _drain_stdin()

        # Scan each resolved tier.
        per_tier = []  # list of (tier_dir, scan)
        for tier_dir in tier_dirs:
            scan = scan_tier(tier_dir)
            per_tier.append((tier_dir, scan))

        if not per_tier:
            # No tiers resolved (e.g. --tier project with no project dir).
            per_tier = [("<none>", {"stale": [], "duplicates": [],
                                    "skill_candidates": [],
                                    "expired_provisional": []})]

        # Apply mutations if requested (bounded: status -> stale + notes).
        per_tier_counts = {}  # tier_dir -> counts
        if apply_changes:
            for tier_dir, scan in per_tier:
                if tier_dir == "<none>":
                    per_tier_counts[tier_dir] = {
                        "stale": 0, "duplicates": 0,
                        "skill_candidates": 0, "expired_provisional": 0}
                    continue
                per_tier_counts[tier_dir] = apply_scan(tier_dir, scan)

        merged_scan = _merge_scans(per_tier)

        if as_json:
            payload = dict(merged_scan)
            if apply_changes:
                total = {"stale": 0, "duplicates": 0,
                         "skill_candidates": 0, "expired_provisional": 0}
                for c in per_tier_counts.values():
                    for k in total:
                        total[k] += c.get(k, 0)
                payload["applied"] = total
            print(json.dumps(payload, indent=2))
        else:
            out_lines = []
            for tier_dir, scan in per_tier:
                counts = per_tier_counts.get(tier_dir) if apply_changes else None
                out_lines.append(_format_text(tier_dir, scan, counts))
            print("\n\n".join(out_lines))

    except Exception as e:
        # Never crash — preserve the never-fail (exit 0) contract. Diagnostics
        # go to stderr so stdout stays clean for piping; a real crash is now
        # distinguishable from a healthy empty tier instead of being silent.
        try:
            import traceback
            sys.stderr.write("feedback: {}\n".format(repr(e)))
            sys.stderr.write(traceback.format_exc())
        except Exception:
            pass

    return 0


if __name__ == "__main__":
    sys.exit(main())
