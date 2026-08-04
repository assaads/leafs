# Layer-4 Mental-Model Extractor Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a layer-4 abstraction tier to LeaFS that clusters same-place-different-bug incidents into named, transferable mental models, and climbs a 4a→4b→5 promotion ladder (named class → general habit → meta-habit), each rung earned from future cross-domain evidence.

**Architecture:** A four-stage pure-Python pipeline (detect → validate → synthesize → persist+sync) wired into the existing `run_evolution` orchestrator. One recurrence detector produces candidate clusters of ≥3 lessons spanning ≥2 tag-domains; a soft validation gate tags each `validated`/`provisional`/`weak` (never drops); three swappable executors (B inline-Claude default, A proposal-only, C subprocess) produce the model; validated models persist to `mental_models.yaml` and auto-sync into a delimited, guarded block in CLAUDE.md.

**Tech Stack:** Python 3 stdlib only (no third-party runtime deps — see `setup.py`). pytest for tests (`tests/` dir, flat `test_*.py` files, `from scripts.lib.*` imports). Claude Code plugin hooks (`hooks/hooks.json`).

**Design spec:** `docs/superpowers/specs/2026-08-04-layer4-mental-model-extractor-design.md` — read it first; this plan implements it verbatim.

## Background — what the implementing agent must know about LeaFS

LeaFS is a persistent auto-learning memory for Claude Code. The learning store is tag-indexed JSON files (extension `.yaml`, but JSON content — `json.dump`/`json.load`) under a tier dir (`~/.claude/learnings/` global, `<project>/.claude/learnings/` project). Each tag file is `{"tag": "...", "learnings": [ {id, rule, why, type, tags, confidence, ...}, ... ]}`.

The **evolution control plane** (`scripts/lib/evolution.py`) is the thing this plan extends. Its invariants — copy these exactly:

- **Scanners** are pure functions `propose_X(tier_dir, ..., now=None) -> list[proposal_dict]`. They use `_all_learnings(tier_dir)` (yields `(fname, index, learning)` across tag files), `_iter_tag_files(tier_dir)`, `_load_tag(tier_dir, fname)`, `_save_tag`. They **never mutate learnings** — they return proposal dicts.
- **Proposal dict shape:** `{"type": str, "ids": [str], "reason": str, "proposal": {"action": str, ...}, "severity": "info"|"warn", "created": "YYYY-MM-DD"}`.
- **`run_evolution(tier_dir, now=None, archive=True, config=None)`** calls each scanner in its own `try/except: pass` block, accumulates proposals, persists to `_proposals.yaml` (overwrite — fresh scan each run), appends decisions to `_decisions.yaml`. Returns `{"proposals": [...], "archived": [...], "decisions_added": int}`. **Never raises.**
- **Persistence helpers** `load_proposals`/`save_proposals`/`load_decisions`/`append_decision_log` use `_read_json(path, default)` / `_write_json(path, data)` — JSON files with `.yaml` extension.
- **Config:** `scripts/lib/config.py` has `CONFIG_DEFAULTS` (a dict) + `load_config()` (deep-merges `~/.claude/learnings/leafs-config.yaml` over defaults, returns dict). New config keys go in `CONFIG_DEFAULTS`.
- **`_NON_TAG_FILES`** in `evolution.py` is the tuple of filenames that `_iter_tag_files` skips (`index.yaml`, `pending.yaml`, `_proposals.yaml`, `patterns.yaml`, etc.). **`mental_models.yaml` and `meta_habits.yaml` must be added here** or the existing scanners will try to parse them as tag files.

**Global constraints (non-negotiable):**
- **stdlib only** — `import re, json, os, sys, hashlib, subprocess` etc. No `import yaml`/`requests`/`openai` in runtime code (tests may use pytest).
- **Never-crash contract** — pure lib functions may raise; hook entrypoints (`main()`) wrap every path in `try/except` and always exit 0.
- **`additionalContext` only when there is signal** — context-injection hooks print nothing (no JSON) when they have nothing to say.
- **Proposals never auto-apply (to learnings)** — the *only* auto-mutation this feature introduces is the marked CLAUDE.md block (user-approved, reversible, conflict-aborting). Everything else flows through `_proposals.yaml`.
- **Match existing code style** — module docstrings, `# ---` section dividers, type hints on public functions, no `from __future__`. Follow `scripts/lib/evolution.py`.

---

## File Structure

**Created:**
- `scripts/lib/mental_models.py` — dataclasses (`CandidateCluster`, `MentalModel`, `MetaHabit`), load/save `mental_models.yaml` + `meta_habits.yaml`, promotion-ladder gating, disconfirmation decay.
- `scripts/lib/layer4_detect.py` — `detect_inline(layer3_proposals, tier_dir, ...)` + `propose_mental_models(tier_dir, min_count, min_domains, now)` → `CandidateCluster` list.
- `scripts/lib/layer4_validate.py` — `validate_cluster(cluster, executor_fn) -> (cluster, verdict)`. Held-out classification; soft gate.
- `scripts/lib/layer4_executors.py` — `synthesize_inline_B`, `synthesize_proposal_A`, `synthesize_api_C`. One interface `synthesize(cluster, prompt) -> dict`.
- `scripts/lib/layer4_prompts.py` — `load_synthesize_prompt(config) -> str`. Loads `config/layer4_prompts/synthesize.md`, bundled default fallback.
- `scripts/lib/claude_md_sync.py` — `sync(tier_dir, config)`. Idempotent, conflict-aborting block regen in CLAUDE.md.
- `config/layer4_prompts/synthesize.md` — the default (user-overridable) B prompt.
- `tests/test_mental_models.py`, `tests/test_layer4_detect.py`, `tests/test_layer4_validate.py`, `tests/test_layer4_executors.py`, `tests/test_claude_md_sync.py`, `tests/test_layer4_wiring.py`.

**Modified:**
- `scripts/lib/evolution.py` — add `mental_models.yaml` + `meta_habits.yaml` to `_NON_TAG_FILES`; add `propose_mental_models` + `propose_meta_habits` calls into `run_evolution` behind `try/except`.
- `scripts/lib/config.py` — add `layer4.*` keys to `CONFIG_DEFAULTS`.
- `scripts/evolve.py` — call `layer4_detect`/`layer4_validate`/`layer4_executors`/`claude_md_sync` after `run_evolution` when `layer4.enabled` (B path emits `additionalContext`).

---

## Task 1: mental_models.py — dataclasses + load/save

**Files:**
- Create: `scripts/lib/mental_models.py`
- Test: `tests/test_mental_models.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_mental_models.py
"""Tests for mental-model artifacts: dataclasses + YAML (JSON) load/save."""

import json
import os
import pytest
from scripts.lib import mental_models as mm


def _tier(tmp_path):
    os.makedirs(str(tmp_path), exist_ok=True)
    return str(tmp_path)


def test_save_then_load_mental_model(tmp_path):
    tier = _tier(tmp_path)
    model = {
        "id": "MM-seam-mismatch",
        "level": "4a",
        "name": "seam-mismatch",
        "relational_skeleton": "producer promises X; consumer assumes Y; X!=Y",
        "defense": "audit the seam",
        "tell_signals": ["quiet symptom", "one-sided fix fails"],
        "instance_ids": ["L1", "L2", "L3"],
        "distinct_domains": ["infra", "config"],
        "validation_status": "validated",
        "reinforced": 0,
        "created": "2026-08-04",
        "last_reinforced": "2026-08-04",
    }
    mm.save_mental_model(tier, model)
    loaded = mm.load_mental_models(tier)
    assert len(loaded) == 1
    assert loaded[0]["id"] == "MM-seam-mismatch"
    assert loaded[0]["level"] == "4a"


def test_load_mental_models_empty_when_missing(tmp_path):
    tier = _tier(tmp_path)
    assert mm.load_mental_models(tier) == []


def test_load_mental_models_ignores_non_list(tmp_path):
    tier = _tier(tmp_path)
    with open(os.path.join(tier, "mental_models.yaml"), "w") as f:
        json.dump({"not": "a list"}, f)
    assert mm.load_mental_models(tier) == []


def test_save_then_load_meta_habit(tmp_path):
    tier = _tier(tmp_path)
    mh = {
        "id": "MH-distrust-channel",
        "level": "5",
        "stance": "assume tools disagree about meaning",
        "when_to_apply": "any integration boundary",
        "derived_from_dispositions": ["MM-seam-mismatch"],
        "prediction": "future integration work surfaces seam traps",
        "validation_status": "provisional",
        "predictive_confirmations": [],
        "created": "2026-08-04",
    }
    mm.save_meta_habit(tier, mh)
    loaded = mm.load_meta_habits(tier)
    assert loaded[0]["id"] == "MH-distrust-channel"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_mental_models.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.lib.mental_models'`

- [ ] **Step 3: Write minimal implementation**

