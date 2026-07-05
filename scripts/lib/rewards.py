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
