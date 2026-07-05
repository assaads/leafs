# LeaFS v4 — Cross-Session Trajectory Aggregation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Compute analytics across sessions — error frequency by category and technology, improvement trends, coverage gaps, cross-project patterns, and time-to-resolution trends — periodically, persist them to an analytics file, and expose a queryable CLI ("show me error trends for React", "top 5 recurring error types").

**Architecture:** A pure module `scripts/lib/analytics.py` reads tiers and computes six aggregates into one analytics dict. `run_analytics` persists it to `~/.claude/learnings/_analytics.yaml`. A CLI `scripts/analytics.py` runs in two modes: `--compute` (recompute + persist, throttled hourly) and `--query "..."` (read the cached file + answer). Heavy work runs as a periodic/throttled job (registered on `PostToolUse` with a 1h throttle), **never on retrieval** — the retrieval path stays `<100ms`. Reuses the existing `_safe_metrics` / `_NON_TAG_FILES` / tag-file walk idiom from `stats.py`.

**Tech Stack:** Python 3 stdlib, pytest, Claude Code `PostToolUse` hook (throttled).

---

## Shared Design Decisions (read before any task)

1. **Analytics are computed periodically, never on retrieval.** The retrieval path must stay `<100ms`. `run_analytics` writes `_analytics.yaml`; reads are cheap.
2. **Improvement tracking is bucketed, not snapshot-based (MVP).** We don't yet store periodic accuracy snapshots. Instead we bucket entries by age (recent `< window_days` vs older) and compare aggregate success rates. Full before/after time-series is a documented gap.
3. **Coverage gap = category with failures but no high-confidence entry.** A `failure_type` (or tag) that has ≥1 entry with `metrics.failures > 0` AND no entry with `confidence ≥ 0.7` for that bucket → gap → candidate to create.
4. **Cross-project = error types shared across tiers.** `failure_type` (or `failure_step_category`) present in ≥2 distinct project tiers → strong global-propagation candidate (consumed by Plan 07).
5. **Query is keyword-routed.** `--query "top 5 recurring"` → top-N by frequency; `"react"` → filter by tech; `"trends"`/`"improving"` → improvement block. A small intent table; unknown queries print the full report.
6. **Never raise.** Every compute function is total.

---

## File Structure

**Create:**
- `scripts/lib/analytics.py` — compute functions + `run_analytics` + `query`.
- `scripts/analytics.py` — CLI (`--compute`, `--query`, `--json`).
- `tests/test_analytics.py` — compute + query tests.

**Modify:**
- `hooks/hooks.json` — register `analytics.py` on `PostToolUse` (1h throttle inside).
- `scripts/lib/config.py` — analytics config keys.
- `README.md` — analytics section.

---

## Task 1: Compute functions (`lib/analytics.py`)

**Files:**
- Create: `scripts/lib/analytics.py`
- Test: `tests/test_analytics.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_analytics.py`:

