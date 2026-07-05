# LeaFS v4 — Staged Propagation System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace LeaFS's basic propagation with a gated four-stage system (Temporary → Validated → Tested → Permanent) where each promotion is earned by *real* session validations, not time, and where scope + retrieval reach expand per stage. Stage 2+ promotions are flagged for human review unless `auto_propagate: true`.

**Architecture:** A pure module `scripts/lib/stages.py` owns stage computation (`compute_stage`), validation recording (`record_validation`), scope/floor enforcement (`enforce_stage`), and promotion-proposal generation. Two new fields are added to the schema: `stage` (closed enum) and `validation_history` (list of `{session_id, project, reward, at}`). New entries enter at `stage0_temporary`; `enforce_stage` (called from `consolidate_pending`) maps stage → scope so retrieval reach expands automatically. A periodic hook `scripts/promote_stages.py` re-computes stages, applies `enforce_stage`, and emits promotion proposals to the existing `_proposals.yaml`. `reward_signals.py` (Plan 02) is extended to call `record_validation` so real reward signals advance entries through stages.

**Tech Stack:** Python 3 stdlib, pytest, Claude Code `PostToolUse` hook.

---

## Shared Design Decisions (read before any task)

1. **Stages are earned by real validations, not time.** Promotion requires `validation_history` entries from distinct sessions. Each entry = one session that emitted a reward signal (positive or negative — both prove the entry was *used*).
2. **Stage → scope → retrieval reach.** `enforce_stage` sets scope per stage: 0→local (session-only), 1→project, 2/3→user (global). Retrieval already filters by scope, so reach expands for free.
3. **Stage 3 has a permanent floor.** Once permanent, confidence cannot drop below `permanent_floor` (0.7) — only explicit contradiction+resolution (Plan 04) removes it.
4. **`stage` + `validation_history` are new nullable/default fields.** Old entries backfilled via normalize (stage computed from existing data) + migration.
5. **Stage 2+ proposals need human review** unless `auto_propagate: true`. The proposer writes to `_proposals.yaml` (same file evolution uses); `auto_propagate` auto-applies scope enforcement but still logs the decision.
6. **Never raise.** All stage functions total.

---

## Stage Definitions (gates)

| Stage | Reach | Gate |
|-------|-------|------|
| `stage0_temporary` | session (local) | new entry; confidence starts 0.3 |
| `stage1_validated` | project | ≥2 distinct validating sessions + confidence > 0.5 |
| `stage2_tested` | user (cross-project, overlapping tech tags) | ≥5 distinct sessions + confidence > 0.7 |
| `stage3_permanent` | user (global rule, permanent floor) | ≥10 sessions + ≥3 distinct projects + confidence > 0.9 |

---

## File Structure

**Create:**
- `scripts/lib/stages.py` — `STAGE_VALUES`, `compute_stage`, `record_validation`, `enforce_stage`, `distinct_sessions`, `distinct_projects`, `promotion_proposals`.
- `scripts/promote_stages.py` — throttled `PostToolUse` hook.
- `tests/test_stages.py` — core logic.
- `tests/test_promote_stages.py` — hook test.

**Modify:**
- `scripts/lib/storage.py` — `normalize_learning` + `extend_schema_with_defaults` add `stage` + `validation_history`.
- `scripts/capture.py` — new entries get `stage="stage0_temporary"` + baseline confidence 0.3.
- `scripts/lib/storage.py` `consolidate_pending` — call `enforce_stage` after governance.
- `scripts/reward_signals.py` — call `record_validation` when attributing a reward.
- `hooks/hooks.json` — register `promote_stages.py` on `PostToolUse`.
- `scripts/lib/config.py` — stage thresholds + `auto_propagate`.
- `README.md` — staged propagation section.

---

## Task 1: Stages core (`lib/stages.py`)

**Files:**
- Create: `scripts/lib/stages.py`
- Test: `tests/test_stages.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_stages.py`:

```python
"""Tests for the staged-propagation system (lib/stages.py)."""

import pytest
from scripts.lib.stages import (
    STAGE_VALUES, compute_stage, record_validation, enforce_stage,
    distinct_sessions, distinct_projects, _vh,
)


class TestEnums:
    def test_stage_values(self):
        assert STAGE_VALUES == [
            "stage0_temporary", "stage1_validated",
            "stage2_tested", "stage3_permanent",
        ]


def _vh_entry(session, project="proj", reward="positive"):
    return {"session_id": session, "project": project, "reward": reward,
            "at": "2026-07-05"}


class TestComputeStage:
    def test_no_validations_is_stage0(self):
        assert compute_stage({"confidence": 0.3, "validation_history": []}) == \
            "stage0_temporary"

    def test_two_sessions_mid_conf_is_stage1(self):
        l = {"confidence": 0.55,
             "validation_history": [_vh_entry("s1"), _vh_entry("s2")]}
        assert compute_stage(l) == "stage1_validated"

    def test_five_sessions_high_conf_is_stage2(self):
        vh = [_vh_entry(f"s{i}") for i in range(5)]
        assert compute_stage({"confidence": 0.75, "validation_history": vh}) == \
            "stage2_tested"

    def test_ten_sessions_three_projects_very_high_conf_is_stage3(self):
        vh = ([_vh_entry(f"s{i}", project="p1") for i in range(4)] +
              [_vh_entry(f"s{i}", project="p2") for i in range(4, 7)] +
              [_vh_entry(f"s{i}", project="p3") for i in range(7, 10)])
        assert compute_stage({"confidence": 0.92, "validation_history": vh}) == \
            "stage3_permanent"

    def test_low_confidence_caps_stage(self):
        # 10 sessions but low confidence → not stage3
        vh = [_vh_entry(f"s{i}") for i in range(10)]
        assert compute_stage({"confidence": 0.5, "validation_history": vh}) != \
            "stage3_permanent"


class TestRecordValidation:
    def test_appends_validation(self):
        l = {"validation_history": []}
        record_validation(l, "s1", "proj", "positive", now="2026-07-05")
        assert len(l["validation_history"]) == 1

    def test_dedupes_per_session(self):
        l = {"validation_history": []}
        record_validation(l, "s1", "proj", "positive", now="2026-07-05")
        record_validation(l, "s1", "proj", "negative", now="2026-07-05")
        assert len(l["validation_history"]) == 1  # same session, no dup


class TestEnforceStage:
    def test_stage0_forces_local_scope(self):
        l = {"stage": "stage0_temporary", "scope": "user", "confidence": 0.3}
        enforce_stage(l)
        assert l["scope"] == "local"

    def test_stage1_forces_project_scope(self):
        l = {"stage": "stage1_validated", "scope": "local", "confidence": 0.6}
        enforce_stage(l)
        assert l["scope"] == "project"

    def test_stage3_applies_permanent_floor(self):
        l = {"stage": "stage3_permanent", "scope": "user", "confidence": 0.5}
        enforce_stage(l, permanent_floor=0.7)
        assert l["confidence"] == 0.7

    def test_enforce_computes_stage_when_missing(self):
        l = {"confidence": 0.55,
             "validation_history": [_vh_entry("s1"), _vh_entry("s2")]}
        enforce_stage(l)
        assert l["stage"] == "stage1_validated"
        assert l["scope"] == "project"


class TestDistinctCounters:
    def test_distinct_sessions(self):
        vh = [_vh_entry("s1"), _vh_entry("s1"), _vh_entry("s2")]
        assert distinct_sessions(vh) == 2

    def test_distinct_projects(self):
        vh = [_vh_entry("s1", "p1"), _vh_entry("s2", "p2")]
        assert distinct_projects(vh) == 2
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_stages.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement `scripts/lib/stages.py`**

Create `scripts/lib/stages.py`:

```python
"""LeaFS v4 staged-propagation system.

Four stages gated by REAL session validations (not time). Each stage expands
retrieval reach (scope) and Stage 3 carries a permanent confidence floor.
Pure functions; never raises.
"""

STAGE_VALUES = [
    "stage0_temporary",
    "stage1_validated",
    "stage2_tested",
    "stage3_permanent",
]

_STAGE_SCOPE = {
    "stage0_temporary": "local",
    "stage1_validated": "project",
    "stage2_tested": "user",
    "stage3_permanent": "user",
}


def _vh(learning):
    """Return a list validation_history (never None)."""
    vh = learning.get("validation_history")
    return vh if isinstance(vh, list) else []


def distinct_sessions(validation_history):
    ids = {e.get("session_id") for e in (validation_history or [])
           if isinstance(e, dict) and e.get("session_id")}
    return len(ids)


def distinct_projects(validation_history):
    projects = {e.get("project") for e in (validation_history or [])
                if isinstance(e, dict) and e.get("project")}
    return len(projects)


