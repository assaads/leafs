#!/usr/bin/env python3
"""Auto-capture learnings from bug fixes via PostToolUse hook.

Detects bug fix patterns in Edit/Write tool calls and captures
them as structured learnings with refinement checks.
"""
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from lib.diff_categories import classify_fix
from lib.storage import (
    detect_tags,
    detect_scope,
    ensure_dir,
    find_similar,
    global_learnings_dir,
    learning_fingerprint,
    load_pending,
    project_learnings_dir,
    refinement_check,
    save_pending,
)

THROTTLE_SECONDS = 30

# Strong signals — high confidence bug indicators
BUG_SIGNAL_PATTERNS = [
    (re.compile(r"\b(?:fix|fixed|fixing)\b", re.I), 0.85),
    (re.compile(r"\bbug\b", re.I), 0.85),
    (re.compile(r"\broot cause\b", re.I), 0.85),
    (re.compile(r"\bpatch\b", re.I), 0.85),
    (re.compile(r"\bnull check\b", re.I), 0.85),
    (re.compile(r"\bmissing import\b", re.I), 0.85),
    (re.compile(r"\boff[- ]by[- ]one\b", re.I), 0.85),
    (re.compile(r"\bdeadlock\b", re.I), 0.85),
    (re.compile(r"\brace condition\b", re.I), 0.85),
    (re.compile(r"\bworkaround\b", re.I), 0.80),
]

# Medium signals — guard-too-strict patterns
GUARD_PATTERNS = [
    # Replace raise/return 40x with graceful handling
    (re.compile(r"if\s+\S+\s*!=\s*\S+.*(?:raise|return)\s+40[0-9]"), 0.70),
    # Replace strict check with auto-promotion/graceful handling
    (re.compile(r"if\s+\S+\s*!=\s*\S+.*:\s*$"), 0.70),
]


def _throttle_file():
    tier_dir = global_learnings_dir()
    return os.path.join(tier_dir, ".bug_capture_throttle")


def _check_throttle():
    marker = _throttle_file()
    if not os.path.exists(marker):
        return False
    try:
        with open(marker) as f:
            last = float(f.read().strip())
        return (time.time() - last) < THROTTLE_SECONDS
    except (ValueError, OSError):
        return False


def _stamp_throttle():
    marker = _throttle_file()
    try:
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w") as f:
            f.write(str(time.time()))
    except OSError:
        pass


def detect_bug(data):
    """Analyze PostToolUse data for bug fix signals.

    Returns dict with learning fields or None.
    """
    tool_name = data.get("tool_name", "")
    tool_input = data.get("tool_input", {})
    tool_result = data.get("tool_result") or ""

    # Only process Edit and Write
    if tool_name not in ("Edit", "Write"):
        return None

    # Gather context from the tool call
    file_path = tool_input.get("file_path", "")
    old_string = tool_input.get("old_string", "")
    new_string = tool_input.get("new_string", "")
    content = tool_input.get("content", "")

    # For Write, content is the whole file; combine with result
    combined = f"{old_string} {new_string} {content} {tool_result}"

    if not combined.strip():
        return None

    # Check strong bug signals
    best_conf = 0.0
    matched_signal = None
    for pattern, conf in BUG_SIGNAL_PATTERNS:
        if pattern.search(combined):
            if conf > best_conf:
                best_conf = conf
                matched_signal = pattern.pattern

    # Check guard-too-strict patterns (medium confidence)
    if best_conf < 0.70 and old_string:
        for pattern, conf in GUARD_PATTERNS:
            if pattern.search(old_string):
                # Only if new_string doesn't also have the strict pattern (it was replaced)
                if not pattern.search(new_string):
                    if conf > best_conf:
                        best_conf = conf
                        matched_signal = "guard-too-strict"

    if best_conf < 0.70:
        return None

    # Build learning
    rule = _extract_rule(old_string, new_string, content, best_conf)
    if not rule:
        return None

    tags = detect_tags(file_paths=[file_path] if file_path else None, text=rule)
    cwd = os.environ.get("PWD", "")
    scope = detect_scope(rule, project_root=cwd if cwd else None)

    # Classify the fix into the shared taxonomy (Loop 2). signal_text carries
    # the real surrounding text (tool_result + matched signal description) so
    # the classifier sees bug keywords even when the diff alone is ambiguous.
    fix_category = None
    cat_result = classify_fix(
        old_string=old_string,
        new_string=new_string,
        tool_name=tool_name,
        signal_text=f"{tool_result} {matched_signal or ''}".strip(),
    )
    if cat_result is not None:
        fix_category = cat_result[0]

    return {
        "rule": rule,
        "why": f"Bug detected via {matched_signal}" if matched_signal else "Auto-captured bug fix",
        "type": "bugfix",
        "tags": tags,
        "scope": scope,
        "confidence": round(best_conf, 2),
        "files": [file_path] if file_path else [],
        "fix_category": fix_category,
    }


def _extract_rule(old_string, new_string, content, confidence):
    """Distill a rule from the bug fix context."""
    parts = []

    if new_string and old_string:
        # Diff-based: what changed
        if "null" in (old_string + new_string).lower():
            parts.append("Add null checks before accessing properties")
        elif "role" in (old_string + new_string).lower():
            parts.append("Handle role-based access with graceful fallback")
        elif "import" in (old_string + new_string).lower():
            parts.append("Ensure all required imports are present")

    if content:
        if "null check" in content.lower():
            parts.append("Always validate objects before property access")

    if parts:
        return parts[0]

    # Generic fallback
    if confidence >= 0.85:
        return "Review similar code paths for the same bug pattern"
    return None


def _write_bug_learning(learning):
    """Write bug learning to pending.yaml with refinement check."""
    from datetime import datetime, timezone

    cwd = os.environ.get("PWD", "")
    if learning["scope"] == "project" and cwd:
        tier_dir = project_learnings_dir(cwd) or global_learnings_dir()
    else:
        tier_dir = global_learnings_dir()

    ensure_dir(tier_dir)

    # Refinement check
    result = refinement_check(tier_dir, learning["rule"], learning.get("why", ""))
    if result is not None:
        action, _ = result
        if action == "refine":
            return  # Already refined existing learning
        elif action == "skip":
            return  # Existing learning covers this

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    entry = {
        "rule": learning["rule"],
        "why": learning.get("why", ""),
        "type": learning["type"],
        "tags": learning.get("tags", []),
        "scope": learning["scope"],
        "confidence": learning["confidence"],
        "created": now,
        "last_used": now,
        "reinforced": 0,
        "raw_context": "auto-captured from bug fix",
        "source": "bug-capture",
    }
    if learning.get("files"):
        entry["files"] = learning["files"]
    if learning.get("fix_category"):
        entry["fix_category"] = learning["fix_category"]

    entry["_fingerprint"] = learning_fingerprint(entry["rule"])

    pending = load_pending(tier_dir)
    pending.append(entry)
    save_pending(tier_dir, pending)


def main():
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            return

        data = json.loads(raw)

        if _check_throttle():
            return

        learning = detect_bug(data)
        if learning:
            _write_bug_learning(learning)
            _stamp_throttle()
    except SystemExit:
        raise
    except Exception:
        pass  # Never crash


if __name__ == "__main__":
    main()