```python
"""Tests for cross-session analytics (lib/analytics.py)."""

import os
import json
import tempfile
import pytest
from scripts.lib import analytics as an


def _tier(tmp, entries, tag="backend"):
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, f"{tag}.yaml"), "w") as f:
        json.dump({"tag": tag, "learnings": entries}, f)
    with open(os.path.join(tmp, "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {tag: {"file": f"{tag}.yaml"}}}, f)
    return tmp


def _e(lid, **kw):
    base = {"id": lid, "rule": f"r{lid}", "tags": ["backend"], "confidence": 0.5,
            "metrics": {"applied_count": 0, "successes": 0, "failures": 0,
                        "time_saved_min": 0}}
    base.update(kw)
    return base


class TestFrequency:
    def test_by_failure_type(self, tmp_path):
        tier = _tier(str(tmp_path), [
            _e("L1", failure_type="wrong_api_or_tool"),
            _e("L2", failure_type="wrong_api_or_tool"),
            _e("L3", failure_type="wrong_syntax"),
        ])
        freq = an.error_frequency_by_category(tier)
        assert freq["failure_type"]["wrong_api_or_tool"] == 2
        assert freq["failure_type"]["wrong_syntax"] == 1

    def test_by_step_category(self, tmp_path):
        tier = _tier(str(tmp_path), [
            _e("L1", failure_step_category="tool_misuse"),
            _e("L2", failure_step_category="planning_error"),
        ])
        freq = an.error_frequency_by_category(tier)
        assert freq["failure_step_category"]["tool_misuse"] == 1

    def test_by_technology(self, tmp_path):
        tier = _tier(str(tmp_path), [
            _e("L1", tags=["backend", "database"]),
            _e("L2", tags=["backend"]),
        ])
        freq = an.error_frequency_by_technology(tier)
        assert freq["backend"] == 2
        assert freq["database"] == 1


class TestCoverageGaps:
    def test_flags_category_with_failures_no_high_conf_entry(self, tmp_path):
        tier = _tier(str(tmp_path), [
            _e("L1", failure_type="wrong_api_or_tool", confidence=0.3,
               metrics={"applied_count": 3, "successes": 0, "failures": 3, "time_saved_min": 0}),
        ])
        gaps = an.coverage_gaps(tier)
        assert "wrong_api_or_tool" in gaps

    def test_no_gap_when_high_confidence_entry_exists(self, tmp_path):
        tier = _tier(str(tmp_path), [
            _e("L1", failure_type="wrong_api_or_tool", confidence=0.85,
               metrics={"applied_count": 3, "successes": 1, "failures": 2, "time_saved_min": 0}),
        ])
        gaps = an.coverage_gaps(tier)
        assert "wrong_api_or_tool" not in gaps


class TestImprovement:
    def test_returns_recent_vs_older_success_rate(self, tmp_path):
        from datetime import datetime, timedelta
        recent = (datetime.utcnow() - timedelta(days=5)).strftime("%Y-%m-%d")
        old = (datetime.utcnow() - timedelta(days=60)).strftime("%Y-%m-%d")
        tier = _tier(str(tmp_path), [
            _e("L1", created=old, metrics={"applied_count": 4, "successes": 1, "failures": 3, "time_saved_min": 0}),
            _e("L2", created=recent, metrics={"applied_count": 4, "successes": 3, "failures": 1, "time_saved_min": 0}),
        ])
        imp = an.improvement(tier, window_days=30)
        assert imp["recent_success_rate"] > imp["older_success_rate"]
        assert imp["direction"] == "improving"


class TestCrossProject:
    def test_flags_shared_failure_type_across_tiers(self, tmp_path):
        t1 = _tier(str(tmp_path / "a"), [_e("L1", failure_type="wrong_syntax")])
        t2 = _tier(str(tmp_path / "b"), [_e("L2", failure_type="wrong_syntax")])
        cross = an.cross_project_patterns([t1, t2])
        assert "wrong_syntax" in cross
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_analytics.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement `scripts/lib/analytics.py`**

Create `scripts/lib/analytics.py`:

```python
"""LeaFS v4 cross-session analytics.

Computes error frequency (by category + technology), coverage gaps,
improvement trends, cross-project patterns, and time-saved totals.
Periodic only — never on the retrieval path. Pure functions; never raises.
"""

import json
import os
from datetime import datetime, timedelta

_NON_TAG_FILES = ("index.yaml", "pending.yaml", "_uncategorized.yaml",
                  "_archive.yaml", "config.yaml", "leafs-config.yaml",
                  "patterns.yaml", "_proposals.yaml", "_decisions.yaml",
                  "_analytics.yaml")


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return None


def _iter_learnings(tier_dir):
    try:
        files = os.listdir(tier_dir)
    except OSError:
        return
    for fname in sorted(files):
        if not fname.endswith(".yaml") or fname in _NON_TAG_FILES:
            continue
        data = _read_json(os.path.join(tier_dir, fname))
        learnings = (data or {}).get("learnings")
        if isinstance(learnings, list):
            for l in learnings:
                if isinstance(l, dict):
                    yield l


def _metrics(learning):
    m = learning.get("metrics") or {}
    return m if isinstance(m, dict) else {}


def error_frequency_by_category(tier_dir):
    by_ft, by_step = {}, {}
    for l in _iter_learnings(tier_dir):
        ft = l.get("failure_type")
        if ft:
            by_ft[ft] = by_ft.get(ft, 0) + 1
        sc = l.get("failure_step_category")
        if sc:
            by_step[sc] = by_step.get(sc, 0) + 1
    return {"failure_type": by_ft, "failure_step_category": by_step}


