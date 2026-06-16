#!/usr/bin/env python3
"""
LeaFS — Stats Collector / Dashboard (SIA pattern 8).

Read-only summary of memory health for a tier: total learnings, breakdowns by
status and lesson class, provisional/validated counts, accumulated time saved,
total applications, and a top-applied leaderboard. Emits JSON or text.

Mirrors consolidate.py shape: try/except everywhere, always exits 0. Never
mutates the tier.

Usage:
    stats.py [--tier global|project|both] [--json]
"""

import json
import os
import select
import sys

# Add scripts dir to path for lib imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.storage import global_learnings_dir, project_learnings_dir


def _drain_stdin(timeout=0.0):
    """Consume piped stdin if data is ready within `timeout` seconds.

    Avoids blocking when run as a standalone CLI (no piped input).
    """
    try:
        if sys.stdin.isatty():
            return
        ready, _, _ = select.select([sys.stdin], [], [], timeout)
        if ready:
            sys.stdin.read()
    except Exception:
        pass


# Files that are not tag files — skipped when scanning a tier dir.
_NON_TAG_FILES = ("index.yaml", "pending.yaml", "_uncategorized.yaml")

# How many entries the top-applied leaderboard holds.
TOP_APPLIED_LIMIT = 10


# ---------------------------------------------------------------------------
# I/O helpers (local — avoid coupling to storage.py private names)
# ---------------------------------------------------------------------------

def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError, ValueError):
        return {}


def _safe_metrics(learning):
    """Return numerically-coerced metric defaults for the learning."""
    defaults = {"applied_count": 0, "successes": 0, "failures": 0,
                "time_saved_min": 0, "last_applied": None}
    m = learning.get("metrics")
    if not isinstance(m, dict):
        m = {}
    out = {}
    for k, default in defaults.items():
        v = m.get(k, default)
        if k == "last_applied":
            if v is not None and not isinstance(v, str):
                v = None
        else:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                v = default
        out[k] = v
    return out


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------

def collect_stats(tier_dir):
    """Collect read-only memory-health stats for a tier dir.

    Args:
        tier_dir: Tier directory path.

    Returns:
        Stats dict: {total, by_status, by_class, provisional_count,
        validated_count, total_time_saved_min, total_applied, top_applied}.
        Empty/missing dir → zeroed stats. Never raises.
    """
    stats = {
        "total": 0,
        "by_status": {},
        "by_class": {},
        "provisional_count": 0,
        "validated_count": 0,
        "total_time_saved_min": 0,
        "total_applied": 0,
        "top_applied": [],
    }

    try:
        filenames = os.listdir(tier_dir)
    except OSError:
        return stats

    applied_rows = []  # list of {id, rule, applied_count} for the leaderboard

    for fname in filenames:
        if not fname.endswith(".yaml") or fname in _NON_TAG_FILES:
            continue
        path = os.path.join(tier_dir, fname)
        tag_data = _read_json(path)
        learnings = tag_data.get("learnings")
        if not isinstance(learnings, list):
            continue

        for l in learnings:
            stats["total"] += 1

            status = l.get("status", "active")
            stats["by_status"][status] = stats["by_status"].get(status, 0) + 1

            cls = l.get("lesson_class", "process")
            stats["by_class"][cls] = stats["by_class"].get(cls, 0) + 1

            if l.get("provisional"):
                stats["provisional_count"] += 1
            if l.get("validated"):
                stats["validated_count"] += 1

            m = _safe_metrics(l)
            stats["total_applied"] += m["applied_count"]
            stats["total_time_saved_min"] += m["time_saved_min"]

            applied_rows.append({
                # Coerce a missing id to a placeholder so the leaderboard never
                # emits a raw "[None]" row. The learning is still counted in
                # total — only the display id is substituted.
                "id": l.get("id") if l.get("id") is not None else "(no-id)",
                "rule": l.get("rule", ""),
                "applied_count": m["applied_count"],
            })

    # Build the leaderboard: descending by applied_count, ties by id.
    applied_rows.sort(key=lambda r: (-r["applied_count"], str(r["id"])))
    stats["top_applied"] = [r for r in applied_rows[:TOP_APPLIED_LIMIT]
                            if r["applied_count"] > 0]

    return stats


# ---------------------------------------------------------------------------
# Formatters
# ---------------------------------------------------------------------------

def format_stats_json(stats):
    """Format stats as a JSON string. Never raises."""
    try:
        return json.dumps(stats, indent=2, ensure_ascii=False)
    except (TypeError, ValueError):
        return "{}"


