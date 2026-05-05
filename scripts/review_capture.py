#!/usr/bin/env python3
"""Auto-capture learnings from code review feedback via PostToolUse hook.

Detects review tool calls and extracts findings as structured learnings.
"""
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(__file__))
from lib.storage import (
    detect_tags,
    detect_scope,
    ensure_dir,
    global_learnings_dir,
    learning_fingerprint,
    load_pending,
    project_learnings_dir,
    refinement_check,
    save_pending,
)

THROTTLE_SECONDS = 30

# Tool name patterns that indicate code review
REVIEW_TOOL_PATTERNS = [
    re.compile(r"deepseek", re.I),
    re.compile(r"code.?review", re.I),
    re.compile(r"review", re.I),
]

# Keywords indicating issues in review results
ISSUE_KEYWORDS = [
    re.compile(r"\bissue\b", re.I),
    re.compile(r"\bbug\b", re.I),
    re.compile(r"\bvulnerability\b", re.I),
    re.compile(r"\bimprovement\b", re.I),
    re.compile(r"\berror\b", re.I),
    re.compile(r"\bsecurity\b", re.I),
    re.compile(r"\bfix\b", re.I),
    re.compile(r"\bproblem\b", re.I),
    re.compile(r"\bsuggestion\b", re.I),
    re.compile(r"\bwarning\b", re.I),
    re.compile(r"\bmissing\b", re.I),
]

# Severity indicators for classification
SEVERITY_BUG = [re.compile(r"\bbug\b", re.I), re.compile(r"\bvulnerability\b", re.I),
                re.compile(r"\bsecurity\b", re.I), re.compile(r"\berror\b", re.I),
                re.compile(r"\bfix\b", re.I), re.compile(r"\bmissing\b", re.I)]


def _throttle_file():
    tier_dir = global_learnings_dir()
    return os.path.join(tier_dir, ".review_capture_throttle")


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


def _is_review_tool(tool_name):
    """Check if tool_name matches review patterns."""
    for pattern in REVIEW_TOOL_PATTERNS:
        if pattern.search(tool_name):
            return True
    return False


def _has_issue_keywords(text):
    """Check if text contains issue-related keywords."""
    for pattern in ISSUE_KEYWORDS:
        if pattern.search(text):
            return True
    return False


def _classify_severity(text):
    """Classify review finding as bugfix or pattern."""
    for pattern in SEVERITY_BUG:
        if pattern.search(text):
            return "bugfix"
    return "pattern"


def detect_review(data):
    """Analyze PostToolUse data for review findings.

    Returns dict with learning fields or None.
    """
    tool_name = data.get("tool_name", "")
    tool_result = str(data.get("tool_result") or "")

    if not _is_review_tool(tool_name):
        return None

    if not _has_issue_keywords(tool_result):
        return None

    # Extract rule from the finding
    rule = _extract_rule(tool_result)
    if not rule:
        return None

    learning_type = _classify_severity(tool_result)
    tags = detect_tags(text=rule)
    cwd = os.environ.get("PWD", "")
    scope = detect_scope(rule, project_root=cwd if cwd else None)

    return {
        "rule": rule,
        "why": f"Code review finding: {_extract_first_issue(tool_result)}",
        "type": learning_type,
        "tags": tags,
        "scope": scope,
        "confidence": 0.75,
        "source": "code-review",
    }


def _extract_rule(text):
    """Extract an actionable rule from review text."""
    # Look for sentences with actionable content
    sentences = re.split(r'[.!?\n]', text)
    for sentence in sentences:
        s = sentence.strip()
        if len(s) > 15 and any(p.search(s) for p in ISSUE_KEYWORDS):
            # Clean up and return
            clean = re.sub(r'^(Bug|Issue|Fix|Problem|Error|Warning|Vulnerability):\s*', '', s, flags=re.I)
            if len(clean) > 10:
                return clean[:200]
    return None


def _extract_first_issue(text):
    """Extract the first issue description for the 'why' field."""
    sentences = re.split(r'[.!?\n]', text)
    for sentence in sentences:
        s = sentence.strip()
        if len(s) > 10 and any(p.search(s) for p in ISSUE_KEYWORDS):
            return s[:150]
    return text[:150]


def _write_review_learning(learning):
    """Write review learning to pending.yaml with refinement check."""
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
        if action in ("refine", "skip"):
            return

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
        "raw_context": "auto-captured from code review",
        "source": "code-review",
    }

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

        learning = detect_review(data)
        if learning:
            _write_review_learning(learning)
            _stamp_throttle()
    except SystemExit:
        raise
    except Exception:
        pass


if __name__ == "__main__":
    main()