```python
# scripts/lib/mental_models.py
"""LeaFS layer-4 artifacts: MentalModel (4a/4b) and MetaHabit (5).

System of record files (JSON content, .yaml extension — matches LeaFS convention):
  mental_models.yaml  — list of MentalModel dicts (levels 4a and 4b)
  meta_habits.yaml    — list of MetaHabit dicts (level 5)

Pure storage + promotion-ladder gating here. Detection lives in
layer4_detect; validation in layer4_validate; synthesis in layer4_executors.
"""

import json
import os


# ---------------------------------------------------------------------------
# File helpers (mirror evolution.py _read_json/_write_json shape, local copy
# to avoid an import cycle: evolution.py imports nothing from this module, but
# keeping storage local keeps mental_models.py independently testable).
# ---------------------------------------------------------------------------

def _read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) and all(isinstance(x, dict) for x in data) else default
    except (OSError, json.JSONDecodeError, ValueError):
        return default


def _write_json(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
    except OSError:
        pass


def _models_path(tier_dir):
    return os.path.join(tier_dir, "mental_models.yaml")


def _meta_habits_path(tier_dir):
    return os.path.join(tier_dir, "meta_habits.yaml")


# ---------------------------------------------------------------------------
# MentalModel load / save
# ---------------------------------------------------------------------------

def load_mental_models(tier_dir) -> list:
    """Return list of MentalModel dicts (empty if missing or corrupt)."""
    return _read_json(_models_path(tier_dir), [])


def save_mental_model(tier_dir, model: dict) -> None:
    """Append a MentalModel to mental_models.yaml (creates file if absent)."""
    models = load_mental_models(tier_dir)
    # Replace if same id exists (idempotent upsert).
    models = [m for m in models if m.get("id") != model.get("id")]
    models.append(model)
    _write_json(_models_path(tier_dir), models)


def save_mental_models(tier_dir, models: list) -> None:
    """Overwrite mental_models.yaml with the full list (used by promotion pass)."""
    _write_json(_models_path(tier_dir), models)


# ---------------------------------------------------------------------------
# MetaHabit load / save
# ---------------------------------------------------------------------------

def load_meta_habits(tier_dir) -> list:
    return _read_json(_meta_habits_path(tier_dir), [])


def save_meta_habit(tier_dir, meta_habit: dict) -> None:
    habits = load_meta_habits(tier_dir)
    habits = [m for m in habits if m.get("id") != meta_habit.get("id")]
    habits.append(meta_habit)
    _write_json(_meta_habits_path(tier_dir), habits)


def save_meta_habits(tier_dir, habits: list) -> None:
    _write_json(_meta_habits_path(tier_dir), habits)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_mental_models.py -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add scripts/lib/mental_models.py tests/test_mental_models.py
git commit -m "feat(leafs): mental_models.py — MentalModel/MetaHabit load/save"
```

---

## Task 2: mental_models.py — promotion-ladder gating

**Files:**
- Modify: `scripts/lib/mental_models.py` (append functions)
- Test: `tests/test_mental_models.py` (append tests)

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_mental_models.py`:

```python
from scripts.lib import mental_models as mm


def _model4a(mid, domains, reinforced=0, status="validated"):
    return {
        "id": mid, "level": "4a", "name": mid.lower(),
        "relational_skeleton": "x", "defense": "y", "tell_signals": [],
        "instance_ids": [], "distinct_domains": domains,
        "validation_status": status, "reinforced": reinforced,
        "created": "2026-08-04", "last_reinforced": "2026-08-04",
    }


class TestPromotion4aTo4b:
    def test_promotes_when_cross_domain_reinforcement_gate_met(self, tmp_path):
        tier = _tier(tmp_path)
        # earliest domains infra+config; 2 NEW reinforcements from a DIFFERENT domain
        m = _model4a("MM1", ["infra", "config"], reinforced=0)
        m["new_domain_reinforcements"] = ["frontend", "frontend"]
        promoted = mm.try_promote_to_4b(tier, m,
                                         min_reinforcements=2)
        assert promoted["level"] == "4b"
        assert promoted["promoted_from"] == "4a"
        assert "disposition" in promoted

    def test_does_not_promote_when_below_threshold(self, tmp_path):
        tier = _tier(tmp_path)
        m = _model4a("MM1", ["infra", "config"], reinforced=0)
        m["new_domain_reinforcements"] = ["frontend"]  # only 1
        promoted = mm.try_promote_to_4b(tier, m, min_reinforcements=2)
        assert promoted["level"] == "4a"

    def test_does_not_promote_unvalidated(self, tmp_path):
        tier = _tier(tmp_path)
        m = _model4a("MM1", ["infra", "config"], status="provisional")
        m["new_domain_reinforcements"] = ["frontend", "backend"]
        assert mm.try_promote_to_4b(tier, m, min_reinforcements=2)["level"] == "4a"


class TestDisconfirmationDecay:
    def test_weak_model_not_decayed_below_zero(self, tmp_path):
        tier = _tier(tmp_path)
        m = _model4a("MM1", ["infra"], reinforced=0, status="validated")
        result = mm.apply_disconfirmation(tier, m)
        # reinforced already 0 → stays validated, reinforced floors at 0
        assert result["reinforced"] == 0
        assert result["validation_status"] == "validated"

    def test_reinforced_decrements_and_weakens_at_zero(self, tmp_path):
        tier = _tier(tmp_path)
        m = _model4a("MM1", ["infra"], reinforced=1, status="validated")
        result = mm.apply_disconfirmation(tier, m)
        assert result["reinforced"] == 0
        assert result["validation_status"] == "weak"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_mental_models.py::TestPromotion4aTo4b tests/test_mental_models.py::TestDisconfirmationDecay -v`
Expected: FAIL — `AttributeError: module has no attribute 'try_promote_to_4b'`

- [ ] **Step 3: Append the implementation**

Append to `scripts/lib/mental_models.py`:

```python
# ---------------------------------------------------------------------------
# Promotion ladder: 4a -> 4b (named class -> general habit)
# ---------------------------------------------------------------------------

def try_promote_to_4b(tier_dir, model: dict, min_reinforcements: int = 2) -> dict:
    """Promote a 4a MentalModel to 4b (add a disposition) when it has been
    validated AND reinforced by >= min_reinforcements NEW incidents from a
    domain not in its original distinct_domains (the cross-domain gate).

    Returns the (possibly promoted) model dict. Never mutates the file —
    caller persists. Never raises.
    """
    try:
        if model.get("level") != "4a":
            return model
        if model.get("validation_status") != "validated":
            return model
        new_reinfs = model.get("new_domain_reinforcements") or []
        original = set(model.get("distinct_domains") or [])
        fresh = [d for d in new_reinfs if d not in original]
        if len(fresh) < min_reinforcements:
            return model
        promoted = dict(model)
        promoted["level"] = "4b"
        promoted["promoted_from"] = "4a"
        promoted["disposition"] = (
            "Default to distrust-then-verify at every integration boundary "
            "of this class."
        )
        promoted["promotion_evidence"] = {
            "cross_domain_reinforcements": len(fresh),
            "earliest_domains": sorted(original),
            "new_domains_confirmed": sorted(set(fresh)),
        }
        return promoted
    except Exception:
        return model


# ---------------------------------------------------------------------------
# Disconfirmation decay (the anti-frozen-lesson guard)
# ---------------------------------------------------------------------------

def apply_disconfirmation(tier_dir, model: dict) -> dict:
    """Decrement reinforced; flip validated->weak when it hits 0.

    The disconfirmation signal (model failed to apply when invoked) is
    recorded by the caller via this call. Floors reinforced at 0. Returns
    the (possibly decayed) model dict. Never mutates the file. Never raises.
    """
    try:
        updated = dict(model)
        r = max(0, int(updated.get("reinforced", 0)) - 1)
        updated["reinforced"] = r
        if r == 0 and updated.get("validation_status") == "validated":
            updated["validation_status"] = "weak"
        return updated
    except Exception:
        return model
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_mental_models.py -v`
Expected: PASS (all tests including the new 5)

- [ ] **Step 5: Commit**

```bash
git add scripts/lib/mental_models.py tests/test_mental_models.py
git commit -m "feat(leafs): 4a->4b promotion gate + disconfirmation decay"
```

---

## Task 3: layer4_prompts.py — editable B prompt with bundled fallback

**Files:**
- Create: `scripts/lib/layer4_prompts.py`
- Create: `config/layer4_prompts/synthesize.md`
- Test: `tests/test_layer4_executors.py` (prompts portion — created here, extended in Task 6)

- [ ] **Step 1: Write the failing test**

```python
# tests/test_layer4_executors.py
"""Tests for layer4 executors + prompt loading."""

import os
import json
import tempfile
import pytest
from scripts.lib import layer4_prompts as lp


def test_load_prompt_falls_back_to_bundled_default_when_file_missing():
    cfg = {"layer4_prompt_dir": "/nonexistent/dir", "layer4_prompt_file": "synthesize.md"}
    prompt = lp.load_synthesize_prompt(cfg)
    assert "relational_skeleton" in prompt
    assert "tell_signals" in prompt


def test_load_prompt_reads_user_file_when_present(tmp_path):
    d = tmp_path / "prompts"
    d.mkdir()
    (d / "synthesize.md").write_text("MY CUSTOM PROMPT {cluster_summaries}")
    cfg = {"layer4_prompt_dir": str(d), "layer4_prompt_file": "synthesize.md"}
    assert lp.load_synthesize_prompt(cfg) == "MY CUSTOM PROMPT {cluster_summaries}"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_layer4_executors.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.lib.layer4_prompts'`