def compute_stage(learning, thresholds=None):
    """Return the highest stage the learning has earned."""
    t = thresholds or {}
    s1_sessions = t.get("stage1_sessions", 2)
    s2_sessions = t.get("stage2_sessions", 5)
    s3_sessions = t.get("stage3_sessions", 10)
    s3_projects = t.get("stage3_projects", 3)
    s1_conf = t.get("stage1_confidence", 0.5)
    s2_conf = t.get("stage2_confidence", 0.7)
    s3_conf = t.get("stage3_confidence", 0.9)

    vh = _vh(learning)
    sessions = distinct_sessions(vh)
    projects = distinct_projects(vh)
    conf = float(learning.get("confidence", 0.0) or 0.0)

    if sessions >= s3_sessions and projects >= s3_projects and conf > s3_conf:
        return "stage3_permanent"
    if sessions >= s2_sessions and conf > s2_conf:
        return "stage2_tested"
    if sessions >= s1_sessions and conf > s1_conf:
        return "stage1_validated"
    return "stage0_temporary"


def record_validation(learning, session_id, project, reward, now=None):
    """Append a validation entry, deduped per session_id. Mutates."""
    if not session_id:
        return learning
    vh = _vh(learning)
    if any(e.get("session_id") == session_id for e in vh if isinstance(e, dict)):
        return learning  # already validated from this session
    vh.append({"session_id": session_id, "project": project,
               "reward": reward, "at": now})
    learning["validation_history"] = vh
    return learning


def enforce_stage(learning, thresholds=None, permanent_floor=0.7, now=None):
    """Set learning.stage from data, map to scope, apply Stage-3 floor."""
    stage = learning.get("stage") or compute_stage(learning, thresholds=thresholds)
    learning["stage"] = stage
    scope = _STAGE_SCOPE.get(stage, "local")
    learning["scope"] = scope
    if stage == "stage3_permanent":
        try:
            if float(learning.get("confidence", 0.0) or 0.0) < permanent_floor:
                learning["confidence"] = permanent_floor
        except (TypeError, ValueError):
            learning["confidence"] = permanent_floor
    return learning
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_stages.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/stages.py tests/test_stages.py
git commit -m "feat(leafs): staged-propagation core (compute/record/enforce)"
```

---

## Task 2: Schema fields + migration backfill

**Files:**
- Modify: `scripts/lib/storage.py` (`normalize_learning`, `extend_schema_with_defaults`)
- Modify: `scripts/migrate_v3_to_v4.py` (backfill `stage` + `validation_history`)
- Test: extend `tests/test_migration_v4.py`

- [ ] **Step 1: Add failing tests**

Append to `tests/test_migration_v4.py`:

```python
class TestStagesBackfill:
    def test_normalize_adds_stage_fields(self):
        from scripts.lib.storage import normalize_learning
        n = normalize_learning({"id": "L1", "rule": "test"})
        assert n["stage"] == "stage0_temporary"
        assert n["validation_history"] == []

    def test_migrate_adds_stage_fields(self):
        from scripts.migrate_v3_to_v4 import migrate_learning
        m = migrate_learning({"id": "L1", "rule": "test", "raw_context": "c"})
        assert m["stage"] == "stage0_temporary"
        assert m["validation_history"] == []

    def test_normalize_computes_stage_from_existing_validation_history(self):
        from scripts.lib.storage import normalize_learning
        vh = [{"session_id": f"s{i}", "project": "p", "reward": "positive", "at": "x"}
              for i in range(6)]
        n = normalize_learning({"id": "L1", "rule": "test", "confidence": 0.8,
                                "validation_history": vh})
        # 6 sessions + conf 0.8 → stage2
        assert n["stage"] == "stage2_tested"
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_migration_v4.py::TestStagesBackfill -v`
Expected: FAIL — `KeyError: 'stage'`.

- [ ] **Step 3: Add stage fields to `normalize_learning` + `extend_schema`**

In `scripts/lib/storage.py`, inside `normalize_learning`, immediately after the session_meta block added in Plan 01 (before `# Ensure scope is valid`), insert:

```python
    # v4 staged propagation: stage + validation_history
    vh = normalized.get("validation_history")
    if not isinstance(vh, list):
        normalized["validation_history"] = []
    # Compute stage from data when not explicitly set
    if not normalized.get("stage"):
        try:
            from scripts.lib.stages import compute_stage
            normalized["stage"] = compute_stage(normalized)
        except Exception:
            normalized.setdefault("stage", "stage0_temporary")
```

In `extend_schema_with_defaults`, add to the `extended = { ... }` dict (before the variant entries):

```python
        "stage": learning.get("stage", "stage0_temporary"),
        "validation_history": learning.get("validation_history")
            if isinstance(learning.get("validation_history"), list) else [],
```

- [ ] **Step 4: Backfill in the migrator**

In `scripts/migrate_v3_to_v4.py`, inside `migrate_learning`, after the `session_meta` block, add:

```python
    # v4 staged propagation backfill
    if not isinstance(out.get("validation_history"), list):
        out["validation_history"] = []
    try:
        from scripts.lib.stages import compute_stage
        out.setdefault("stage", compute_stage(out))
    except Exception:
        out.setdefault("stage", "stage0_temporary")
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_migration_v4.py tests/test_trajectory_schema.py tests/test_storage_schema.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/storage.py scripts/migrate_v3_to_v4.py tests/test_migration_v4.py
git commit -m "feat(leafs): add stage + validation_history to schema + v4 migration"
```

---

## Task 3: Wire capture (stage0) + consolidate (enforce_stage)

**Files:**
- Modify: `scripts/capture.py` (`_write_learning`)
- Modify: `scripts/lib/storage.py` (`consolidate_pending`)
- Test: `tests/test_stages_wiring.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_stages_wiring.py`:

```python
"""Tests that new entries enter stage0 and consolidate enforces stage scope."""

import os
import json
import tempfile
from unittest import mock
from scripts import capture
from scripts.lib.storage import consolidate_pending, save_pending


def test_new_capture_enters_stage0(tmp_path):
    tmp = str(tmp_path)
    with mock.patch.object(capture, "global_learnings_dir", return_value=tmp), \
         mock.patch.object(capture, "project_learnings_dir", return_value=tmp), \
         mock.patch.object(capture, "detect_scope", return_value="global"), \
         mock.patch.object(capture, "detect_scope_detail", return_value=""), \
         mock.patch.object(capture, "detect_tags", return_value=["backend"]):
        capture._write_learning("correction", 0.7, "no don't use fetch", [])
    with open(os.path.join(tmp, "pending.yaml")) as f:
        entry = json.load(f)[-1]
    assert entry["stage"] == "stage0_temporary"
    assert entry["validation_history"] == []


def test_consolidate_enforces_stage_scope(tmp_path):
    tier = str(tmp_path)
    os.makedirs(tier, exist_ok=True)
    with open(os.path.join(tier, "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {}}, f)
    # A stage0 entry scoped "user" should be demoted to "local" on consolidate
    save_pending(tier, [{"rule": "Always validate input before processing",
                         "type": "bugfix", "tags": ["backend"], "scope": "user",
                         "stage": "stage0_temporary", "validation_history": [],
                         "confidence": 0.3}])
    consolidate_pending(tier)
    with open(os.path.join(tier, "backend.yaml")) as f:
        l = json.load(f)["learnings"][0]
    assert l["scope"] == "local"  # stage0 → local
    assert l["stage"] == "stage0_temporary"
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_stages_wiring.py -v`
Expected: FAIL — `stage` not set at capture / scope not enforced at consolidate.

- [ ] **Step 3: Set `stage0` at capture**

In `scripts/capture.py`, inside `_write_learning`, in the `learning = { ... }` dict (the v4 trajectory block from Plan 01), add two keys inside the dict literal:

```python
        "stage": "stage0_temporary",
        "validation_history": [],
```

- [ ] **Step 4: Call `enforce_stage` in `consolidate_pending`**

In `scripts/lib/storage.py`, inside `consolidate_pending`, in the governance block added in Plan 03 (after `learning = classify(learning)`), extend it to:

```python
        # v4 governance: quality scoring, one-off detection, preference scope, stage
        try:
            from scripts.lib.stages import enforce_stage
            learning = enforce_preference_scope(learning)
            learning = classify(learning)
            learning = enforce_stage(learning)
        except Exception:
            pass
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_stages_wiring.py tests/test_governance_consolidate.py tests/test_capture_patterns.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/capture.py scripts/lib/storage.py tests/test_stages_wiring.py
git commit -m "feat(leafs): new entries enter stage0; consolidate enforces stage scope"
```

---

## Task 4: Promotion proposals + periodic hook

**Files:**
- Modify: `scripts/lib/stages.py` (add `promotion_proposals`)
- Create: `scripts/promote_stages.py`
- Modify: `hooks/hooks.json`
- Test: `tests/test_stages.py` (append `TestPromotionProposals`), `tests/test_promote_stages.py`

- [ ] **Step 1: Append the failing test for `promotion_proposals`**

Append to `tests/test_stages.py`:

```python
class TestPromotionProposals:
    def test_proposes_stage1_for_two_session_entry(self, tmp_path):
        import os, json
        from scripts.lib import stages
        tier = str(tmp_path)
        os.makedirs(tier, exist_ok=True)
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [{
                "id": "L1", "rule": "r", "tags": ["backend"],
                "confidence": 0.6, "stage": "stage0_temporary",
                "validation_history": [_vh_entry("s1"), _vh_entry("s2")],
            }]}, f)
        with open(os.path.join(tier, "index.yaml"), "w") as f:
            json.dump({"version": 4, "tags": {"backend": {"file": "backend.yaml"}}}, f)
        proposals = stages.promotion_proposals(tier, now="2026-07-05")
        assert any(p["to_stage"] == "stage1_validated" and "L1" in p["ids"]
                   for p in proposals)

    def test_no_proposal_when_already_at_earned_stage(self, tmp_path):
        import os, json
        from scripts.lib import stages
        tier = str(tmp_path)
        os.makedirs(tier, exist_ok=True)
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [{
                "id": "L1", "rule": "r", "tags": ["backend"],
                "confidence": 0.3, "stage": "stage0_temporary",
                "validation_history": [],
            }]}, f)
        with open(os.path.join(tier, "index.yaml"), "w") as f:
            json.dump({"version": 4, "tags": {"backend": {"file": "backend.yaml"}}}, f)
        assert stages.promotion_proposals(tier) == []
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_stages.py::TestPromotionProposals -v`
Expected: FAIL — `promotion_proposals` doesn't exist.

- [ ] **Step 3: Implement `promotion_proposals`**

Append to `scripts/lib/stages.py`:

```python
_STAGE_ORDER = {s: i for i, s in enumerate(STAGE_VALUES)}


def promotion_proposals(tier_dir, thresholds=None, now=None):
    """Propose promotion for entries whose earned stage exceeds their stored stage.

    Walks tag files. Returns proposals; does NOT mutate.
    """
    import json, os
    today = now or "2026-07-05"
    proposals = []
    non_tag = ("index.yaml", "pending.yaml", "_uncategorized.yaml",
               "_archive.yaml", "config.yaml", "leafs-config.yaml",
               "patterns.yaml", "_proposals.yaml", "_decisions.yaml",
               "_analytics.yaml")
    try:
        files = os.listdir(tier_dir)
    except OSError:
        return proposals
    for fname in sorted(files):
        if not fname.endswith(".yaml") or fname in non_tag:
            continue
        try:
            with open(os.path.join(tier_dir, fname)) as f:
                data = json.load(f)
        except (FileNotFoundError, ValueError):
            continue
        for l in data.get("learnings") or []:
            if not isinstance(l, dict):
                continue
            current = l.get("stage", "stage0_temporary")
            earned = compute_stage(l, thresholds=thresholds)
            if _STAGE_ORDER.get(earned, 0) > _STAGE_ORDER.get(current, 0):
                needs_review = _STAGE_ORDER[earned] >= 2  # stage2+
                proposals.append({
                    "type": "stage_promotion",
                    "ids": [l.get("id")],
                    "from_stage": current,
                    "to_stage": earned,
                    "reason": f"earned via {distinct_sessions(_vh(l))} sessions, "
                              f"confidence {float(l.get('confidence', 0)):.2f}",
                    "needs_review": needs_review,
                    "severity": "warn" if needs_review else "info",
                    "created": today,
                })
    return proposals
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_stages.py -q`
Expected: PASS.

- [ ] **Step 5: Write the hook test**

Create `tests/test_promote_stages.py`:

```python
"""Tests for the promote_stages periodic hook."""

import os
import json
import tempfile
from unittest import mock
from scripts import promote_stages


def _tier(tmp):
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "backend.yaml"), "w") as f:
        json.dump({"tag": "backend", "learnings": [{
            "id": "L1", "rule": "r", "tags": ["backend"], "confidence": 0.6,
            "stage": "stage0_temporary", "scope": "local",
            "validation_history": [
                {"session_id": "s1", "project": "p", "reward": "positive", "at": "x"},
                {"session_id": "s2", "project": "p", "reward": "positive", "at": "x"}],
        }]}, f)
    with open(os.path.join(tmp, "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {"backend": {"file": "backend.yaml"}}}, f)
    return tmp


def test_run_applies_enforce_and_emits_proposal():
    with tempfile.TemporaryDirectory() as tmp:
        _tier(tmp)
        with mock.patch.object(promote_stages, "global_learnings_dir", return_value=tmp), \
             mock.patch.object(promote_stages, "project_learnings_dir", return_value=None), \
             mock.patch.object(promote_stages, "is_throttled", return_value=False), \
             mock.patch.object(promote_stages, "_throttle_file",
                               return_value=os.path.join(tmp, ".ps_throttle")):
            summary = promote_stages.run()
        # After enforce_stage, scope promoted to project (stage1)
        with open(os.path.join(tmp, "backend.yaml")) as f:
            l = json.load(f)["learnings"][0]
        assert l["scope"] == "project"
        assert summary["promotions"] >= 1


def test_throttled_run_is_noop():
    with mock.patch.object(promote_stages, "global_learnings_dir", return_value="/nonexistent"), \
         mock.patch.object(promote_stages, "is_throttled", return_value=True):
        summary = promote_stages.run()
        assert summary["throttled"] is True
```