def error_frequency_by_technology(tier_dir):
    by_tech = {}
    for l in _iter_learnings(tier_dir):
        for t in (l.get("tags") or l.get("domains") or []):
            by_tech[t] = by_tech.get(t, 0) + 1
    return by_tech


def coverage_gaps(tier_dir, min_confidence=0.7):
    """Categories with failures but no high-confidence entry → candidate to create."""
    with_failures = set()
    high_conf = set()
    for l in _iter_learnings(tier_dir):
        ft = l.get("failure_type")
        if not ft:
            continue
        m = _metrics(l)
        if m.get("failures", 0) > 0:
            with_failures.add(ft)
        if l.get("confidence", 0) >= min_confidence:
            high_conf.add(ft)
    return sorted(with_failures - high_conf)


def improvement(tier_dir, window_days=30):
    """Compare aggregate success_rate of recent vs older entries."""
    cutoff = datetime.utcnow() - timedelta(days=window_days)

    def _rate(bucket):
        if not bucket:
            return None
        applied = sum(_metrics(l).get("applied_count", 0) for l in bucket)
        if not applied:
            return None
        succ = sum(_metrics(l).get("successes", 0) for l in bucket)
        return succ / applied

    recent, older = [], []
    for l in _iter_learnings(tier_dir):
        created = (l.get("created") or (l.get("created_at") or "")[:10])
        try:
            d = datetime.strptime(created, "%Y-%m-%d")
        except (ValueError, TypeError):
            continue
        (recent if d >= cutoff else older).append(l)

    r_rate = _rate(recent)
    o_rate = _rate(older)
    direction = "unknown"
    if r_rate is not None and o_rate is not None:
        direction = "improving" if r_rate > o_rate else ("flat" if r_rate == o_rate else "worsening")
    return {"recent_success_rate": r_rate or 0.0,
            "older_success_rate": o_rate or 0.0,
            "direction": direction,
            "recent_n": len(recent), "older_n": len(older)}


def cross_project_patterns(tier_dirs, min_tiers=2):
    """failure_types appearing in >= min_tiers distinct tiers → global candidate."""
    type_to_tiers = {}
    for tier in tier_dirs:
        seen = set()
        for l in _iter_learnings(tier):
            ft = l.get("failure_type")
            if ft:
                seen.add(ft)
        for ft in seen:
            type_to_tiers.setdefault(ft, 0)
            type_to_tiers[ft] += 1
    return sorted(ft for ft, n in type_to_tiers.items() if n >= min_tiers)


def time_saved_total(tier_dir):
    total = 0
    for l in _iter_learnings(tier_dir):
        total += _metrics(l).get("time_saved_min", 0)
    return total


def compute_analytics(tier_dir, project_tiers=None, window_days=30, now=None):
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    project_tiers = [t for t in (project_tiers or []) if t and os.path.isdir(t)]
    all_tiers = [tier_dir] + project_tiers
    return {
        "computed_at": today,
        "error_frequency": error_frequency_by_category(tier_dir),
        "error_frequency_by_technology": error_frequency_by_technology(tier_dir),
        "coverage_gaps": coverage_gaps(tier_dir),
        "improvement": improvement(tier_dir, window_days=window_days),
        "cross_project_patterns": cross_project_patterns(all_tiers),
        "time_saved_min": sum(time_saved_total(t) for t in all_tiers),
    }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_analytics.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/analytics.py tests/test_analytics.py
