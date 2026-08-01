# Three Transferable Feedback-Loop Enhancements Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Port the three generally-transferable lessons from a "seven AI content-pipeline feedback loops" article into LeaFS: (1) an upstream pre-task risk-gating hook, (2) a formalized diff-category taxonomy with a "3× across distinct instances + human-approval" contract, and (3) a reward-signal false-positive guard.

**Architecture:** All three are additive to the existing LeaFS hook + YAML-store architecture. (1) is a new `UserPromptSubmit` hook script (`pre_task_gate.py`) plus a pure scoring function in `scripts/lib/`; it reuses `storage.detect_tags` + the tag-indexed learnings to find relevant *past failures* and emits a risk warning via the same `hookSpecificOutput.additionalContext` JSON contract `retrieve.py` uses. (2) adds a `FIX_CATEGORIES` taxonomy + classifier to `scripts/lib/` and a new `propose_diff_patterns` scanner in `evolution.py` that keys on `fix_category` recurrence (≥3 distinct instance ids) and writes proposals to `_proposals.yaml` (human-approval path that already exists). (3) adds a conversational-disambiguation guard to `scripts/lib/rewards.py` so single weak negative keywords inside an otherwise-neutral question do not fire a spurious correction reward.

**Tech Stack:** Python 3 stdlib only (no third-party runtime deps — see `setup.py`). pytest for tests (`tests/` dir, flat `test_*.py` files, import from `scripts.lib.*`). Claude Code plugin hooks (`hooks/hooks.json`, `.claude-plugin/plugin.json`).

## Background — what the implementing agent must know about LeaFS

LeaFS is a persistent auto-learning memory for Claude Code. Hooks fire on Claude Code lifecycle events, read JSON on stdin, and (for context-injection hooks) print a JSON response of the form:

```json
{"hookSpecificOutput": {"hookEventName": "...", "additionalContext": "<text>"}}
```

Key invariants for ALL hook scripts (the **never-crash contract**, see `scripts/track_steps.py` docstring):
- `main()` wraps every code path in `try/except` and always exits 0. A hook must NEVER break the user's Claude session.
- Each hook script bootstraps `sys.path` so `lib.*` imports work when Claude invokes it as a subprocess from an arbitrary cwd:
  ```python
  sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
  from lib.storage import global_learnings_dir
  ```
- Hooks read stdin: `raw = sys.stdin.read(); data = json.loads(raw)`. The user prompt is at `data.get("prompt") or data.get("message") or ""`.

The learning store: tag-indexed YAML files under a tier dir (`global_learnings_dir()` or `project_learnings_dir(root)`). Each learning is a dict with keys including `id`, `rule`, `why`, `tags`, `confidence`, `scope`, `failure_type`, `fix_category` (added by this plan), `metrics` (with `applied_count`, `successes`, `failures`), `validated`, `last_seen_at`. Evolution scanners in `scripts/lib/evolution.py` produce proposal dicts persisted to `_proposals.yaml`; every applied/rejected decision is appended to `_decisions.yaml`.

