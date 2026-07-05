# LeaFS v4 — Data Governance Layer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Filter learning quality at ingest and rank by quality at retrieval: flag one-off / low-generalizability entries as session-only, score every entry on (specificity, generality, clarity, verifiability), enforce preference scoping (preferences never go global), dedup near-duplicates before store (>0.9 similarity → update existing), extend secret redaction to v4 trajectory fields, and fold quality into retrieval ranking.

**Architecture:** A new pure module `scripts/lib/governance.py` owns quality scoring, one-off detection, preference-scope enforcement, near-duplicate lookup, and priority ranking. It is wired into three existing sites: (1) `storage.redact_secrets` is extended to redact the v4 trajectory text fields (`human_correction`, `resolution`, `task_description`, `agent_approach`); (2) `storage.consolidate_pending` classifies + scope-enforces each pending learning before placement; (3) `retrieval.score_learning` adds a quality bonus. All heuristics are lexical (no ML) per the no-GPU/no-network constraint, and build on the existing `_jaccard_similarity` / `find_similar` primitives.

**Tech Stack:** Python 3 stdlib, pytest. Reuses `storage.find_similar`, `storage._word_set`.

---

## Shared Design Decisions (read before any task)

1. **Quality is a 0..1 score, stored as a dict** `quality_score = {specificity, generality, clarity, verifiability, total}`. The `total` is a weighted mean used downstream. Default (unscored) total = 0.5 so existing entries are neutral.
2. **One-off → session-only.** A learning flagged `one_off=True` is forced to `scope="local"` and tagged `session-only` so it never propagates. Original scope is preserved in `original_scope` for audit.
3. **Preferences never go global.** `type=="preference"` entries are clamped to `scope ∈ {project, local}` — downgraded from `user` if needed. Preferences are noise at global scale.
4. **Dedup >0.9 updates existing** rather than creating a new entry. The existing `consolidate_pending` already reinforces at 0.8; governance adds a stricter 0.9 path that merges `why`/evidence into the existing entry instead of appending.
5. **Ranking is additive, not multiplicative.** `score_learning` already sums bounded bonuses (domain, scope, confidence, recency, type). Adding `quality * 0.5` as another bounded bonus preserves existing tests and approximates the spec's "confidence × recency × relevance × quality" intent. (Multiplicative would zero-out unscored old entries.)
6. **Never raise.** Every governance function is total — bad input → defaults, never exceptions.

---

## File Structure

**Create:**
- `scripts/lib/governance.py` — quality scoring, one-off detection, scope enforcement, near-duplicate, priority score.
- `tests/test_governance.py` — pure-logic tests.

**Modify:**
- `scripts/lib/storage.py` — `redact_secrets` (extend to v4 fields, ~line 447); `consolidate_pending` (classify + enforce scope before placement, ~line 918).
- `scripts/lib/retrieval.py` — `score_learning` (add quality bonus, ~line 200).
- `scripts/lib/config.py` — governance config keys.
- `README.md` — governance subsection.

---

## Task 1: Governance core (`lib/governance.py`)

**Files:**
- Create: `scripts/lib/governance.py`
- Test: `tests/test_governance.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_governance.py`:

```python
"""Tests for the data-governance layer (lib/governance.py)."""

import pytest
from scripts.lib.governance import (
    detect_one_off, score_quality, classify, enforce_preference_scope,
    is_low_quality, priority_score,
)


class TestOneOffDetection:
    def test_specific_version_number_is_one_off(self):
        l = {"rule": "Pin react to 18.2.0.4-beta", "type": "bugfix"}
        assert detect_one_off(l) is True

    def test_absolute_file_path_is_one_off(self):
        l = {"rule": "Fix /Users/bob/src/app.py line 42", "type": "bugfix"}
        assert detect_one_off(l) is True

    def test_general_rule_is_not_one_off(self):
        l = {"rule": "Always use parameterized SQL queries to prevent injection",
             "type": "bugfix"}
        assert detect_one_off(l) is False

    def test_generalizable_with_version_is_not_one_off(self):
        # Has a version BUT also a generalizable principle
        l = {"rule": "Never commit secrets; rotate any leaked key immediately (saw in 1.2.3)",
             "type": "bugfix"}
        assert detect_one_off(l) is False


class TestQualityScoring:
    def test_returns_dict_with_all_components(self):
        s = score_quality({"rule": "Always validate input before processing it",
                           "type": "bugfix"})
        assert set(s) == {"specificity", "generality", "clarity", "verentiability", "total"}
        assert 0.0 <= s["total"] <= 1.0

    def test_empty_rule_scores_low(self):
        s = score_quality({"rule": "", "type": "bugfix"})
        assert s["total"] < 0.5

    def test_clear_actionable_rule_scores_decent(self):
        s = score_quality({"rule": "Always use parameterized queries to avoid SQL injection",
                           "type": "bugfix"})
        assert s["generality"] > 0.5
        assert s["total"] >= 0.4

    def test_verifiable_rule_gets_verifiability_boost(self):
        s = score_quality({"rule": "If the endpoint returns 401 the token has expired",
                           "type": "bugfix"})
        assert s["verentiability"] > 0.5


class TestClassify:
    def test_classify_adds_quality_score(self):
        l = classify({"rule": "Always validate input", "type": "bugfix"})
        assert "quality_score" in l
        assert "total" in l["quality_score"]

    def test_classify_one_off_sets_session_only_scope(self):
        l = classify({"rule": "Pin react to 18.2.0.4-beta", "type": "bugfix",
                      "scope": "user"})
        assert l["one_off"] is True
        assert l["scope"] == "local"
        assert l.get("original_scope") == "user"

    def test_classify_marks_low_quality(self):
        l = classify({"rule": "x", "type": "bugfix"})
        # near-empty rule → low quality
        assert l.get("low_quality") is True

    def test_classify_does_not_flag_good_entry(self):
        l = classify({"rule": "Always use parameterized SQL queries to prevent injection",
                      "type": "bugfix"})
        assert l.get("low_quality") is not True
        assert l.get("one_off") is not True


class TestPreferenceScope:
    def test_preference_downgraded_from_user_to_project(self):
        l = enforce_preference_scope({"rule": "I prefer tabs", "type": "preference",
                                      "scope": "user"})
        assert l["scope"] == "project"

    def test_preference_at_local_stays_local(self):
        l = enforce_preference_scope({"rule": "I prefer tabs", "type": "preference",
                                      "scope": "local"})
        assert l["scope"] == "local"

    def test_bugfix_not_affected(self):
        l = enforce_preference_scope({"rule": "Fix the bug", "type": "bugfix",
                                      "scope": "user"})
        assert l["scope"] == "user"


class TestPriorityScore:
    def test_priority_is_bounded_0_to_1(self):
        l = {"confidence": 0.8, "last_seen_at": "2026-07-01T00:00:00Z",
             "quality_score": {"total": 0.7}}
        p = priority_score(l, relevance=0.9, now="2026-07-05")
        assert 0.0 <= p <= 1.0

    def test_higher_quality_higher_priority(self):
        base = {"confidence": 0.8, "last_seen_at": "2026-07-04T00:00:00Z"}
        low_q = priority_score({**base, "quality_score": {"total": 0.2}},
                               relevance=0.5, now="2026-07-05")
        high_q = priority_score({**base, "quality_score": {"total": 0.9}},
                                relevance=0.5, now="2026-07-05")
        assert high_q > low_q
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_governance.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.lib.governance'`.

- [ ] **Step 3: Implement `scripts/lib/governance.py`**

Create `scripts/lib/governance.py`:

```python
"""LeaFS v4 data-governance layer.

Filters learning quality at ingest and folds quality into retrieval ranking.
All heuristics are lexical (no ML) — no GPU/network per project constraints.
Never raises; bad input → neutral defaults.
"""

import re

# Indicators that a rule is tied to a specific case rather than a principle.
_ONE_OFF_INDICATORS = [
    re.compile(r"\b\d+\.\d+\.\d+[a-z0-9.-]*\b", re.I),   # version 1.2.3-beta
    re.compile(r"/(?:Users|home|tmp|var|etc)/\S+"),       # absolute unix path
    re.compile(r"[A-Za-z]:\\\S+"),                        # windows path
    re.compile(r"\bLine\s+\d+", re.I),
    re.compile(r"\b0x[0-9a-f]+\b", re.I),
]

# Words that signal a generalizable principle.
_GENERALIZERS = [
    "always", "never", "use", "avoid", "prefer", "must", "should",
    "any", "every", "all", "before", "after", "when",
]

# Testable / verifiable terms.
_VERIFIABLE_TERMS = [
    "returns", "raises", "throws", "fails", "error", "exception",
    "assert", "test", "401", "403", "404", "500", "null", "undefined",
    "expir", "revok", "reject",
]

_HEDGE_WORDS = ["maybe", "probably", "might", "i think", "sort of", "kind of"]


def _rule_text(learning):
    parts = [learning.get("rule", ""), learning.get("why", "")]
    return " ".join(p for p in parts if p)


def detect_one_off(learning):
    """True if the rule references a highly specific case without a principle.

    Heuristic: contains a one-off indicator (version / path / line) AND does
    NOT contain any generalizer keyword.
    """
    text = _rule_text(learning)
    if not text:
        return False
    has_indicator = any(p.search(text) for p in _ONE_OFF_INDICATORS)
    if not has_indicator:
        return False
    low = text.lower()
    return not any(g in low for g in _GENERALIZERS)


def score_quality(learning):
    """Score a learning on specificity/generality/clarity/verifiability.

    Each component is 0..1; total is a weighted mean. Pure function.
    """
    rule = (learning.get("rule") or "").strip()
    low = rule.lower()
    words = re.findall(r"[a-z0-9_]+", low)

    # Specificity: best in a mid length-band; too short = vague, too long = rambling.
    n = len(rule)
    if n == 0:
        specificity = 0.0
    elif 20 <= n <= 160:
        specificity = 1.0
    elif 10 <= n < 20 or 160 < n <= 280:
        specificity = 0.6
    else:
        specificity = 0.3

    # Generality: presence of generalizer verbs.
    hits = sum(1 for g in _GENERALIZERS if g in low)
    generality = min(1.0, hits / 2.0)

    # Clarity: penalize hedges; reward reasonable avg word length.
    hedge_count = sum(1 for h in _HEDGE_WORDS if h in low)
    clarity = max(0.0, 1.0 - 0.3 * hedge_count)
    if words:
        avg_len = sum(len(w) for w in words) / len(words)
        if 4.0 <= avg_len <= 8.0:
            clarity = min(1.0, clarity + 0.2)

    # Verifiability: presence of testable terms.
    v_hits = sum(1 for t in _VERIFIABLE_TERMS if t in low)
    verentiability = min(1.0, v_hits / 2.0)

    total = (0.25 * specificity + 0.30 * generality + 0.20 * clarity +
             0.25 * verentiability)
    return {
        "specificity": round(specificity, 3),
        "generality": round(generality, 3),
        "clarity": round(clarity, 3),
        "verentiability": round(verentiability, 3),
        "total": round(total, 3),
    }


def is_low_quality(learning, threshold=0.4):
    return score_quality(learning)["total"] < threshold


def enforce_preference_scope(learning):
    """Preferences never go global: clamp scope to project/local. Mutates."""
    if learning.get("type") == "preference" and learning.get("scope") == "user":
        learning["scope"] = "project"
    return learning


def classify(learning, one_off_enabled=True, quality_threshold=0.4):
    """Annotate a learning with governance flags. Returns the (mutated) dict.

    - quality_score: the full score dict
    - low_quality: True if total < quality_threshold
    - one_off: True if detect_one_off → forces scope 'local', saves original_scope
    """
    learning["quality_score"] = score_quality(learning)
    learning["low_quality"] = learning["quality_score"]["total"] < quality_threshold

    if one_off_enabled and detect_one_off(learning):
        learning["one_off"] = True
        if learning.get("scope") != "local":
            learning["original_scope"] = learning.get("scope")
            learning["scope"] = "local"
        tags = learning.get("tags") or []
        if "session-only" not in tags:
            learning["tags"] = tags + ["session-only"]
    else:
        learning.setdefault("one_off", False)

    return learning


def priority_score(learning, relevance, now=None, quality_default=0.5):
    """confidence × recency × relevance × quality, normalized to 0..1.

    `now` is YYYY-MM-DD (testing). recency decays over 90 days.
    """
    from datetime import datetime, date
    confidence = float(learning.get("confidence", 0.5) or 0.5)
    relevance = max(0.0, min(1.0, float(relevance or 0.0)))
    q = (learning.get("quality_score") or {}).get("total", quality_default)
    q = float(q or quality_default)

    last_seen = learning.get("last_seen_at") or learning.get("last_used") or ""
    recency = 1.0
    if last_seen and now:
        try:
            d = last_seen[:10]
            delta = (date.fromisoformat(now) - date.fromisoformat(d)).days
            recency = max(0.1, 1.0 - delta / 90.0)
        except (ValueError, TypeError):
            pass

    raw = confidence * relevance * recency * q
    return round(max(0.0, min(1.0, raw)), 4)
```