git commit -m "feat(leafs): cross-session analytics compute functions"
```

---

## Task 2: Persistence + `query`

**Files:**
- Modify: `scripts/lib/analytics.py` (add `run_analytics`, `load_analytics`, `save_analytics`, `query`)
- Test: `tests/test_analytics.py` (append `TestQuery`)

- [ ] **Step 1: Append the failing test**

Append to `tests/test_analytics.py`:

```python
class TestPersistAndQuery:
    def test_save_and_load(self, tmp_path):
        tier = _tier(str(tmp_path), [_e("L1", failure_type="wrong_syntax")])
        an.run_analytics(tier, now="2026-07-05")
        loaded = an.load_analytics(tier)
        assert loaded["computed_at"] == "2026-07-05"
        assert "error_frequency" in loaded

    def test_query_top_recurring(self, tmp_path):
        tier = _tier(str(tmp_path), [
            _e("L1", failure_type="wrong_api_or_tool"),
            _e("L2", failure_type="wrong_api_or_tool"),
            _e("L3", failure_type="wrong_api_or_tool"),
            _e("L4", failure_type="wrong_syntax"),
        ])
        an.run_analytics(tier, now="2026-07-05")
        result = an.query(tier, "top recurring error types")
        assert "wrong_api_or_tool" in result

    def test_query_filter_by_tech(self, tmp_path):
        tier = _tier(str(tmp_path), [_e("L1", tags=["react"])])
        an.run_analytics(tier, now="2026-07-05")
        result = an.query(tier, "react")
        assert "react" in result.lower()

    def test_query_coverage_gaps(self, tmp_path):
        tier = _tier(str(tmp_path), [
            _e("L1", failure_type="wrong_api_or_tool", confidence=0.2,
               metrics={"applied_count": 2, "successes": 0, "failures": 2, "time_saved_min": 0}),
        ])
        an.run_analytics(tier, now="2026-07-05")
        result = an.query(tier, "coverage gaps")
        assert "wrong_api_or_tool" in result
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_analytics.py::TestPersistAndQuery -v`
Expected: FAIL — functions don't exist.

- [ ] **Step 3: Implement persistence + `query`**

Append to `scripts/lib/analytics.py`:

```python
def _analytics_path(tier_dir):
    return os.path.join(tier_dir, "_analytics.yaml")


def load_analytics(tier_dir):
    data = _read_json(_analytics_path(tier_dir))
    return data if isinstance(data, dict) else {}


