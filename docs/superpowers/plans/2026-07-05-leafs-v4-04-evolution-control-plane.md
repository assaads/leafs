# LeaFS v4 — Automated Evolution Control Plane Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an active control plane that makes automated decisions about the learning store: propose promotions to permanent rules, propose merges of near-duplicates, flag contradictions for human resolution, trigger proactive refinement when accuracy drops, detect recurring failure patterns, and archive stale entries (recoverably). Every decision is written to an auditable log.

**Architecture:** A pure module `scripts/lib/evolution.py` owns six scanners + an orchestrator. Each scanner reads the tier with one pass, returns *proposals* (never mutates without a flag). The orchestrator `run_evolution` runs all six, persists proposals to `~/.claude/learnings/_proposals.yaml`, appends every decision to `~/.claude/learnings/_decisions.yaml` (append-only audit log), and performs the only side-effecting action — archiving stale entries to `_archive.yaml` (recoverable; existing `run_decay` *deletes*, so this plan does NOT use it). A throttled `PostToolUse` hook `scripts/evolve.py` runs the orchestrator periodically. Reuses `find_similar`, `_success_rate`, `dynamic_accuracy`, `should_promote`, `quality_score`.

**Tech Stack:** Python 3 stdlib, pytest, Claude Code `PostToolUse` hook.

---

## Shared Design Decisions (read before any task)