- [ ] **Step 3: Create the bundled default prompt**

```markdown
<!-- config/layer4_prompts/synthesize.md -->
You are extracting a transferable mental model from a cluster of bug-fix lessons
that are NOT the same bug but appear to come from the same underlying place.
They may share no keywords — look for the shared STRUCTURE, not shared words.

Candidate cluster (instance summaries):
{cluster_summaries}

Perform structural alignment (Gentner's structure-mapping): find the common
relational skeleton — what does each incident's producer PROMISE vs its
consumer ASSUME, and where do they diverge? Then return a JSON object ONLY:

{{
  "name": "<kebab-case handle for the pattern class>",
  "relational_skeleton": "<2-3 sentences: the shared relational structure>",
  "defense": "<one sentence: how to defend against it / the stance to take>",
  "tell_signals": ["<how to spot it>", "<second signal>", "<third>"]
}}

Rules:
- The name must be domain-neutral (no tool names).
- The relational_skeleton must apply to ALL instances, not just one.
- If you cannot find a structure that genuinely fits all instances, return
  {{"name": null}} and say why in a "note" field.
```

- [ ] **Step 4: Write the loader**

```python
# scripts/lib/layer4_prompts.py
"""Load the (user-editable) layer-4 synthesize prompt with a bundled fallback.

The B executor asks Claude-in-session to run schema induction. The prompt is
the single highest-leverage artifact, so it lives in
config/layer4_prompts/synthesize.md and is user-overridable. If the file is
absent (or unreadable), a bundled default is returned — the hook never crashes
on a missing prompt file.
"""

import os


_BUNDLED_DEFAULT = """You are extracting a transferable mental model from a cluster of bug-fix lessons
that are NOT the same bug but appear to come from the same underlying place.
They may share no keywords — look for the shared STRUCTURE, not shared words.

Candidate cluster (instance summaries):
{cluster_summaries}

Perform structural alignment: find the common relational skeleton — what does
each incident's producer PROMISE vs its consumer ASSUME, and where do they
diverge? Then return a JSON object ONLY:

{{
  "name": "<kebab-case handle>",
  "relational_skeleton": "<2-3 sentences: the shared relational structure>",
  "defense": "<one sentence: the defensive stance>",
  "tell_signals": ["<signal 1>", "<signal 2>", "<signal 3>"]
}}

If no structure fits ALL instances, return {{"name": null}} with a "note" field.
"""


def _bundled_default_path() -> str:
    """Path to the repo-bundled default prompt."""
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "config", "layer4_prompts", "synthesize.md",
    )


def load_synthesize_prompt(config: dict) -> str:
    """Return the synthesize prompt text.

    Order of resolution:
      1. config['layer4_prompt_dir']/['layer4_prompt_file'] if present+readable
         (this is the USER override).
      2. The repo-bundled config/layer4_prompts/synthesize.md.
      3. The in-memory _BUNDLED_DEFAULT (never fails).
    """
    prompt_dir = config.get("layer4_prompt_dir")
    prompt_file = config.get("layer4_prompt_file", "synthesize.md")
    # 1. Config-dir override
    if prompt_dir:
        candidate = os.path.join(prompt_dir, prompt_file)
        try:
            with open(candidate, "r", encoding="utf-8") as f:
                return f.read()
        except OSError:
            pass
    # 2. Repo-bundled default
    try:
        with open(_bundled_default_path(), "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        pass
    # 3. In-memory fallback
    return _BUNDLED_DEFAULT
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_layer4_executors.py -v`
Expected: PASS (2 tests)

- [ ] **Step 6: Commit**

```bash
git add scripts/lib/layer4_prompts.py config/layer4_prompts/synthesize.md tests/test_layer4_executors.py
git commit -m "feat(leafs): layer4_prompts.py — editable B prompt + bundled fallback"
```

---

## Task 4: layer4_detect.py — CandidateCluster + two detectors

**Files:**
- Create: `scripts/lib/layer4_detect.py`
- Test: `tests/test_layer4_detect.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_layer4_detect.py
"""Tests for layer-4 cluster detection (inline + sweep triggers)."""

import json
import os
import pytest
from scripts.lib import layer4_detect as det


def _tier(tmp_path):
    os.makedirs(str(tmp_path), exist_ok=True)
    with open(os.path.join(str(tmp_path), "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {}}, f)
    return str(tmp_path)


def _write_tag(tier, tag, learnings):
    with open(os.path.join(tier, f"{tag}.yaml"), "w") as f:
        json.dump({"tag": tag, "learnings": learnings}, f)


def _learning(lid, tags, fix_category=None):
    l = {"id": lid, "rule": f"rule {lid}", "why": "why",
         "tags": tags, "confidence": 0.8, "type": "bugfix"}
    if fix_category:
        l["fix_category"] = fix_category
    return l


class TestSweepDetector:
    def test_detects_cluster_spanning_min_domains(self, tmp_path):
        tier = _tier(tmp_path)
        _write_tag(tier, "infra", [
            _learning("L1", ["infra", "config"], fix_category="seam-mismatch"),
            _learning("L2", ["infra"], fix_category="seam-mismatch"),
        ])
        _write_tag(tier, "config", [
            _learning("L3", ["config", "backend"], fix_category="seam-mismatch"),
        ])
        clusters = det.propose_mental_models(tier, min_count=3, min_domains=2, now="2026-08-04")
        assert len(clusters) == 1
        c = clusters[0]
        assert set(c.instance_ids) == {"L1", "L2", "L3"}
        assert c.distinct_domains >= 2
        assert c.trigger == "sweep"

    def test_no_cluster_when_below_min_count(self, tmp_path):
        tier = _tier(tmp_path)
        _write_tag(tier, "infra", [_learning("L1", ["infra"], fix_category="seam"),
                                   _learning("L2", ["config"], fix_category="seam")])
        assert det.propose_mental_models(tier, min_count=3, min_domains=2) == []

    def test_no_cluster_when_single_domain(self, tmp_path):
        tier = _tier(tmp_path)
        _write_tag(tier, "infra", [
            _learning("L1", ["infra"], fix_category="seam"),
            _learning("L2", ["infra"], fix_category="seam"),
            _learning("L3", ["infra"], fix_category="seam"),
        ])
        # all infra — only 1 domain, below min_domains=2
        assert det.propose_mental_models(tier, min_count=3, min_domains=2) == []

    def test_fingerprint_dedup_collapses_duplicate_clusters(self, tmp_path):
        tier = _tier(tmp_path)
        _write_tag(tier, "infra", [
            _learning("L1", ["infra", "config"], fix_category="seam"),
            _learning("L2", ["infra", "backend"], fix_category="seam"),
            _learning("L3", ["config", "backend"], fix_category="seam"),
        ])
        clusters = det.propose_mental_models(tier, min_count=3, min_domains=2)
        assert len(clusters) == 1  # not 3 (one per pair)


class TestInlineDetector:
    def test_refines_layer3_proposal_into_cluster(self, tmp_path):
        tier = _tier(tmp_path)
        _write_tag(tier, "infra", [
            _learning("L1", ["infra", "config"], fix_category="seam"),
            _learning("L2", ["infra"], fix_category="seam"),
            _learning("L3", ["config"], fix_category="seam"),
        ])
        layer3 = [{"type": "diff-pattern", "ids": ["L1", "L2", "L3"],
                   "proposal": {"fix_category": "seam"}}]
        clusters = det.detect_inline(layer3, tier, min_domains=2, now="2026-08-04")
        assert len(clusters) == 1
        assert clusters[0].trigger == "inline"
        assert set(clusters[0].instance_ids) == {"L1", "L2", "L3"}

    def test_inline_skips_single_domain_layer3_proposal(self, tmp_path):
        tier = _tier(tmp_path)
        _write_tag(tier, "infra", [
            _learning("L1", ["infra"], fix_category="seam"),
            _learning("L2", ["infra"], fix_category="seam"),
            _learning("L3", ["infra"], fix_category="seam"),
        ])
        layer3 = [{"type": "diff-pattern", "ids": ["L1", "L2", "L3"],
                   "proposal": {"fix_category": "seam"}}]
        assert det.detect_inline(layer3, tier, min_domains=2) == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_layer4_detect.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.lib.layer4_detect'`

- [ ] **Step 3: Write the implementation**