def save_analytics(tier_dir, analytics):
    path = _analytics_path(tier_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(analytics, f, indent=2, ensure_ascii=False)


def run_analytics(tier_dir, project_tiers=None, window_days=30, now=None,
                  persist=True):
    analytics = compute_analytics(tier_dir, project_tiers=project_tiers,
                                  window_days=window_days, now=now)
    if persist:
        try:
            save_analytics(tier_dir, analytics)
        except Exception:
            pass
    return analytics


def query(tier_dir, q):
    """Answer a free-text query against the cached analytics file.

    Keyword-routed: 'top'/'recurring' → frequency ranking; 'gap'/'coverage'
    → coverage gaps; 'trend'/'improv' → improvement block; otherwise if the
    query matches a known technology/category, filter; else full report.
    """
    a = load_analytics(tier_dir)
    if not a:
        return "No analytics yet. Run: python3 scripts/analytics.py --compute"
    ql = (q or "").lower()

    if "top" in ql or "recurring" in ql:
        freq = a.get("error_frequency", {}).get("failure_type", {})
        ranked = sorted(freq.items(), key=lambda kv: kv[1], reverse=True)
        lines = [f"Top recurring failure types:"]
        lines += [f"  {k}: {v}x" for k, v in ranked[:5]]
        return "\n".join(lines) or "No failure-type data."

    if "gap" in ql or "coverage" in ql:
        gaps = a.get("coverage_gaps", [])
        if not gaps:
            return "No coverage gaps — every failure category has a high-confidence entry."
        return "Coverage gaps (failures with no high-confidence entry):\n  " + "\n  ".join(gaps)

    if "trend" in ql or "improv" in ql:
        imp = a.get("improvement", {})
        return (f"Improvement: {imp.get('direction', 'unknown')} "
                f"(recent {imp.get('recent_success_rate', 0):.2f} vs "
                f"older {imp.get('older_success_rate', 0):.2f})")

    # Technology/category filter
    tech = a.get("error_frequency_by_technology", {})
    ft = a.get("error_frequency", {}).get("failure_type", {})
    hits = []
    for key, val in {**tech, **ft}.items():
        if ql and ql in key.lower():
            hits.append(f"{key}: {val}")
    if hits:
        return f"Matches for '{q}':\n  " + "\n  ".join(hits)

    # Full report fallback
    return json.dumps(a, indent=2)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_analytics.py -q`
Expected: PASS — full analytics suite green.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/analytics.py tests/test_analytics.py
git commit -m "feat(leafs): analytics persistence + keyword-routed query"
```

---

## Task 3: CLI (`scripts/analytics.py`)

**Files:**
- Create: `scripts/analytics.py`
- Test: `tests/test_analytics_cli.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_analytics_cli.py`:

```python
"""Tests for the analytics CLI."""

import os
import json
import tempfile
from unittest import mock
from scripts import analytics as cli


def _tier(tmp):
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "backend.yaml"), "w") as f:
        json.dump({"tag": "backend", "learnings": [
            {"id": "L1", "rule": "r", "tags": ["backend"], "confidence": 0.5,
             "failure_type": "wrong_syntax"}]}, f)
    with open(os.path.join(tmp, "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {"backend": {"file": "backend.yaml"}}}, f)
    return tmp


def test_compute_mode_persists_and_prints(capsys):
    with tempfile.TemporaryDirectory() as tmp:
        _tier(tmp)
        with mock.patch.object(cli, "global_learnings_dir", return_value=tmp), \
             mock.patch.object(cli, "project_learnings_dir", return_value=None), \
             mock.patch.object(cli, "_throttle_file", return_value=os.path.join(tmp, ".a_throttle")), \
             mock.patch.object(cli, "is_throttled", return_value=False):
            cli.main(["--compute"])
        assert os.path.exists(os.path.join(tmp, "_analytics.yaml"))


def test_query_mode_prints_answer(capsys):
    with tempfile.TemporaryDirectory() as tmp:
        _tier(tmp)
        with mock.patch.object(cli, "global_learnings_dir", return_value=tmp), \
             mock.patch.object(cli, "project_learnings_dir", return_value=None):
            cli.main(["--query", "top recurring error types"])
        out = capsys.readouterr().out
        assert "wrong_syntax" in out


def test_no_args_defaults_to_query_full(capsys):
    with tempfile.TemporaryDirectory() as tmp:
        _tier(tmp)
        with mock.patch.object(cli, "global_learnings_dir", return_value=tmp), \
             mock.patch.object(cli, "project_learnings_dir", return_value=None):
            cli.main([])
        out = capsys.readouterr().out
        assert "error_frequency" in out
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_analytics_cli.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement `scripts/analytics.py`**

Create `scripts/analytics.py`:

```python
"""LeaFS analytics CLI + periodic hook.

Modes:
  python3 scripts/analytics.py --compute            # recompute + persist (throttled 1h)
  python3 scripts/analytics.py --query "react"      # keyword query against cache
  python3 scripts/analytics.py                      # full cached report (JSON-ish)
  python3 scripts/analytics.py --json               # machine-readable cache dump

Registered on PostToolUse (throttled) so _analytics.yaml stays fresh.
"""

import json
import os
import sys
import time

from scripts.lib.storage import global_learnings_dir, project_learnings_dir
from scripts.lib.config import load_config
from scripts.lib import analytics

THROTTLE_SECONDS = 3600  # 1h


def _throttle_file():
    return os.path.join(global_learnings_dir(), ".analytics_throttle")


def is_throttled(path=None, interval=None):
    path = path or _throttle_file()
    interval = interval if interval is not None else THROTTLE_SECONDS
    try:
        return (time.time() - os.path.getmtime(path)) < interval
    except OSError:
        return False


def _stamp_throttle():
    path = _throttle_file()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(str(time.time()))
    except OSError:
        pass


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    cfg = load_config()
    g_dir = global_learnings_dir()
    p_dir = project_learnings_dir(os.environ.get("PWD") or None)
    project_tiers = [p_dir] if p_dir and os.path.isdir(p_dir) else []

    try:
        if "--compute" in argv:
            interval = cfg.get("analytics_interval_seconds", THROTTLE_SECONDS)
            if is_throttled(interval=interval):
                return
            analytics.run_analytics(g_dir, project_tiers=project_tiers,
                                    window_days=cfg.get("analytics_window_days", 30))
            _stamp_throttle()
            print("LeaFS analytics: computed.")
            return

        if "--json" in argv:
            print(json.dumps(analytics.load_analytics(g_dir), indent=2))
            return

        if "--query" in argv:
            i = argv.index("--query")
            q = argv[i + 1] if i + 1 < len(argv) else ""
            print(analytics.query(g_dir, q))
            return

        # Default: full cached report
        cached = analytics.load_analytics(g_dir)
        if not cached:
            print("No analytics yet. Run: python3 scripts/analytics.py --compute")
            return
        print(json.dumps(cached, indent=2))
    except Exception:
        pass


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_analytics_cli.py -v`
Expected: PASS.

- [ ] **Step 5: Register as a throttled PostToolUse hook**

In `hooks/hooks.json`, inside `PostToolUse`, add:

```json
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 \"${CLAUDE_PLUGIN_ROOT}/scripts/analytics.py\" --compute",
            "timeout": 10
          }
        ]
      }