1. **Propose, don't auto-commit (except archive).** Promotions, merges, contradictions, patterns, refinements all write *proposals* to `_proposals.yaml` for human review. Only stale-archival mutates the store, and it is *recoverable* (moves to `_archive.yaml`, sets `archived: true`, never deletes).
2. **One proposal shape.** `{type, ids, reason, proposal, severity, created}`. `type ∈ {promotion, merge, contradiction, refinement, pattern}`.
3. **Archive ≠ decay.** `storage.run_decay` deletes entries. This plan's `archive_stale` *moves* them to `_archive.yaml` with `archived: true` and a lineage note. Recoverable by hand or a future restore command.
4. **Promotion gate = real data.** `confidence >= 0.9 AND validated AND metrics.applied_count >= min_sessions`. Uses the existing `should_promote` policy gate + `validated` flag + `metrics`. Time alone never promotes.
5. **Refinement "was above 0.7" is approximated.** We do not store accuracy history yet (that arrives in Plan 06's analytics snapshots). MVP flags entries where *current* accuracy (dynamic_accuracy if a reward window exists, else `_success_rate`) `< 0.5` AND `applied_count >= 3` AND `confidence < 0.5`. Documented gap.
6. **Contradiction detection is lexical.** Same tag, topically similar (Jaccard ≥ 0.3), one rule affirmative + the other negated → flag. Never auto-resolve.
7. **Never raise.** Every scanner is total; bad data → skipped.

---

## File Structure

**Create:**
- `scripts/lib/evolution.py` — six scanners + `run_evolution` + decision-log/proposal persistence.
- `scripts/evolve.py` — throttled `PostToolUse` hook.
- `tests/test_evolution.py` — scanner + orchestrator tests.

**Modify:**
- `hooks/hooks.json` — register `evolve.py` on `PostToolUse` (throttled inside the script).
- `scripts/lib/config.py` — evolution thresholds.
- `README.md` — evolution-control-plane section.

---

## Task 1: Persistence helpers + decision log

**Files:**
- Create: `scripts/lib/evolution.py` (skeleton + helpers)
- Test: `tests/test_evolution.py` (persistence tests)

- [ ] **Step 1: Write the failing tests**

Create `tests/test_evolution.py`:

```python
"""Tests for the automated evolution control plane (lib/evolution.py)."""

import os
import json
import tempfile
import pytest
from scripts.lib import evolution as ev


def _tier(tmp):
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {}}, f)
    return tmp


class TestPersistence:
    def test_load_proposals_empty(self, tmp_path):
        tier = _tier(str(tmp_path))
        assert ev.load_proposals(tier) == []

    def test_save_then_load_proposals(self, tmp_path):
        tier = _tier(str(tmp_path))
        ev.save_proposals(tier, [{"type": "promotion", "ids": ["L1"]}])
        assert ev.load_proposals(tier)[0]["ids"] == ["L1"]

    def test_append_decision_log_writes_and_appends(self, tmp_path):
        tier = _tier(str(tmp_path))
        ev.append_decision_log(tier, {"type": "archive", "ids": ["L1"], "reason": "stale"})
        ev.append_decision_log(tier, {"type": "archive", "ids": ["L2"], "reason": "stale"})
        log = ev.load_decisions(tier)
        assert len(log) == 2
        assert log[0]["ids"] == ["L1"]
        assert log[1]["ids"] == ["L2"]


class TestArchiveStale:
    def _entry(self, lid, conf, days_old, applied=0):
        from datetime import datetime, timedelta
        created = (datetime.utcnow() - timedelta(days=days_old)).strftime("%Y-%m-%d")
        return {"id": lid, "rule": f"rule {lid}", "confidence": conf,
                "created": created, "tags": ["backend"], "metrics": {
                    "applied_count": applied, "successes": 0, "failures": 0},
                "last_seen_at": created}

    def test_stale_entry_archived_recoverably(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                self._entry("L1", conf=0.2, days_old=45)]}, f)
        archived = ev.archive_stale(tier, max_age_days=30, min_confidence=0.3)
        assert "L1" in archived
        # Removed from active tag file
        with open(os.path.join(tier, "backend.yaml")) as f:
            assert json.load(f)["learnings"] == []
        # Present in _archive.yaml with archived=True (recoverable)
        with open(os.path.join(tier, "_archive.yaml")) as f:
            arc = json.load(f)
        assert any(l["id"] == "L1" and l.get("archived") is True
                   for l in arc.get("learnings", []))

    def test_fresh_entry_not_archived(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                self._entry("L1", conf=0.9, days_old=2)]}, f)
        assert ev.archive_stale(tier) == []

    def test_high_confidence_old_entry_not_archived(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                self._entry("L1", conf=0.8, days_old=60)]}, f)
        assert ev.archive_stale(tier, min_confidence=0.3) == []
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_evolution.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.lib.evolution'`.

- [ ] **Step 3: Implement the helpers + `archive_stale`**

Create `scripts/lib/evolution.py`:

```python
"""LeaFS v4 automated evolution control plane.

Scanners propose promotions, merges, contradictions, refinements, patterns.
run_evolution orchestrates them, persists proposals + an audit log, and
archives stale entries recoverably. Never auto-commits structural changes
except archive (which is reversible). Never raises.
"""

import json
import os
from datetime import datetime, timedelta

PROPOSAL_TYPES = ("promotion", "merge", "contradiction", "refinement", "pattern")

_NON_TAG_FILES = ("index.yaml", "pending.yaml", "_uncategorized.yaml",
                  "_archive.yaml", "config.yaml", "leafs-config.yaml",
                  "patterns.yaml", "_proposals.yaml", "_decisions.yaml")


# ---------------------------------------------------------------------------
# Persistence helpers
# ---------------------------------------------------------------------------

def _read_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def load_proposals(tier_dir):
    data = _read_json(os.path.join(tier_dir, "_proposals.yaml"), None)
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("proposals"), list):
        return data["proposals"]
    return []


def save_proposals(tier_dir, proposals):
    _write_json(os.path.join(tier_dir, "_proposals.yaml"), proposals)


def load_decisions(tier_dir):
    data = _read_json(os.path.join(tier_dir, "_decisions.yaml"), None)
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("decisions"), list):
        return data["decisions"]
    return []


def append_decision_log(tier_dir, decision):
    log = load_decisions(tier_dir)
    log.append(decision)
    _write_json(os.path.join(tier_dir, "_decisions.yaml"), log)


def _iter_tag_files(tier_dir):
    try:
        for fname in sorted(os.listdir(tier_dir)):
            if not fname.endswith(".yaml") or fname in _NON_TAG_FILES:
                continue
            yield fname
    except OSError:
        return


def _load_tag(tier_dir, fname):
    return _read_json(os.path.join(tier_dir, fname), {"learnings": []})


def _save_tag(tier_dir, fname, data):
    _write_json(os.path.join(tier_dir, fname), data)


# ---------------------------------------------------------------------------
# Stale archival (recoverable)
# ---------------------------------------------------------------------------

def archive_stale(tier_dir, now=None, max_age_days=30, min_confidence=0.3):
    """Move old, low-confidence, unused entries to _archive.yaml.

    Recoverable: archived entries keep archived=True + a lineage note in
    _archive.yaml. Returns list of archived ids.
    """
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    cutoff = datetime.utcnow() - timedelta(days=max_age_days)
    archive_path = os.path.join(tier_dir, "_archive.yaml")
    archive = _read_json(archive_path, {"learnings": []})
    if not isinstance(archive.get("learnings"), list):
        archive["learnings"] = []

    archived_ids = []
    for fname in _iter_tag_files(tier_dir):
        data = _load_tag(tier_dir, fname)
        learnings = data.get("learnings")
        if not isinstance(learnings, list):
            continue
        kept = []
        for l in learnings:
            created_str = l.get("created") or (l.get("created_at") or "")[:10]
            conf = l.get("confidence", 0.5)
            try:
                created = datetime.strptime(created_str, "%Y-%m-%d")
            except (ValueError, TypeError):
                kept.append(l)
                continue
            metrics = l.get("metrics") or {}
            applied = metrics.get("applied_count", 0) if isinstance(metrics, dict) else 0
            is_stale = (created < cutoff and conf < min_confidence and applied == 0)
            if is_stale:
                l["archived"] = True
                lineage = l.setdefault("lineage", [])
                lineage.append({"date": today, "note": "archived: stale (old, low-confidence, unused)"})
                archive["learnings"].append(l)
                archived_ids.append(l.get("id"))
            else:
                kept.append(l)
        if len(kept) != len(learnings):
            data["learnings"] = kept
            _save_tag(tier_dir, fname, data)

    if archived_ids:
        _write_json(archive_path, archive)
        append_decision_log(tier_dir, {
            "type": "archive", "ids": archived_ids,
            "reason": "stale: old + low-confidence + unused",
            "date": today,
        })
    return archived_ids
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_evolution.py::TestPersistence tests/test_evolution.py::TestArchiveStale -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/evolution.py tests/test_evolution.py
git commit -m "feat(leafs): evolution persistence helpers + recoverable stale archive"
```

---

## Task 2: Promotion + merge scanners

**Files:**
- Modify: `scripts/lib/evolution.py` (add `propose_promotions`, `propose_merges`)
- Test: `tests/test_evolution.py` (append two classes)

- [ ] **Step 1: Append failing tests**

Append to `tests/test_evolution.py`:

```python
class TestProposePromotions:
    def _entry(self, lid, conf, validated, applied):
        return {"id": lid, "rule": f"r{lid}", "confidence": conf,
                "validated": validated, "tags": ["backend"],
                "metrics": {"applied_count": applied, "successes": 0, "failures": 0}}

    def test_proposes_validated_high_confidence(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                self._entry("L1", conf=0.92, validated=True, applied=6)]}, f)
        proposals = ev.propose_promotions(tier, min_confidence=0.9, min_sessions=5)
        assert len(proposals) == 1
        assert proposals[0]["type"] == "promotion"
        assert "L1" in proposals[0]["ids"]

    def test_skips_unvalidated(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                self._entry("L1", conf=0.95, validated=False, applied=10)]}, f)
        assert ev.propose_promotions(tier) == []

    def test_skips_low_applied_count(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                self._entry("L1", conf=0.95, validated=True, applied=2)]}, f)
        assert ev.propose_promotions(tier, min_sessions=5) == []


class TestProposeMerges:
    def test_proposes_merge_for_near_duplicates(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "always use parameterized queries for sql",
                 "tags": ["backend"], "confidence": 0.7},
                {"id": "L2", "rule": "always use parameterized queries for sql injection",
                 "tags": ["backend"], "confidence": 0.7},
            ]}, f)
        proposals = ev.propose_merges(tier, threshold=0.8)
        assert any(p["type"] == "merge" and set(p["ids"]) == {"L1", "L2"} for p in proposals)

    def test_no_merge_for_unrelated(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "use parameterized sql queries", "tags": ["backend"]},
                {"id": "L2", "rule": "restart docker container on env change", "tags": ["backend"]},
            ]}, f)
        assert ev.propose_merges(tier) == []
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_evolution.py::TestProposePromotions tests/test_evolution.py::TestProposeMerges -v`
Expected: FAIL — functions don't exist.

- [ ] **Step 3: Implement the two scanners**

Append to `scripts/lib/evolution.py`:

```python
# ---------------------------------------------------------------------------
# Scanners
# ---------------------------------------------------------------------------

def _all_learnings(tier_dir):
    """Yield (fname, index, learning) for every learning across tag files."""
    for fname in _iter_tag_files(tier_dir):
        data = _load_tag(tier_dir, fname)
        for i, l in enumerate(data.get("learnings") or []):
            if isinstance(l, dict):
                yield fname, i, l


def propose_promotions(tier_dir, min_confidence=0.9, min_sessions=5, now=None):
    """Propose permanent-rule promotion for validated, high-confidence, well-applied entries.

    Gate uses real data: confidence + validated flag + applied_count.
    Returns proposals (does NOT mutate).
    """
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    proposals = []
    for fname, _i, l in _all_learnings(tier_dir):
        conf = l.get("confidence", 0.0)
        metrics = l.get("metrics") or {}
        applied = metrics.get("applied_count", 0) if isinstance(metrics, dict) else 0
        if (conf >= min_confidence and l.get("validated") is True
                and applied >= min_sessions):
            proposals.append({
                "type": "promotion",
                "ids": [l.get("id")],
                "reason": f"confidence {conf:.2f} >= {min_confidence}, validated, "
                          f"applied {applied}x >= {min_sessions}",
                "proposal": {"action": "promote_to_permanent_rule",
                             "rule": l.get("rule", "")},
                "severity": "info",
                "created": today,
            })
    return proposals


def propose_merges(tier_dir, threshold=0.8, now=None):
    """Propose merging near-duplicate entries with overlapping tags.

    Pairwise find_similar within each tag file at `threshold`. Returns proposals.
    """
    from scripts.lib.storage import find_similar
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    proposals = []
    seen_pairs = set()
    for fname in _iter_tag_files(tier_dir):
        data = _load_tag(tier_dir, fname)
        learnings = data.get("learnings") or []
        for i, a in enumerate(learnings):
            if not isinstance(a, dict):
                continue
            sim = find_similar(learnings, a.get("rule", ""), threshold=threshold)
            if sim is None:
                continue
            idx, score = sim
            if idx <= i:
                continue  # each pair once
            b = learnings[idx]
            if not isinstance(b, dict):
                continue
            tags_a = set(a.get("tags") or a.get("domains") or [])
            tags_b = set(b.get("tags") or b.get("domains") or [])
            if not (tags_a & tags_b):  # overlapping tags required
                continue
            pair = tuple(sorted([a.get("id"), b.get("id")]))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            proposals.append({
                "type": "merge",
                "ids": list(pair),
                "reason": f"similarity {score:.2f} >= {threshold}, overlapping tags "
                          f"{sorted(tags_a & tags_b)}",
                "proposal": {"action": "merge",
                             "rule": a.get("rule", "")},
                "severity": "info",
                "created": today,
            })
    return proposals
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_evolution.py::TestProposePromotions tests/test_evolution.py::TestProposeMerges -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/evolution.py tests/test_evolution.py
git commit -m "feat(leafs): promotion + merge scanners"
```

---

## Task 3: Contradiction, refinement, and pattern scanners

**Files:**
- Modify: `scripts/lib/evolution.py` (add `propose_contradictions`, `propose_refinements`, `propose_patterns`)
- Test: `tests/test_evolution.py` (append three classes)

- [ ] **Step 1: Append failing tests**

Append to `tests/test_evolution.py`:

```python
class TestProposeContradictions:
    def test_flags_negation_vs_affirmation_same_tag(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "use fetch for http requests", "tags": ["backend"]},
                {"id": "L2", "rule": "never use fetch for http requests", "tags": ["backend"]},
            ]}, f)
        proposals = ev.propose_contradictions(tier)
        assert any(p["type"] == "contradiction" and set(p["ids"]) == {"L1", "L2"} for p in proposals)

    def test_no_contradiction_for_unrelated(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "use fetch for http", "tags": ["backend"]},
                {"id": "L2", "rule": "restart docker on env change", "tags": ["backend"]},
            ]}, f)
        assert ev.propose_contradictions(tier) == []


class TestProposeRefinements:
    def test_flags_low_accuracy_after_use(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "outdated rule about old api",
                 "tags": ["backend"], "confidence": 0.4,
                 "metrics": {"applied_count": 4, "successes": 1, "failures": 3},
                 "reward_window": [
                     {"signal": "negative"}, {"signal": "negative"},
                     {"signal": "positive"}]},
                 }]}, f)
        proposals = ev.propose_refinements(tier)
        assert any(p["type"] == "refinement" and "L1" in p["ids"] for p in proposals)

    def test_skips_healthy_entry(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "good rule", "tags": ["backend"], "confidence": 0.9,
                 "metrics": {"applied_count": 5, "successes": 5, "failures": 0},
                 "reward_window": [{"signal": "positive"}]}]}, f)
        assert ev.propose_refinements(tier) == []


class TestProposePatterns:
    def test_flags_recurring_failure_type(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "r1", "tags": ["backend"], "failure_type": "wrong_api_or_tool"},
                {"id": "L2", "rule": "r2", "tags": ["backend"], "failure_type": "wrong_api_or_tool"},
                {"id": "L3", "rule": "r3", "tags": ["backend"], "failure_type": "wrong_api_or_tool"},
            ]}, f)
        proposals = ev.propose_patterns(tier, min_count=3)
        assert any(p["type"] == "pattern" and "wrong_api_or_tool" in p["reason"] for p in proposals)

    def test_no_pattern_below_threshold(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "r1", "tags": ["backend"], "failure_type": "wrong_syntax"},
                {"id": "L2", "rule": "r2", "tags": ["backend"], "failure_type": "wrong_syntax"},
            ]}, f)
        assert ev.propose_patterns(tier, min_count=3) == []
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_evolution.py::TestProposeContradictions tests/test_evolution.py::TestProposeRefinements tests/test_evolution.py::TestProposePatterns -v`
Expected: FAIL — functions don't exist.

- [ ] **Step 3: Implement the three scanners**

Append to `scripts/lib/evolution.py`:

```python
import re as _re

_AFFIRM_TERMS = ("use", "always", "do ", "prefer", "add", "enable", "should")
_NEGATE_TERMS = ("don't", "do not", "never", "avoid", "stop", "not ", "disable", "don?t")


def _negation_score(rule):
    low = (rule or "").lower()
    if any(t in low for t in _NEGATE_TERMS):
        return 1.0
    if any(t in low for t in _AFFIRM_TERMS):
        return 0.0
    return 0.5


def _word_set(text):
    return set(_re.findall(r"[a-z0-9_]+", (text or "").lower()))


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def propose_contradictions(tier_dir, similarity_floor=0.3, now=None):
    """Flag pairs that are topically similar but one affirms while the other negates.

    Pairwise within each tag file. Returns proposals; never auto-resolves.
    """
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    proposals = []
    for fname in _iter_tag_files(tier_dir):
        data = _load_tag(tier_dir, fname)
        learnings = data.get("learnings") or []
        for i, a in enumerate(learnings):
            if not isinstance(a, dict):
                continue
            na = _negation_score(a.get("rule", ""))
            wa = _word_set(a.get("rule", ""))
            for b in learnings[i + 1:]:
                if not isinstance(b, dict):
                    continue
                nb = _negation_score(b.get("rule", ""))
                if abs(na - nb) < 1.0:  # need one fully affirm, one fully negate
                    continue
                sim = _jaccard(wa, _word_set(b.get("rule", "")))
                if sim >= similarity_floor:
                    proposals.append({
                        "type": "contradiction",
                        "ids": [a.get("id"), b.get("id")],
                        "reason": f"opposite guidance on same topic (similarity {sim:.2f}); "
                                  f"needs human resolution",
                        "proposal": {"action": "resolve_conflict",
                                     "rule_a": a.get("rule", ""),
                                     "rule_b": b.get("rule", "")},
                        "severity": "warn",
                        "created": today,
                    })
    return proposals


def _accuracy(learning):
    """dynamic_accuracy (reward window) if present, else success_rate."""
    rw = learning.get("reward_window")
    if isinstance(rw, list) and rw:
        pos = sum(1 for e in rw if e.get("signal") == "positive")
        return pos / len(rw)
    metrics = learning.get("metrics") or {}
    if isinstance(metrics, dict):
        applied = metrics.get("applied_count", 0)
        if applied:
            return metrics.get("successes", 0) / applied
    return None


def propose_refinements(tier_dir, accuracy_floor=0.5, min_applied=3, now=None):
    """Flag entries whose current accuracy dropped (proxy: low acc + low conf + used)."""
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    proposals = []
    for _fname, _i, l in _all_learnings(tier_dir):
        metrics = l.get("metrics") or {}
        applied = metrics.get("applied_count", 0) if isinstance(metrics, dict) else 0
        if applied < min_applied:
            continue
        acc = _accuracy(l)
        if acc is None:
            continue
        if acc < accuracy_floor and l.get("confidence", 1.0) < accuracy_floor:
            proposals.append({
                "type": "refinement",
                "ids": [l.get("id")],
                "reason": f"accuracy {acc:.2f} < {accuracy_floor} and confidence "
                          f"{l.get('confidence', 0):.2f} low — environment may have changed",
                "proposal": {"action": "refine_rule", "rule": l.get("rule", "")},
                "severity": "warn",
                "created": today,
            })
    return proposals


def propose_patterns(tier_dir, min_count=3, now=None):
    """When a failure_type recurs min_count+ times, propose a candidate pattern entry."""
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    by_type = {}
    for _fname, _i, l in _all_learnings(tier_dir):
        ft = l.get("failure_type")
        if not ft:
            continue
        by_type.setdefault(ft, []).append(l.get("id"))
    proposals = []
    for ft, ids in by_type.items():
        if len(ids) >= min_count:
            proposals.append({
                "type": "pattern",
                "ids": ids,
                "reason": f"failure_type '{ft}' recurring {len(ids)}x — candidate pattern entry",
                "proposal": {"action": "create_pattern_entry",
                             "failure_type": ft,
                             "candidate_rule": f"Recurring {ft} failures — review and generalize"},
                "severity": "info",
                "created": today,
            })
    return proposals
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_evolution.py::TestProposeContradictions tests/test_evolution.py::TestProposeRefinements tests/test_evolution.py::TestProposePatterns -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/evolution.py tests/test_evolution.py
git commit -m "feat(leafs): contradiction, refinement, pattern scanners"
```

---

## Task 4: Orchestrator (`run_evolution`)

**Files:**
- Modify: `scripts/lib/evolution.py` (add `run_evolution`)
- Test: `tests/test_evolution.py` (append `TestRunEvolution`)

- [ ] **Step 1: Append the failing test**

Append to `tests/test_evolution.py`:

```python
class TestRunEvolution:
    def test_runs_all_scanners_and_writes_outputs(self, tmp_path):
        tier = _tier(str(tmp_path))
        # one stale + one promotion candidate
        from datetime import datetime, timedelta
        old = (datetime.utcnow() - timedelta(days=60)).strftime("%Y-%m-%d")
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "stale", "tags": ["backend"], "confidence": 0.1,
                 "created": old, "metrics": {"applied_count": 0, "successes": 0, "failures": 0}},
                {"id": "L2", "rule": "promote me", "tags": ["backend"], "confidence": 0.95,
                 "validated": True,
                 "metrics": {"applied_count": 6, "successes": 6, "failures": 0}},
            ]}, f)
        result = ev.run_evolution(tier)
        assert "L1" in result["archived"]
        assert any("L2" in p["ids"] for p in result["proposals"] if p["type"] == "promotion")
        # Outputs persisted
        assert isinstance(ev.load_proposals(tier), list)
        assert any(d["type"] == "archive" for d in ev.load_decisions(tier))
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_evolution.py::TestRunEvolution -v`
Expected: FAIL — `run_evolution` doesn't exist.

- [ ] **Step 3: Implement `run_evolution`**

Append to `scripts/lib/evolution.py`:

```python
def run_evolution(tier_dir, now=None, archive=True, config=None):
    """Run all scanners, persist proposals + decision log, archive stale.

    Returns {proposals, archived, decisions_added}. Never raises.
    """
    cfg = config or {}
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    proposals = []
    try:
        proposals += propose_promotions(
            tier_dir,
            min_confidence=cfg.get("evolution_promotion_confidence", 0.9),
            min_sessions=cfg.get("evolution_promotion_sessions", 5),
            now=today)
    except Exception:
        pass
    try:
        proposals += propose_merges(
            tier_dir,
            threshold=cfg.get("evolution_merge_threshold", 0.8), now=today)
    except Exception:
        pass
    try:
        proposals += propose_contradictions(tier_dir, now=today)
    except Exception:
        pass
    try:
        proposals += propose_refinements(tier_dir, now=today)
    except Exception:
        pass
    try:
        proposals += propose_patterns(
            tier_dir,
            min_count=cfg.get("evolution_pattern_min", 3), now=today)
    except Exception:
        pass

    # Persist proposals (overwrite — fresh scan each run)
    try:
        save_proposals(tier_dir, proposals)
    except Exception:
        pass

    archived = []
    if archive:
        try:
            archived = archive_stale(
                tier_dir, now=today,
                max_age_days=cfg.get("evolution_stale_days", 30),
                min_confidence=cfg.get("evolution_stale_min_confidence", 0.3))
        except Exception:
            archived = []

    decisions_added = 0
    for p in proposals:
        append_decision_log(tier_dir, {
            "type": p["type"], "ids": p["ids"], "reason": p["reason"],
            "severity": p.get("severity", "info"), "date": today,
            "status": "proposed",
        })
        decisions_added += 1

    return {"proposals": proposals, "archived": archived,
            "decisions_added": decisions_added}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_evolution.py -q`
Expected: PASS — full evolution suite green.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/evolution.py tests/test_evolution.py
git commit -m "feat(leafs): run_evolution orchestrator + decision audit log"
```

---

## Task 5: `evolve.py` hook + registration

**Files:**
- Create: `scripts/evolve.py`
- Modify: `hooks/hooks.json`
- Test: `tests/test_evolve_hook.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_evolve_hook.py`:

```python
"""Tests for the evolve PostToolUse hook (throttled, silent, never raises)."""

import os
import json
import tempfile
from unittest import mock
from scripts import evolve


def test_run_processes_tier_and_returns_summary():
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "index.yaml"), "w") as f:
            json.dump({"version": 4, "tags": {}}, f)
        with mock.patch.object(evolve, "global_learnings_dir", return_value=tmp), \
             mock.patch.object(evolve, "project_learnings_dir", return_value=None), \
             mock.patch.object(evolve, "_throttle_file", return_value=os.path.join(tmp, ".evolve_throttle")), \
             mock.patch.object(evolve, "is_throttled", return_value=False):
            summary = evolve.run()
        assert "proposals" in summary
        assert "archived" in summary