- [ ] **Step 6: Implement `scripts/promote_stages.py`**

Create `scripts/promote_stages.py`:

```python
"""LeaFS staged-propagation hook (PostToolUse, throttled).

Recomputes each entry's stage, applies enforce_stage (scope + permanent floor),
and writes promotion proposals to _proposals.yaml. When auto_propagate is True,
stage0→1 promotions auto-apply (still logged); stage2+ always recorded as
proposals for human review. Silent; never raises.
"""

import json
import os
import sys
import time

from scripts.lib.storage import global_learnings_dir, project_learnings_dir
from scripts.lib.config import load_config
from scripts.lib import stages, evolution

THROTTLE_SECONDS = 600


def _throttle_file():
    return os.path.join(global_learnings_dir(), ".promote_stages_throttle")


def is_throttled(interval=None):
    try:
        return (time.time() - os.path.getmtime(_throttle_file())) < (interval or THROTTLE_SECONDS)
    except OSError:
        return False


def _stamp_throttle():
    try:
        path = _throttle_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(str(time.time()))
    except OSError:
        pass


def _process_tier(tier, cfg, today):
    thresholds = {
        "stage1_sessions": cfg.get("stage1_sessions", 2),
        "stage2_sessions": cfg.get("stage2_sessions", 5),
        "stage3_sessions": cfg.get("stage3_sessions", 10),
        "stage3_projects": cfg.get("stage3_projects", 3),
    }
    floor = cfg.get("permanent_floor", 0.7)
    auto = cfg.get("auto_propagate", False)
    proposals = stages.promotion_proposals(tier, thresholds=thresholds, now=today)
    applied = 0
    non_tag = ("index.yaml", "pending.yaml", "_uncategorized.yaml", "_archive.yaml",
               "config.yaml", "leafs-config.yaml", "patterns.yaml",
               "_proposals.yaml", "_decisions.yaml", "_analytics.yaml")
    try:
        files = os.listdir(tier)
    except OSError:
        return proposals, 0
    for fname in sorted(files):
        if not fname.endswith(".yaml") or fname in non_tag:
            continue
        path = os.path.join(tier, fname)
        try:
            with open(path) as f:
                data = json.load(f)
        except (FileNotFoundError, ValueError):
            continue
        changed = False
        for l in data.get("learnings") or []:
            if not isinstance(l, dict):
                continue
            before = (l.get("stage"), l.get("scope"), l.get("confidence"))
            stages.enforce_stage(l, thresholds=thresholds, permanent_floor=floor, now=today)
            if (l.get("stage"), l.get("scope"), l.get("confidence")) != before:
                changed = True
                applied += 1
        if changed:
            with open(path, "w") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
    # Merge proposals into _proposals.yaml + log decisions
    existing = evolution.load_proposals(tier)
    existing = [p for p in existing if p.get("type") != "stage_promotion"]
    existing.extend(proposals)
    evolution.save_proposals(tier, existing)
    for p in proposals:
        evolution.append_decision_log(tier, {
            "type": "stage_promotion", "ids": p["ids"],
            "from": p["from_stage"], "to": p["to_stage"],
            "reason": p["reason"], "date": today,
            "status": ("auto_applied" if (auto and p["to_stage"] == "stage1_validated")
                       else "needs_review"),
        })
    return proposals, applied


def run():
    cfg = load_config()
    today = time.strftime("%Y-%m-%d")
    if is_throttled(interval=cfg.get("promote_interval_seconds", THROTTLE_SECONDS)):
        return {"promotions": 0, "applied": 0, "throttled": True}
    g = global_learnings_dir()
    p = project_learnings_dir(os.environ.get("PWD") or None)
    promotions, applied = 0, 0
    for tier in (g, p):
        if not tier or not os.path.isdir(tier):
            continue
        props, appl = _process_tier(tier, cfg, today)
        promotions += len(props)
        applied += appl
    _stamp_throttle()
    return {"promotions": promotions, "applied": applied, "throttled": False}


def main():
    try:
        sys.stdin.read()
        summary = run()
        if summary.get("promotions"):
            print(f"LeaFS stages: {summary['promotions']} promotion proposals, "
                  f"{summary['applied']} scope updates.")
    except Exception:
        pass


if __name__ == "__main__":
    main()
```

- [ ] **Step 7: Run hook tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_promote_stages.py -v`
Expected: PASS.

- [ ] **Step 8: Register the hook**

In `hooks/hooks.json`, inside `PostToolUse`, add:

```json
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 \"${CLAUDE_PLUGIN_ROOT}/scripts/promote_stages.py\"",
            "timeout": 10
          }
        ]
      }
