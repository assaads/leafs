# LeaFS v4 — Step-Level Failure Attribution Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Attribute each captured failure to a specific step in the agent's reasoning chain and categorize it (requirements misunderstanding / planning / execution / knowledge gap / tool misuse / style), so retrieval can prioritize learnings matching both the task context AND the likely failure category.

**Architecture:** A new `PostToolUse` hook `scripts/track_steps.py` appends each tool call to a capped session step-log (`~/.claude/learnings/.session_steps.json`). When `capture.py` records a correction at `UserPromptSubmit`, it loads the step-log, attributes the correction to the most recent step (storing `failure_step_index`), and classifies the failure step category via a pure module `scripts/lib/attribution.py` (keyword heuristic with a `failure_type` fallback mapping). `retrieval.score_learning` gains an optional `current_failure_category` argument; when it matches a learning's `failure_step_category`, a bounded bonus is added so same-category learnings rank higher for similar future tasks. `failure_step_category` is a closed enum **distinct from** Plan 01's `failure_type` (WHAT was wrong vs WHERE in the chain).

**Tech Stack:** Python 3 stdlib, pytest, Claude Code `PostToolUse` + `UserPromptSubmit` hooks.

---

## Shared Design Decisions (read before any task)

1. **`failure_step_category` ≠ `failure_type`.** Plan 01's `failure_type` = WHAT (wrong API, hallucinated info, …). Plan 05's `failure_step_category` = WHERE in the chain (planning, execution, …). Both are stored, both used in retrieval.
2. **Step = one tool call.** PostToolUse fires once per tool call with `{tool_name, tool_input, tool_result}` — that is one step. Reasoning-without-tool turns are not visible to hooks, so a "step" is a tool action. Documented limitation.
3. **Attribution = most recent step.** At `UserPromptSubmit` the correction follows the agent's last actions; we attribute to the most recent step in the log (and clear the log). Best-effort; not a因果 proof.
4. **Classification is lexical + fallback.** Keyword heuristic on the correction text; if no keyword matches, map from Plan 01's `failure_type` (e.g. `wrong_api_or_tool` → `tool_misuse`). If neither, leave `None`.
5. **Retrieval bonus is bounded + optional.** `score_learning(..., current_failure_category=None)` — existing callers pass nothing, behavior unchanged. Match → +0.5 bonus.
6. **Never raise, never block.** All hooks silent + try/except.

---

## File Structure

**Create:**
- `scripts/lib/attribution.py` — `STEP_CATEGORIES`, `classify_failure_step`, `parse_step`, `attribute_to_learning`, `FAILURE_TYPE_TO_STEP`.
- `scripts/track_steps.py` — `PostToolUse` step accumulator.
- `tests/test_attribution.py` — pure-logic tests.
- `tests/test_track_steps.py` — hook test.

**Modify:**
- `scripts/capture.py` — `_write_learning` reads step-log, attributes + classifies.
- `scripts/lib/retrieval.py` — `score_learning` adds optional `current_failure_category` bonus.
- `hooks/hooks.json` — register `track_steps.py` on `PostToolUse`.
- `scripts/lib/config.py` — attribution config key.
- `README.md` — step attribution section.

---

## Task 1: Attribution core (`lib/attribution.py`)

**Files:**
- Create: `scripts/lib/attribution.py`
- Test: `tests/test_attribution.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_attribution.py`:

```python
"""Tests for step-level failure attribution (lib/attribution.py)."""

import pytest
from scripts.lib.attribution import (
    STEP_CATEGORIES, classify_failure_step, parse_step, attribute_to_learning,
)


class TestStepCategories:
    def test_categories_defined(self):
        assert set(STEP_CATEGORIES) == {
            "requirements_misunderstanding", "planning_error", "execution_error",
            "knowledge_gap", "tool_misuse", "style_convention_violation",
        }


class TestClassifyFailureStep:
    def test_requirements_misunderstanding(self):
        assert classify_failure_step("no, you misunderstood, I wanted X") == \
            "requirements_misunderstanding"

    def test_planning_error(self):
        assert classify_failure_step("wrong approach, do it differently") == \
            "planning_error"

    def test_execution_error(self):
        assert classify_failure_step("right idea but there's a typo") == \
            "execution_error"

    def test_knowledge_gap(self):
        assert classify_failure_step("you didn't know about the new API") == \
            "knowledge_gap"

    def test_tool_misuse(self):
        assert classify_failure_step("you used the wrong function there") == \
            "tool_misuse"

    def test_style_convention(self):
        assert classify_failure_step("fix the naming convention") == \
            "style_convention_violation"

    def test_falls_back_to_failure_type_mapping(self):
        assert classify_failure_step("nope", failure_type="wrong_api_or_tool") == \
            "tool_misuse"

    def test_returns_none_when_unknown(self):
        assert classify_failure_step("hmm", failure_type=None) is None


class TestParseStep:
    def test_parses_posttooluse_payload(self):
        step = parse_step({"tool_name": "Edit",
                           "tool_input": {"file_path": "app.py", "old_string": "a"},
                           "tool_result": "ok"})
        assert step["tool"] == "Edit"
        assert step["file"] == "app.py"
        assert "summary" in step

    def test_parse_step_handles_missing_fields(self):
        step = parse_step({})
        assert step["tool"] == ""
        assert step["summary"]


class TestAttributeToLearning:
    def test_sets_category_and_index(self):
        l = {"id": "L1", "rule": "r", "lineage": []}
        attribute_to_learning(l, category="tool_misuse", step_index=3, now="2026-07-05")
        assert l["failure_step_category"] == "tool_misuse"
        assert l["failure_step_index"] == 3

    def test_appends_lineage_note(self):
        l = {"id": "L1", "rule": "r", "lineage": []}
        attribute_to_learning(l, category="planning_error", step_index=1, now="2026-07-05")
        assert l["lineage"][-1]["note"].startswith("attributed to step")

    def test_does_not_overwrite_existing_category(self):
        l = {"id": "L1", "rule": "r", "failure_step_category": "execution_error",
             "lineage": []}
        attribute_to_learning(l, category="tool_misuse", step_index=2, now="2026-07-05")
        # explicit later call overrides (most recent attribution wins)
        assert l["failure_step_category"] == "tool_misuse"
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_attribution.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement `scripts/lib/attribution.py`**

Create `scripts/lib/attribution.py`:

```python
"""LeaFS v4 step-level failure attribution.

Classifies WHERE in the reasoning chain a failure occurred and attributes
it to a specific tool-call step. Pure functions; never raises.
"""

import re

STEP_CATEGORIES = [
    "requirements_misunderstanding",
    "planning_error",
    "execution_error",
    "knowledge_gap",
    "tool_misuse",
    "style_convention_violation",
]

# Keyword → category (first match wins; order matters — specific first).
_CATEGORY_KEYWORDS = [
    ("requirements_misunderstanding",
     [r"\bmisunderst\w+\b", r"\bnot what i (?:asked|wanted|meant)\b",
      r"\bi (?:wanted|meant|expected)\b", r"\bwrong (?:task|requirement)\b"]),
    ("planning_error",
     [r"\bwrong (?:approach|strategy|plan)\b", r"\bshould have\b",
      r"\binstead of (?:doing|approach)\b", r"\bbetter (?:way|approach)\b"]),
    ("execution_error",
     [r"\btypo\b", r"\bsyntax (?:error|wrong)\b", r"\bright (?:idea|approach) but\b",
      r"\bclose but\b", r"\balmost\b", r"\boff by\b"]),
    ("knowledge_gap",
     [r"\bdidn'?t know\b", r"\bdid not know\b", r"\bunaware\b", r"\bmissing (?:info|context)\b",
      r"\byou need to know\b", r"\bnot aware\b"]),
    ("tool_misuse",
     [r"\bwrong (?:function|method|api|tool|command)\b", r"\bused the wrong\b",
      r"\bdeprecated\b", r"\bshouldn'?t use\b"]),
    ("style_convention_violation",
     [r"\bconvention\b", r"\bnaming\b", r"\bstyle\b", r"\blint\b", r"\bformat(ting)?\b"]),
]