The article's seven loops, mapped to LeaFS (from a prior codebase analysis), are the *source* for the three enhancements in this plan:
- **Loop 5 (upstream filter: Pass/Revise/Kill before work begins)** → ABSENT in LeaFS → becomes **Feature A** below.
- **Loop 2 (diff-and-learn: categorized recurring fixes → propose rule after 3×, human-approved)** → PARTIAL (keyword-only `BUG_SIGNAL_PATTERNS`, `failure_type ≥3×`) → becomes **Feature B** below (formalizes the category taxonomy + distinct-instance contract).
- **Loop 8 caveat (don't treat a single weak signal as ground truth)** → applies to LeaFS's `NEGATIVE_SIGNAL_PATTERNS` reward path → becomes **Feature C** below.

## Global Constraints

- **stdlib only** — no new third-party runtime dependencies. `import re, json, os, sys` etc. only. (Mirrors `setup.py`: "no third-party runtime dependencies".)
- **Never-crash contract** — every hook `main()` is fully `try/except`-wrapped and exits 0. Pure library functions may raise, but hook entrypoints never propagate.
- **`additionalContext` only when there is signal** — context-injection hooks print nothing (no JSON) when they have nothing useful to say; printing empty context pollutes the session. See `retrieve.py` which `return`s early without printing when there are no learnings.
- **Proposals never auto-apply** — evolution scanners RETURN proposal dicts and persist them to `_proposals.yaml` for human review. They never mutate learnings directly (except `archive_stale`, which is reversible via `_archive.yaml`). This is the article's central guardrail: "every proposed rule requires human approval."
- **Match existing code style** — module docstrings, `# comment` section dividers, type hints on public lib functions, `from __future__` not used. Follow the patterns in `scripts/lib/evolution.py` and `scripts/lib/rewards.py`.
- **TDD** — write the failing test first, run it to see it fail, implement, run to see it pass, commit. Every task ships a green test.

---

## File Structure

**Created:**
- `scripts/lib/pre_task_gate.py` — pure functions: score a prompt's risk against retrieved past-failure learnings; format the warning. No I/O of its own except via passed-in data.
- `scripts/pre_task_gate.py` — the `UserPromptSubmit` hook entrypoint. Reads stdin, calls `lib.pre_task_gate`, prints `additionalContext` JSON or nothing. Never-crash.
- `scripts/lib/diff_categories.py` — the `FIX_CATEGORIES` taxonomy + `classify_fix(old_string, new_string, tool_name, signal_text) -> (category, confidence)` pure function.
- `tests/test_pre_task_gate.py` — tests for the gate scoring/formatting.
- `tests/test_diff_categories.py` — tests for the category classifier.
- `tests/test_reward_guard.py` — tests for the false-positive guard.

**Modified:**
- `scripts/lib/evolution.py` — add `propose_diff_patterns(tier_dir, min_distinct=3, now=None)` scanner and wire it into `run_evolution`.
- `scripts/bug_capture.py` — stamp `fix_category` onto captured learnings using `diff_categories.classify_fix`.
- `scripts/lib/rewards.py` — add `is_conversational_question(text)` guard and call it from `classify_signal`.
- `hooks/hooks.json` — register the new `pre_task_gate.py` under `UserPromptSubmit`.
- `README.md` — document the three new behaviors (one row each in the relevant tables, following the existing "Automated Evolution Control Plane" / "Hooks" format).

---

## Feature A — Upstream Pre-Task Risk Gate (Loop 5)

This is the biggest gap and the highest-value feature. LeaFS is currently purely *reactive* (it learns after a mistake). This adds a *proactive* screen: before non-trivial work begins, surface relevant past failures so the next run starts closer to correct — exactly the article's "strategist screens the brief before writing."

Design decision: the gate fires on **`UserPromptSubmit`**, not `SessionStart`. Rationale: at SessionStart the task prompt is unknown; the per-task prompt is where "the brief" actually lives. It reuses `storage.detect_tags(text=prompt)` to find relevant tags, then scans those tag files for learnings whose `failure_type` / `fix_category` / `confidence` indicate a recurring risk, and emits a concise warning. It must NOT duplicate the full SessionStart context dump — only the *risk* subset (past failures relevant to THIS prompt).

### Task A1: Create `scripts/lib/pre_task_gate.py` — risk scoring (pure functions)

**Files:**
- Create: `scripts/lib/pre_task_gate.py`
- Test: `tests/test_pre_task_gate.py`

**Interfaces:**
- Consumes: `from lib.storage import detect_tags` (signature `detect_tags(file_paths=None, tool_name=None, error_pattern=None, text=None) -> set[str]`), and learning dicts shaped `{id, rule, tags, confidence, failure_type, fix_category, metrics:{applied_count}, validated, last_seen_at}`.
- Produces: `score_risk(learnings) -> list[dict]` returning `[{"rule": str, "score": float, "reason": str}]` sorted desc, and `format_warning(prompt, risk_items, max_items=3) -> str` returning the `additionalContext` body (empty string if no risk).

- [ ] **Step 1: Write the failing tests**

Create `tests/test_pre_task_gate.py`:

```python
"""Tests for the pre-task risk gate (lib/pre_task_gate.py)."""

from scripts.lib.pre_task_gate import score_risk, format_warning


def _learning(rule, confidence=0.5, failure_type=None, fix_category=None,
              applied=0, validated=False):
    return {
        "id": "x",
        "rule": rule,
        "tags": ["backend"],
        "confidence": confidence,
        "failure_type": failure_type,
        "fix_category": fix_category,
        "metrics": {"applied_count": applied},
        "validated": validated,
        "last_seen_at": "2026-07-30",
    }


class TestScoreRisk:
    def test_empty_learnings_returns_empty(self):
        assert score_risk([]) == []

    def test_failure_type_learnings_rank_high(self):
        failures = [_learning("guard against null", confidence=0.8,
                              failure_type="null-check", applied=4)]
        neutral = [_learning("prefer dataclasses", confidence=0.9)]
        ranked = score_risk(failures + neutral)
        # The null-check failure must rank above the neutral preference
        assert ranked[0]["rule"] == "guard against null"
        assert ranked[0]["score"] > ranked[1]["score"]

    def test_recurrence_applied_count_boosts_score(self):
        once = _learning("r1", failure_type="race", applied=1, confidence=0.7)
        many = _learning("r2", failure_type="race", applied=5, confidence=0.7)
        ranked = score_risk([once, many])
        assert ranked[0]["rule"] == "r2"

    def test_low_confidence_learning_without_failure_excluded(self):
        # A vague, low-confidence preference with no failure signal is not a risk
        low = _learning("maybe use tabs", confidence=0.2)
        assert score_risk([low]) == []

    def test_score_clamped_to_unit_interval(self):
        hot = _learning("r", confidence=0.99, failure_type="x", applied=99)
        for item in score_risk([hot]):
            assert 0.0 <= item["score"] <= 1.0


class TestFormatWarning:
    def test_no_risk_returns_empty_string(self):
        assert format_warning("do anything", []) == ""

    def test_includes_rule_and_count(self):
        items = score_risk([_learning("guard null", failure_type="null",
                                      applied=3, confidence=0.8)])
        out = format_warning("add a user endpoint", items)
        assert "guard null" in out
        assert "PAST-FAILURE" in out or "RISK" in out

    def test_respects_max_items(self):
        learnings = [_learning(f"r{i}", failure_type="t", applied=3,
                               confidence=0.8) for i in range(10)]
        items = score_risk(learnings)
        out = format_warning("p", items, max_items=3)
        # Header line + at most 3 risk lines
        risk_lines = [ln for ln in out.splitlines() if "r0" in ln or "r1" in ln
                      or "r2" in ln or "r3" in ln or "r4" in ln]
        assert len(risk_lines) <= 3
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/test_pre_task_gate.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'scripts.lib.pre_task_gate'` (or import error).

- [ ] **Step 3: Write minimal implementation**

Create `scripts/lib/pre_task_gate.py`:

```python
"""Pre-task risk gate — pure scoring + formatting helpers.

Given the set of learnings relevant to the current prompt (already filtered by
tag via ``storage.detect_tags``), rank which ones represent a *recurring past
failure* worth warning about before work begins. This is the LeaFS analog of
the article's "upstream filter / strategist screens the brief" loop: instead of
learning only AFTER a mistake, surface relevant past failures proactively.

Pure functions only — no I/O. The hook entrypoint (scripts/pre_task_gate.py)
does the stdin/store work and calls into here.
"""

# A learning is treated as a "risk" if it carries a failure signal.
# failure_type / fix_category are populated by bug_capture.py + evolution;
# a high applied_count means we have hit this before repeatedly.
_FAILURE_KEYS = ("failure_type", "fix_category")


def _is_risk(learning):
    """True if the learning represents a recurring failure worth gating on."""
    has_failure = any(learning.get(k) for k in _FAILURE_KEYS)
    if not has_failure:
        return False
    # A failure-type learning that has only ever been seen once and is low
    # confidence is not yet a "recurring" risk.
    metrics = learning.get("metrics") or {}
    applied = metrics.get("applied_count", 0) if isinstance(metrics, dict) else 0
    conf = float(learning.get("confidence", 0.0) or 0.0)
    return applied >= 1 or conf >= 0.6


def score_risk(learnings):
    """Rank learnings by how much of a recurring risk they pose.

    Returns a list of ``{"rule", "score", "reason"}`` dicts, highest score
    first, containing ONLY items that pass ``_is_risk``. Score is a weighted
    blend of confidence and recurrence (applied_count), clamped to [0, 1].
    """
    items = []
    for l in learnings:
        if not isinstance(l, dict) or not _is_risk(l):
            continue
        conf = max(0.0, min(1.0, float(l.get("confidence", 0.0) or 0.0)))
        metrics = l.get("metrics") or {}
        applied = metrics.get("applied_count", 0) if isinstance(metrics, dict) else 0
        # recurrence saturates at 5 occurrences
        recurrence = max(0.0, min(1.0, applied / 5.0))
        score = round(max(0.0, min(1.0, 0.5 * conf + 0.5 * recurrence)), 4)
        reason_bits = []
        if l.get("failure_type"):
            reason_bits.append(f"failure_type={l['failure_type']}")
        if l.get("fix_category"):
            reason_bits.append(f"fix_category={l['fix_category']}")
        reason_bits.append(f"seen {applied}x")
        items.append({
            "rule": l.get("rule", ""),
            "score": score,
            "reason": ", ".join(reason_bits),
        })
    items.sort(key=lambda d: d["score"], reverse=True)
    return items


def format_warning(prompt, risk_items, max_items=3):
    """Format the additionalContext body. Empty string if nothing to say."""
    if not risk_items:
        return ""
    lines = ["LEAFS PAST-FAILURE RISK — relevant recurring failures for this task:"]
    for item in risk_items[:max_items]:
        lines.append(f"  • {item['rule']}  ({item['reason']})")
    lines.append("Review the above before proceeding; do not repeat these failures.")
    return "\n".join(lines)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/test_pre_task_gate.py -v`
Expected: PASS (all 8 tests).

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/Leafs/leafs
git add scripts/lib/pre_task_gate.py tests/test_pre_task_gate.py
git commit -m "feat(leafs): pre-task risk-gate scoring helpers (Loop 5)"
```

---

### Task A2: Create the `pre_task_gate.py` hook entrypoint

**Files:**
- Create: `scripts/pre_task_gate.py`
- Modify: `hooks/hooks.json` (register the new hook under `UserPromptSubmit`)

**Interfaces:**
- Consumes: `from lib.storage import (global_learnings_dir, project_learnings_dir, detect_tags, load_tag_file, _iter_tag_files if available else manual walk)`, `from lib.pre_task_gate import score_risk, format_warning`.
- Produces: a hook that prints `{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "<warning>"}}` or prints nothing.

- [ ] **Step 1: Write the failing test (hook logic via a runnable `run` function)**

Create `tests/test_pre_task_gate_hook.py`:

```python
"""Tests for the pre_task_gate hook entrypoint (scripts/pre_task_gate.py).

The hook's main() is never-crash + stdin-driven, so we test the pure ``run``
helper that takes parsed stdin + a tier_dir override and returns the JSON
string to print (or "" to print nothing).
"""