def test_throttled_run_is_noop():
    with mock.patch.object(evolve, "global_learnings_dir", return_value="/nonexistent"), \
         mock.patch.object(evolve, "is_throttled", return_value=True):
        summary = evolve.run()
        assert summary == {"proposals": [], "archived": [], "decisions_added": 0,
                           "throttled": True}


def test_main_never_raises_on_bad_stdin():
    from scripts import evolve as e
    import io
    with mock.patch("sys.stdin", io.StringIO("not json")):
        e.main()  # should not raise
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_evolve_hook.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.evolve'`.

- [ ] **Step 3: Implement `scripts/evolve.py`**

Create `scripts/evolve.py`:

```python
"""LeaFS evolution control-plane hook (PostToolUse, throttled).

Runs lib.evolution.run_evolution on global + project tiers, persists
proposals + audit log, prints a one-line summary. Silent on success;
never raises. Throttled to one run per evolve_interval_seconds.
"""

import json
import os
import sys
import time

from scripts.lib.storage import global_learnings_dir, project_learnings_dir
from scripts.lib.config import load_config
from scripts.lib import evolution


THROTTLE_SECONDS = 300  # default; overridable via config evolve_interval_seconds


def _throttle_file():
    return os.path.join(global_learnings_dir(), ".evolve_throttle")


def is_throttled(path=None, interval=None):
    path = path or _throttle_file()
    interval = interval if interval is not None else THROTTLE_SECONDS
    try:
        last = os.path.getmtime(path)
        return (time.time() - last) < interval
    except OSError:
        return False


def _stamp_throttle(path=None):
    path = path or _throttle_file()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(str(time.time()))
    except OSError:
        pass


def run():
    cfg = load_config()
    interval = cfg.get("evolve_interval_seconds", THROTTLE_SECONDS)
    if is_throttled(interval=interval):
        return {"proposals": [], "archived": [], "decisions_added": 0, "throttled": True}

    g_dir = global_learnings_dir()
    p_dir = project_learnings_dir(os.environ.get("PWD") or None)

    proposals, archived, decisions = [], [], 0
    for tier in (g_dir, p_dir):
        if not tier or not os.path.isdir(tier):
            continue
        result = evolution.run_evolution(tier, config=cfg)
        proposals += result["proposals"]
        archived += result["archived"]
        decisions += result["decisions_added"]

    _stamp_throttle()
    return {"proposals": proposals, "archived": archived,
            "decisions_added": decisions, "throttled": False}


def main():
    try:
        # Drain stdin (PostToolUse payload) — we don't use it, but must read it.
        sys.stdin.read()
        summary = run()
        if summary["proposals"] or summary["archived"]:
            print(f"LeaFS evolution: {len(summary['proposals'])} proposals, "
                  f"{len(summary['archived'])} archived.")
    except Exception:
        pass


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_evolve_hook.py -v`
Expected: PASS.