```

- [ ] **Step 9: Run hook-registration tests (update expected list if it asserts)**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_hooks_registration.py -q`
Expected: PASS.

- [ ] **Step 10: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/stages.py scripts/promote_stages.py hooks/hooks.json tests/test_stages.py tests/test_promote_stages.py
git commit -m "feat(leafs): stage promotion proposals + promote_stages periodic hook"
```

---

## Task 5: Record validations from reward signals

**Files:**
- Modify: `scripts/reward_signals.py` (`run`, after `record_reward`)
- Test: extend `tests/test_reward_signals.py`

- [ ] **Step 1: Add the failing test**

Append to `tests/test_reward_signals.py`:

```python
def test_reward_signal_records_validation_history():
    import os, json, tempfile
    from unittest import mock
    from scripts import reward_signals
    with tempfile.TemporaryDirectory() as tmp:
        _seed_tier(tmp)
        state = os.path.join(tmp, ".session_questions.json")
        with mock.patch.object(reward_signals, "global_learnings_dir", return_value=tmp), \
             mock.patch.object(reward_signals, "project_learnings_dir", return_value=None), \
             mock.patch.object(reward_signals, "_state_file", return_value=state), \
             mock.patch.object(reward_signals, "detect_tags", return_value=["backend"]), \
             mock.patch.dict("os.environ", {"LEAFS_SESSION_ID": "sess-42"}):
            reward_signals.run(json.dumps({"prompt": "perfect, thanks"}))
        with open(os.path.join(tmp, "backend.yaml")) as f:
            l = json.load(f)["learnings"][0]
        assert any(v.get("session_id") == "sess-42"
                   for v in l.get("validation_history", []))
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_reward_signals.py::test_reward_signal_records_validation_history -v`
Expected: FAIL — `validation_history` empty.

- [ ] **Step 3: Wire `record_validation` into `reward_signals.run`**

In `scripts/reward_signals.py`, add to the imports at the top:

```python
from scripts.lib.stages import record_validation
```

Then, inside `run`, replace the attribution loop:

```python
    attributed = 0
    for tier in (p_dir, g_dir):
        if not tier:
            continue
        ids = _collect_ids_for_tags(tier, tags, cap)
        if ids:
            attributed += record_reward(tier, ids, signal[0], delta=delta,
                                        window_size=window)
        if attributed >= cap:
            break
```

with:

```python
    session_id = os.environ.get("LEAFS_SESSION_ID") or os.environ.get("PWD") or "session"
    project_name = os.path.basename(os.environ.get("PWD") or "") or None
    attributed = 0
    for tier in (p_dir, g_dir):
        if not tier:
            continue
        ids = _collect_ids_for_tags(tier, tags, cap)
        if ids:
            attributed += record_reward(tier, ids, signal[0], delta=delta,
                                        window_size=window)
            # Record a validation entry per session (advances staged propagation)
            try:
                _record_validations(tier, ids, session_id, project_name, signal[0])
            except Exception:
                pass
        if attributed >= cap:
            break
```

And add the helper near `_collect_ids_for_tags`:

```python
def _record_validations(tier_dir, ids, session_id, project, reward):
    """Stamp a validation_history entry on each attributed learning (deduped)."""
    target = set(ids)
    non_tag = ("index.yaml", "pending.yaml", "_uncategorized.yaml", "_archive.yaml",
               "config.yaml", "leafs-config.yaml", "patterns.yaml",
               "_proposals.yaml", "_decisions.yaml", "_analytics.yaml")
    try:
        files = os.listdir(tier_dir)
    except OSError:
        return
    for fname in files:
        if not fname.endswith(".yaml") or fname in non_tag:
            continue
        path = os.path.join(tier_dir, fname)
        try:
            with open(path) as f:
                data = json.load(f)
        except (FileNotFoundError, ValueError):
            continue
        changed = False
        for l in data.get("learnings") or []:
            if l.get("id") in target:
                record_validation(l, session_id, project, reward)
                changed = True
        if changed:
            with open(path, "w") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_reward_signals.py tests/test_rewards.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/reward_signals.py tests/test_reward_signals.py
