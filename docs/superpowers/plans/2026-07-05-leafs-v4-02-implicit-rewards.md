# LeaFS v4 — Implicit Reward Signals Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Capture implicit success/failure signals from the user's messages (duplicate questions, "no/wrong/actually", "thanks/perfect/that works", pasted corrections, "you already told me this") and feed them into each entry's confidence + a rolling reward window — without any extra user action.

**Architecture:** A pure-logic module `scripts/lib/rewards.py` owns signal classification, the rolling `reward_window` per learning, confidence adjustment, and duplicate-question detection. A new `UserPromptSubmit` hook `scripts/reward_signals.py` reads the prompt, classifies the signal, and attributes it to tag-matched learnings (the same tag set `retrieve.py` uses for contextual injection) via a `record_reward` persistence helper that mirrors the existing `record_application` file-walk. Signals append to a learning's `reward_window` (capped list) and nudge `confidence` by ±delta (clamped 0..1). `dynamic_accuracy` (successes ÷ (successes+failures) over the window) is computed on demand — it is read in later plans (control plane, retrieval ranking), not stored.

**Tech Stack:** Python 3 stdlib, pytest, Claude Code `UserPromptSubmit` hook. Reuses `storage.find_similar`/word-set Jaccard for duplicate-question detection.

---

## Shared Design Decisions (read before any task)

1. **Attribution = tag match.** Reward signals apply to learnings whose tags match the current prompt (cap `reward_attribution_max`, default 5). This is the same tag set `retrieve.py` uses, so signals land on the entries that would have been injected. MVP — a future plan may track exact injected IDs.
2. **Two bookkept fields, both on the learning dict:** `reward_window` (list of `{signal, weight, at}`, capped) and `confidence` (adjusted ±delta). Existing `metrics.successes`/`metrics.failures` are also bumped for compatibility with the existing `_success_rate` and `stats.py` dashboard.
3. **`dynamic_accuracy` is computed, not stored.** Pure function over `reward_window`. Returning it on every write would just duplicate data.
4. **No double-counting with capture.** `capture.py` already writes a *new* learning on corrections. Reward signals *adjust confidence on existing* learnings — they never create entries.
5. **Silent hook.** `reward_signals.py` prints nothing on success (exit 0), like `consolidate.py`. It must never raise — wrap everything in try/except.
6. **Duplicate-question detection is session-scoped.** State lives in `~/.claude/learnings/.session_questions.json` (capped list of recent normalized prompts). A duplicate fires one negative signal.

---

## File Structure

**Create:**
- `scripts/lib/rewards.py` — signal patterns, `classify_signal`, `apply_reward_to_learning`, `record_reward`, `dynamic_accuracy`, `detect_duplicate_question`, `normalize_question`.
- `scripts/reward_signals.py` — `UserPromptSubmit` hook.
- `tests/test_rewards.py` — pure-logic tests.
- `tests/test_reward_signals.py` — hook integration tests.

**Modify:**
- `hooks/hooks.json` — register `reward_signals.py` on `UserPromptSubmit` (after the existing `capture.py` entry).
- `scripts/lib/config.py` — add reward config keys to `CONFIG_DEFAULTS`.
- `README.md` — new "Implicit Reward Signals" subsection.

---

## Task 1: Reward core logic (`lib/rewards.py`)

**Files:**
- Create: `scripts/lib/rewards.py`
- Test: `tests/test_rewards.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_rewards.py`:

```python
"""Tests for implicit reward-signal logic (lib/rewards.py)."""

import pytest
from scripts.lib.rewards import (
    classify_signal,
    apply_reward_to_learning,
    dynamic_accuracy,
    detect_duplicate_question,
    normalize_question,
    NEGATIVE_SIGNAL_PATTERNS,
    POSITIVE_SIGNAL_PATTERNS,
)


class TestClassifySignal:
    def test_negative_no_wrong(self):
        assert classify_signal("no that's wrong")[0] == "negative"

    def test_negative_actually(self):
        assert classify_signal("actually use the other one")[0] == "negative"

    def test_negative_try_again(self):
        assert classify_signal("try again")[0] == "negative"

    def test_positive_thanks(self):
        assert classify_signal("thanks that works")[0] == "positive"

    def test_positive_perfect(self):
        assert classify_signal("perfect")[0] == "positive"

    def test_positive_that_works(self):
        assert classify_signal("that works great")[0] == "positive"

    def test_neutral_returns_none(self):
        assert classify_signal("what time is it") is None

    def test_negative_outranks_positive_when_both(self):
        # "no" present → negative wins even if a positive word appears
        sig, _ = classify_signal("no, perfect is wrong here")
        assert sig == "negative"


class TestApplyReward:
    def _learning(self, conf=0.5):
        return {"id": "L1", "rule": "r", "confidence": conf,
                "metrics": {"successes": 0, "failures": 0, "applied_count": 0},
                "reward_window": []}

    def test_positive_increases_confidence(self):
        l = self._learning(0.5)
        apply_reward_to_learning(l, "positive", delta=0.05)
        assert l["confidence"] == pytest.approx(0.55)

    def test_negative_decreases_confidence(self):
        l = self._learning(0.5)
        apply_reward_to_learning(l, "negative", delta=0.05)
        assert l["confidence"] == pytest.approx(0.45)

    def test_confidence_clamped_at_1(self):
        l = self._learning(0.98)
        apply_reward_to_learning(l, "positive", delta=0.05)
        assert l["confidence"] == 1.0

    def test_confidence_clamped_at_0(self):
        l = self._learning(0.02)
        apply_reward_to_learning(l, "negative", delta=0.05)
        assert l["confidence"] == 0.0

    def test_appends_to_reward_window(self):
        l = self._learning()
        apply_reward_to_learning(l, "positive")
        assert len(l["reward_window"]) == 1
        assert l["reward_window"][0]["signal"] == "positive"

    def test_window_capped(self):
        l = self._learning()
        for _ in range(15):
            apply_reward_to_learning(l, "positive", window_size=10)
        assert len(l["reward_window"]) == 10

    def test_positive_bumps_successes_metric(self):
        l = self._learning()
        apply_reward_to_learning(l, "positive")
        assert l["metrics"]["successes"] == 1

    def test_negative_bumps_failures_metric(self):
        l = self._learning()
        apply_reward_to_learning(l, "negative")
        assert l["metrics"]["failures"] == 1


class TestDynamicAccuracy:
    def test_empty_window_returns_none(self):
        assert dynamic_accuracy({"reward_window": []}) is None

    def test_all_positive_is_1(self):
        l = {"reward_window": [{"signal": "positive"}, {"signal": "positive"}]}
        assert dynamic_accuracy(l) == 1.0

    def test_all_negative_is_0(self):
        l = {"reward_window": [{"signal": "negative"}]}
        assert dynamic_accuracy(l) == 0.0

    def test_mixed(self):
        l = {"reward_window": [
            {"signal": "positive"}, {"signal": "positive"},
            {"signal": "negative"}]}
        assert dynamic_accuracy(l) == pytest.approx(2 / 3)


class TestDuplicateQuestion:
    def test_first_question_not_duplicate(self):
        assert detect_duplicate_question([], "how do i fix the bug") is False

    def test_near_identical_is_duplicate(self):
        prev = ["how do i fix the login bug"]
        assert detect_duplicate_question(prev, "how do i fix the login bug?", threshold=0.7) is True

    def test_unrelated_not_duplicate(self):
        prev = ["how do i fix the login bug"]
        assert detect_duplicate_question(prev, "what is the weather", threshold=0.7) is False

    def test_normalize_lowercases_and_strips_punct(self):
        assert normalize_question("  Fix The BUG?? ") == "fix the bug"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_rewards.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.lib.rewards'`.

- [ ] **Step 3: Implement `scripts/lib/rewards.py`**

Create `scripts/lib/rewards.py`:

```python
"""Implicit reward-signal logic for LeaFS v4.

Detects positive/negative signals in user messages, attributes them to
tag-matched learnings by adjusting confidence + a rolling reward_window,
and detects duplicate questions (negative signal: prior answer unhelpful).

Pure functions where possible; record_reward handles persistence by
walking tag files (mirrors lifecycle.record_application).
"""

import os
import re

# Negative signals: correction/override words. Order matters — checked first.
NEGATIVE_SIGNAL_PATTERNS = [
    re.compile(r"\bno\b[\s,;.]{0,3}", re.I),
    re.compile(r"\bwrong\b", re.I),
    re.compile(r"\bincorrect\b", re.I),
    re.compile(r"\bactually\b", re.I),
    re.compile(r"\btry again\b", re.I),
    re.compile(r"\bthat'?s not (?:right|correct|it)\b", re.I),
    re.compile(r"\bnot (?:that|what|it)\b", re.I),
    re.compile(r"\byou already (?:told|said) me\b", re.I),
]

# Positive signals: acceptance/ thanks.
POSITIVE_SIGNAL_PATTERNS = [
    re.compile(r"\bthanks\b", re.I),
    re.compile(r"\bthank you\b", re.I),
    re.compile(r"\bperfect\b", re.I),
    re.compile(r"\bthat works\b", re.I),
    re.compile(r"\bgreat\b", re.I),
    re.compile(r"\b(?:looks?|sounds) good\b", re.I),
    re.compile(r"\bexactly\b", re.I),
    re.compile(r"\b(?:shipped|merged|done)\b", re.I),
]


def classify_signal(text):
    """Classify a user message as a reward signal.

    Returns ("positive"|"negative", weight) or None if neutral.
    Negative wins when both match (a correction containing a compliment).
    """
    if not text:
        return None
    has_neg = any(p.search(text) for p in NEGATIVE_SIGNAL_PATTERNS)
    has_pos = any(p.search(text) for p in POSITIVE_SIGNAL_PATTERNS)
    if has_neg:
        return ("negative", 1.0)
    if has_pos:
        return ("positive", 1.0)
    return None


def apply_reward_to_learning(learning, signal, delta=0.05, window_size=10,
                             weight=1.0, now=None):
    """Apply a reward signal to a learning dict (mutates in place).

    - appends {signal, weight, at} to reward_window (capped to window_size)
    - bumps metrics.successes / .failures + .applied_count
    - adjusts confidence by +/- delta (clamped 0..1)
    """
    from scripts.lib.lifecycle import _ensure_metrics  # reuse coercion

    metrics = _ensure_metrics(learning)
    window = learning.get("reward_window")
    if not isinstance(window, list):
        window = []
        learning["reward_window"] = window

    window.append({"signal": signal, "weight": weight, "at": now})
    if len(window) > window_size:
        del window[: len(window) - window_size]

    metrics["applied_count"] = metrics.get("applied_count", 0) + 1
    if signal == "positive":
        metrics["successes"] = metrics.get("successes", 0) + 1
        learning["confidence"] = min(1.0, float(learning.get("confidence", 0.5)) + delta)
    else:
        metrics["failures"] = metrics.get("failures", 0) + 1
        learning["confidence"] = max(0.0, float(learning.get("confidence", 0.5)) - delta)
    learning["last_seen_at"] = now or learning.get("last_seen_at")


def dynamic_accuracy(learning):
    """Share of positive signals in reward_window. None if empty."""
    window = learning.get("reward_window") or []
    if not window:
        return None
    pos = sum(1 for e in window if e.get("signal") == "positive")
    total = len(window)
    return pos / total if total else None


def _word_set(text):
    return set(re.findall(r"[a-z0-9_]+", (text or "").lower()))


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def normalize_question(text):
    """Lowercase, keep words only, collapse whitespace."""
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))


def detect_duplicate_question(prior_questions, current_text, threshold=0.75):
    """True if current_text is >= threshold Jaccard-similar to a prior question.

    prior_questions: list of raw prior question strings.
    """
    if not prior_questions or not current_text:
        return False
    cur = _word_set(normalize_question(current_text))
    if not cur:
        return False
    for q in prior_questions:
        sim = _jaccard(cur, _word_set(normalize_question(q)))
        if sim >= threshold:
            return True
    return False


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

_NON_TAG_FILES = ("index.yaml", "pending.yaml", "_uncategorized.yaml",
                  "_archive.yaml", "config.yaml", "leafs-config.yaml",
                  "patterns.yaml")


def _read_json(path):
    import json
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return None


def _write_json(path, data):
    import json
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def record_reward(tier_dir, learning_ids, signal, now=None,
                  delta=0.05, window_size=10, weight=1.0):
    """Apply a reward signal to every learning whose id is in learning_ids.

    Walks tag files like lifecycle.record_application. Returns count updated.
    Never raises.
    """
    import json
    if not learning_ids or not signal:
        return 0
    target = set(learning_ids)
    try:
        filenames = os.listdir(tier_dir)
    except OSError:
        return 0

    updated = 0
    for fname in filenames:
        if not fname.endswith(".yaml") or fname in _NON_TAG_FILES:
            continue
        path = os.path.join(tier_dir, fname)
        tag_data = _read_json(path)
        learnings = tag_data.get("learnings") if isinstance(tag_data, dict) else None
        if not isinstance(learnings, list):
            continue
        changed = False
        for l in learnings:
            if l.get("id") in target:
                apply_reward_to_learning(l, signal, delta=delta,
                                         window_size=window_size, weight=weight, now=now)
                changed = True
                updated += 1
        if changed:
            _write_json(path, tag_data)
    return updated
```