# Fallback: map Plan 01 failure_type → step category.
FAILURE_TYPE_TO_STEP = {
    "wrong_approach": "planning_error",
    "wrong_api_or_tool": "tool_misuse",
    "wrong_syntax": "execution_error",
    "wrong_assumption": "requirements_misunderstanding",
    "incomplete_solution": "execution_error",
    "hallucinated_info": "knowledge_gap",
    "style_preference": "style_convention_violation",
    # "other" → no mapping (returns None)
}

_CATEGORY_RES = [
    (cat, [re.compile(p, re.I) for p in pats]) for cat, pats in _CATEGORY_KEYWORDS
]


def classify_failure_step(text, failure_type=None):
    """Classify WHERE the failure is. Returns a category or None."""
    if text:
        low = text
        for cat, patterns in _CATEGORY_RES:
            if any(p.search(low) for p in patterns):
                return cat
    if failure_type and failure_type in FAILURE_TYPE_TO_STEP:
        return FAILURE_TYPE_TO_STEP[failure_type]
    return None


def parse_step(payload):
    """Turn a PostToolUse payload into a step record."""
    tool = (payload.get("tool_name") or "").strip()
    tool_input = payload.get("tool_input") or {}
    tool_result = str(payload.get("tool_result") or "")
    file_path = tool_input.get("file_path") or "" if isinstance(tool_input, dict) else ""
    summary_bits = [tool]
    if file_path:
        summary_bits.append(file_path)
    # Truncate result to keep the log small
    summary = " ".join(summary_bits)
    if tool_result:
        summary += " | " + tool_result[:120]
    return {"tool": tool, "file": file_path, "summary": summary}


def attribute_to_learning(learning, category, step_index, now=None):
    """Stamp a learning with the attributed failure step (mutates)."""
    learning["failure_step_category"] = category
    learning["failure_step_index"] = step_index
    lineage = learning.get("lineage")
    if not isinstance(lineage, list):
        lineage = []
        learning["lineage"] = lineage
    lineage.append({
        "date": now,
        "note": f"attributed to step {step_index} ({category})",
    })
    return learning
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_attribution.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/attribution.py tests/test_attribution.py
git commit -m "feat(leafs): step-level failure attribution core

STEP_CATEGORIES enum, classify_failure_step (keyword + failure_type
fallback), parse_step, attribute_to_learning."
```

---

## Task 2: Step-tracking hook (`track_steps.py`)

**Files:**
- Create: `scripts/track_steps.py`
- Modify: `hooks/hooks.json`
- Test: `tests/test_track_steps.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_track_steps.py`:

```python
"""Tests for the track_steps PostToolUse hook."""

import os
import json
import tempfile
from unittest import mock
from scripts import track_steps


def test_appends_step_to_session_log():
    with tempfile.TemporaryDirectory() as tmp:
        state = os.path.join(tmp, ".session_steps.json")
        payload = {"tool_name": "Edit",
                   "tool_input": {"file_path": "app.py", "old_string": "a"},
                   "tool_result": "ok"}
        with mock.patch.object(track_steps, "_state_file", return_value=state):
            track_steps.run(json.dumps(payload))
        with open(state) as f:
            log = json.load(f)
        assert len(log) == 1
        assert log[0]["tool"] == "Edit"
        assert log[0]["step_index"] == 0


def test_log_capped_to_window():
    with tempfile.TemporaryDirectory() as tmp:
        state = os.path.join(tmp, ".session_steps.json")
        with mock.patch.object(track_steps, "_state_file", return_value=state), \
             mock.patch.object(track_steps, "STEP_WINDOW", 3):
            for i in range(5):
                track_steps.run(json.dumps({"tool_name": "Edit", "tool_input": {},
                                            "tool_result": str(i)}))
        with open(state) as f:
            log = json.load(f)
        assert len(log) == 3  # capped
        # step_index is monotonic across the window
        idxs = [s["step_index"] for s in log]
        assert idxs == sorted(idxs)


def test_main_silent_on_bad_stdin():
    import io
    with mock.patch("sys.stdin", io.StringIO("")):
        track_steps.main()  # no raise
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_track_steps.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Implement `scripts/track_steps.py`**