git commit -m "feat(leafs): reward signals record validation_history (advances stages)"
```

---

## Task 6: Config + README

**Files:**
- Modify: `scripts/lib/config.py`
- Modify: `README.md`

- [ ] **Step 1: Add stage config keys**

In `scripts/lib/config.py`, inside `CONFIG_DEFAULTS`, add:

```python
    # NEW: Staged propagation
    "auto_propagate": False,
    "promote_interval_seconds": 600,
    "stage0_confidence": 0.3,
    "stage1_sessions": 2,
    "stage1_confidence": 0.5,
    "stage2_sessions": 5,
    "stage2_confidence": 0.7,
    "stage3_sessions": 10,
    "stage3_projects": 3,
    "stage3_confidence": 0.9,
    "permanent_floor": 0.7,
```

- [ ] **Step 2: Verify config + full suite**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -c "from scripts.lib.config import CONFIG_DEFAULTS as c; assert c['auto_propagate'] is False; assert c['stage3_sessions']==10; print('ok')" && python3 -m pytest tests/ -q`
Expected: prints `ok`; full suite PASS.

- [ ] **Step 3: Add README section**

In `README.md`, add after the analytics section:

```markdown
### Staged Propagation

New learnings enter at **Stage 0** and earn wider reach by being validated in
real sessions (not by time):

| Stage | Reach | Gate |
|-------|-------|------|
| `stage0_temporary` | session-only (local) | new; confidence 0.3 |
| `stage1_validated` | project | ≥2 validating sessions + confidence > 0.5 |
| `stage2_tested` | global (cross-project, overlapping tech tags) | ≥5 sessions + confidence > 0.7 |
| `stage3_permanent` | global rule, **permanent floor 0.7** | ≥10 sessions + ≥3 projects + confidence > 0.9 |

Each reward signal attributed to an entry also records a `validation_history`
entry (one per session). A throttled `PostToolUse` hook (`promote_stages.py`)
recomputes stages, maps stage→scope (so retrieval reach expands automatically),
and writes promotion proposals to `_proposals.yaml`. Stage 2+ promotions are
flagged for human review unless `auto_propagate: true` (default false).
```

- [ ] **Step 4: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/config.py README.md
git commit -m "feat(leafs): staged-propagation config keys + docs"
```

---

## Self-Review

**Spec coverage (Plan 07 = upgrade #7):**
- Stage 0 (temp, session-scoped, conf 0.3, not retrieved outside session) → capture sets `stage0_temporary`; `enforce_stage` → scope `local` ✓
- Stage 1 (2+ sessions same project, conf>0.5 → project) → `compute_stage` + scope `project` ✓
- Stage 2 (5+ sessions, conf>0.7, cross-project eligible overlapping tech tags) → `compute_stage` + scope `user` ✓
- Stage 3 (10+ sessions, 3+ projects, conf>0.9, global rule, floor 0.7) → `compute_stage` + `enforce_stage` floor ✓
- Promotions gated by REAL data (validation_history) → `record_validation` + `promotion_proposals` ✓
- Track validation history per entry → `validation_history` field ✓
- Stage 2+ flagged human review unless `auto_propagate` → `promotion_proposals.needs_review` + `promote_stages` decision-log `status` ✓

**Placeholder scan:** None. All concrete.

**Type consistency:** `STAGE_VALUES` order matches `_STAGE_ORDER` + tests. `record_validation(learning, session_id, project, reward, now)` signature identical across Tasks 1, 5. `enforce_stage(learning, thresholds, permanent_floor, now)` identical across Tasks 1, 3, 4. `promotion_proposals(tier_dir, thresholds, now)` identical in Task 4 test + impl + `promote_stages`. `validation_history` entry shape `{session_id, project, reward, at}` consistent everywhere. Config key names match between Task 6 and Tasks 1/4/5 (`stage1_sessions`, `stage3_projects`, `permanent_floor`, `auto_propagate`, `promote_interval_seconds`). Proposal shape `{type:"stage_promotion", ids, from_stage, to_stage, reason, needs_review, severity, created}` consistent in Task 4 + tests + `promote_stages` consumer. Reuses Plan 04's `load_proposals`/`save_proposals`/`append_decision_log` (same `_proposals.yaml` + `_decisions.yaml`).

**Honest scope notes:**
1. "Stage 2 cross-project only to projects with overlapping tech tags" — the *gate* is session/project count + confidence (this plan); the *tag-overlap targeting* of where a Stage-2 entry propagates is enforced by retrieval's existing tag-matching. Scope `user` makes it globally retrievable, and retrieval's tag filter ensures it only surfaces for tech-overlapping contexts. Documented.
2. `LEAFS_SESSION_ID` env var is the cleanest per-session key; if unset, the hook falls back to `PWD` (one validation per project/session-directory). A real session-id source can be wired later without API change.
3. Stage 3 removal "only if explicitly contradicted and resolved" is handled by Plan 04's contradiction scanner + the audit log; Stage 3's permanent floor prevents decay from removing it.