- [ ] **Step 4: Run reward tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_rewards.py -v`
Expected: PASS — all reward tests green.

- [ ] **Step 5: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/rewards.py tests/test_rewards.py
git commit -m "feat(leafs): add implicit reward-signal core logic

lib/rewards.py: classify_signal, apply_reward_to_learning (confidence
+/- delta, clamped; reward_window capped; metrics bumped), dynamic_accuracy,
detect_duplicate_question (Jaccard), record_reward persistence."
```

---

## Task 2: Wire reward config keys

**Files:**
- Modify: `scripts/lib/config.py` (`CONFIG_DEFAULTS`)

- [ ] **Step 1: Add reward keys to `CONFIG_DEFAULTS`**

In `scripts/lib/config.py`, inside `CONFIG_DEFAULTS`, add (after the secret-redaction block):

```python
    # NEW: Implicit reward signals
    "rewards_enabled": True,
    "reward_window_size": 10,
    "reward_confidence_delta": 0.05,
    "reward_attribution_max": 5,
    "duplicate_question_threshold": 0.75,
    "session_question_window": 20,
```

- [ ] **Step 2: Verify config loads**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -c "from scripts.lib.config import CONFIG_DEFAULTS as c; assert c['rewards_enabled'] and c['reward_window_size']==10; print('ok')"`
Expected: prints `ok`.

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_config.py -q`
Expected: PASS — no regression.

- [ ] **Step 3: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/lib/config.py
git commit -m "feat(leafs): add reward-signal config keys"
```

---

## Task 3: Reward-signal hook (`reward_signals.py`)

**Files:**
- Create: `scripts/reward_signals.py`
- Modify: `hooks/hooks.json`
- Test: `tests/test_reward_signals.py`

- [ ] **Step 1: Write the failing integration test**

Create `tests/test_reward_signals.py`:

```python
"""Integration tests for the reward_signals UserPromptSubmit hook."""

import os
import json
import tempfile
from unittest import mock
from scripts import reward_signals