- [ ] **Step 5: Register the hook**

In `hooks/hooks.json`, inside the `PostToolUse` array, add a new entry:

```json
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 \"${CLAUDE_PLUGIN_ROOT}/scripts/evolve.py\"",
            "timeout": 10
          }
        ]
      }
```

- [ ] **Step 6: Run hook-registration tests (update if needed)**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_hooks_registration.py -q`
If it asserts a specific list of PostToolUse hooks, add `evolve.py` to its expected list (mirror the existing assertion). Expected: PASS.

- [ ] **Step 7: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/evolve.py hooks/hooks.json tests/test_evolve_hook.py
git commit -m "feat(leafs): evolve PostToolUse hook (throttled, silent)

Runs run_evolution on global+project tiers every 5min, writes proposals
+ audit log, prints a one-line summary when actions taken."
```

---

## Task 6: Config keys + README

**Files:**
- Modify: `scripts/lib/config.py`
- Modify: `README.md`

- [ ] **Step 1: Add evolution config keys**

In `scripts/lib/config.py`, inside `CONFIG_DEFAULTS`, add:

```python
    # NEW: Evolution control plane
    "evolve_enabled": True,
    "evolve_interval_seconds": 300,
    "evolve_promotion_confidence": 0.9,
    "evolve_promotion_sessions": 5,
    "evolve_merge_threshold": 0.8,
    "evolve_pattern_min": 3,
    "evolution_stale_days": 30,
    "evolution_stale_min_confidence": 0.3,
```

