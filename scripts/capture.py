#!/usr/bin/env python3
"""
LeaFS — Capture Hook: detect corrections, positive feedback, and explicit markers.

Reads JSON from stdin, extracts the user prompt, detects learning patterns,
and writes them to _pending.yaml in the appropriate tier.

Never crashes — all code wrapped in try/except, exits 0.
"""

import json
import os
import re
import sys
import time

# ---------------------------------------------------------------------------
# Bootstrap: add script dir to path so lib.storage is importable
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.storage import (
    detect_tags,
    detect_scope,
    load_pending,
    save_pending,
    ensure_dir,
    global_learnings_dir,
    project_learnings_dir,
)

# ---------------------------------------------------------------------------
# Pattern definitions
# ---------------------------------------------------------------------------

# (compiled_regex, confidence)
CORRECTION_PATTERNS = [
    (re.compile(r"\bno\b.{0,10}\b(?:don'?t|wrong|not|should|meant)\b", re.I), 0.85),
    (re.compile(r"\bnot like that\b|\bnot what i\b|\bnot how it\b", re.I), 0.80),
    (re.compile(r"\bdon'?t (?:do|use|write|add|create|put)\b", re.I), 0.80),
    (re.compile(r"\bstop (?:doing|using|adding)\b", re.I), 0.80),
    (re.compile(r"\binstead of\b", re.I), 0.75),
    (re.compile(r"\bthe (?:bug|issue|problem) (?:is|was)\b", re.I), 0.70),
    (re.compile(r"\b(?:fix|fixing|fixed) (?:the|this) (?:bug|error|issue)\b", re.I), 0.70),
    (re.compile(r"\b(?:that|this) (?:should|must|needs?) (?:be|use|have)\b", re.I), 0.75),
    (re.compile(r"\bi (?:wanted|meant|expected)\b.{0,20}\bnot\b", re.I), 0.80),
    (re.compile(r"\bwrong(?:ly)?\b", re.I), 0.65),
    (re.compile(r"\bincorrect(?:ly)?\b", re.I), 0.65),
    (re.compile(r"\bdoesn'?t (?:work|match|belong)\b", re.I), 0.70),
    (re.compile(r"\bbut it (?:should|needs)\b|\bi want\b", re.I), 0.70),
]

POSITIVE_PATTERNS = [
    (re.compile(r"\byes (?:exactly|perfect|correct|right)\b", re.I), 0.85),
    (re.compile(r"\bperfect\b", re.I), 0.70),
    (re.compile(r"\bkeep (?:doing|that up)\b", re.I), 0.80),
    (re.compile(r"\b(?:that|this) is (?:right|correct|good)\b", re.I), 0.75),
    (re.compile(r"\b(?:that|this) was (?:right|correct|good)\b", re.I), 0.75),
    (re.compile(r"\bgood (?:catch|find)\b", re.I), 0.80),
]

EXPLICIT_PATTERNS = [
    (re.compile(r"\bremember\s*:\s*", re.I), 0.95),
    (re.compile(r"\bnote\s*:\s*", re.I), 0.90),
    (re.compile(r"\bfor (?:next time|future)\s*:\s*", re.I), 0.90),
]

EXCLUDE_PATTERNS = [
    re.compile(r"^\s*(?:how|what|why|when|where|can|does|is|are)\b", re.I),
    re.compile(r"\?"),
]

FILE_PATH_RE = re.compile(
    r"(?:[\w./-]+\.(?:py|ts|tsx|js|yaml|json|md|sql))"
)

# ---------------------------------------------------------------------------
# Debounce
# ---------------------------------------------------------------------------

DEBOUNCE_SECONDS = 10


def _debounce_file():
    return os.path.join(os.path.expanduser("~"), ".claude", "learnings", ".last_capture")


def _check_debounce():
    """Return True if we should skip (too soon)."""
    try:
        marker = _debounce_file()
        if os.path.exists(marker):
            with open(marker, "r") as f:
                last = float(f.read().strip())
            if time.time() - last < DEBOUNCE_SECONDS:
                return True
    except (OSError, ValueError):
        pass
    return False