def _seed_tier(tmp, tag="backend", lid="L1", conf=0.5):
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "backend.yaml"), "w") as f:
        json.dump({"tag": tag, "learnings": [
            {"id": lid, "rule": "r", "confidence": conf, "tags": [tag],
             "metrics": {"successes": 0, "failures": 0, "applied_count": 0},
             "reward_window": []}]}, f)
    with open(os.path.join(tmp, "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {tag: {"file": "backend.yaml"}}}, f)
    return tmp


class TestHookMain:
    def test_negative_signal_lowers_confidence_of_tag_matched_entry(self, capsys):
        with tempfile.TemporaryDirectory() as tmp:
            _seed_tier(tmp)
            state = os.path.join(tmp, ".session_questions.json")
            payload = {"prompt": "no that's wrong, fix it"}
            with mock.patch.object(reward_signals, "global_learnings_dir", return_value=tmp), \
                 mock.patch.object(reward_signals, "project_learnings_dir", return_value=None), \
                 mock.patch.object(reward_signals, "_state_file", return_value=state), \
                 mock.patch.object(reward_signals, "detect_tags", return_value=["backend"]):
                reward_signals.run(json.dumps(payload))
            with open(os.path.join(tmp, "backend.yaml")) as f:
                data = json.load(f)
            assert data["learnings"][0]["confidence"] < 0.5
            assert data["learnings"][0]["metrics"]["failures"] == 1

    def test_positive_signal_raises_confidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            _seed_tier(tmp)
            state = os.path.join(tmp, ".session_questions.json")
            with mock.patch.object(reward_signals, "global_learnings_dir", return_value=tmp), \
                 mock.patch.object(reward_signals, "project_learnings_dir", return_value=None), \
                 mock.patch.object(reward_signals, "_state_file", return_value=state), \
                 mock.patch.object(reward_signals, "detect_tags", return_value=["backend"]):
                reward_signals.run(json.dumps({"prompt": "perfect, thanks"}))
            with open(os.path.join(tmp, "backend.yaml")) as f:
                data = json.load(f)
            assert data["learnings"][0]["confidence"] > 0.5

    def test_neutral_message_does_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            _seed_tier(tmp)
            state = os.path.join(tmp, ".session_questions.json")
            with mock.patch.object(reward_signals, "global_learnings_dir", return_value=tmp), \
                 mock.patch.object(reward_signals, "project_learnings_dir", return_value=None), \
                 mock.patch.object(reward_signals, "_state_file", return_value=state), \
                 mock.patch.object(reward_signals, "detect_tags", return_value=[]):
                reward_signals.run(json.dumps({"prompt": "what time is it"}))
            with open(os.path.join(tmp, "backend.yaml")) as f:
                data = json.load(f)
            assert data["learnings"][0]["confidence"] == 0.5  # unchanged

    def test_duplicate_question_fires_negative(self):
        with tempfile.TemporaryDirectory() as tmp:
            _seed_tier(tmp)
            state = os.path.join(tmp, ".session_questions.json")
            with open(state, "w") as f:
                json.dump(["how do i fix the login bug"], f)
            with mock.patch.object(reward_signals, "global_learnings_dir", return_value=tmp), \
                 mock.patch.object(reward_signals, "project_learnings_dir", return_value=None), \
                 mock.patch.object(reward_signals, "_state_file", return_value=state), \
                 mock.patch.object(reward_signals, "detect_tags", return_value=["backend"]):
                reward_signals.run(json.dumps({"prompt": "how do i fix the login bug?"}))
            with open(os.path.join(tmp, "backend.yaml")) as f:
                data = json.load(f)
            # duplicate → negative reward applied
            assert data["learnings"][0]["metrics"]["failures"] == 1
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_reward_signals.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts.reward_signals'`.

- [ ] **Step 3: Implement `scripts/reward_signals.py`**

Create `scripts/reward_signals.py`:

```python
"""LeaFS reward-signal hook (UserPromptSubmit).

Reads the user's prompt, detects implicit reward signals (positive/negative
words, duplicate questions), and attributes them to tag-matched learnings
via lib.rewards.record_reward. Silent on success; never raises.
"""

import json
import os
import sys

from scripts.lib import storage
from scripts.lib.storage import global_learnings_dir, project_learnings_dir, detect_tags
from scripts.lib.config import load_config
from scripts.lib.rewards import (
    classify_signal, detect_duplicate_question, record_reward,
)


def _state_file():
    return os.path.join(global_learnings_dir(), ".session_questions.json")


def _load_question_state(path):
    try:
        with open(path) as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
    except (FileNotFoundError, ValueError):
        pass
    return []


def _append_question_state(path, text, window):
    prior = _load_question_state(path)
    prior.append(text)
    prior = prior[-window:]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(prior, f)


def _collect_ids_for_tags(tier_dir, tags, cap):
    """Return up to `cap` learning ids whose tags intersect `tags`."""
    if not tags or not tier_dir:
        return []
    target = set(tags)
    ids = []
    try:
        filenames = os.listdir(tier_dir)
    except OSError:
        return ids
    for fname in filenames:
        if not fname.endswith(".yaml"):
            continue
        if fname in ("index.yaml", "pending.yaml", "_uncategorized.yaml",
                     "_archive.yaml", "config.yaml", "leafs-config.yaml",
                     "patterns.yaml"):
            continue
        try:
            with open(os.path.join(tier_dir, fname)) as f:
                data = json.load(f)
        except (FileNotFoundError, ValueError):
            continue
        for l in data.get("learnings") or []:
            lt = set(l.get("tags") or l.get("domains") or [])
            if lt & target:
                if l.get("id"):
                    ids.append(l["id"])
                if len(ids) >= cap:
                    return ids
    return ids


def run(raw_stdin):
    """Entry point that takes the raw stdin string (testable)."""
    try:
        data = json.loads(raw_stdin) if raw_stdin else {}
    except (json.JSONDecodeError, ValueError):
        return
    prompt = (data.get("prompt") or data.get("message") or "").strip()
    if not prompt:
        return

    cfg = load_config()
    if not cfg.get("rewards_enabled", True):
        return

    delta = cfg.get("reward_confidence_delta", 0.05)
    window = cfg.get("reward_window_size", 10)
    cap = cfg.get("reward_attribution_max", 5)
    dup_thresh = cfg.get("duplicate_question_threshold", 0.75)
    qwindow = cfg.get("session_question_window", 20)

    tags = detect_tags(text=prompt) or []

    signal = classify_signal(prompt)

    # Duplicate-question detection — independent signal source.
    state_path = _state_file()
    prior = _load_question_state(state_path)
    is_dup = detect_duplicate_question(prior, prompt, threshold=dup_thresh)
    _append_question_state(state_path, prompt, qwindow)

    if is_dup:
        signal = ("negative", 1.0)  # prior answer was unhelpful
    if not signal:
        return

    g_dir = global_learnings_dir()
    p_dir = project_learnings_dir(os.environ.get("PWD") or None)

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


def main():
    try:
        run(sys.stdin.read())
    except Exception:
        pass  # never crash the hook


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run the integration tests to verify they pass**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_reward_signals.py -v`
Expected: PASS — all 4 tests green.

- [ ] **Step 5: Register the hook in `hooks/hooks.json`**

In `hooks/hooks.json`, add `reward_signals.py` as a second entry in the `UserPromptSubmit` array (after the existing `capture.py` block):

```json
    "UserPromptSubmit": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 \"${CLAUDE_PLUGIN_ROOT}/scripts/capture.py\"",
            "timeout": 10
          }
        ]
      },
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 \"${CLAUDE_PLUGIN_ROOT}/scripts/reward_signals.py\"",
            "timeout": 10
          }
        ]
      }
    ],
```

- [ ] **Step 6: Run hook-registration tests for regression**

Run: `cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452 && python3 -m pytest tests/test_hooks_registration.py -q`
Expected: PASS (if it asserts specific hook structure, add `reward_signals.py` to its expected list — open the test and mirror the existing assertion style for the new entry).

- [ ] **Step 7: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add scripts/reward_signals.py hooks/hooks.json tests/test_reward_signals.py
git commit -m "feat(leafs): reward-signal UserPromptSubmit hook

Detects implicit pos/neg signals + duplicate questions, attributes to
tag-matched learnings via record_reward (confidence +/- delta, reward
window, metrics). Registered on UserPromptSubmit alongside capture.py."
```

---

## Task 4: README — Implicit Reward Signals section

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Add the section**

In `README.md`, after the existing **Bug Capture** or **Review Capture** section under "What Gets Captured", add:

```markdown
### Implicit Reward Signals

LeaFS also learns from *implicit* signals — no explicit "remember:" needed.
Each user message is scanned for reward signals:

**Negative** (lowers confidence, bumps failures):
- Correction words: "no", "wrong", "actually", "try again", "that's not right"
- "You already told me this" (retrieval gave irrelevant context)
- Duplicate / near-identical question in the same session (prior answer unhelpful)

**Positive** (raises confidence, bumps successes):
- "thanks", "perfect", "that works", "great", "looks good", "shipped"

Signals are attributed to the learnings whose tags match the current prompt
(cap 5 per message) and adjust confidence by ±`reward_confidence_delta`
(default 0.05, clamped 0..1). Each signal appends to the learning's
`reward_window` (capped at 10) so `dynamic_accuracy` tracks recent
performance. Disable with `rewards_enabled: false` in the config.
```

- [ ] **Step 2: Commit**

```bash
cd /home/claudedev/.cache/claude-worktrees/leafs-1783252557-8606-9452
git add README.md
git commit -m "docs(leafs): document implicit reward signals"
```

---

## Self-Review

**Spec coverage (Plan 02 = upgrade #2):**
- FAILURE signals: same/similar question twice → Task 1 `detect_duplicate_question` + Task 3 ✓; "no/wrong/actually/that's not right/try again" → Task 1 `NEGATIVE_SIGNAL_PATTERNS` ✓; pasted correction → covered by negative-pattern match on correction text ✓; task abandoned mid-way → explicitly out of scope (unreliable to detect from a single prompt; noted as MVP gap below); "you already told me this" → Task 1 pattern ✓.
- SUCCESS signals: accept without modification → not detectable per-message (MVP gap, see below); "thanks/perfect/that works/great" → Task 1 `POSITIVE_SIGNAL_PATTERNS` ✓; output used in final commit/diff → deferred to Plan 06 (analytics, which can diff commits); same task faster next session → Plan 06 (time-to-resolution) ✓; references past entry as helpful → partially covered by positive-pattern match.
- Feed into confidence system → Task 1 `apply_reward_to_learning` (±delta clamped) ✓.
- Rolling window per entry + dynamic accuracy → Task 1 `reward_window`, `dynamic_accuracy` ✓.

**MVP gaps (honest, deferred):**
1. **Task abandoned mid-way** — not reliably detectable from one UserPromptSubmit payload. Defer to a Stop-hook based heuristic in a future plan.
2. **Output accepted without modification / output used in commit** — requires correlating agent output with subsequent commits; belongs in Plan 06 (cross-session analytics with git-diff access), not this real-time hook.

**Placeholder scan:** None. Every step has real code/tests/commands.

**Type consistency:** `record_reward(tier_dir, learning_ids, signal, now, delta, window_size, weight)` signature used identically in Task 1 (definition) and Task 3 (call). `apply_reward_to_learning(learning, signal, delta, window_size, weight, now)` identical in Task 1 tests and impl. `classify_signal` returns `("positive"|"negative", weight)` or `None` consistently. Config keys (`reward_confidence_delta`, `reward_window_size`, `reward_attribution_max`, `duplicate_question_threshold`, `session_question_window`) match between Task 2 (defaults) and Task 3 (reads). `reward_window` field name matches Plan 04/Plan 06 reads.

**Dependency handoff:** `dynamic_accuracy` and `reward_window` are consumed by Plan 04 (control plane: refinement trigger when accuracy drops) and Plan 06 (analytics: improvement tracking). The field names are fixed here.