def format_stats_text(stats):
    """Format stats as a human-readable text block. Never raises."""
    if not isinstance(stats, dict):
        stats = {}
    lines = []
    lines.append("## LeaFS stats")
    lines.append("  total: {}".format(stats.get("total", 0)))

    by_status = stats.get("by_status", {}) or {}
    if by_status:
        parts = ["{}={}".format(k, v) for k, v in sorted(by_status.items())]
        lines.append("  by_status: " + ", ".join(parts))
    else:
        lines.append("  by_status: (none)")

    by_class = stats.get("by_class", {}) or {}
    if by_class:
        parts = ["{}={}".format(k, v) for k, v in sorted(by_class.items())]
        lines.append("  by_class: " + ", ".join(parts))
    else:
        lines.append("  by_class: (none)")

    lines.append("  provisional: {}".format(stats.get("provisional_count", 0)))
    lines.append("  validated: {}".format(stats.get("validated_count", 0)))
    lines.append("  total_applied: {}".format(stats.get("total_applied", 0)))
    lines.append("  total_time_saved_min: {}".format(
        stats.get("total_time_saved_min", 0)))

    top = stats.get("top_applied", []) or []
    if top:
        lines.append("  top_applied:")
        for row in top:
            lines.append("    [{id}] {n}x {rule}".format(
                id=row.get("id"), n=row.get("applied_count", 0),
                rule=(row.get("rule", "") or "")[:60]))

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tier resolution + arg parsing
# ---------------------------------------------------------------------------

def _resolve_tiers(tier):
    dirs = []
    if tier in ("global", "both"):
        dirs.append(global_learnings_dir())
    if tier in ("project", "both"):
        pdir = project_learnings_dir()
        if pdir:
            dirs.append(pdir)
    return dirs


def _parse_args(argv):
    tier = "both"
    as_json = False
    args = list(argv or [])
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--json":
            as_json = True
        elif arg == "--tier":
            if i + 1 < len(args):
                tier = args[i + 1]
                i += 1
        elif arg.startswith("--tier="):
            tier = arg.split("=", 1)[1]
        i += 1
    return tier, as_json


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main(argv=None):
    """Entry point. Accepts an explicit argv for testability.

    Returns the exit code (always 0). The `__main__` block calls sys.exit()
    on it. Read-only: never mutates the tier.
    """
    if argv is None:
        argv = sys.argv[1:]

    try:
        tier, as_json = _parse_args(argv)
        tier_dirs = _resolve_tiers(tier)

        # Consume stdin if piped (hook context) to avoid pipe errors.
        _drain_stdin()

        # Aggregate stats across the resolved tiers.
        aggregated = {
            "total": 0, "by_status": {}, "by_class": {},
            "provisional_count": 0, "validated_count": 0,
            "total_time_saved_min": 0, "total_applied": 0,
            "top_applied": [],
        }
        for tier_dir in tier_dirs:
            s = collect_stats(tier_dir)
            aggregated["total"] += s["total"]
            for k, v in s["by_status"].items():
                aggregated["by_status"][k] = (
                    aggregated["by_status"].get(k, 0) + v)
            for k, v in s["by_class"].items():
                aggregated["by_class"][k] = (
                    aggregated["by_class"].get(k, 0) + v)
            aggregated["provisional_count"] += s["provisional_count"]
            aggregated["validated_count"] += s["validated_count"]
            aggregated["total_applied"] += s["total_applied"]
            aggregated["total_time_saved_min"] += s["total_time_saved_min"]
            aggregated["top_applied"].extend(s["top_applied"])

        # Re-rank the merged leaderboard.
        aggregated["top_applied"].sort(
            key=lambda r: (-r["applied_count"], str(r.get("id"))))
        aggregated["top_applied"] = aggregated["top_applied"][:TOP_APPLIED_LIMIT]

        if as_json:
            print(format_stats_json(aggregated))
        else:
            print(format_stats_text(aggregated))

    except Exception as e:
        # Never crash — preserve the never-fail (exit 0) contract. Diagnostics
        # go to stderr so stdout stays clean for piping; a real crash is now
        # distinguishable from a healthy empty tier instead of being silent.
        try:
            import traceback
            sys.stderr.write("stats: {}\n".format(repr(e)))
            sys.stderr.write(traceback.format_exc())
        except Exception:
            pass

    return 0


if __name__ == "__main__":
    sys.exit(main())