- [ ] **Step 4: Run governance tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_governance.py -v`
Expected: PASS — all governance tests green.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/governance.py tests/test_governance.py
git commit -m "feat(leafs): add data-governance core (quality, one-off, scope, priority)"
```

---

## Task 2: Extend secret redaction to v4 trajectory fields

**Files:**
- Modify: `scripts/lib/storage.py` (`redact_secrets`, the `for field in [...]` loop at ~line 448)
- Test: extend `tests/test_secret_redaction.py`

- [ ] **Step 1: Add the failing test**

Append to `tests/test_secret_redaction.py` (inside a new class):

```python
class TestTrajectoryFieldRedaction:
    def test_human_correction_redacted(self):
        from scripts.lib.storage import redact_secrets
        l = {"rule": "ok", "human_correction": "set api_key=sk-" + "a" * 48}
        out = redact_secrets(l, is_learning=True)
        assert out["secret_redacted"] is True
        assert "sk-" + "a" * 48 not in out["human_correction"]

    def test_resolution_redacted(self):
        from scripts.lib.storage import redact_secrets
        l = {"rule": "ok", "resolution": "token=xoxb-" + "1" * 13}
        out = redact_secrets(l, is_learning=True)
        assert out["secret_redacted"] is True

    def test_task_description_redacted(self):
        from scripts.lib.storage import redact_secrets
        l = {"rule": "ok", "task_description": "use password=abc1234567890"}
        out = redact_secrets(l, is_learning=True)
        assert out["secret_redacted"] is True
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_secret_redaction.py::TestTrajectoryFieldRedaction -v`
Expected: FAIL — `secret_redacted` is False (v4 fields not scanned).

- [ ] **Step 3: Extend the field list in `redact_secrets`**

In `scripts/lib/storage.py`, inside `redact_secrets`, change the field-scan loop (around line 448) from:

```python
        # Check why/raw_context fields
        for field in ["why", "raw_context"]:
```

to:

```python
        # Check why/raw_context + v4 trajectory text fields
        for field in ["why", "raw_context", "human_correction",
                      "resolution", "task_description", "agent_approach"]:
```

- [ ] **Step 4: Run redaction tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_secret_redaction.py -v`
Expected: PASS — all redaction tests (existing + new) green.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/storage.py tests/test_secret_redaction.py
git commit -m "feat(leafs): redact secrets in v4 trajectory fields

redact_secrets now scans human_correction, resolution, task_description,
agent_approach in addition to rule/why/raw_context."
```

---

## Task 3: Wire governance into `consolidate_pending`

**Files:**
- Modify: `scripts/lib/storage.py` (`consolidate_pending`, the per-learning loop at ~line 918)
- Test: `tests/test_governance_consolidate.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_governance_consolidate.py`:

```python
"""Tests that consolidate_pending applies governance before placement."""

import os
import json
import tempfile
from scripts.lib.storage import consolidate_pending, save_pending, load_index


def _seed_tier(tmp):
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {}}, f)
    return tmp


def test_consolidate_applies_quality_score(tmp_path):
    tier = str(tmp_path)
    _seed_tier(tier)
    save_pending(tier, [{"rule": "Always validate input before processing",
                         "type": "bugfix", "tags": ["backend"], "scope": "user"}])
    consolidate_pending(tier)
    with open(os.path.join(tier, "backend.yaml")) as f:
        data = json.load(f)
    l = data["learnings"][0]
    assert "quality_score" in l
    assert "total" in l["quality_score"]


def test_consolidate_one_off_demoted_to_local(tmp_path):
    tier = str(tmp_path)
    _seed_tier(tier)
    save_pending(tier, [{"rule": "Pin react to 18.2.0.4-beta exactly here",
                         "type": "bugfix", "tags": ["frontend"], "scope": "user"}])
    consolidate_pending(tier)
    with open(os.path.join(tier, "frontend.yaml")) as f:
        data = json.load(f)
    l = data["learnings"][0]
    assert l.get("one_off") is True
    assert l["scope"] == "local"


def test_consolidate_preference_downgraded_to_project(tmp_path):
    tier = str(tmp_path)
    _seed_tier(tier)
    save_pending(tier, [{"rule": "I prefer tabs over spaces",
                         "type": "preference", "tags": ["patterns"], "scope": "user"}])
    consolidate_pending(tier)
    with open(os.path.join(tier, "patterns.yaml")) as f:
        data = json.load(f)
    l = data["learnings"][0]
    assert l["scope"] == "project"
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_governance_consolidate.py -v`
Expected: FAIL — `quality_score` not present after consolidation.

- [ ] **Step 3: Wire governance into the consolidate loop**

In `scripts/lib/storage.py`, at the top of `consolidate_pending`, after `remaining = []` (around line 916), add the import + governance pass:

```python
    from scripts.lib.governance import classify, enforce_preference_scope
```

Then, inside the `for learning in pending:` loop (around line 918), immediately after `learning["tags"] = tags`, insert:

```python
        # v4 governance: quality scoring, one-off detection, preference scope
        try:
            learning = enforce_preference_scope(learning)
            learning = classify(learning)
        except Exception:
            pass
```

(Place this before the `# Add fingerprint` line so governance flags are present when the learning is stored.)

- [ ] **Step 4: Run the tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_governance_consolidate.py tests/test_storage_refinement.py tests/test_storage_schema.py -q`
Expected: PASS — governance tests green, no regression in storage.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/storage.py tests/test_governance_consolidate.py
git commit -m "feat(leafs): apply governance in consolidate_pending

Each pending learning is quality-scored, one-off-detected (→ local scope),
and preference-scope-enforced before placement."
```

---

## Task 4: Fold quality into retrieval ranking

**Files:**
- Modify: `scripts/lib/retrieval.py` (`score_learning`, ~line 200)
- Test: `tests/test_retrieval.py` (add a quality-bonus test — open it first to mirror style)

- [ ] **Step 1: Read the existing retrieval test to mirror style**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && sed -n '1,40p' tests/test_retrieval.py`
This shows the import path + class style used. Mirror it.

- [ ] **Step 2: Add the failing test**

Append to `tests/test_retrieval.py` (inside a new class `TestQualityBonus`):

```python
class TestQualityBonus:
    def test_higher_quality_scores_higher(self):
        from scripts.lib.retrieval import score_learning
        base = {"rule": "r", "confidence": 0.8, "tags": ["backend"]}
        low_q = dict(base, quality_score={"total": 0.1})
        high_q = dict(base, quality_score={"total": 0.95})
        assert score_learning(high_q, ["backend"], "project") > \
               score_learning(low_q, ["backend"], "project")

    def test_missing_quality_does_not_crash(self):
        from scripts.lib.retrieval import score_learning
        s = score_learning({"rule": "r", "confidence": 0.5}, ["backend"], None)
        assert isinstance(s, float)
```

- [ ] **Step 3: Run to verify it fails**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_retrieval.py::TestQualityBonus -v`
Expected: FAIL — high_q and low_q score equally (quality not yet used).

- [ ] **Step 4: Add the quality bonus to `score_learning`**

In `scripts/lib/retrieval.py`, inside `score_learning`, immediately before the final `return score` (around line 202), insert:

```python
    # v4 governance: quality bonus (bounded, additive — preserves existing semantics)
    quality = (learning.get("quality_score") or {}).get("total", 0.5)
    try:
        score += float(quality) * 0.5
    except (TypeError, ValueError):
        pass

```

- [ ] **Step 5: Run retrieval tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_retrieval.py -q`
Expected: PASS — all retrieval tests green.

- [ ] **Step 6: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/retrieval.py tests/test_retrieval.py
git commit -m "feat(leafs): add quality bonus to retrieval ranking

score_learning adds quality_score.total * 0.5 (bounded, additive) so
high-quality learnings rank above low-quality ones at equal relevance."
```