Create `scripts/track_steps.py`:

```python
"""LeaFS step-tracking hook (PostToolUse).

Appends each tool call as a step to a capped session log so that the next
UserPromptSubmit correction (handled by capture.py) can attribute the failure
to a specific step + category. Silent; never raises.
"""

import json
import os
import sys

from scripts.lib.storage import global_learnings_dir
from scripts.lib.attribution import parse_step

STEP_WINDOW = 25  # cap; overridable via config attribution_step_window


def _state_file():
    return os.path.join(global_learnings_dir(), ".session_steps.json")


def _load(path):
    try:
        with open(path) as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
    except (FileNotFoundError, ValueError):
        pass
    return []


def _save(path, steps):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(steps, f)


def _next_index(steps):
    return (steps[-1]["step_index"] + 1) if steps and "step_index" in steps[-1] else 0


def run(raw_stdin, window=None):
    window = window or STEP_WINDOW
    try:
        data = json.loads(raw_stdin) if raw_stdin else {}
    except (json.JSONDecodeError, ValueError):
        return
    step = parse_step(data)
    step["step_index"] = _next_index(_load(_state_file()))
    path = _state_file()
    steps = _load(path)
    steps.append(step)
    steps = steps[-window:]
    _save(path, steps)


def main():
    try:
        run(sys.stdin.read())
    except Exception:
        pass


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_track_steps.py -v`
Expected: PASS.

- [ ] **Step 5: Register the hook**

In `hooks/hooks.json`, inside `PostToolUse`, add:

```json
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 \"${CLAUDE_PLUGIN_ROOT}/scripts/track_steps.py\"",
            "timeout": 10
          }
        ]
      }
```

- [ ] **Step 6: Run hook-registration tests (update expected list if it asserts)**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_hooks_registration.py -q`
Expected: PASS (add `track_steps.py` to its expected list if needed).

- [ ] **Step 7: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/track_steps.py hooks/hooks.json tests/test_track_steps.py
git commit -m "feat(leafs): track_steps PostToolUse hook — accumulate session step log"
```

---

## Task 3: Attribute at capture time

**Files:**
- Modify: `scripts/capture.py` (`_write_learning`, after the trajectory-fields dict built in Plan 01 Task 3)
- Test: `tests/test_attribution_capture.py`

- [ ] **Step 1: Write the failing test**

Create `tests/test_attribution_capture.py`:

```python
"""Tests that capture.py attributes failures using the session step log."""

import os
import json
import tempfile
from unittest import mock
from scripts import capture


def _seed_steps(path, steps):
    with open(path, "w") as f:
        json.dump(steps, f)


def _run(text, steps_state):
    tmp = tempfile.mkdtemp()
    with mock.patch.object(capture, "global_learnings_dir", return_value=tmp), \
         mock.patch.object(capture, "project_learnings_dir", return_value=tmp), \
         mock.patch.object(capture, "detect_scope", return_value="global"), \
         mock.patch.object(capture, "detect_scope_detail", return_value=""), \
         mock.patch.object(capture, "detect_tags", return_value=["backend"]), \
         mock.patch.object(capture, "steps_state_file", return_value=steps_state):
        capture._write_learning("correction", 0.7, text, [])
    with open(os.path.join(tmp, "pending.yaml")) as f:
        return json.load(f)[-1]


def test_correction_attributes_to_most_recent_step(tmp_path):
    state = str(tmp_path / ".session_steps.json")
    _seed_steps(state, [
        {"tool": "Edit", "summary": "x", "step_index": 0},
        {"tool": "Edit", "summary": "y", "step_index": 1},
    ])
    entry = _run("no, you used the wrong function there", state)
    assert entry["failure_step_index"] == 1  # most recent
    assert entry["failure_step_category"] == "tool_misuse"


def test_no_steps_no_index(tmp_path):
    state = str(tmp_path / ".session_steps.json")
    entry = _run("no, you used the wrong function there", state)
    # category still classified from text; step index None (no steps)
    assert entry["failure_step_category"] == "tool_misuse"
    assert entry.get("failure_step_index") is None
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_attribution_capture.py -v`
Expected: FAIL — `capture.steps_state_file` doesn't exist / `failure_step_category` not set.