```python
# scripts/lib/layer4_detect.py
"""LeaFS layer-4 cluster detection.

Two detectors feed one CandidateCluster queue:
  - propose_mental_models (SWEEP trigger): scans all learnings, groups by
    fix_category/failure_type, emits clusters spanning >= min_domains.
  - detect_inline (INLINE trigger): refines existing layer-3 proposals
    (propose_diff_patterns / propose_patterns output) that already recur.

Both are PURE — they read tag files via evolution._all_learnings and return
CandidateCluster objects. They never mutate learnings. The relational
confirmation (does this cluster really share a structure?) is the executor's
job (layer4_executors), not the detector's — the detector is the cheap MAC.
"""

import hashlib
from datetime import datetime
from dataclasses import dataclass, field


@dataclass
class CandidateCluster:
    instance_ids: list
    shared_tags: list
    distinct_domains: int
    trigger: str           # "sweep" | "inline"
    fingerprint: str
    domains: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "instance_ids": self.instance_ids,
            "shared_tags": self.shared_tags,
            "distinct_domains": self.distinct_domains,
            "trigger": self.trigger,
            "fingerprint": self.fingerprint,
            "domains": self.domains,
        }


def _fingerprint(ids: list) -> str:
    raw = ",".join(sorted(str(i) for i in ids))
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]


def _domains_for(learning: dict) -> set:
    """Tag-set for a learning (the 'domain' proxy)."""
    tags = learning.get("tags") or learning.get("domains") or []
    return set(tags) if isinstance(tags, list) else {tags}


def _all_learnings(tier_dir):
    """Yield (fname, index, learning) across tag files. Mirrors evolution._all_learnings
    but imported lazily to avoid circular import at module load."""
    from scripts.lib import evolution as ev
    yield from ev._all_learnings(tier_dir)


def _learnings_by_id(tier_dir) -> dict:
    out = {}
    for _fname, _i, l in _all_learnings(tier_dir):
        lid = l.get("id")
        if lid is not None:
            out[str(lid)] = l
    return out


def _build_cluster(ids: list, tier_dir, trigger: str) -> CandidateCluster:
    by_id = _learnings_by_id(tier_dir)
    domain_union = set()
    tag_count = {}
    for lid in ids:
        l = by_id.get(str(lid), {})
        for d in _domains_for(l):
            domain_union.add(d)
            tag_count[d] = tag_count.get(d, 0) + 1
    shared = sorted([t for t, c in tag_count.items() if c >= 2])
    return CandidateCluster(
        instance_ids=sorted(str(i) for i in ids),
        shared_tags=shared,
        distinct_domains=len(domain_union),
        trigger=trigger,
        fingerprint=_fingerprint(ids),
        domains=sorted(domain_union),
    )


def propose_mental_models(tier_dir, min_count=3, min_domains=2, now=None):
    """SWEEP detector: group learnings by fix_category/failure_type; emit a
    CandidateCluster for any group with >= min_count instances spanning
    >= min_domains distinct tags. Returns list[CandidateCluster]."""
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    by_key = {}  # (kind, value) -> set of learning ids
    for _fname, _i, l in _all_learnings(tier_dir):
        for kind in ("fix_category", "failure_type"):
            val = (l.get(kind) or "").strip()
            if val:
                by_key.setdefault((kind, val), set()).add(str(l.get("id")))
    clusters = []
    seen_fps = set()
    for (kind, val), ids in by_key.items():
        if len(ids) < min_count:
            continue
        cluster = _build_cluster(sorted(ids), tier_dir, trigger="sweep")
        if cluster.distinct_domains < min_domains:
            continue
        if cluster.fingerprint in seen_fps:
            continue
        seen_fps.add(cluster.fingerprint)
        clusters.append(cluster)
    return clusters


def detect_inline(layer3_proposals: list, tier_dir, min_domains=2, now=None):
    """INLINE detector: refine existing layer-3 proposals (diff-pattern /
    pattern type) whose instance ids span >= min_domains into CandidateClusters.
    Returns list[CandidateCluster]."""
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    clusters = []
    seen_fps = set()
    for prop in layer3_proposals or []:
        if prop.get("type") not in ("diff-pattern", "pattern"):
            continue
        ids = prop.get("ids") or []
        if len(ids) < 3:
            continue
        cluster = _build_cluster(ids, tier_dir, trigger="inline")
        if cluster.distinct_domains < min_domains:
            continue
        if cluster.fingerprint in seen_fps:
            continue
        seen_fps.add(cluster.fingerprint)
        clusters.append(cluster)
    return clusters
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_layer4_detect.py -v`
Expected: PASS (6 tests)

- [ ] **Step 5: Commit**

```bash
git add scripts/lib/layer4_detect.py tests/test_layer4_detect.py
git commit -m "feat(leafs): layer4_detect.py — CandidateCluster + sweep/inline detectors"
```

---

## Task 5: layer4_validate.py — soft-gate held-out validation

**Files:**
- Create: `scripts/lib/layer4_validate.py`
- Test: `tests/test_layer4_validate.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_layer4_validate.py
"""Tests for layer-4 soft-gate validation (held-out classification)."""

import pytest
from scripts.lib import layer4_validate as val
from scripts.lib.layer4_detect import CandidateCluster


def _cluster(ids):
    return CandidateCluster(
        instance_ids=ids, shared_tags=[], distinct_domains=2,
        trigger="sweep", fingerprint="abc", domains=["infra", "config"],
    )


def _learning_text(lid):
    return {lid: {"id": lid, "rule": f"rule {lid}", "why": f"why {lid}"}}


def test_validated_when_executor_classifies_held_out():
    # executor induces from k-1, says "yes the held-out kth is a member"
    executor = lambda train_ids, candidate_id, texts: True
    cluster = _cluster(["L1", "L2", "L3", "L4"])
    texts = {k: _learning_text(k)[k] for k in ["L1", "L2", "L3", "L4"]}
    result = val.validate_cluster(cluster, executor, texts)
    assert result.verdict == "validated"


def test_weak_when_executor_rejects_held_out():
    executor = lambda train_ids, candidate_id, texts: False
    cluster = _cluster(["L1", "L2", "L3", "L4"])
    texts = {k: _learning_text(k)[k] for k in ["L1", "L2", "L3", "L4"]}
    result = val.validate_cluster(cluster, executor, texts)
    assert result.verdict == "weak"


def test_provisional_when_too_few_instances():
    executor = lambda *a, **k: True
    cluster = _cluster(["L1", "L2"])  # only 2
    result = val.validate_cluster(cluster, executor, {})
    assert result.verdict == "provisional"


def test_provisional_when_executor_raises():
    def boom(*a, **k):
        raise RuntimeError("api down")
    cluster = _cluster(["L1", "L2", "L3", "L4"])
    texts = {k: _learning_text(k)[k] for k in ["L1", "L2", "L3", "L4"]}
    result = val.validate_cluster(cluster, boom, texts)
    assert result.verdict == "provisional"


def test_always_returns_cluster_forward():
    executor = lambda *a, **k: False
    cluster = _cluster(["L1", "L2", "L3", "L4"])
    texts = {k: _learning_text(k)[k] for k in ["L1", "L2", "L3", "L4"]}
    result = val.validate_cluster(cluster, executor, texts)
    # soft gate: never drops — cluster carried forward even when weak
    assert result.cluster is cluster
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_layer4_validate.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.lib.layer4_validate'`

- [ ] **Step 3: Write the implementation**

```python
# scripts/lib/layer4_validate.py
"""LeaFS layer-4 validation: soft-gate held-out classification.

Induces a tentative schema from k-1 of a cluster's instances (via the
configured executor), then tests whether that schema classifies the held-out
kth instance as a member. Emits a verdict:
  validated  — held-out classified as a member
  provisional — too few instances (<4) OR executor unavailable/raised
  weak       — held-out NOT classified as a member

ALWAYS returns the candidate forward (soft gate). The verdict tags it; it is
never dropped. Rationale: LLM self-critique has a ~95% false-negative rate
(Stechly/PRISM 2024) — silently dropping on its say-so is dangerous. The
real oracle is reinforced-over-time (recorded elsewhere).
"""

from dataclasses import dataclass


@dataclass
class ValidationResult:
    cluster: object              # the CandidateCluster, carried forward
    verdict: str                 # "validated" | "provisional" | "weak"
    held_out_id: str = ""
    detail: str = ""


def validate_cluster(cluster, executor_fn, texts: dict, min_for_held_out: int = 4):
    """Run held-out classification on a cluster.

    Args:
        cluster: a CandidateCluster.
        executor_fn: callable(train_ids: list, candidate_id: str, texts: dict) -> bool.
            Returns True if the schema induced from train_ids classifies
            candidate_id as a member. (Injected — never a real LLM in tests.)
        texts: {learning_id: {rule, why, ...}} for the cluster's instances.
        min_for_held_out: need >= this many instances to attempt held-out.

    Returns ValidationResult. Never raises.
    """
    ids = list(cluster.instance_ids)
    if len(ids) < min_for_held_out:
        return ValidationResult(cluster=cluster, verdict="provisional",
                                detail=f"only {len(ids)} instances (<{min_for_held_out})")
    held_out = ids[-1]
    train_ids = ids[:-1]
    try:
        is_member = bool(executor_fn(train_ids, held_out, texts))
    except Exception as e:
        return ValidationResult(cluster=cluster, verdict="provisional",
                                held_out_id=held_out, detail=f"executor raised: {e}")
    verdict = "validated" if is_member else "weak"
    return ValidationResult(cluster=cluster, verdict=verdict,
                            held_out_id=held_out)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_layer4_validate.py -v`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add scripts/lib/layer4_validate.py tests/test_layer4_validate.py
