"""Demo: the cover algorithm's constant-context property, against REAL leafs data.

Loads the user's actual leaFS lessons from ``~/.claude/learnings/*.yaml`` (the
JSON-content tag files), builds a temporal memory list, and shows that the
``cover(T, 96)`` reading window stays at <= 96 lines whether the store holds 30
lessons or a million -- while raw storage keeps growing. Also renders the
recency-decaying view of the real lessons and the (C) hybrid fusion shape.

Run: ``python3 examples/cover_demo.py``
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Make ``leafs`` importable when running from the worktree root.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from leafs.cover import cover, hybrid_view, view  # noqa: E402

BUDGET = 96            # OptMem default reading window (~8k tokens of dense text)
TOK_PER_LINE = 83      # OptMem heuristic: 96 lines ~= 8k tokens
LEARNINGS_DIR = Path(os.path.expanduser("~/.claude/learnings"))

# A tiny leaFS-style domain scorer (mirrors scripts/lib/retrieval.py:score_learning
# domain_match boost). In the full plan this calls the real score_learning.
ACTIVE_DOMAIN_KEYWORDS = ["docker", "container", "compose", "terraform", "auth",
                          "token", "session", "database", "migration", "pytest",
                          "test", "ci", "deploy", "secret", "ansible"]


def score_relevance(rule: str) -> float:
    """Count of active-domain keyword hits in the rule text (leaFS domain boost)."""
    low = rule.lower()
    return float(sum(low.count(kw) for kw in ACTIVE_DOMAIN_KEYWORDS))


def load_real_lessons() -> list[dict]:
    """Load real leaFS lessons from the global learnings dir, oldest first.

    Each lesson is ``{rule, tags, created}``. Tag files only (skips pending,
    backups, config, index, analytics). Falls back to synthetic data if absent.
    """
    if not LEARNINGS_DIR.is_dir():
        return _synthetic(30)
    skip = ("pending", "_", "config", "index", "analytics")
    lessons: list[dict] = []
    for path in sorted(LEARNINGS_DIR.glob("*.yaml")):
        name = path.name
        if name.startswith(skip):
            continue
        try:
            data = json.loads(path.read_text())
        except (ValueError, OSError):
            continue
        for entry in data.get("learnings", []):
            rule = entry.get("rule")
            if not rule:
                continue
            lessons.append({
                "rule": rule,
                "tags": entry.get("tags", []),
                "created": entry.get("created") or entry.get("last_used") or "",
            })
    if not lessons:
        return _synthetic(30)
    # Oldest first so high index == present (what cover assumes).
    lessons.sort(key=lambda d: d["created"])
    return lessons


def _synthetic(n: int) -> list[dict]:
    return [{"rule": f"synthetic lesson #{i}", "tags": ["general"], "created": ""}
            for i in range(n)]


def fmt_rule(rule: str, width: int = 70) -> str:
    rule = " ".join(rule.split())
    return rule if len(rule) <= width else rule[: width - 1] + "…"


def section(title: str) -> None:
    print(f"\n{'=' * 72}\n{title}\n{'=' * 72}")


def main() -> None:
    lessons = load_real_lessons()
    real_T = len(lessons)

    # ------------------------------------------------------------------ #
    section(f"1. REAL leaFS lessons loaded: {real_T}")
    # ------------------------------------------------------------------ #
    by_tag: dict[str, int] = {}
    for d in lessons:
        for t in d.get("tags") or ["untagged"]:
            by_tag[t] = by_tag.get(t, 0) + 1
    print(f"source: {LEARNINGS_DIR}")
    print("by tag: " + ", ".join(f"{t}={n}" for t, n in
          sorted(by_tag.items(), key=lambda kv: -kv[1])))

    # ------------------------------------------------------------------ #
    section("2. CONSTANT-CONTEXT: wake size vs store size (budget=96)")
    # ------------------------------------------------------------------ #
    hdr = f"{'memories T':>12} | {'wake lines':>11} | {'budget':>7} | {'~tokens':>9} | {'oldest block':>13}"
    print(hdr)
    print("-" * len(hdr))
    for T in [real_T, 100, 1000, 10000, 100000, 1_000_000]:
        if T <= 0:
            continue
        c = cover(T, BUDGET)
        biggest = max((hi - lo for lo, hi in c), default=0)
        print(f"{T:>12,} | {len(c):>11} | {BUDGET:>7} | "
              f"{len(c) * TOK_PER_LINE:>9,} | {biggest:>13,}")
    print("\n=> wake lines never exceed 96, no matter how many memories exist.")
    print("=> the oldest block just gets coarser (one summary line spans more).")

    # ------------------------------------------------------------------ #
    section(f"3. RECENCY-DECAYING VIEW of your {real_T} real lessons (budget=96)")
    # ------------------------------------------------------------------ #
    rules = [d["rule"] for d in lessons]
    v = view(rules, BUDGET)
    print(f"rendered {real_T} lessons into {len(v)} lines. "
          f"Block size = how many lessons share one summary line.\n")
    for (lo, hi), members in v:
        size = hi - lo
        if size == 1:
            print(f"  [#{lo:>4}]       1  {fmt_rule(members[0])}")
        else:
            print(f"  [#{lo:>4}-#{hi - 1:<4}] {size:>2}  "
                  f"(summary of {size}; most recent: {fmt_rule(members[-1], 50)})")

    # ------------------------------------------------------------------ #
    section("4. (C) HYBRID fusion: temporal cover x domain-relevance (budget=96)")
    # ------------------------------------------------------------------ #
    hv = hybrid_view(rules, BUDGET, score_fn=score_relevance)
    relevant = [(block, ranked) for block, ranked in hv if ranked and score_relevance(ranked[0][1]) > 0]
    print(f"cover window: {len(hv)} lines (constant). "
          f"{len(relevant)} block(s) contain domain-relevant lessons.")
    print("Within each block, lessons are ranked by relevance so the summary\n"
          "head is the most relevant. Top relevant lesson per relevant block:\n")
    shown = 0
    for block, ranked in relevant:
        if shown >= 12:
            break
        idx, rule = ranked[0]
        print(f"  block {block}  (relevance {score_relevance(rule):.0f})  "
              f"#{idx}: {fmt_rule(rule, 54)}")
        shown += 1
    if not relevant:
        print("  (none of the loaded rules matched the demo domain keywords --")
        print("   the fusion still produces a constant-size window; relevance")
        print("   only reorders within blocks.)")

    print(f"\n{'=' * 72}\nDone. cover.py + tests + demo = the spike.\n{'=' * 72}")


if __name__ == "__main__":
    main()