def _stamp_debounce():
    """Write current timestamp."""
    try:
        marker = _debounce_file()
        ensure_dir(os.path.dirname(marker))
        with open(marker, "w") as f:
            f.write(str(time.time()))
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------

def _is_excluded(text):
    """Return True if text matches exclude patterns (questions, etc.)."""
    for pat in EXCLUDE_PATTERNS:
        if pat.search(text):
            return True
    return False


def _extract_file_paths(text):
    """Return list of file paths found in text."""
    return FILE_PATH_RE.findall(text)


def detect(text):
    """Analyze text for learning patterns.

    Returns (category, confidence, matched_text) or None.
    category: "explicit" | "correction" | "positive"
    """
    text = text.strip()
    if not text or _is_excluded(text):
        return None

    # Check explicit first (highest confidence)
    for pat, conf in EXPLICIT_PATTERNS:
        m = pat.search(text)
        if m:
            return ("explicit", conf, text)

    # Check corrections
    best_corr = None
    for pat, conf in CORRECTION_PATTERNS:
        m = pat.search(text)
        if m:
            if best_corr is None or conf > best_corr[1]:
                best_corr = ("correction", conf, text)

    # Check positive
    best_pos = None
    for pat, conf in POSITIVE_PATTERNS:
        m = pat.search(text)
        if m:
            if best_pos is None or conf > best_pos[1]:
                best_pos = ("positive", conf, text)

    # Prefer correction over positive if both match
    if best_corr and best_pos:
        return best_corr if best_corr[1] >= best_pos[1] else best_pos
    if best_corr:
        return best_corr
    if best_pos:
        return best_pos

    return None


# ---------------------------------------------------------------------------
# Learning persistence
# ---------------------------------------------------------------------------

def _format_preview(text, max_len=60):
    """Short preview for the feedback line."""
    clean = " ".join(text.split())
    if len(clean) > max_len:
        return clean[:max_len - 3] + "..."
    return clean


def _write_learning(category, confidence, text, file_paths):
    """Write the detected learning to _pending.yaml."""
    from datetime import datetime, timezone

    # Determine scope
    cwd = os.environ.get("PWD", "")
    scope = detect_scope(text, project_root=cwd if cwd else None)

    if scope == "project" and cwd:
        tier_dir = project_learnings_dir(cwd)
        if tier_dir is None:
            # Project learnings dir doesn't exist yet — fall back to global
            tier_dir = global_learnings_dir()
            scope = "global"
    else:
        tier_dir = global_learnings_dir()

    ensure_dir(tier_dir)

    # Detect tags
    tags = detect_tags(file_paths=file_paths or None, text=text)

    # Load existing pending
    pending = load_pending(tier_dir)

    # Build learning entry
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    learning = {
        "rule": text.strip(),
        "category": category,
        "confidence": confidence,
        "tags": tags,
        "created": now,
        "last_used": now,
        "reinforced": 0,
    }

    if file_paths:
        learning["files"] = file_paths

    pending.append(learning)
    save_pending(tier_dir, pending)

    return tier_dir


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    try:
        # Read JSON from stdin
        raw = sys.stdin.read()
        if not raw.strip():
            return

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return

        # Extract the user's prompt/message
        prompt = data.get("prompt") or data.get("message") or ""
        if not prompt:
            return

        # Debounce check
        if _check_debounce():
            return

        # Detect patterns
        result = detect(prompt)
        if result is None:
            return

        category, confidence, matched_text = result

        # Extract file paths from text
        file_paths = _extract_file_paths(prompt)

        # Stamp debounce
        _stamp_debounce()

        # Write to pending
        _write_learning(category, confidence, matched_text, file_paths)

        # Output feedback line
        pct = int(confidence * 100)
        preview = _format_preview(matched_text)
        print(f"LeaFS captured ({category}, {pct}%): {preview}")

    except Exception:
        # Never crash
        pass


if __name__ == "__main__":
    main()