- [ ] **Step 2: Verify config + full suite**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -c "from scripts.lib.config import CONFIG_DEFAULTS as c; assert c['evolve_interval_seconds']==300; print('ok')" && python3 -m pytest tests/ -q`
Expected: prints `ok`; full suite PASS.

- [ ] **Step 3: Add README section**

In `README.md`, add after the governance section:

```markdown
### Automated Evolution Control Plane

A throttled background pass (every `evolve_interval_seconds`, default 300s)
makes six automated decisions on the learning store:

| Decision | Trigger | Action |
|----------|---------|--------|
| **Promotion** | confidence ≥ 0.9 + validated + applied ≥ 5 sessions | Propose → permanent rule (human review) |
| **Merge** | similarity ≥ 0.8 + overlapping tags | Propose merged entry (human review) |
| **Contradiction** | same tag, opposite guidance, topically similar | Flag — present both, store resolution |
| **Refinement** | accuracy < 0.5 + confidence < 0.5 + used ≥ 3x | Flag `needs_refinement` |
| **Pattern** | same failure_type ≥ 3x | Propose candidate pattern entry |
| **Stale archive** | unused 30d + confidence < 0.3 | Move to `_archive.yaml` (recoverable) |

Proposals land in `~/.claude/learnings/_proposals.yaml`. Every decision is
appended to `~/.claude/learnings/_decisions.yaml` for audit. Only archival
mutates the store, and it is reversible (`_archive.yaml`).
```

- [ ] **Step 4: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/config.py README.md
git commit -m "feat(leafs): evolution config keys + docs"
```