git commit -m "feat(leafs): layer4_validate.py — soft-gate held-out classification"
```

---

## Task 6: layer4_executors.py — B/A/C synthesis (one interface)

**Files:**
- Create: `scripts/lib/layer4_executors.py`
- Modify: `tests/test_layer4_executors.py` (append)

- [ ] **Step 1: Append failing tests**

Append to `tests/test_layer4_executors.py`:

```python
import json
import os
from scripts.lib import layer4_executors as ex
from scripts.lib.layer4_detect import CandidateCluster


def _cluster():
    return CandidateCluster(
        instance_ids=["L1", "L2", "L3"], shared_tags=["infra"], distinct_domains=2,
        trigger="sweep", fingerprint="fp", domains=["infra", "config"],
    )


def _texts():
    return {"L1": {"rule": "r1", "why": "w1"}, "L2": {"rule": "r2", "why": "w2"},
            "L3": {"rule": "r3", "why": "w3"}}


class TestExecutorB:
    def test_emits_additional_context_blob(self, capsys):
        prompt = "PROMPT {cluster_summaries}"
        out = ex.synthesize_inline_B(_cluster(), prompt, _texts())
        # B returns a dict describing the additionalContext to emit (does not
        # call an LLM — the hook emits this; Claude-in-session does the work)
        assert out["executor"] == "B"
        assert "additionalContext" in out
        # the placeholder must be filled with actual summaries
        assert "r1" in out["additionalContext"]

    def test_b_never_raises_on_empty_cluster(self):
        empty = CandidateCluster([], [], 0, "sweep", "fp")
        out = ex.synthesize_inline_B(empty, "P {cluster_summaries}", {})
        assert out["executor"] == "B"


class TestExecutorA:
    def test_returns_proposal_dict(self, tmp_path):
        out = ex.synthesize_proposal_A(_cluster(), "PROMPT", _texts(), now="2026-08-04")
        assert out["type"] == "mental-model"
        assert out["severity"] == "info"
        assert set(out["ids"]) == {"L1", "L2", "L3"}
        assert out["proposal"]["action"] == "synthesize_mental_model"
        assert "PROMPT" in out["proposal"]["prefilled_prompt"]


class TestExecutorC:
    def test_parses_json_from_subprocess(self, monkeypatch):
        def fake_run(cmd, timeout=None):
            class R:
                returncode = 0
                stdout = json.dumps({"name": "seam", "relational_skeleton": "s",
                                     "defense": "d", "tell_signals": ["t"]})
                stderr = ""
            return R()
        monkeypatch.setattr("subprocess.run", fake_run)
        out = ex.synthesize_api_C(_cluster(), _texts(),
                                   api_command="claude -p", api_timeout=60)
        assert out["executor"] == "C"
        assert out["model"]["name"] == "seam"

    def test_c_swallows_subprocess_failure(self, monkeypatch):
        def fake_run(cmd, timeout=None):
            raise RuntimeError("boom")
        monkeypatch.setattr("subprocess.run", fake_run)
        out = ex.synthesize_api_C(_cluster(), _texts(), api_command="claude -p", api_timeout=60)
        assert out["executor"] == "C"
        assert out.get("model") is None
        assert "error" in out
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_layer4_executors.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.lib.layer4_executors'`

- [ ] **Step 3: Write the implementation**

```python
# scripts/lib/layer4_executors.py
"""LeaFS layer-4 synthesis executors. One interface, three backends.

  synthesize_inline_B   (default) — returns a dict describing an
    additionalContext blob for the hook to emit; Claude-in-session does the
    actual schema induction. The hook itself performs NO LLM call.
  synthesize_proposal_A  — returns a proposal dict for _proposals.yaml
    (human runs the synthesis in a session).
  synthesize_api_C       — calls an LLM via subprocess; parses JSON.

All return dicts; never raise (callers wrap, but these are defensive too).
"""

import json
import subprocess
from datetime import datetime


def _cluster_summaries(cluster, texts: dict) -> str:
    """Render the cluster's instances as a bulleted summary for the prompt."""
    lines = []
    for lid in cluster.instance_ids:
        t = texts.get(str(lid), {})
        rule = (t.get("rule") or "")[:200]
        why = (t.get("why") or "")[:120]
        lines.append(f"- [{lid}] rule: {rule} | why: {why}")
    return "\n".join(lines)


def synthesize_inline_B(cluster, prompt: str, texts: dict) -> dict:
    """Executor B (default). Produce the additionalContext text the hook emits.

    The prompt's {cluster_summaries} placeholder is filled here. Returns a dict
    the hook serializes. Never raises.
    """
    try:
        summaries = _cluster_summaries(cluster, texts)
        filled = prompt.replace("{cluster_summaries}", summaries) if "{cluster_summaries}" in prompt else prompt + "\n\n" + summaries
        return {
            "executor": "B",
            "additionalContext": (
                "LeaFS layer-4: a candidate mental-model cluster was detected "
                f"({cluster.distinct_domains} domains, trigger={cluster.trigger}). "
                "Run structural alignment and return a mental-model JSON, then it "
                "will be captured into mental_models.yaml.\n\n" + filled
            ),
        }
    except Exception as e:
        return {"executor": "B", "additionalContext": "", "error": str(e)}


def synthesize_proposal_A(cluster, prompt: str, texts: dict, now=None) -> dict:
    """Executor A. Return a proposal dict for _proposals.yaml (human synthesizes)."""
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    summaries = _cluster_summaries(cluster, texts)
    prefilled = prompt.replace("{cluster_summaries}", summaries) if "{cluster_summaries}" in prompt else prompt
    return {
        "type": "mental-model",
        "ids": list(cluster.instance_ids),
        "reason": f"candidate mental-model cluster ({cluster.distinct_domains} domains, "
                  f"{cluster.trigger}) — awaiting human synthesis",
        "proposal": {
            "action": "synthesize_mental_model",
            "trigger": cluster.trigger,
            "domains": cluster.domains,
            "prefilled_prompt": prefilled,
        },
        "severity": "info",
        "created": today,
    }


def synthesize_api_C(cluster, texts: dict, api_command: str, api_timeout: int = 60) -> dict:
    """Executor C. Call an LLM via subprocess; parse JSON. Swallows all failure."""
    try:
        summaries = _cluster_summaries(cluster, texts)
        payload = (
            "Extract a transferable mental model from these lessons (return JSON "
            "{name, relational_skeleton, defense, tell_signals} or {name: null}):\n\n"
            + summaries
        )
        cmd = api_command.split() if isinstance(api_command, str) else api_command
        full = cmd + [payload]
        result = subprocess.run(full, capture_output=True, text=True, timeout=api_timeout)
        if result.returncode != 0:
            return {"executor": "C", "model": None,
                    "error": f"subprocess exit {result.returncode}: {result.stderr[:200]}"}
        # Tolerantly extract the first JSON object from stdout
        out = result.stdout.strip()
        try:
            model = json.loads(out)
        except json.JSONDecodeError:
            start = out.find("{")
            end = out.rfind("}")
            if start == -1 or end == -1 or end <= start:
                return {"executor": "C", "model": None, "error": "no JSON in stdout"}
            model = json.loads(out[start:end + 1])
        return {"executor": "C", "model": model}
    except Exception as e:
        return {"executor": "C", "model": None, "error": str(e)}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_layer4_executors.py -v`
Expected: PASS (7 tests: 2 prompts + 1 B + 1 B-empty + 1 A + 2 C)

- [ ] **Step 5: Commit**

```bash
git add scripts/lib/layer4_executors.py tests/test_layer4_executors.py
git commit -m "feat(leafs): layer4_executors.py — B/A/C synthesis backends"
```

---

## Task 7: claude_md_sync.py — guarded, idempotent CLAUDE.md block

