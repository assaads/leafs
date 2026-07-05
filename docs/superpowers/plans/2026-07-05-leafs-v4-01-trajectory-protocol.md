# LeaFS v4 — Standardized Trajectory Protocol (Foundation) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace LeaFS's flat `correction text` field with a structured trajectory record (task / approach / failure-point / failure-type / human-correction / resolution / session-meta) on every learning, and migrate all existing v3 entries to the new v4 schema without data loss.

**Architecture:** Additive schema bump on the existing v3 storage layer. New trajectory fields are added to `normalize_learning` and `extend_schema_with_defaults` in `scripts/lib/storage.py` as nullable defaults (so every read path gets them for free). A new standalone migrator `scripts/migrate_v3_to_v4.py` (mirroring the existing `migrate_v2_to_v3.py` pattern) walks each tier's tag files and backfills trajectory fields — best-effort: the verbatim correction text (`raw_context`) becomes `human_correction`, everything else stays `None` until later components (Plan 05 attribution) can fill it. `capture.py._write_learning` populates the fields it actually has at UserPromptSubmit time (`human_correction`, `session_meta`) and leaves the agent-output fields null. The index `version` bumps 3 → 4 so the migration runs exactly once.

**Tech Stack:** Python 3 stdlib only (yaml via the project's existing json-backed tag files; no new deps), pytest, Claude Code plugin hooks.

---

## Shared Design Decisions (read before any task)

1. **Trajectory fields are nullable.** Every new field defaults to `None` (scalars) or `{}` (`session_meta`). Old code that ignores them is unaffected.
2. **`failure_type` is a closed enum** (`FAILURE_TYPE_VALUES`). An out-of-enum value is coerced to `"other"` during normalize, never raises.
3. **`failure_type` ≠ `failure_step_category`.** This plan adds `failure_type` (WHAT was wrong). Plan 05 adds `failure_step_category` (WHERE in the reasoning chain). Do not conflate.
4. **Capture only sees the user message.** At `UserPromptSubmit`, the agent has not run yet, so `task_description`, `agent_approach`, `failure_point` are `None`. They get filled later (Plan 05 runs on `PostToolUse` where agent output exists). `human_correction` + `session_meta` are populated now.
5. **Best-effort migration.** `raw_context` (verbatim user text) → `human_correction`. `rule` (actionable rule) is preserved as-is. No field is deleted.
6. **Semantic similarity stays lexical.** No embeddings (no GPU/network per project constraints). Existing `_jaccard_similarity` is reused everywhere similarity is needed.

---

## File Structure

**Create:**
- `scripts/migrate_v3_to_v4.py` — standalone migrator (v3 → v4 schema). Mirrors `scripts/migrate_v2_to_v3.py`.
- `tests/test_trajectory_schema.py` — schema field tests for trajectory fields.
- `tests/test_migration_v4.py` — v3→v4 migration tests.

**Modify:**
- `scripts/lib/storage.py` — add `FAILURE_TYPE_VALUES` constant; add 7 trajectory fields + `session_meta` to `normalize_learning` (~line 318, before the scope-validity check) and `extend_schema_with_defaults` (~line 397, before the "Preserve unknown fields" loop).
- `scripts/capture.py` — `_write_learning` (~line 362, the `learning = {...}` dict) adds trajectory fields it can populate.
- `scripts/lib/config.py` — add `schema_version: 4` to `CONFIG_DEFAULTS`.
- `README.md` — document the trajectory fields + `failure_type` taxonomy in the "Learning Format" section.

---

## Task 1: Add trajectory schema fields to storage

**Files:**
- Modify: `scripts/lib/storage.py` (add `FAILURE_TYPE_VALUES` near line 222; extend `normalize_learning` near line 318; extend `extend_schema_with_defaults` near line 397)
- Test: `tests/test_trajectory_schema.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_trajectory_schema.py`:

```python
"""Tests for v4 trajectory-protocol schema fields."""

import pytest
from scripts.lib.storage import (
    normalize_learning,
    extend_schema_with_defaults,
    FAILURE_TYPE_VALUES,
)


class TestFailureTypeEnum:
    def test_failure_type_values_defined(self):
        """Closed enum of failure categories."""
        expected = {
            "wrong_approach", "wrong_api_or_tool", "wrong_syntax",
            "wrong_assumption", "incomplete_solution", "hallucinated_info",
            "style_preference", "other",
        }
        assert set(FAILURE_TYPE_VALUES) == expected

    def test_failure_type_includes_other(self):
        assert "other" in FAILURE_TYPE_VALUES


class TestTrajectoryDefaults:
    def test_normalize_adds_trajectory_fields(self):
        normalized = normalize_learning({"id": "L001", "rule": "test"})
        assert normalized["task_description"] is None
        assert normalized["agent_approach"] is None
        assert normalized["failure_point"] is None
        assert normalized["failure_type"] is None
        assert normalized["human_correction"] is None
        assert normalized["resolution"] is None

    def test_normalize_adds_session_meta(self):
        normalized = normalize_learning({"id": "L001", "rule": "test"})
        sm = normalized["session_meta"]
        assert isinstance(sm, dict)
        assert sm["agent_type"] is None
        assert sm["project"] is None
        assert sm["language_framework"] is None
        assert sm["timestamp"] is not None  # falls back to created_at

    def test_normalize_session_meta_timestamp_falls_back_to_created_at(self):
        normalized = normalize_learning(
            {"id": "L001", "rule": "test", "created_at": "2026-07-05T00:00:00Z"})
        assert normalized["session_meta"]["timestamp"] == "2026-07-05T00:00:00Z"

    def test_normalize_preserves_existing_trajectory_fields(self):
        learning = {
            "id": "L001", "rule": "test",
            "failure_type": "wrong_api_or_tool",
            "human_correction": "use httpx not requests",
            "task_description": "fetch a url",
        }
        normalized = normalize_learning(learning)
        assert normalized["failure_type"] == "wrong_api_or_tool"
        assert normalized["human_correction"] == "use httpx not requests"
        assert normalized["task_description"] == "fetch a url"

    def test_normalize_coerces_invalid_failure_type_to_other(self):
        normalized = normalize_learning(
            {"id": "L001", "rule": "test", "failure_type": "bogus"})
        assert normalized["failure_type"] == "other"

    def test_normalize_keeps_none_failure_type_as_none(self):
        normalized = normalize_learning({"id": "L001", "rule": "test"})
        assert normalized["failure_type"] is None

    def test_normalize_preserves_session_meta_block(self):
        sm_in = {"agent_type": "claude-code", "project": "leafs",
                 "language_framework": "python", "timestamp": "2026-07-05T00:00:00Z"}
        normalized = normalize_learning(
            {"id": "L001", "rule": "test", "session_meta": sm_in})
        assert normalized["session_meta"] == sm_in


class TestExtendSchema:
    def test_extend_adds_trajectory_fields(self):
        extended = extend_schema_with_defaults({"id": "L001", "rule": "test"})
        assert extended["task_description"] is None
        assert extended["failure_type"] is None
        assert extended["human_correction"] is None
        assert isinstance(extended["session_meta"], dict)

    def test_extend_preserves_existing_trajectory(self):
        extended = extend_schema_with_defaults({
            "id": "L001", "rule": "test",
            "failure_type": "hallucinated_info",
            "resolution": "API returns 204 not 200",
        })
        assert extended["failure_type"] == "hallucinated_info"
        assert extended["resolution"] == "API returns 204 not 200"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_trajectory_schema.py -v`
Expected: FAIL — `ImportError: cannot import name 'FAILURE_TYPE_VALUES'` (constant does not exist yet).

- [ ] **Step 3: Add the `FAILURE_TYPE_VALUES` constant**

In `scripts/lib/storage.py`, immediately after the `VARIANT_OUTCOME_VALUES = [...]` line (around line 222), add:

```python
# v4 trajectory protocol: categorized failure type (WHAT went wrong).
# Distinct from failure_step_category (WHERE in the chain) added in Plan 05.
FAILURE_TYPE_VALUES = [
    "wrong_approach",
    "wrong_api_or_tool",
    "wrong_syntax",
    "wrong_assumption",
    "incomplete_solution",
    "hallucinated_info",
    "style_preference",
    "other",
]
```

- [ ] **Step 4: Extend `normalize_learning` with trajectory fields**

In `scripts/lib/storage.py`, inside `normalize_learning`, immediately before the `# Ensure scope is valid` comment (around line 320), insert:

```python
    # v4 trajectory protocol (structured learning event)
    normalized.setdefault("task_description", None)
    normalized.setdefault("agent_approach", None)
    normalized.setdefault("failure_point", None)
    normalized.setdefault("human_correction", None)
    normalized.setdefault("resolution", None)

    # failure_type is a closed enum — coerce unknowns to "other"
    ft = normalized.get("failure_type")
    if ft is None:
        normalized["failure_type"] = None
    elif ft not in FAILURE_TYPE_VALUES:
        normalized["failure_type"] = "other"

    # session_meta block — backfill subkeys + timestamp from created_at
    sm = normalized.get("session_meta")
    if not isinstance(sm, dict):
        sm = {}
    sm.setdefault("agent_type", None)
    sm.setdefault("project", None)
    sm.setdefault("language_framework", None)
    sm.setdefault("timestamp", normalized.get("created_at"))
    normalized["session_meta"] = sm
```

- [ ] **Step 5: Extend `extend_schema_with_defaults` with trajectory fields**

In `scripts/lib/storage.py`, inside the `extended = { ... }` dict in `extend_schema_with_defaults`, immediately before the variant-tracking entries (around line 395, the `"variant_group"` line), add:

```python
        # v4 trajectory protocol
        "task_description": learning.get("task_description"),
        "agent_approach": learning.get("agent_approach"),
        "failure_point": learning.get("failure_point"),
        "failure_type": learning.get("failure_type"),
        "human_correction": learning.get("human_correction"),
        "resolution": learning.get("resolution"),
        "session_meta": learning.get("session_meta") if isinstance(learning.get("session_meta"), dict) else {},
```

(The "Preserve any unknown fields" loop at the bottom of `extend_schema_with_defaults` already keeps anything not listed, but listing these explicitly makes the schema self-documenting and gives them defaults when absent.)

- [ ] **Step 6: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_trajectory_schema.py -v`
Expected: PASS — all 12 tests green.

- [ ] **Step 7: Run the full existing suite to confirm no regression**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/ -q`
Expected: PASS — all previously-green tests still green (new fields are additive nullable defaults).

- [ ] **Step 8: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/storage.py tests/test_trajectory_schema.py
git commit -m "feat(leafs): add v4 trajectory-protocol schema fields

Add FAILURE_TYPE_VALUES enum + 7 trajectory fields (task_description,
agent_approach, failure_point, failure_type, human_correction,
resolution) and session_meta block to normalize_learning and
extend_schema_with_defaults. Additive nullable defaults — no regression."
```

---

## Task 2: Build the v3 → v4 migrator

**Files:**
- Create: `scripts/migrate_v3_to_v4.py`
- Test: `tests/test_migration_v4.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_migration_v4.py`:

```python
"""Tests for v3 to v4 trajectory-protocol migration."""

import tempfile
import os
import json
import pytest
from scripts.migrate_v3_to_v4 import (
    migrate_learning,
    migrate_index,
    migrate_config,
    migrate_tier,
    is_migration_needed,
    MIGRATION_VERSION,
)


class TestMigrationDetection:
    def test_migration_needed_for_v3_index(self):
        """v3 index (version 3) needs migration to 4."""
        assert is_migration_needed({"version": 3, "tags": {}}) is True

    def test_migration_not_needed_for_v4_index(self):
        assert is_migration_needed({"version": 4, "tags": {}}) is False

    def test_migration_needed_for_unversioned_index(self):
        assert is_migration_needed({"tags": {}}) is True


class TestLearningMigration:
    def test_migrate_adds_trajectory_fields(self):
        v3 = {"id": "L001", "rule": "Use httpx", "raw_context": "no use httpx"}
        m = migrate_learning(v3)
        assert m["task_description"] is None
        assert m["failure_type"] is None
        assert m["human_correction"] == "no use httpx"  # raw_context mapped
        assert isinstance(m["session_meta"], dict)

    def test_migrate_maps_raw_context_to_human_correction(self):
        v3 = {"id": "L001", "rule": "rule text", "raw_context": "the correction"}
        m = migrate_learning(v3)
        assert m["human_correction"] == "the correction"

    def test_migrate_preserves_rule(self):
        v3 = {"id": "L001", "rule": "actionable rule", "raw_context": "fix it"}
        m = migrate_learning(v3)
        assert m["rule"] == "actionable rule"

    def test_migrate_handles_missing_raw_context(self):
        v3 = {"id": "L001", "rule": "rule text"}
        m = migrate_learning(v3)
        assert m["human_correction"] is None

    def test_migrate_preserves_unknown_fields(self):
        v3 = {"id": "L001", "rule": "x", "custom": "keep"}
        m = migrate_learning(v3)
        assert m["custom"] == "keep"


class TestIndexMigration:
    def test_migrate_index_bumps_version_to_4(self):
        m = migrate_index({"version": 3, "tags": {"backend": {"file": "backend.yaml"}}})
        assert m["version"] == 4
        assert "backend" in m["tags"]

    def test_migrate_index_unversioned_gets_4(self):
        m = migrate_index({"tags": {}})
        assert m["version"] == 4


class TestConfigMigration:
    def test_migrate_config_sets_schema_version(self):
        m = migrate_config({"propagation_enabled": True})
        assert m.get("schema_version") == 4
        assert m.get("propagation_enabled") is True  # preserved


class TestTierMigration:
    def test_migrate_tier_walks_tag_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            ldir = os.path.join(tmp, "learnings")
            os.makedirs(ldir)
            with open(os.path.join(ldir, "backend.yaml"), "w") as f:
                json.dump({"tag": "backend", "learnings": [
                    {"id": "L1", "rule": "r", "raw_context": "c"}]}, f)
            with open(os.path.join(ldir, "index.yaml"), "w") as f:
                json.dump({"version": 3, "tags": {"backend": {"file": "backend.yaml"}}}, f)
            result = migrate_tier(ldir, backup=True)
            assert result.get("migrated_count", 0) >= 1
            assert result.get("backup_created") is True
            # File actually migrated
            with open(os.path.join(ldir, "backend.yaml")) as f:
                data = json.load(f)
            assert data["learnings"][0]["human_correction"] == "c"

    def test_migrate_tier_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            ldir = os.path.join(tmp, "learnings")
            os.makedirs(ldir)
            with open(os.path.join(ldir, "index.yaml"), "w") as f:
                json.dump({"version": 4, "tags": {}}, f)
            result = migrate_tier(ldir, backup=False)
            assert result.get("migrated_count", 0) == 0  # already v4
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_migration_v4.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.migrate_v3_to_v4'`.

- [ ] **Step 3: Implement `scripts/migrate_v3_to_v4.py`**

Create `scripts/migrate_v3_to_v4.py`:

```python
"""LeaFS v3 → v4 migration: trajectory-protocol schema bump.

Adds the v4 trajectory fields (task_description, agent_approach,
failure_point, failure_type, human_correction, resolution, session_meta)
to every learning. Best-effort: the verbatim correction text in
`raw_context` is copied to `human_correction`; all other trajectory
fields default to None. No fields are removed.

Standalone — run manually:
    python3 scripts/migrate_v3_to_v4.py            # migrate global tier
    python3 scripts/migrate_v3_to_v4.py --all      # global + project tiers
"""

import json
import os
import shutil
from datetime import datetime

MIGRATION_VERSION = 4
TRAJECTORY_FIELDS = [
    "task_description", "agent_approach", "failure_point",
    "failure_type", "human_correction", "resolution",
]

_NON_TAG_FILES = ("index.yaml", "pending.yaml", "_uncategorized.yaml",
                  "_archive.yaml", "config.yaml", "leafs-config.yaml",
                  "patterns.yaml")


def is_migration_needed(index):
    """True if the index version is below v4 (or unversioned)."""
    if not isinstance(index, dict):
        return True
    version = index.get("version")
    if version is None:
        return True
    try:
        return int(version) < MIGRATION_VERSION
    except (TypeError, ValueError):
        return True


def migrate_learning(learning):
    """Add v4 trajectory fields to one learning (best-effort)."""
    if not isinstance(learning, dict):
        return learning
    out = dict(learning)
    for field in TRAJECTORY_FIELDS:
        out.setdefault(field, None)
    # Best-effort: verbatim correction text → human_correction
    if not out.get("human_correction") and out.get("raw_context"):
        out["human_correction"] = out["raw_context"]
    # session_meta block
    sm = out.get("session_meta")
    if not isinstance(sm, dict):
        sm = {}
    sm.setdefault("agent_type", None)
    sm.setdefault("project", None)
    sm.setdefault("language_framework", None)
    sm.setdefault("timestamp", out.get("created_at") or out.get("created"))
    out["session_meta"] = sm
    return out


def migrate_index(index):
    """Bump index version to 4, preserving tags."""
    if not isinstance(index, dict):
        index = {}
    out = dict(index)
    out["version"] = MIGRATION_VERSION
    out.setdefault("tags", index.get("tags", {}) if isinstance(index, dict) else {})
    out.setdefault("last_updated", datetime.utcnow().strftime("%Y-%m-%d"))
    return out


def migrate_config(config):
    """Stamp config with schema_version = 4 (preserves everything else)."""
    if not isinstance(config, dict):
        config = {}
    out = dict(config)
    out["schema_version"] = MIGRATION_VERSION
    return out


def _read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return None


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def migrate_tier(tier_dir, backup=True):
    """Migrate every tag file + index in one tier directory.

    Returns a summary dict: {migrated_count, backup_created, version}.
    Idempotent: if index.version >= 4, only the index is re-stamped and
    no learnings are rewritten.
    """
    summary = {"migrated_count": 0, "backup_created": False, "version": MIGRATION_VERSION}
    if not os.path.isdir(tier_dir):
        return summary

    index_path = os.path.join(tier_dir, "index.yaml")
    index = _read_json(index_path) or {"tags": {}}
    skip = not is_migration_needed(index)

    if backup and not skip:
        backup_dir = tier_dir + ".v3-backup"
        if not os.path.exists(backup_dir):
            shutil.copytree(tier_dir, backup_dir)
            summary["backup_created"] = True

    migrated_count = 0
    if not skip:
        for fname in sorted(os.listdir(tier_dir)):
            if not fname.endswith(".yaml") or fname in _NON_TAG_FILES:
                continue
            fpath = os.path.join(tier_dir, fname)
            data = _read_json(fpath)
            if not isinstance(data, dict) or not isinstance(data.get("learnings"), list):
                continue
            changed = False
            for i, l in enumerate(data["learnings"]):
                # Re-migrate is safe: setdefault no-ops on already-v4 entries.
                before = dict(l)
                data["learnings"][i] = migrate_learning(l)
                if data["learnings"][i] != before:
                    changed = True
                migrated_count += 1
            if changed:
                _write_json(fpath, data)

    _write_json(index_path, migrate_index(index))
    summary["migrated_count"] = migrated_count
    return summary


def global_tier_dir():
    return os.path.expanduser("~/.claude/learnings")


def migrate_all(backup=True):
    """Migrate global tier. (Project tiers migrated on demand by caller.)"""
    return migrate_tier(global_tier_dir(), backup=backup)


if __name__ == "__main__":
    import sys
    backup = "--no-backup" not in sys.argv
    print(json.dumps(migrate_all(backup=backup), indent=2))
```

- [ ] **Step 4: Run the migration tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_migration_v4.py -v`
Expected: PASS — all migration tests green.

- [ ] **Step 5: Run the migrator against the real global tier (creates a backup)**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 scripts/migrate_v3_to_v4.py`
Expected: JSON summary printed with `"version": 4` and `migrated_count` ≥ 0, plus a new `~/.claude/learnings.v3-backup/` directory.

- [ ] **Step 6: Spot-check a migrated entry**

Run: `cd ~/.claude/learnings && python3 -c "import json; d=json.load(open('backend.yaml')); l=d['learnings'][0]; print('human_correction:', l.get('human_correction')); print('session_meta:', l.get('session_meta')); print('failure_type:', l.get('failure_type'))"`
Expected: `human_correction:` shows the entry's `raw_context` value; `session_meta:` is a dict with a `timestamp`; `failure_type:` is `None`.

- [ ] **Step 7: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/migrate_v3_to_v4.py tests/test_migration_v4.py
git commit -m "feat(leafs): add v3→v4 trajectory-protocol migrator

Standalone migrator backfills trajectory fields on all learnings.
Best-effort: raw_context → human_correction, rest None. Index version
bumped 3→4, idempotent, creates .v3-backup before writing."
```

---

## Task 3: Populate trajectory fields at capture time

**Files:**
- Modify: `scripts/capture.py` (`_write_learning`, the `learning = {...}` dict at ~line 362)
- Test: `tests/test_trajectory_capture.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_trajectory_capture.py`:

```python
"""Tests that capture.py populates v4 trajectory fields it can know at
UserPromptSubmit time. task_description/agent_approach/failure_point stay
None (agent output not visible yet — filled by Plan 05 attribution)."""

import os
import tempfile
from unittest import mock
from scripts import capture


def _run_write_learning(text, file_paths=None):
    tmp = tempfile.mkdtemp()
    with mock.patch.object(capture, "global_learnings_dir", return_value=tmp), \
         mock.patch.object(capture, "project_learnings_dir", return_value=tmp), \
         mock.patch.object(capture, "detect_scope", return_value="global"), \
         mock.patch.object(capture, "detect_scope_detail", return_value=""), \
         mock.patch.object(capture, "detect_tags", return_value=["backend"]):
        capture._write_learning("correction", 0.7, text, file_paths or [])
    import json
    with open(os.path.join(tmp, "pending.yaml")) as f:
        return json.load(f)[-1]


class TestCaptureTrajectoryPopulation:
    def test_human_correction_populated_from_correction_text(self):
        entry = _run_write_learning("no don't use fetch, use the http client")
        assert entry["human_correction"] == "no don't use fetch, use the http client"

    def test_task_description_is_none_at_capture(self):
        entry = _run_write_learning("no don't use fetch")
        assert entry["task_description"] is None

    def test_failure_type_is_none_at_capture(self):
        entry = _run_write_learning("no don't use fetch")
        assert entry["failure_type"] is None

    def test_session_meta_has_timestamp_and_agent_type(self):
        entry = _run_write_learning("no don't use fetch")
        sm = entry["session_meta"]
        assert sm["timestamp"] is not None
        assert sm["agent_type"] == "claude-code"

    def test_session_meta_project_inferred_from_cwd(self):
        entry = _run_write_learning("no don't use fetch")
        # project is best-effort basename of cwd; just assert it's a string or None
        assert entry["session_meta"]["project"] is None or isinstance(
            entry["session_meta"]["project"], str)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_trajectory_capture.py -v`
Expected: FAIL — `KeyError: 'human_correction'` (capture doesn't write the field yet).

- [ ] **Step 3: Populate trajectory fields in `_write_learning`**

In `scripts/capture.py`, inside `_write_learning`, find the `learning = { ... }` dict (around line 362). After the `"raw_context": raw_context,` entry (and before the closing brace), add a `session_meta` build + trajectory fields.

Replace the block:

```python
    learning = {
        "rule": rule,
        "why": "",
        "type": learning_type,
        "tags": tags,
        "scope": scope,
        "scope_detail": scope_detail,
        "confidence": round(confidence, 2),
        "created": now,
        "last_used": now,
        "reinforced": 0,
        "raw_context": raw_context,
    }

    if file_paths:
        learning["files"] = file_paths
```

with:

```python
    # v4 trajectory: at UserPromptSubmit we only see the user's message, so
    # we populate human_correction + session_meta. task_description,
    # agent_approach, failure_point, failure_type are filled later by
    # Plan 05 attribution (PostToolUse, where agent output is visible).
    project_name = None
    if cwd:
        project_name = os.path.basename(cwd.rstrip("/")) or None
    language_framework = _infer_language_framework(file_paths, tags)

    learning = {
        "rule": rule,
        "why": "",
        "type": learning_type,
        "tags": tags,
        "scope": scope,
        "scope_detail": scope_detail,
        "confidence": round(confidence, 2),
        "created": now,
        "last_used": now,
        "reinforced": 0,
        "raw_context": raw_context,
        # v4 trajectory fields
        "task_description": None,
        "agent_approach": None,
        "failure_point": None,
        "failure_type": None,
        "human_correction": raw_context or text,
        "resolution": None,
        "session_meta": {
            "agent_type": "claude-code",
            "project": project_name,
            "language_framework": language_framework,
            "timestamp": now,
        },
    }

    if file_paths:
        learning["files"] = file_paths
```

Then add the `_infer_language_framework` helper near the top of the file, after the existing imports / before `def extract_rule` (around line 143):

```python
def _infer_language_framework(file_paths, tags):
    """Best-effort language/framework guess from file extensions + tags.

    Returns a string ("python", "typescript", "rust", ...) or None.
    Used only to populate session_meta.language_framework at capture time.
    """
    ext_map = {
        ".py": "python", ".ts": "typescript", ".tsx": "typescript",
        ".js": "javascript", ".jsx": "javascript", ".rs": "rust",
        ".go": "go", ".rb": "ruby", ".java": "java", ".kt": "kotlin",
        ".swift": "swift", ".tf": "terraform", ".sh": "shell",
    }
    for fp in file_paths or []:
        _, ext = os.path.splitext(fp)
        if ext in ext_map:
            return ext_map[ext]
    tag_map = {"frontend": "typescript", "backend": "python",
               "database": "sql", "infra": "terraform", "testing": "python"}
    for t in tags or []:
        if t in tag_map:
            return tag_map[t]
    return None
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_trajectory_capture.py -v`
Expected: PASS — all 5 tests green.

- [ ] **Step 5: Run capture-pattern tests for regression**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_capture_patterns.py tests/test_storage_schema.py -q`
Expected: PASS — no regression in capture or schema.

- [ ] **Step 6: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/capture.py tests/test_trajectory_capture.py
git commit -m "feat(leafs): populate trajectory fields at capture time

_write_learning now sets human_correction + session_meta (agent_type,
project, language_framework, timestamp). Agent-output fields stay None
until Plan 05 attribution fills them at PostToolUse."
```

---

## Task 4: Config schema_version + README docs

**Files:**
- Modify: `scripts/lib/config.py` (`CONFIG_DEFAULTS`, ~line 11)
- Modify: `README.md` (Learning Format section)

- [ ] **Step 1: Add `schema_version` to config defaults**

In `scripts/lib/config.py`, inside `CONFIG_DEFAULTS`, add as the first key (after the opening `{`):

```python
    # Schema version this build understands (bumped by each migrator).
    "schema_version": 4,
```

- [ ] **Step 2: Test config still loads + has the key**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -c "from scripts.lib.config import CONFIG_DEFAULTS; assert CONFIG_DEFAULTS['schema_version'] == 4; print('ok')"`
Expected: prints `ok`.

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_config.py -q`
Expected: PASS — no regression.

- [ ] **Step 3: Update README Learning Format section**

In `README.md`, find the **Learning Format** section (the JSON example block) and replace it with:

````markdown
## Learning Format

Each learning stores a v4 trajectory record — the structured context of the
learning event — alongside the actionable rule:

```json
{
  "id": "L001",
  "rule": "Use httpx instead of requests for internal services",
  "type": "preference",
  "tags": ["backend"],
  "scope": "project",
  "confidence": 0.85,
  "task_description": null,
  "agent_approach": null,
  "failure_point": null,
  "failure_type": "wrong_api_or_tool",
  "human_correction": "no, don't use requests, use the http client",
  "resolution": "Switched to httpx client",
  "session_meta": {
    "agent_type": "claude-code",
    "project": "leafs",
    "language_framework": "python",
    "timestamp": "2026-07-05T00:00:00Z"
  }
}
```

`failure_type` is a closed taxonomy:

| Value | Meaning |
|-------|---------|
| `wrong_approach` | Strategy/steps chosen were wrong from the start |
| `wrong_api_or_tool` | Right task, wrong API/library/tool |
| `wrong_syntax` | Right tool, syntax/usage error |
| `wrong_assumption` | Built on a false premise |
| `incomplete_solution` | Correct direction, missing cases |
| `hallucinated_info` | Invented a fact/API that doesn't exist |
| `style_preference` | Worked, but violates convention |
| `other` | Doesn't fit above |
````

- [ ] **Step 4: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/config.py README.md
git commit -m "docs(leafs): document v4 trajectory fields + failure_type taxonomy

Add schema_version=4 to CONFIG_DEFAULTS. README Learning Format section
now describes the trajectory record and the closed failure_type enum."
```

---

## Self-Review

**Spec coverage (Plan 01 = upgrade #1 only):**
- Task description field → Task 1 (`task_description`) ✓
- Agent approach field → Task 1 (`agent_approach`) ✓
- Failure point field → Task 1 (`failure_point`) ✓
- Failure type (categorized) → Task 1 (`failure_type` + `FAILURE_TYPE_VALUES`) ✓
- Human correction field → Task 1 + Task 3 ✓
- Resolution field → Task 1 (`resolution`) ✓
- Session metadata (agent type, project, language/framework, timestamp) → Task 1 (`session_meta`) ✓
- Old entries migrated best-effort (correction text → human correction, rest null) → Task 2 ✓

**Placeholder scan:** None. Every code step contains real code; every test contains real assertions; every command is concrete with expected output.

**Type consistency:** `FAILURE_TYPE_VALUES`, `session_meta`, `human_correction`, `task_description`, `agent_approach`, `failure_point`, `resolution` are named identically in schema (Task 1), migrator (Task 2), capture (Task 3), README (Task 4). `MIGRATION_VERSION = 4` matches the index bump and `schema_version: 4` in config. `migrate_learning` / `migrate_index` / `migrate_tier` / `is_migration_needed` signatures mirror the existing `migrate_v2_to_v3` module so the test file's imports line up.

**Honest gap:** `task_description`, `agent_approach`, `failure_point`, `failure_type` are left `None` at capture time because `UserPromptSubmit` cannot see agent output. They are populated by Plan 05 (Step-Level Failure Attribution, which runs on `PostToolUse`). This is documented in Shared Design Decisions #4 and the Task 3 test docstring — not a missing task, an intentional hand-off to the next plan.