---

## Self-Review

**Spec coverage (Plan 04 = upgrade #3):**
- Auto-promotion (conf>0.9, 5+ sessions, propose not auto-commit) → `propose_promotions` ✓
- Auto-merge (>80% similarity + overlapping tags) → `propose_merges` ✓
- Contradiction detection (same tags, opposite guidance, flag, store resolution) → `propose_contradictions` (flag + audit; resolution stored as a decision when human acts) ✓
- Proactive refinement (accuracy <0.5 after >0.7) → `propose_refinements` (MVP proxy; documented) ✓
- Pattern detection (same failure_type 3+ → candidate entry) → `propose_patterns` ✓
- Stale detection (30d unused + conf<0.3 → archived recoverable) → `archive_stale` ✓
- Observable: every decision logged → `append_decision_log` / `_decisions.yaml` ✓

**Placeholder scan:** None. All code/tests/commands concrete.

**Type consistency:** Proposal dict `{type, ids, reason, proposal, severity, created}` identical across all five scanners + orchestrator + tests. `run_evolution` return shape `{proposals, archived, decisions_added}` matches Task 4 test + Task 5 hook. Config key names (`evolve_promotion_confidence`, `evolve_promotion_sessions`, `evolve_merge_threshold`, `evolve_pattern_min`, `evolution_stale_days`, `evolution_stale_min_confidence`, `evolve_interval_seconds`) match between Task 6 (defaults) and Task 4 + Task 5 (reads). `load_proposals`/`save_proposals`/`append_decision_log`/`load_decisions` signatures match their tests. `failure_type` values come from Plan 01's `FAILURE_TYPE_VALUES`.

**Honest gap:** "Accuracy drops below 0.5 *after being above 0.7*" requires accuracy history we don't yet store. MVP flags current low accuracy + low confidence + repeated use. Full before/after tracking arrives when Plan 06's periodic analytics snapshots exist (they can feed an accuracy-history store consumed here in a future revision). Documented in Shared Design Decisions #5.