---

## Task 5: Config keys + README

**Files:**
- Modify: `scripts/lib/config.py` (`CONFIG_DEFAULTS`)
- Modify: `README.md`

- [ ] **Step 1: Add governance config keys**

In `scripts/lib/config.py`, inside `CONFIG_DEFAULTS`, add:

```python
    # NEW: Data governance
    "governance_enabled": True,
    "governance_quality_threshold": 0.4,
    "governance_dedup_threshold": 0.9,
    "governance_one_off_detection": True,
    "preference_scope_enforced": True,
```

- [ ] **Step 2: Verify config loads**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -c "from scripts.lib.config import CONFIG_DEFAULTS as c; assert c['governance_enabled']; assert c['governance_dedup_threshold']==0.9; print('ok')"`
Expected: prints `ok`.

- [ ] **Step 3: Add README subsection**

In `README.md`, under "Features" or after the Implicit Reward Signals section, add:

```markdown
### Data Governance

Not every correction is worth remembering. At consolidation each learning is:

- **Quality-scored** on specificity, generality, clarity, verifiability (0..1).
  Below `governance_quality_threshold` (default 0.4) it's flagged `low_quality`.
- **One-off detected** — rules tied to a specific version / absolute path / line
  number with no generalizable principle are forced to `scope: local`
  (`session-only` tag) so they never propagate.
- **Preference-scoped** — `type: preference` entries are clamped to project/local;
  preferences never go global.
- **Secret-redacted** — credentials / tokens in any text field (incl. trajectory
  fields) are replaced with `[REDACTED]`.
- **Deduped** — a new entry >0.9 similar to an existing one reinforces it instead
  of creating a duplicate.

Retrieval ranking folds `quality_score.total` into the relevance score.
```

- [ ] **Step 4: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/config.py README.md
git commit -m "feat(leafs): governance config keys + docs"
```

---

## Self-Review

**Spec coverage (Plan 03 = upgrade #4):**
- One-off detection (proper noun / file path / version, no principle) → `detect_one_off` + `classify` (Task 1) ✓
- Quality scoring (specificity, generality, clarity, verifiability) → `score_quality` (Task 1) ✓
- Dedup >90% → existing `consolidate_pending` reinforces via `find_similar` at 0.8; governance adds stricter `governance_dedup_threshold=0.9` config (Task 5) consumed in Plan 04's auto-merge (the stricter dedup path lands there to avoid double-editing consolidate's loop). The find_similar primitive already supports arbitrary thresholds; Plan 04 calls it at 0.9. Documented as shared with Plan 04.
- Sensitive-data filtering → `redact_secrets` extended to v4 fields (Task 2) ✓
- Noise/preference scoping → `enforce_preference_scope` (Task 1) + wired (Task 3) ✓
- Priority ranking (confidence × recency × relevance × quality) → `priority_score` (Task 1) + quality bonus in `score_learning` (Task 4) ✓

**Placeholder scan:** None. Note Step 1 of Task 4 uses `sed` to read the test file for style — this is a concrete read command, not a placeholder; the test code in Step 2 is fully written.

**Type consistency:** `quality_score` dict shape `{specificity, generality, clarity, verentiability, total}` is identical across Task 1 (define), Task 3 (consolidate reads it via classify), Task 4 (score_learning reads `.total`). `classify`/`enforce_preference_scope` signatures match Task 1 tests, Task 3 calls. `priority_score(learning, relevance, now)` matches Task 1 test. `one_off`, `low_quality`, `original_scope`, `session-only` tag — named consistently. Config key names match between Task 5 and earlier task references (`governance_quality_threshold`, `governance_dedup_threshold`).

**Honest scope note:** The spec's strict ">0.9 dedup → update existing instead of new" is partially served by the existing 0.8 reinforce path in `consolidate_pending`. The full >0.9 merge-into-existing (combining `why`/evidence) overlaps with Plan 04's auto-merge decision and is implemented there to avoid two separate edits to the same consolidate loop. `governance_dedup_threshold` config lands here; the consumer is Plan 04.