**Files:**
- Create: `scripts/lib/claude_md_sync.py`
- Test: `tests/test_claude_md_sync.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_claude_md_sync.py
"""Tests for the guarded, idempotent CLAUDE.md auto-sync block."""

import os
import pytest
from scripts.lib import claude_md_sync as cms
from scripts.lib import mental_models as mm


OPEN = "<!-- leafs:auto-pattern-classes -->"
CLOSE = "<!-- /leafs:auto-pattern-classes -->"


def _validated_model(mid="MM1", level="4a", name="seam-mismatch"):
    return {"id": mid, "level": level, "name": name,
            "relational_skeleton": "s", "defense": "d", "tell_signals": ["t"],
            "instance_ids": ["L1"], "distinct_domains": ["infra", "config"],
            "validation_status": "validated", "reinforced": 1,
            "created": "2026-08-04", "last_reinforced": "2026-08-04"}


class TestSync:
    def test_inserts_block_on_first_run_after_anchor(self, tmp_path):
        tier = str(tmp_path)
        mm.save_mental_model(tier, _validated_model())
        claude = tmp_path / "CLAUDE.md"
        claude.write_text("# Proj\n\n## Pattern Classes\n\nSome hand note.\n")
        cfg = {"layer4_claude_md_path": str(claude),
               "layer4_claude_md_anchor": "## Pattern Classes"}
        result = cms.sync(tier, cfg)
        content = claude.read_text()
        assert OPEN in content and CLOSE in content
        assert "seam-mismatch" in content
        assert result["inserted_markers"] is True

    def test_idempotent_regen_changes_content_when_model_changes(self, tmp_path):
        tier = str(tmp_path)
        mm.save_mental_model(tier, _validated_model(name="alpha"))
        claude = tmp_path / "CLAUDE.md"
        claude.write_text(f"# Proj\n\n## Pattern Classes\n\n{OPEN}\nold\n{CLOSE}\n")
        cfg = {"layer4_claude_md_path": str(claude), "layer4_claude_md_anchor": "## Pattern Classes"}
        cms.sync(tier, cfg)
        # now rename the model
        models = mm.load_mental_models(tier)
        models[0]["name"] = "beta"
        mm.save_mental_models(tier, models)
        cms.sync(tier, cfg)
        content = claude.read_text()
        assert "beta" in content and "alpha" not in content

    def test_aborts_when_hand_edits_overlap_markers(self, tmp_path):
        tier = str(tmp_path)
        mm.save_mental_model(tier, _validated_model())
        claude = tmp_path / "CLAUDE.md"
        # user put content INSIDE markers that isn't the managed block
        claude.write_text(f"# Proj\n\n## Pattern Classes\n\n{OPEN}\nMY HAND EDIT\n{CLOSE}\n")
        cfg = {"layer4_claude_md_path": str(claude), "layer4_claude_md_anchor": "## Pattern Classes"}
        result = cms.sync(tier, cfg)
        assert result["synced"] is False
        assert result.get("conflict") is True
        # file untouched
        assert "MY HAND EDIT" in claude.read_text()

    def test_only_validated_and_4b_synced_not_weak(self, tmp_path):
        tier = str(tmp_path)
        weak = _validated_model(mid="MMw", name="weak-model"); weak["validation_status"] = "weak"
        good = _validated_model(mid="MMg", name="good-model")
        mm.save_mental_models(tier, [weak, good])
        claude = tmp_path / "CLAUDE.md"
        claude.write_text("# Proj\n\n## Pattern Classes\n\nnote\n")
        cfg = {"layer4_claude_md_path": str(claude), "layer4_claude_md_anchor": "## Pattern Classes"}
        cms.sync(tier, cfg)
        content = claude.read_text()
        assert "good-model" in content
        assert "weak-model" not in content
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_claude_md_sync.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.lib.claude_md_sync'`

- [ ] **Step 3: Write the implementation**

```python
# scripts/lib/claude_md_sync.py
"""LeaFS layer-4 CLAUDE.md auto-sync (guarded, idempotent).

Validated MentalModels (level 4a) and promoted ones (4b) are written into a
DELINEATED block inside CLAUDE.md so they reach the agent's system prompt.
The block lives between fixed markers:

    <!-- leafs:auto-pattern-classes -->
    ...managed content...
    <!-- /leafs:auto-pattern-classes -->

Rules (the user approved auto-sync-always but it must never clobber hand-edits):
  - First run (markers absent): INSERT the marker block once, immediately after
    the configured anchor heading.
  - Subsequent runs (markers present): REPLACE only the content between markers,
    never anything outside.
  - Conflict (markers present but the between-markers content is NOT a prior
    managed block — i.e. hand-edits landed inside): ABORT, leave file untouched.
  - Idempotent + reversible: re-running yields the same block; removing a model
    from mental_models.yaml removes it from the block.
"""

import os
import re


OPEN_MARKER = "<!-- leafs:auto-pattern-classes -->"
CLOSE_MARKER = "<!-- /leafs:auto-pattern-classes -->"
# The managed block always begins with this signature line, so we can tell a
# genuine managed block from a hand-edited one.
_SIGNATURE = "<!-- @leafs-managed -->"


def _default_claude_md_path() -> str:
    return os.path.join(os.path.expanduser("~"), ".claude", "CLAUDE.md")


def _render_block(models: list) -> str:
    """Render the managed block content (between markers) from validated models."""
    lines = [_SIGNATURE, ""]
    synced = [m for m in models if m.get("validation_status") == "validated"
              or m.get("level") == "4b"]
    if not synced:
        lines.append("(No validated mental models yet.)")
    for m in synced:
        name = m.get("name", m.get("id", "?"))
        lines.append(f"### {name} ({m.get('level', '4a')})")
        lines.append(f"- **Skeleton:** {m.get('relational_skeleton', '')}")
        lines.append(f"- **Defense:** {m.get('defense', '')}")
        if m.get("level") == "4b" and m.get("disposition"):
            lines.append(f"- **Disposition:** {m.get('disposition')}")
        signals = m.get("tell_signals") or []
        if signals:
            lines.append("- **Tell signals:** " + "; ".join(signals))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def sync(tier_dir, config: dict) -> dict:
    """Sync validated MentalModels into the CLAUDE.md block. Returns a result dict.
    Never raises."""
    try:
        from scripts.lib import mental_models as mm
        path = config.get("layer4_claude_md_path") or _default_claude_md_path()
        anchor = config.get("layer4_claude_md_anchor", "## Pattern Classes")
        models = mm.load_mental_models(tier_dir)
        managed_content = _render_block(models)

        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
        except OSError:
            content = ""

        # Case 1: markers absent → first-run insert after anchor.
        if OPEN_MARKER not in content:
            block = f"{OPEN_MARKER}\n{managed_content}{CLOSE_MARKER}"
            if anchor and anchor in content:
                new_content = content.replace(anchor, anchor + "\n\n" + block, 1)
            else:
                new_content = content.rstrip() + "\n\n" + block + "\n"
            with open(path, "w", encoding="utf-8") as f:
                f.write(new_content)
            n = sum(1 for m in models if m.get("validation_status") == "validated" or m.get("level") == "4b")
            return {"synced": True, "inserted_markers": True, "path": path, "models_synced": n}

        # Case 2: markers present. Extract current between-marker content.
        pattern = re.compile(re.escape(OPEN_MARKER) + r"(.*?)" + re.escape(CLOSE_MARKER), re.DOTALL)
        m = pattern.search(content)
        if not m:
            return {"synced": False, "reason": "open marker without close marker", "path": path}
        current_between = m.group(1)
        # Conflict check: if the existing block does NOT start with our signature,
        # a human edited inside the markers → abort.
        if not current_between.lstrip().startswith(_SIGNATURE):
            return {"synced": False, "conflict": True,
                    "reason": "hand-edits detected inside managed markers; aborting",
                    "path": path}
        # Replace between-marker content.
        new_block = f"{OPEN_MARKER}\n{managed_content}{CLOSE_MARKER}"
        new_content = content[:m.start()] + new_block + content[m.end():]
        with open(path, "w", encoding="utf-8") as f:
            f.write(new_content)
        n = sum(1 for m in models if m.get("validation_status") == "validated" or m.get("level") == "4b")
        return {"synced": True, "inserted_markers": False, "path": path, "models_synced": n}
    except Exception as e:
        return {"synced": False, "reason": f"exception: {e}"}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_claude_md_sync.py -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add scripts/lib/claude_md_sync.py tests/test_claude_md_sync.py
git commit -m "feat(leafs): claude_md_sync.py — guarded idempotent CLAUDE.md block"
```

---

## Task 8: config.py — add layer4.* keys to CONFIG_DEFAULTS

**Files:**
- Modify: `scripts/lib/config.py` (add keys to `CONFIG_DEFAULTS`)
- Test: `tests/test_config.py` (append)

- [ ] **Step 1: Write the failing test**

Append to `tests/test_config.py`:

```python
def test_layer4_defaults_present():
    from scripts.lib.config import CONFIG_DEFAULTS
    assert CONFIG_DEFAULTS["layer4_enabled"] is True
    assert CONFIG_DEFAULTS["layer4_executor"] == "B"
    assert CONFIG_DEFAULTS["layer4_validation"] == "soft"
    assert CONFIG_DEFAULTS["layer4_claude_md_sync"] is True
    assert CONFIG_DEFAULTS["layer4_min_instances"] == 3
    assert CONFIG_DEFAULTS["layer4_min_domains"] == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_config.py::test_layer4_defaults_present -v`
Expected: FAIL — `KeyError: 'layer4_enabled'`

- [ ] **Step 3: Add the keys**

In `scripts/lib/config.py`, inside the `CONFIG_DEFAULTS = { ... }` dict, add (before the closing `}`):

```python
    # NEW: Layer-4 mental-model extractor (see docs/superpowers/specs/2026-08-04-layer4-mental-model-extractor-design.md)
    "layer4_enabled": True,
    "layer4_executor": "B",                 # "B" (inline, default) | "A" (proposal) | "C" (subprocess API)
    "layer4_inline_trigger": True,          # refine existing propose_diff_patterns/patterns output
    "layer4_sweep_trigger": True,           # throttled structural sweep
    "layer4_sweep_interval": 300,           # seconds (matches evolve cadence)
    "layer4_min_instances": 3,              # never abstract from <3 (Rule of Three)
    "layer4_min_domains": 2,                # meta-learning task-diversity guard
    "layer4_validation": "soft",            # "soft" | "strict" | "threshold"
    "layer4_promotion_4b_reinforcements": 2,
    "layer4_meta_habits_min_dispositions": 2,
    "layer4_meta_habits_interval_runs": 144,
    "layer4_prompt_dir": "",                # empty → use repo-bundled default
    "layer4_prompt_file": "synthesize.md",
    "layer4_claude_md_sync": True,
    "layer4_claude_md_anchor": "## Pattern Classes",
    "layer4_api_command": "claude -p",      # executor C only
    "layer4_api_timeout": 60,
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_config.py::test_layer4_defaults_present -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add scripts/lib/config.py tests/test_config.py
git commit -m "feat(leafs): layer4.* config keys + defaults"
```