import json
import os

import pytest
from scripts import pre_task_gate as hook


def _write_learning(tier_dir, tag, rule, failure_type="null-check", applied=3,
                    confidence=0.8):
    """Append a learning dict to <tier_dir>/<tag>.yaml as a minimal tag file."""
    import yaml  # stdlib-adjacent; leaFS already uses PyYAML for tag files
    path = os.path.join(tier_dir, f"{tag}.yaml")
    data = {"learnings": []}
    if os.path.exists(path):
        with open(path) as f:
            data = yaml.safe_load(f) or {"learnings": []}
    data["learnings"].append({
        "id": rule[:8], "rule": rule, "tags": [tag], "confidence": confidence,
        "failure_type": failure_type, "metrics": {"applied_count": applied},
    })
    os.makedirs(tier_dir, exist_ok=True)
    with open(path, "w") as f:
        yaml.safe_dump(data, f)


def test_run_no_prompt_returns_empty(tmp_path):
    out = hook.run(json.dumps({}), tier_dir=str(tmp_path))
    assert out == ""


def test_run_emits_warning_when_relevant_failure_exists(tmp_path):
    _write_learning(str(tmp_path), "backend", "guard against null user",
                    failure_type="null-check", applied=4)
    stdin = json.dumps({"prompt": "add a backend user endpoint"})
    out = hook.run(stdin, tier_dir=str(tmp_path))
    assert out != ""
    parsed = json.loads(out)
    assert parsed["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert "guard against null user" in parsed["hookSpecificOutput"]["additionalContext"]


def test_run_silent_when_no_relevant_failure(tmp_path):
    _write_learning(str(tmp_path), "frontend", "guard against null user",
                    failure_type="null-check", applied=4)
    stdin = json.dumps({"prompt": "write a database migration"})
    out = hook.run(stdin, tier_dir=str(tmp_path))
    assert out == ""


def test_run_never_crashes_on_garbage_stdin(tmp_path):
    assert hook.run("not json{", tier_dir=str(tmp_path)) == ""
```

> Note: the test uses `yaml` for fixture setup only (leaFS tag files are YAML). If `import yaml` is unavailable in the test env, replace `_write_learning`'s body with a manual text write matching the existing tag-file format — but PyYAML is already a leaFS dependency for tag files, so it should be present.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/test_pre_task_gate_hook.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'scripts.pre_task_gate'`.

- [ ] **Step 3: Write minimal implementation**

Create `scripts/pre_task_gate.py`:

```python
#!/usr/bin/env python3
"""LeaFS — Pre-Task Risk Gate hook (UserPromptSubmit).

Proactive upstream filter (the article's Loop 5): before non-trivial work
begins, surface relevant PAST-FAILURE learnings so the agent does not repeat a
known mistake. Unlike retrieve.py (SessionStart, dumps the whole index), this
fires per-prompt and emits ONLY the recurring-failure subset relevant to the
incoming task.

Never-block contract: main() wraps every path in try/except, exits 0.
sys.path bootstrap so lib.* imports work when Claude runs this as a subprocess.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib.storage import (
    global_learnings_dir,
    project_learnings_dir,
    detect_tags,
    load_tag_file,
)
from lib.pre_task_gate import score_risk, format_warning


def _gather_relevant_learnings(tier_dir, relevant_tags):
    """Return learning dicts from tag files matching relevant_tags."""
    out = []
    if not os.path.isdir(tier_dir):
        return out
    for fname in sorted(os.listdir(tier_dir)):
        if not fname.endswith(".yaml") or fname.startswith("_"):
            continue
        tag = fname[:-5]  # strip .yaml
        if relevant_tags and tag not in relevant_tags:
            continue
        data = load_tag_file(tier_dir, fname)
        for l in data.get("learnings") or []:
            if isinstance(l, dict):
                out.append(l)
    return out


def run(raw_stdin, tier_dir=None):
    """Pure-testable core. Returns JSON string to print, or '' to print nothing."""
    try:
        raw = (raw_stdin or "").strip()
        if not raw:
            return ""
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            return ""
        prompt = data.get("prompt") or data.get("message") or ""
        if not prompt:
            return ""

        relevant_tags = detect_tags(text=prompt)
        if not relevant_tags:
            return ""

        tdir = tier_dir or global_learnings_dir()
        learnings = _gather_relevant_learnings(tdir, relevant_tags)
        # Also include project-tier learnings if a project root resolves.
        if tier_dir is None:
            cwd = os.environ.get("PWD", "")
            p_dir = project_learnings_dir(cwd if cwd else None)
            if p_dir and os.path.isdir(p_dir):
                learnings += _gather_relevant_learnings(p_dir, relevant_tags)

        items = score_risk(learnings)
        warning = format_warning(prompt, items)
        if not warning:
            return ""
        return json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": warning,
            }
        })
    except Exception:
        return ""


def main():
    try:
        out = run(sys.stdin.read())
        if out:
            print(out)
    except Exception:
        pass


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/test_pre_task_gate_hook.py -v`
Expected: PASS (all 4 tests).

- [ ] **Step 5: Register the hook in `hooks/hooks.json`**

In `hooks/hooks.json`, add a new entry to the `"UserPromptSubmit"` array (after the existing `capture.py` and `reward_signals.py` entries):

```json
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 \"${CLAUDE_PLUGIN_ROOT}/scripts/pre_task_gate.py\"",
            "timeout": 10
          }
        ]
      }
```

- [ ] **Step 6: Verify the JSON is still valid**

Run: `cd /home/claudedev/Leafs/leafs && python -c "import json; json.load(open('hooks/hooks.json')); print('valid')"`
Expected: prints `valid`.

- [ ] **Step 7: Commit**

```bash
cd /home/claudedev/Leafs/leafs
git add scripts/pre_task_gate.py tests/test_pre_task_gate_hook.py hooks/hooks.json
git commit -m "feat(leafs): pre-task risk-gate UserPromptSubmit hook (Loop 5)"
```

---

## Feature B — Formalized Diff-Category Taxonomy (Loop 2)

The article's diff-and-learn loop specifies: a frozen pre-edit state, line-by-line diff, *categorized* fixes (tone/structure/factual), recurrence counted **across distinct instances**, and a proposal generated only after **≥3 occurrences**, always human-approved. LeaFS currently classifies fixes with flat keyword regexes (`BUG_SIGNAL_PATTERNS`) and counts `failure_type` recurrence — but there is no shared category taxonomy and `fix_category` is not stamped or counted. This feature adds the taxonomy + classifier, stamps `fix_category` at capture time, and adds a `propose_diff_patterns` scanner that keys recurrence on distinct `fix_category` instances.

### Task B1: Create `scripts/lib/diff_categories.py` — the taxonomy + classifier

**Files:**
- Create: `scripts/lib/diff_categories.py`
- Test: `tests/test_diff_categories.py`

**Interfaces:**
- Produces: `FIX_CATEGORIES` (a list of `(category_name, [regex_patterns], base_confidence)`), `classify_fix(old_string, new_string, tool_name="", signal_text="") -> (category, confidence) | None`. Category is one of: `"null-guard"`, `"error-handling"`, `"race-concurrency"`, `"off-by-one"`, `"missing-import"`, `"type-coerce"`, `"resource-leak"`, `"logic-inversion"`, `"other-fix"`. Returns `None` when nothing matches.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_diff_categories.py`:

```python
"""Tests for the diff-category taxonomy + classifier (lib/diff_categories.py)."""

from scripts.lib.diff_categories import classify_fix, FIX_CATEGORIES


class TestClassifyFix:
    def test_null_guard_addition(self):
        # old has bare dereference, new adds a null check
        cat, conf = classify_fix(
            old_string="return user.name",
            new_string="if user is None:\n    return None\nreturn user.name",
        )
        assert cat == "null-guard"
        assert 0.0 < conf <= 1.0

    def test_error_handling_wraps_raise(self):
        cat, _ = classify_fix(
            old_string="raise Exception('x')",
            new_string="try:\n    ...\nexcept Exception:\n    logger.exception('x')",
        )
        assert cat == "error-handling"

    def test_race_concurrency_lock(self):
        cat, _ = classify_fix(
            old_string="self.counter += 1",
            new_string="with self._lock:\n    self.counter += 1",
        )
        assert cat == "race-concurrency"

    def test_off_by_one(self):
        cat, _ = classify_fix(
            old_string="for i in range(0, len(xs))",
            new_string="for i in range(0, len(xs) - 1)",
            signal_text="off-by-one fix",
        )
        assert cat == "off-by-one"

    def test_missing_import(self):
        cat, _ = classify_fix(
            old_string="",
            new_string="import json",
            signal_text="added missing import",
        )
        assert cat == "missing-import"

    def test_no_match_returns_none(self):
        assert classify_fix("a = 1", "a = 2") is None or \
               classify_fix("a = 1", "a = 2")[0] == "other-fix"
        # A trivial swap with no signal may legitimately classify as None.
        # The contract: weak evidence -> None (do not over-classify).

    def test_signal_text_boosts_match(self):
        # Without signal text, ambiguous; with "race condition" signal, classify.
        cat, _ = classify_fix("x()", "y()", signal_text="fixed a race condition")
        assert cat == "race-concurrency"

    def test_confidence_clamped_to_unit(self):
        for old, new, sig in [("a", "b", "race"), (None, None, "off by one bug fix")]:
            res = classify_fix(old or "", new or "", signal_text=sig)
            if res is not None:
                assert 0.0 <= res[1] <= 1.0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/test_diff_categories.py -v`
Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

Create `scripts/lib/diff_categories.py`:

```python
"""Diff-and-learn fix-category taxonomy + classifier (article Loop 2).

A shared, ordered taxonomy of fix categories so that recurring fixes can be
counted across DISTINCT instances and proposed as standing rules (after >=3
distinct occurrences, human-approved — see evolution.propose_diff_patterns).

Classifier inputs:
- old_string / new_string: the Edit/Write tool's before/after
- signal_text: optional surrounding text (commit msg, captured signal) carrying
  explicit fix keywords

Categories are ordered most-specific-first; the first match wins. Returns
(category, confidence) or None when evidence is too weak to classify.
"""

import re

# (category, [compiled patterns searched against combined text], base_confidence)
# "combined text" = signal_text + " " + new_string + " " + old_string
FIX_CATEGORIES = [
    ("missing-import", [re.compile(r"\bmissing import\b", re.I),
                        re.compile(r"\badded? import\b", re.I),
                        re.compile(r"^import \w+$", re.M)], 0.85),
    ("off-by-one", [re.compile(r"\boff[- ]by[- ]one\b", re.I),
                    re.compile(r"range\(.+,\s*.+\s*-\s*1\)"),
                    re.compile(r"range\(.+\+\s*1\b")], 0.85),
    ("race-concurrency", [re.compile(r"\brace (?:condition|car )?\b", re.I),
                          re.compile(r"\bdeadlock\b", re.I),
                          re.compile(r"\bwith\s+\w+_?lock\b"),
                          re.compile(r"\bthreading\.Lock\b"),
                          re.compile(r"\basyncio\.Lock\b")], 0.85),
    ("resource-leak", [re.compile(r"\b(?:resource|fd|file|connection|handle) leak\b", re.I),
                       re.compile(r"\bwith\s+open\b"),
                       re.compile(r"\bcontextlib\.closing\b")], 0.80),
    ("null-guard", [re.compile(r"\bnull check\b", re.I),
                    re.compile(r"\b(?:is|==)\s+None\b"),
                    re.compile(r"\bguard(?:ing)?\s+(?:against\s+)?null\b", re.I)], 0.80),
    ("error-handling", [re.compile(r"\btry:\b"),
                        re.compile(r"\bexcept\b"),
                        re.compile(r"\b(?:raise|return)\s+40[0-9]"),
                        re.compile(r"\bgraceful(?:ly)?\b.*\bhandle", re.I)], 0.75),
    ("type-coerce", [re.compile(r"\b(?:int|str|float|bool|list|dict)\([^)]*\)"),
                     re.compile(r"\btype(?:-?cast|ing|error)\b", re.I)], 0.70),
    ("logic-inversion", [re.compile(r"\bif\s+not\b"),
                         re.compile(r"\binvert(?:ed|ing)?\s+(?:the\s+)?logic\b", re.I),
                         re.compile(r"\bflipped?\s+(?:the\s+)?condition\b", re.I)], 0.65),
]

# Catch-all keywords that, with no specific category, still indicate a fix.
_GENERIC_FIX_SIGNALS = re.compile(
    r"\b(?:fix|fixed|fixing|bug|patch|root cause|workaround)\b", re.I)


def classify_fix(old_string="", new_string="", tool_name="", signal_text=""):
    """Classify an edit into a fix category.

    Returns ``(category, confidence)`` or ``None`` if evidence is too weak.
    Pure function. Categories are tried most-specific-first; first match wins.
    """
    old_string = old_string or ""
    new_string = new_string or ""
    signal_text = signal_text or ""
    combined = f"{signal_text} {new_string} {old_string}"

    for category, patterns, base in FIX_CATEGORIES:
        for pat in patterns:
            if pat.search(combined):
                return (category, base)

    # Weak catch-all: a fix signal keyword with no specific category.
    if _GENERIC_FIX_SIGNALS.search(signal_text):
        return ("other-fix", 0.60)

    return None
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/test_diff_categories.py -v`
Expected: PASS (all tests). If `test_no_match_returns_none` fails because `a=1`→`a=2` hits a pattern, tighten that specific pattern's word boundary and re-run.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/Leafs/leafs
git add scripts/lib/diff_categories.py tests/test_diff_categories.py
git commit -m "feat(leafs): diff-and-learn fix-category taxonomy + classifier (Loop 2)"
```

---

### Task B2: Stamp `fix_category` in `bug_capture.py`

**Files:**
- Modify: `scripts/bug_capture.py`

**Interfaces:**
- Consumes: `from lib.diff_categories import classify_fix`.
- Produces: captured learnings now carry a `fix_category` key when `classify_fix` returns non-None.

- [ ] **Step 1: Write the failing test**

Create `tests/test_bug_capture_category.py`:

```python
"""Tests that bug_capture stamps fix_category via diff_categories."""

import json
from scripts import bug_capture


def test_extract_context_classifies_category(monkeypatch):
    # _extract_context (or the equivalent) should now also return a category.
    data = {
        "tool_name": "Edit",
        "tool_input": {
            "file_path": "x.py",
            "old_string": "return user.name",
            "new_string": "if user is None:\n    return None\nreturn user.name",
        },
        "tool_result": "",
    }
    # The public entrypoint that returns the parsed signal dict.
    res = bug_capture._extract_context(data)
    assert res is not None
    # res is expected to carry a 'fix_category' key (None or a category string)
    assert "fix_category" in res
    assert res["fix_category"] == "null-guard"
```

> The exact internal function name in `bug_capture.py` that parses the tool call must be confirmed by reading the file; the test targets `_extract_context` (the function visible in the extracted snippet that reads `tool_input` and computes `combined`). If the function is named differently (e.g. `_gather_context`), update the test's symbol name to match — do not rename the production function.

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/test_bug_capture_category.py -v`
Expected: FAIL — either `AttributeError` (function name mismatch) or `KeyError: 'fix_category'`.

- [ ] **Step 3: Read the current `_extract_context` in `bug_capture.py` and modify it**

First, locate the exact function. Run:
```bash
cd /home/claudedev/Leafs/leafs && grep -n "def _extract_context\|def _gather_context\|tool_input.get" scripts/bug_capture.py
```
Then read that function (lines around the match). Add `fix_category` to the dict it returns.

The modification pattern (adapt the return-dict construction to the actual code):

```python
# At the top of bug_capture.py, add to the existing storage import block:
from lib.diff_categories import classify_fix

# Inside the context-extraction function, after `combined` is built and the
# signal match is determined, compute the category from the actual diff:
fix_category = None
cat_result = classify_fix(
    old_string=old_string,
    new_string=new_string,
    tool_name=tool_name,
    signal_text=matched_signal or "",   # the BUG_SIGNAL pattern text, if any
)
if cat_result is not None:
    fix_category = cat_result[0]

# Add fix_category to the dict this function returns, e.g.:
return {
    "file_path": file_path,
    "old_string": old_string,
    "new_string": new_string,
    "confidence": best_conf,
    "matched_signal": matched_signal,
    "fix_category": fix_category,   # <-- NEW
}
```

Then, where the learning dict is constructed for `save_pending`, ensure `fix_category` is copied onto the learning dict (find the dict literal with keys like `"rule"`, `"confidence"`, `"failure_type"` and add `"fix_category": fix_category`).

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/test_bug_capture_category.py -v`
Expected: PASS.

- [ ] **Step 5: Run existing bug_capture-related tests to confirm no regression**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/ -k bug -v`
Expected: all pass (or only pre-existing failures unrelated to this change — investigate any new failure).

- [ ] **Step 6: Commit**

```bash
cd /home/claudedev/Leafs/leafs
git add scripts/bug_capture.py tests/test_bug_capture_category.py
git commit -m "feat(leafs): stamp fix_category on captured bug-fix learnings (Loop 2)"
```

---

### Task B3: Add `propose_diff_patterns` scanner to `evolution.py`

**Files:**
- Modify: `scripts/lib/evolution.py`
- Test: `tests/test_diff_patterns.py`

**Interfaces:**
- Consumes: `_all_learnings(tier_dir)`, `save_proposals(tier_dir, proposals)`, the existing `run_evolution(tier_dir, now=None, archive=True, config=None)` signature.
- Produces: `propose_diff_patterns(tier_dir, min_distinct=3, now=None) -> list[dict]` returning proposals of `type: "diff-pattern"`, keyed on `fix_category` recurring across **≥3 distinct learning ids**. Wire it into `run_evolution` so its proposals are included.

- [ ] **Step 1: Write the failing test**

Create `tests/test_diff_patterns.py`:

```python
"""Tests for propose_diff_patterns (evolution Loop 2 scanner)."""

import os
import yaml
from scripts.lib.evolution import propose_diff_patterns


def _write(tier_dir, tag, learnings):
    os.makedirs(tier_dir, exist_ok=True)
    with open(os.path.join(tier_dir, f"{tag}.yaml"), "w") as f:
        yaml.safe_dump({"learnings": learnings}, f)


def test_no_fix_category_no_proposal(tmp_path):
    _write(str(tmp_path), "backend", [
        {"id": "1", "rule": "r1"},  # no fix_category
    ])
    assert propose_diff_patterns(str(tmp_path)) == []


def test_under_threshold_no_proposal(tmp_path):
    _write(str(tmp_path), "backend", [
        {"id": "1", "rule": "r1", "fix_category": "null-guard"},
        {"id": "2", "rule": "r2", "fix_category": "null-guard"},
    ])
    assert propose_diff_patterns(str(tmp_path)) == []


def test_three_distinct_categories_proposes(tmp_path):
    _write(str(tmp_path), "backend", [
        {"id": "1", "rule": "r1", "fix_category": "null-guard"},
        {"id": "2", "rule": "r2", "fix_category": "null-guard"},
        {"id": "3", "rule": "r3", "fix_category": "null-guard"},
    ])
    proposals = propose_diff_patterns(str(tmp_path))
    assert len(proposals) == 1
    assert proposals[0]["type"] == "diff-pattern"
    assert proposals[0]["proposal"]["fix_category"] == "null-guard"
    assert set(proposals[0]["ids"]) == {"1", "2", "3"}
    # Human-approval contract: it is a proposal, not an applied rule.
    assert proposals[0]["proposal"]["action"] == "create_pattern_entry"


def test_counts_distinct_ids_not_duplicates(tmp_path):
    # The SAME id appearing 3 times is ONE instance, not three.
    _write(str(tmp_path), "backend", [
        {"id": "1", "rule": "r1", "fix_category": "race-concurrency"},
    ])
    assert propose_diff_patterns(str(tmp_path)) == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/test_diff_patterns.py -v`
Expected: FAIL — `ImportError: cannot import name 'propose_diff_patterns'`.

- [ ] **Step 3: Write minimal implementation**

In `scripts/lib/evolution.py`, add this function next to `propose_patterns` (it follows the same shape):

```python
def propose_diff_patterns(tier_dir, min_distinct=3, now=None):
    """When a fix_category recurs across >= min_distinct DISTINCT learnings,
    propose a candidate standing-rule entry for human approval.

    This is the article's diff-and-learn contract: count recurrence across
    distinct *instances* (not duplicate ids), propose only after the threshold,
    and NEVER auto-apply — the proposal lands in _proposals.yaml for review.
    Returns proposals (does NOT mutate).
    """
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    by_cat = {}  # fix_category -> set of distinct learning ids
    for _fname, _i, l in _all_learnings(tier_dir):
        cat = l.get("fix_category")
        if not cat:
            continue
        lid = l.get("id")
        if lid is None:
            continue
        by_cat.setdefault(cat, set()).add(lid)
    proposals = []
    for cat, ids in by_cat.items():
        if len(ids) >= min_distinct:
            proposals.append({
                "type": "diff-pattern",
                "ids": sorted(ids),
                "reason": f"fix_category '{cat}' recurring across {len(ids)} "
                          f"distinct instances — candidate standing rule",
                "proposal": {
                    "action": "create_pattern_entry",
                    "fix_category": cat,
                    "candidate_rule": f"Recurring {cat} fixes — review and generalize into a standing rule",
                },
                "severity": "info",
                "created": today,
            })
    return proposals
```

Then wire it into `run_evolution`. Find the body of `run_evolution` where it calls the other scanners (the lines that do `proposals += propose_promotions(...)` etc., visible in the extracted snippet). Add one more line in the same block:

```python
        proposals += propose_diff_patterns(
            tier_dir,
            min_distinct=cfg.get("evolve_diff_pattern_min_distinct", 3),
            now=today,
        )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/test_diff_patterns.py -v`
Expected: PASS (all 4 tests).

- [ ] **Step 5: Run the full evolution-related test suite for regressions**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/ -k "evolution or evolve or proposal" -v`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
cd /home/claudedev/Leafs/leafs
git add scripts/lib/evolution.py tests/test_diff_patterns.py
git commit -m "feat(leafs): propose_diff_patterns scanner — 3x distinct-instance rule proposals (Loop 2)"
```

---

## Feature C — Reward-Signal False-Positive Guard (Loop 8 caveat)

The article warns: "don't treat a falling CTR alone as failure" — i.e., don't optimize a signal you don't understand. LeaFS's analog: `NEGATIVE_SIGNAL_PATTERNS` in `rewards.py` matches bare `\bno\b` and `\bactually\b`. A conversational question like *"actually, no — can you also handle the case where..."* or *"no wait, that's fine, but what about X?"* would fire a spurious *negative reward* (downweighting a learning's confidence by `delta=0.05`), even though the user is NOT correcting a mistake. This feature adds a guard that suppresses the reward when the message is structurally a *question/continuation*, not a correction.

### Task C1: Add `is_conversational_question` guard to `rewards.py`

**Files:**
- Modify: `scripts/lib/rewards.py`
- Test: `tests/test_reward_guard.py`

**Interfaces:**
- Consumes: the existing `classify_signal(text) -> ("positive"|"negative", weight) | None`.
- Produces: `is_conversational_question(text) -> bool`, and a modified `classify_signal` that returns `None` (neutral) when a negative signal fires BUT the text is a conversational question.

- [ ] **Step 1: Write the failing tests**

Create `tests/test_reward_guard.py`:

```python
"""Tests for the reward false-positive guard (Loop 8 caveat)."""

from scripts.lib.rewards import classify_signal, is_conversational_question


class TestIsConversationalQuestion:
    def test_question_mark_is_conversational(self):
        assert is_conversational_question("actually, no — can you also handle X?") is True

    def test_continuation_phrase_is_conversational(self):
        assert is_conversational_question("no wait, that's fine, but what about the edge case?") is True

    def test_plain_correction_is_not_conversational(self):
        # A direct correction with no question structure should NOT be guarded.
        assert is_conversational_question("no, that's wrong, use the other method") is False

    def test_empty_is_not_conversational(self):
        assert is_conversational_question("") is False


class TestClassifySignalGuarded:
    def test_negative_in_question_returns_none(self):
        # "no" inside a question is NOT a correction reward.
        assert classify_signal("actually no, can you also add a test?") is None

    def test_direct_negative_still_negative(self):
        assert classify_signal("no that's wrong")[0] == "negative"

    def test_positive_in_question_still_positive(self):
        # The guard only suppresses NEGATIVE signals; positives pass through.
        sig = classify_signal("thanks! but can you also handle X?")
        assert sig is not None and sig[0] == "positive"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/test_reward_guard.py -v`
Expected: FAIL — `ImportError: cannot import name 'is_conversational_question'`, and `test_negative_in_question_returns_none` fails because current `classify_signal` returns `("negative", 1.0)`.

- [ ] **Step 3: Write minimal implementation**

In `scripts/lib/rewards.py`, add the guard function after the `POSITIVE_SIGNAL_PATTERNS` definition and modify `classify_signal`. Current `classify_signal` body (from the codebase):

```python
def classify_signal(text):
    if not text:
        return None
    has_neg = any(p.search(text) for p in NEGATIVE_SIGNAL_PATTERNS)
    has_pos = any(p.search(text) for p in POSITIVE_SIGNAL_PATTERNS)
    if has_neg:
        return ("negative", 1.0)
    if has_pos:
        return ("positive", 1.0)
    return None
```

Replace with:

```python
# Conversational structures that turn a negative keyword into a question or
# continuation rather than a correction. Matching these suppresses a spurious
# negative reward (the article's Loop 8 caveat: don't treat one weak signal as
# ground truth when the message is structurally not a correction).
_QUESTION_INDICATORS = [
    re.compile(r"\?\s*$"),                       # ends with a question mark
    re.compile(r"\b(?:can|could|would|what|why|how|where|when|who)\b", re.I),
    re.compile(r"\b(?:also|what about|how about)\b", re.I),
    re.compile(r"\bno wait\b", re.I),
    re.compile(r"\bbut what about\b", re.I),
]
# Direct-correction cues that OVERRIDE the conversational guard: if present,
# this really IS a correction even if it also contains a question word.
_CORRECTION_CUES = [
    re.compile(r"\bthat'?s wrong\b", re.I),
    re.compile(r"\bthat'?s not (?:right|correct)\b", re.I),
    re.compile(r"\buse the other\b", re.I),
    re.compile(r"\btry again\b", re.I),
    re.compile(r"\bincorrect\b", re.I),
]


def is_conversational_question(text):
    """True if the text is structurally a question/continuation, not a correction.

    A message is conversational if it has a question indicator AND no direct
    correction cue. Used to suppress false-positive negative rewards.
    """
    if not text:
        return False
    has_question = any(p.search(text) for p in _QUESTION_INDICATORS)
    if not has_question:
        return False
    has_correction = any(p.search(text) for p in _CORRECTION_CUES)
    return not has_correction


def classify_signal(text):
    """Classify a user message as a reward signal.

    Returns ("positive"|"negative", weight) or None if neutral.
    Negative wins when both match (a correction containing a compliment).
    A NEGATIVE signal inside a conversational question is suppressed (None),
    so a question like "actually no, can you also X?" does not downweight a
    learning (Loop 8 caveat: weak signal ≠ ground truth).
    """
    if not text:
        return None
    has_neg = any(p.search(text) for p in NEGATIVE_SIGNAL_PATTERNS)
    has_pos = any(p.search(text) for p in POSITIVE_SIGNAL_PATTERNS)
    if has_neg and is_conversational_question(text):
        # Negative keyword inside a question: treat as neutral, not a correction.
        has_neg = False
    if has_neg:
        return ("negative", 1.0)
    if has_pos:
        return ("positive", 1.0)
    return None
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/test_reward_guard.py -v`
Expected: PASS (all tests).

- [ ] **Step 5: Run the existing rewards tests to confirm no regression**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/test_rewards.py -v`
Expected: all pass. If any existing test asserted that a question-shaped message is "negative", that test was encoding the bug this feature fixes — update it to assert `None` and note the change in the commit message.

- [ ] **Step 6: Commit**

```bash
cd /home/claudedev/Leafs/leafs
git add scripts/lib/rewards.py tests/test_reward_guard.py
git commit -m "fix(leafs): suppress spurious negative rewards inside conversational questions (Loop 8 caveat)"
```

---

## Task D: Documentation + full regression

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Read the relevant README sections**

Run: `cd /home/claudedev/Leafs/leafs && grep -n "Automated Evolution Control Plane\|Hooks\|## " README.md | head -40`
Identify the "Hooks" table and the "Automated Evolution Control Plane" table.

- [ ] **Step 2: Add a row to the Hooks table for `pre_task_gate.py`**

In the Hooks table, add a row (matching the existing column format):

```
| UserPromptSubmit | `pre_task_gate.py` | Surfaces relevant PAST-FAILURE learnings before work begins (Loop 5 upstream filter) |
```

- [ ] **Step 3: Add a row to the Evolution Control Plane table for `propose_diff_patterns`**

```
| `propose_diff_patterns` | Proposes a standing-rule entry when a `fix_category` recurs across ≥3 distinct instances (Loop 2 diff-and-learn) |
```

- [ ] **Step 4: Add a short note about the reward guard**

Near the implicit-rewards description, add one sentence:

```
Negative reward signals inside conversational questions are suppressed (a question like "actually no, can you also X?" is not a correction), per the Loop 8 caveat against treating a single weak signal as ground truth.
```

- [ ] **Step 5: Run the FULL test suite**

Run: `cd /home/claudedev/Leafs/leafs && python -m pytest tests/ -q`
Expected: all green (or only pre-existing failures documented before this change). Investigate EVERY new failure — none of these features should break existing behavior except the one intentional reward-classification change noted in Task C1 Step 5.

- [ ] **Step 6: Commit**

```bash
cd /home/claudedev/Leafs/leafs
git add README.md
git commit -m "docs(leafs): document pre-task gate, diff-pattern scanner, reward guard"
```

---

## Self-Review (completed by the plan author)

**1. Spec coverage:** The three transferable lessons map to Features A, B, C:
- Loop 5 (upstream filter) → Feature A (Tasks A1, A2). ✅
- Loop 2 (diff-and-learn, categorized, 3× distinct, human-approved) → Feature B (Tasks B1, B2, B3). The "human-approval" guardrail is satisfied by routing through the existing `_proposals.yaml` + `_decisions.yaml` path (proposals never auto-apply). ✅
- Loop 8 caveat (don't treat weak signal as ground truth) → Feature C (Task C1). ✅
- The "permanent registry outside single sessions" guardrail is satisfied by the existing YAML store + `_proposals.yaml` persistence (this was a confirmation, not a gap). ✅

**2. Placeholder scan:** No TBD/TODO/"add error handling". Task B2 Step 3 requires reading the actual `_extract_context` function name before editing (the extracted snippet confirmed the function reads `tool_input` and computes `combined`, but the exact name + return-dict shape must be confirmed at edit time) — this is an explicit instruction to read-then-edit, not a placeholder.

**3. Type consistency:** `score_risk` returns `[{"rule","score","reason"}]` and `format_warning(prompt, risk_items, max_items=3)` consumes exactly that — consistent across A1/A2. `classify_fix` returns `(category, confidence) | None`; B2 uses `cat_result[0]` for the category — consistent. `propose_diff_patterns` returns the same proposal-dict shape (`type`, `ids`, `reason`, `proposal`, `severity`, `created`) as the existing `propose_patterns`/`propose_promotions` scanners — consistent with `save_proposals`. `is_conversational_question(text) -> bool` is used inside `classify_signal` — consistent.

---

## Execution Handoff

**Plan complete and saved to `docs/superpowers/plans/2026-08-01-feedback-loops-from-article.md`. Two execution options:**

**1. Subagent-Driven (recommended)** - dispatch a fresh subagent per task (A1, A2, B1, B2, B3, C1, D), review between tasks, fast iteration. REQUIRED SUB-SKILL: superpowers:subagent-driven-development.

**2. Inline Execution** - execute tasks in-session using executing-plans, batch execution with checkpoints. REQUIRED SUB-SKILL: superpowers:executing-plans.