```

- [ ] **Step 6: Run hook-registration tests (update expected list if it asserts)**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_hooks_registration.py -q`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/analytics.py hooks/hooks.json tests/test_analytics_cli.py
git commit -m "feat(leafs): analytics CLI (compute/query/json) + throttled PostToolUse hook"
```

---

## Task 4: Config + README

**Files:**
- Modify: `scripts/lib/config.py`
- Modify: `README.md`

- [ ] **Step 1: Add analytics config keys**

In `scripts/lib/config.py`, inside `CONFIG_DEFAULTS`, add:

```python
    # NEW: Cross-session analytics
    "analytics_enabled": True,
    "analytics_interval_seconds": 3600,
    "analytics_window_days": 30,
```

- [ ] **Step 2: Verify config + full suite**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -c "from scripts.lib.config import CONFIG_DEFAULTS as c; assert c['analytics_interval_seconds']==3600; print('ok')" && python3 -m pytest tests/ -q`
Expected: prints `ok`; full suite PASS.

- [ ] **Step 3: Add README section**

In `README.md`, add after the step-attribution section:

```markdown
### Cross-Session Analytics

A throttled background pass (every `analytics_interval_seconds`, default 1h)
computes aggregates across sessions and stores them in
`~/.claude/learnings/_analytics.yaml`:

- **Error frequency by category** — `failure_type` and `failure_step_category` counts
- **Error frequency by technology** — counts per tag/domain ("React: 8, Python: 3")
- **Coverage gaps** — failure categories with no high-confidence entry → candidate to create
- **Improvement** — recent vs older success rate (improving / flat / worsening)
- **Cross-project patterns** — failure types shared across projects → global-propagation candidate
- **Time saved** — accumulated `metrics.time_saved_min`

Query it from the CLI:

```
python3 scripts/analytics.py --query "top recurring error types"
python3 scripts/analytics.py --query "react"
python3 scripts/analytics.py --query "coverage gaps"
python3 scripts/analytics.py --json          # full machine-readable dump
```

Analytics never run on the retrieval path — retrieval stays <100ms.
```

- [ ] **Step 4: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/config.py README.md
git commit -m "feat(leafs): analytics config keys + docs"
```

---

## Self-Review

**Spec coverage (Plan 06 = upgrade #6):**
- Error frequency by category → `error_frequency_by_category` (failure_type + failure_step_category) ✓
- Error frequency by technology → `error_frequency_by_technology` ✓
- Improvement tracking → `improvement` (bucketed MVP; full time-series is a documented gap) ✓
- Coverage gaps → `coverage_gaps` ✓
- Cross-project patterns → `cross_project_patterns` ✓
- Time-to-resolution trends → `improvement` (success-rate proxy) + `time_saved_total` ✓
- Periodic, not real-time → `run_analytics` persisted to `_analytics.yaml`, run via throttled PostToolUse hook, never on retrieval ✓
- Queryable → `query()` + CLI `--query` ✓

**Placeholder scan:** None. All concrete.

**Type consistency:** `_iter_learnings` / `_metrics` / `_NON_TAG_FILES` mirror `stats.py` idioms. `compute_analytics` return dict keys (`error_frequency`, `error_frequency_by_technology`, `coverage_gaps`, `improvement`, `cross_project_patterns`, `time_saved_min`, `computed_at`) match `query` reads + tests. `run_analytics(tier_dir, project_tiers, window_days, now, persist)` signature matches Task 2 tests + Task 3 CLI. Config keys (`analytics_interval_seconds`, `analytics_window_days`) match Task 4 + Task 3. `failure_type` / `failure_step_category` field names come from Plans 01/05.

**Honest gap:** "Time-to-resolution trends" is proxied by success-rate-over-buckets + `time_saved_min` totals. True per-task time-to-resolution requires correlating task start/end timestamps we don't capture yet — would need a task-session ledger. The success-rate trend is the meaningful signal for "is LeaFS helping"; documented as the MVP metric.