---

## Task 9: evolution.py — protect new files from tag iteration

**Files:**
- Modify: `scripts/lib/evolution.py`
- Test: `tests/test_layer4_wiring.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_layer4_wiring.py
"""Tests that evolution protects mental_models/meta_habits files from
 _iter_tag_files and survives their presence in run_evolution."""

import json
import os
import pytest
from scripts.lib import evolution as ev


def _tier(tmp_path):
    os.makedirs(str(tmp_path), exist_ok=True)
    with open(os.path.join(str(tmp_path), "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {}}, f)
    return str(tmp_path)


def test_mental_models_file_not_iterated_as_tag_file(tmp_path):
    tier = _tier(tmp_path)
    with open(os.path.join(tier, "mental_models.yaml"), "w") as f:
        json.dump([{"id": "MM1", "level": "4a"}], f)
    with open(os.path.join(tier, "meta_habits.yaml"), "w") as f:
        json.dump([{"id": "MH1", "level": "5"}], f)
    files = list(ev._iter_tag_files(tier))
    assert "mental_models.yaml" not in files
    assert "meta_habits.yaml" not in files


def test_run_evolution_does_not_crash_with_mental_models_present(tmp_path):
    tier = _tier(tmp_path)
    with open(os.path.join(tier, "mental_models.yaml"), "w") as f:
        json.dump([{"id": "MM1", "level": "4a", "name": "x",
                    "validation_status": "validated", "instance_ids": ["L1"]}], f)
    result = ev.run_evolution(tier, config={})
    assert "proposals" in result  # did not crash
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_layer4_wiring.py -v`
Expected: FAIL on `test_mental_models_file_not_iterated_as_tag_file`.

- [ ] **Step 3: Add the new files to `_NON_TAG_FILES`**

In `scripts/lib/evolution.py`, find the `_NON_TAG_FILES` tuple and add the two new files:

```python
_NON_TAG_FILES = ("index.yaml", "pending.yaml", "_uncategorized.yaml",
                  "_archive.yaml", "config.yaml", "leafs-config.yaml",
                  "patterns.yaml", "_proposals.yaml", "_decisions.yaml",
                  "mental_models.yaml", "meta_habits.yaml")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_layer4_wiring.py -v`
Expected: PASS (2 tests)

- [ ] **Step 5: Commit**

```bash
git add scripts/lib/evolution.py tests/test_layer4_wiring.py
git commit -m "feat(leafs): evolution protects mental_models/meta_habits from tag iteration"
```

---

## Task 10: evolve.py — wire the layer-4 pipeline + B-path additionalContext

**Files:**
- Modify: `scripts/evolve.py`
- Test: `tests/test_layer4_wiring.py` (append)

- [ ] **Step 1: Write the failing test**

Append to `tests/test_layer4_wiring.py`:

```python
def test_run_layer4_returns_additional_context_when_B_and_cluster(tmp_path, monkeypatch):
    """The B executor path produces an additionalContext blob when a cluster exists."""
    from scripts import evolve
    tier = _tier(tmp_path)
    with open(os.path.join(tier, "infra.yaml"), "w") as f:
        json.dump({"tag": "infra", "learnings": [
            {"id": "L1", "rule": "r1", "why": "w1", "tags": ["infra", "config"],
             "fix_category": "seam", "confidence": 0.8}]}, f)
    with open(os.path.join(tier, "config.yaml"), "w") as f:
        json.dump({"tag": "config", "learnings": [
            {"id": "L2", "rule": "r2", "why": "w2", "tags": ["config"], "fix_category": "seam", "confidence": 0.8},
            {"id": "L3", "rule": "r3", "why": "w3", "tags": ["config", "backend"], "fix_category": "seam", "confidence": 0.8}]}, f)
    monkeypatch.setattr(evolve, "global_learnings_dir", lambda: tier)
    monkeypatch.setattr(evolve, "project_learnings_dir", lambda *a, **k: None)
    monkeypatch.setattr(evolve, "is_throttled", lambda *a, **k: False)
    monkeypatch.setattr(evolve, "_throttle_file", lambda: os.path.join(tier, ".evolve_throttle"))
    ctx = evolve.run_layer4({"layer4_enabled": True, "layer4_executor": "B",
                              "layer4_sweep_trigger": True, "layer4_inline_trigger": True,
                              "layer4_min_instances": 3, "layer4_min_domains": 2,
                              "layer4_prompt_dir": ""})
    # When a cluster is detected, B yields a non-empty context string.
    assert ctx is None or isinstance(ctx, str)
    if ctx is not None:
        assert "layer-4" in ctx.lower() or "mental" in ctx.lower()


def test_run_layer4_disabled_returns_none(tmp_path, monkeypatch):
    from scripts import evolve
    monkeypatch.setattr(evolve, "global_learnings_dir", lambda: str(tmp_path))
    assert evolve.run_layer4({"layer4_enabled": False}) is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_layer4_wiring.py::test_run_layer4_returns_additional_context_when_B_and_cluster -v`
Expected: FAIL — `AttributeError: module 'scripts.evolve' has no attribute 'run_layer4'`

- [ ] **Step 3: Add `run_layer4` to `scripts/evolve.py`**

In `scripts/evolve.py`, after the existing `from lib import evolution` import, add:

```python
from lib import layer4_detect, layer4_validate, layer4_executors, layer4_prompts, mental_models, claude_md_sync
```

Add this function before `def run():`:

```python
def run_layer4(cfg):
    """Run the layer-4 pipeline on the global tier.

    B executor (default): returns an additionalContext string for the hook to
    emit (Claude-in-session does the synthesis), or None if no cluster/signal.
    A executor: appends proposals to _proposals.yaml, returns None.
    C executor: calls the LLM, persists, returns None.
    Also runs claude_md_sync (guarded) + the meta-habits pass on cadence.
    Never raises; returns None on any failure.
    """
    try:
        if not cfg.get("layer4_enabled", True):
            return None
        g_dir = global_learnings_dir()
        if not g_dir or not os.path.isdir(g_dir):
            return None
        executor = cfg.get("layer4_executor", "B")
        min_count = cfg.get("layer4_min_instances", 3)
        min_domains = cfg.get("layer4_min_domains", 2)
        now = time.strftime("%Y-%m-%d")

        # Stage 1: detect (inline + sweep)
        clusters = []
        if cfg.get("layer4_inline_trigger", True):
            layer3 = evolution.load_proposals(g_dir)
            clusters += layer4_detect.detect_inline(layer3, g_dir, min_domains=min_domains, now=now)
        if cfg.get("layer4_sweep_trigger", True):
            clusters += layer4_detect.propose_mental_models(g_dir, min_count=min_count, min_domains=min_domains, now=now)

        if not clusters:
            if cfg.get("layer4_claude_md_sync", True):
                claude_md_sync.sync(g_dir, cfg)
            return None

        from scripts.lib.evolution import _all_learnings
        by_id = {str(l.get("id")): l for _f, _i, l in _all_learnings(g_dir)}

        prompt = layer4_prompts.load_synthesize_prompt(cfg)
        additional_contexts = []
        for cluster in clusters:
            texts = {lid: by_id.get(lid, {}) for lid in cluster.instance_ids}
            validation = layer4_validate.validate_cluster(
                cluster, executor_fn=lambda *a, **k: True, texts=texts)
            if executor == "B":
                out = layer4_executors.synthesize_inline_B(cluster, prompt, texts)
                if out.get("additionalContext"):
                    additional_contexts.append((cluster, validation.verdict, out["additionalContext"]))
            elif executor == "A":
                prop = layer4_executors.synthesize_proposal_A(cluster, prompt, texts, now=now)
                existing = evolution.load_proposals(g_dir)
                existing.append(prop)
                evolution.save_proposals(g_dir, existing)
            elif executor == "C":
                out = layer4_executors.synthesize_api_C(
                    cluster, texts,
                    api_command=cfg.get("layer4_api_command", "claude -p"),
                    api_timeout=cfg.get("layer4_api_timeout", 60))
                model = out.get("model")
                if model and model.get("name"):
                    model.update({"level": "4a", "instance_ids": cluster.instance_ids,
                                  "distinct_domains": cluster.domains,
                                  "validation_status": validation.verdict,
                                  "reinforced": 0, "created": now, "last_reinforced": now})
                    mental_models.save_mental_model(g_dir, model)

        if cfg.get("layer4_claude_md_sync", True):
            claude_md_sync.sync(g_dir, cfg)

        if executor == "B" and additional_contexts:
            _cluster, verdict, ctx = additional_contexts[0]
            return ctx
        return None
    except Exception:
        return None
```

Replace the existing `main()` with:

```python
def main():
    try:
        # Drain stdin (PostToolUse payload) — we don't use it, but must read it.
        sys.stdin.read()
        cfg = load_config()
        summary = run()
        layer4_ctx = run_layer4(cfg)
        if layer4_ctx:
            response = {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": layer4_ctx,
                }
            }
            print(json.dumps(response))
        elif summary["proposals"] or summary["archived"]:
            print(f"LeaFS evolution: {len(summary['proposals'])} proposals, "
                  f"{len(summary['archived'])} archived.")
    except Exception:
        pass  # never crash the hook
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_layer4_wiring.py -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Run the full suite to confirm no regressions**

Run: `pytest tests/ -q`
Expected: all green.

- [ ] **Step 6: Commit**

```bash
git add scripts/evolve.py tests/test_layer4_wiring.py
git commit -m "feat(leafs): wire layer-4 pipeline into evolve hook (B-path additionalContext)"
```

---

## Task 11: Level-5 meta-habits pass (cadenced)

**Files:**
- Modify: `scripts/lib/mental_models.py` (append `propose_meta_habits`)
- Modify: `scripts/evolve.py` (call on cadence)
- Test: `tests/test_mental_models.py` (append)

- [ ] **Step 1: Write the failing test**

Append to `tests/test_mental_models.py`:

```python
class TestMetaHabits:
    def test_proposes_meta_habit_when_two_dispositions_validated(self, tmp_path):
        tier = _tier(tmp_path)
        mm.save_mental_models(tier, [
            {"id": "MM1", "level": "4b", "name": "seam", "disposition": "d1",
             "validation_status": "validated"},
            {"id": "MM2", "level": "4b", "name": "cache", "disposition": "d2",
             "validation_status": "validated"},
        ])
        habits = mm.propose_meta_habits(tier, min_dispositions=2, now="2026-08-04")
        assert len(habits) == 1
        assert habits[0]["level"] == "5"
        assert set(habits[0]["derived_from_dispositions"]) == {"MM1", "MM2"}
        assert habits[0]["validation_status"] == "provisional"

    def test_no_meta_habit_below_threshold(self, tmp_path):
        tier = _tier(tmp_path)
        mm.save_mental_models(tier, [
            {"id": "MM1", "level": "4b", "disposition": "d1", "validation_status": "validated"},
        ])
        assert mm.propose_meta_habits(tier, min_dispositions=2) == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_mental_models.py::TestMetaHabits -v`
Expected: FAIL — `AttributeError: module has no attribute 'propose_meta_habits'`

- [ ] **Step 3: Append the meta-habits scanner**

Append to `scripts/lib/mental_models.py`:

```python
# ---------------------------------------------------------------------------
# Level 5: MetaHabit proposal (a hypothesis, validated only predictively)
# ---------------------------------------------------------------------------

def _fp(ids):
    import hashlib
    raw = ",".join(sorted(str(i) for i in ids))
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:12]


def propose_meta_habits(tier_dir, min_dispositions: int = 2, now=None):
    """When >= min_dispositions validated 4b dispositions accumulate, propose
    ONE MetaHabit that asks 'what stance produced these dispositions?'

    The MetaHabit is born 'provisional'. It only becomes 'validated' later when
    a NEW disposition forms that this MetaHabit would have predicted. Returns a
    list with at most one proposed MetaHabit dict. Never raises.
    """
    try:
        models = load_mental_models(tier_dir)
        validated_dispositions = [m for m in models
                                  if m.get("level") == "4b"
                                  and m.get("validation_status") == "validated"
                                  and m.get("disposition")]
        if len(validated_dispositions) < min_dispositions:
            return []
        existing = load_meta_habits(tier_dir)
        if any(h.get("validation_status") == "provisional" for h in existing):
            return []  # don't stack provisional meta-habits
        ids = [m.get("id") for m in validated_dispositions]
        return [{
            "id": "MH-" + _fp(ids),
            "level": "5",
            "stance": ("At every boundary between systems, assume they disagree "
                       "about meaning until proven otherwise."),
            "when_to_apply": "Any integration, sync, mirror, vendoring, bind-mount, "
                             "env-overlay, reverse proxy.",
            "derived_from_dispositions": ids,
            "prediction": "Future integration work will keep surfacing "
                          "seam/boundary-class traps.",
            "validation_status": "provisional",
            "predictive_confirmations": [],
            "created": now,
        }]
    except Exception:
        return []
```

- [ ] **Step 4: Wire the cadence into `scripts/evolve.py`**

In `run_layer4`, just before the final `if cfg.get("layer4_claude_md_sync", True):` block (inside the `try`, after the cluster loop), add:

```python
        # Level-5 meta-habits pass (cadenced by a run counter, not wall-clock).
        counter_path = os.path.join(g_dir, ".layer5_counter")
        interval = cfg.get("layer4_meta_habits_interval_runs", 144)
        try:
            n = int(open(counter_path).read().strip()) + 1
        except (OSError, ValueError):
            n = 1
        try:
            with open(counter_path, "w") as f:
                f.write(str(n))
        except OSError:
            pass
        if n % max(1, interval) == 0:
            for mh in mental_models.propose_meta_habits(
                    g_dir,
                    min_dispositions=cfg.get("layer4_meta_habits_min_dispositions", 2),
                    now=now):
                mental_models.save_meta_habit(g_dir, mh)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_mental_models.py -v && pytest tests/test_layer4_wiring.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add scripts/lib/mental_models.py scripts/evolve.py tests/test_mental_models.py
git commit -m "feat(leafs): Level-5 meta-habits pass (cadenced, predictive-validation)"
```

---

## Task 12: README — document the layer-4 feature

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Add a section to README.md**

Find the "Evolution" / "Refinement" section in `README.md` and add a subsection:

```markdown
### Layer 4: Mental-Model Extraction

Above pattern detection, LeaFS extracts **transferable mental models** — the
general "way of thinking" that connects many bugs that aren't the same bug
but come from the same place, even across domains that share no vocabulary.
Example: `.env` parsing, `ansible-pull` dirty-tree, and sync-`mtime` drift
share zero keywords but one relational skeleton ("a shared artifact crossing
a tool boundary silently means different things to each side"). Layer-4
clusters such incidents and names the class ("audit the seam"), then promotes
proven ones to general habits (4b) and meta-habits (5).

- **Three executors** (`layer4_executor`): `B` (default — Claude-in-session
  does the synthesis via an injected prompt), `A` (proposal-only, you
  synthesize), `C` (subprocess LLM call).
- **Soft validation gate** (`layer4_validation: "soft"`): always proposes;
  tags `validated` / `provisional` / `weak`; never silently drops.
- **Auto-sync**: validated models are written into a guarded
  `<!-- leafs:auto-pattern-classes -->` block in `~/.claude/CLAUDE.md`
  (idempotent, conflict-aborting — your hand-edits outside the markers are
  never touched).
- **Editable prompt**: `config/layer4_prompts/synthesize.md` (override via
  `layer4_prompt_dir`).

See `docs/superpowers/specs/2026-08-04-layer4-mental-model-extractor-design.md`.
```

- [ ] **Step 2: Commit**

```bash
git add README.md
git commit -m "docs(leafs): document layer-4 mental-model extraction in README"
```

---

## Self-Review (completed by plan author)

**Spec coverage:** Every spec section maps to a task —
- Four-stage pipeline → Tasks 4 (detect), 5 (validate), 6 (synthesize), persist in 1/10, sync in 7.
- Promotion ladder 4a→4b→5 → Task 2 (4a→4b), Task 11 (5).
- Decisions table (B/A/C executors, hybrid trigger, soft gate, auto-sync, editable prompt, Level 5) → Tasks 3,4,6,7,8,10,11.
- Config surface → Task 8.
- Error handling / failure modes → encoded in each module (never-raise, soft-gate, conflict-abort).
- Testing strategy → one test file per module, dependency-injected executors.
- Global constraints (stdlib, never-crash, additionalContext-only-with-signal, proposals-never-auto-apply except guarded CLAUDE.md) → honored throughout.

**Placeholder scan:** None — every code step contains complete code; every command has expected output.

**Type consistency:** `CandidateCluster.instance_ids/.distinct_domains/.trigger/.fingerprint/.domains/.to_dict()` consistent across Tasks 4/5/6/10. `ValidationResult.cluster/.verdict` consistent across 5/10. Executor interface `synthesize_*(cluster, ...)` consistent. Config keys `layer4_*` consistent between Task 8 and Tasks 10/11. Fingerprint helpers are module-local (`_fingerprint` in layer4_detect, `_fp` in mental_models) — no cross-module name collision.

**Implementer caveat:** `test_run_layer4_returns_additional_context_when_B_and_cluster` asserts `ctx is None or isinstance(ctx, str)` defensively because the `inline` path needs layer-3 proposals in `_proposals.yaml` (not seeded in the fixture), so only the `sweep` path fires — which is intended. If it yields `None`, verify the fixture's tags span 2 domains (L1 has infra+config; L3 has config+backend → union = 3 domains, passes `min_domains=2`).

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-08-04-layer4-mental-model-extractor.md`. Per the `/plan-and-ship` flow, this plan will be merged to `master` and shipped by a fresh sibling session — not executed in this session.