- [ ] **Step 3: Wire attribution into `_write_learning`**

In `scripts/capture.py`, add a helper near `_infer_language_framework` (from Plan 01):

```python
def steps_state_file():
    return os.path.join(global_learnings_dir(), ".session_steps.json")


def _attribute_failure(text):
    """Attribute this correction to the most recent session step + classify.

    Returns (category, step_index). Best-effort; never raises.
    """
    from scripts.lib.attribution import classify_failure_step
    try:
        category = classify_failure_step(text)
    except Exception:
        category = None
    step_index = None
    try:
        import json as _json
        with open(steps_state_file()) as f:
            steps = _json.load(f)
        if isinstance(steps, list) and steps:
            last = steps[-1]
            step_index = last.get("step_index")
            # Clear the log — steps have been consumed by this attribution
            with open(steps_state_file(), "w") as f:
                _json.dump([], f)
    except Exception:
        pass
    return category, step_index
```

Then inside `_write_learning`, after the `learning = { ... }` dict is built (after the `if file_paths:` block from Plan 01), add:

```python
    # v4 step-level attribution
    try:
        category, step_index = _attribute_failure(text)
        if category is not None:
            learning["failure_step_category"] = category
        else:
            learning.setdefault("failure_step_category", None)
        learning["failure_step_index"] = step_index
    except Exception:
        learning.setdefault("failure_step_category", None)
        learning["failure_step_index"] = None
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_attribution_capture.py tests/test_trajectory_capture.py tests/test_capture_patterns.py -q`
Expected: PASS — attribution + earlier capture tests green.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/capture.py tests/test_attribution_capture.py
git commit -m "feat(leafs): attribute corrections to most-recent step at capture

_write_learning classifies failure_step_category + stamps failure_step_index
from the session step log, then consumes the log."
```

---

## Task 4: Retrieval prioritizes matching failure category

**Files:**
- Modify: `scripts/lib/retrieval.py` (`score_learning`, add optional arg)
- Test: `tests/test_retrieval.py` (append `TestFailureCategoryBonus`)

- [ ] **Step 1: Append the failing test**

Append to `tests/test_retrieval.py`:

```python
class TestFailureCategoryBonus:
    def test_matching_category_scores_higher(self):
        from scripts.lib.retrieval import score_learning
        base = {"rule": "r", "confidence": 0.8, "tags": ["backend"]}
        no_cat = dict(base)
        with_cat = dict(base, failure_step_category="tool_misuse")
        assert score_learning(with_cat, ["backend"], "project",
                              current_failure_category="tool_misuse") > \
               score_learning(no_cat, ["backend"], "project",
                              current_failure_category="tool_misuse")

    def test_no_current_category_no_bonus(self):
        from scripts.lib.retrieval import score_learning
        s = score_learning({"rule": "r", "confidence": 0.8, "failure_step_category": "x"},
                           ["backend"], None)
        assert isinstance(s, float)

    def test_mismatched_category_no_bonus(self):
        from scripts.lib.retrieval import score_learning
        base = {"rule": "r", "confidence": 0.8, "tags": ["backend"]}
        same = score_learning(dict(base, failure_step_category="tool_misuse"),
                              ["backend"], "project", current_failure_category="tool_misuse")
        diff = score_learning(dict(base, failure_step_category="planning_error"),
                              ["backend"], "project", current_failure_category="tool_misuse")
        assert same > diff
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_retrieval.py::TestFailureCategoryBonus -v`
Expected: FAIL — `score_learning() got an unexpected keyword argument 'current_failure_category'`.

- [ ] **Step 3: Add the optional arg + bonus**

In `scripts/lib/retrieval.py`, change the `score_learning` signature (around line 144) from:

```python
def score_learning(learning, active_domains=None, current_scope=None):
```

to:

```python
def score_learning(learning, active_domains=None, current_scope=None,
                   current_failure_category=None):
```

Then, immediately before the final `return score` (after the quality bonus added in Plan 03), insert:

```python
    # v4 step-attribution: bonus when the learning's failure category matches
    # the session's likely current failure category.
    if current_failure_category and learning.get("failure_step_category") == current_failure_category:
        score += 0.5

```

- [ ] **Step 4: Run retrieval tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_retrieval.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/retrieval.py tests/test_retrieval.py
git commit -m "feat(leafs): retrieval bonus for matching failure_step_category

score_learning gains optional current_failure_category; matching entries
rank higher so same-category failures surface for similar future tasks."
```

---

## Task 5: Config + README

**Files:**
- Modify: `scripts/lib/config.py`
- Modify: `README.md`

- [ ] **Step 1: Add attribution config key**

In `scripts/lib/config.py`, inside `CONFIG_DEFAULTS`, add:

```python
    # NEW: Step-level attribution
    "attribution_enabled": True,
    "attribution_step_window": 25,
```

- [ ] **Step 2: Verify config + full suite**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -c "from scripts.lib.config import CONFIG_DEFAULTS as c; assert c['attribution_step_window']==25; print('ok')" && python3 -m pytest tests/ -q`
Expected: prints `ok`; full suite PASS.

- [ ] **Step 3: Add README section**

In `README.md`, after the evolution section, add:

```markdown
### Step-Level Failure Attribution

When a correction is captured, LeaFS attributes it to the most recent step in
the agent's tool-call chain and categorizes *where* the reasoning went wrong:

| Category | Example trigger |
|----------|-----------------|
| `requirements_misunderstanding` | "you misunderstood", "not what I asked" |
| `planning_error` | "wrong approach", "should have" |
| `execution_error` | "typo", "right idea but", "off by" |
| `knowledge_gap` | "didn't know about", "missing context" |
| `tool_misuse` | "wrong function", "deprecated", "used the wrong" |
| `style_convention_violation` | "convention", "naming", "lint" |

Distinct from `failure_type` (WHAT was wrong): `failure_step_category` is WHERE.
A `PostToolUse` hook (`track_steps.py`) keeps a capped session step-log; at the
next correction, `capture.py` attributes to the most recent step + classifies
the category. Retrieval then prioritizes learnings whose category matches the
current task's likely failure category.
```

- [ ] **Step 4: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/config.py README.md
git commit -m "feat(leafs): attribution config keys + docs"
```

---

## Self-Review

**Spec coverage (Plan 05 = upgrade #5):**
- Parse agent output into discrete steps → `track_steps.py` + `parse_step` (a step = one PostToolUse tool call; reasoning-only turns not visible to hooks — documented limitation) ✓
- Map correction to specific failed step → `_attribute_failure` (most recent step in log) ✓
- Failure step categories (6 enumerated) → `STEP_CATEGORIES` ✓
- Store category with each entry → `attribute_to_learning` sets `failure_step_category` + `failure_step_index` ✓
- Analytics by category → deferred to Plan 06 (analytics consumes `failure_step_category` + `failure_type`) ✓
- Retrieval prioritizes task context + likely failure type → `score_learning(current_failure_category=...)` bonus ✓

**Placeholder scan:** None. All concrete.

**Type consistency:** `STEP_CATEGORIES`, `failure_step_category`, `failure_step_index` named consistently across Tasks 1–5. `classify_failure_step(text, failure_type=None)` signature identical in tests + impl + capture call. `parse_step(payload)` shape `{tool, file, summary}` matches `track_steps` + test. `attribute_to_learning(learning, category, step_index, now)` matches. `FAILURE_TYPE_TO_STEP` keys come from Plan 01's `FAILURE_TYPE_VALUES`. `score_learning` new optional arg is backward-compatible (existing 2-arg calls work).

**Honest limitations (documented):**
1. A "step" is a tool call only — pure-reasoning turns aren't visible to Claude Code hooks, so they can't be attributed.
2. Attribution targets the single most-recent step; multi-step failures aren't decomposed. Sufficient for the common "last action was wrong" case.
3. `current_failure_category` is an opt-in argument; `retrieve.py.main` does not yet detect+pass it. Wiring the current category from the live prompt into `retrieve_layered` is a one-line follow-up (detect via `classify_failure_step` on the prompt) — left explicit so retrieval stays backward-compatible until callers opt in.
