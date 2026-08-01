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
    """Return learning dicts from tag files matching relevant_tags.

    ``detect_tags`` returns the generic ``["patterns"]`` fallback when it cannot
    map prose to a specific tag — that carries no real signal, so when the only
    detected tag is the fallback we scan ALL tag files rather than filtering to
    nothing (graceful degradation; the score_risk step still filters to risk
    items only).
    """
    out = []
    if not os.path.isdir(tier_dir):
        return out
    # Drop the generic fallback; if nothing real remains, scan everything.
    real_tags = {t for t in relevant_tags if t and t != "patterns"}
    scan_all = not real_tags
    for fname in sorted(os.listdir(tier_dir)):
        if not fname.endswith(".yaml") or fname.startswith("_"):
            continue
        tag = fname[:-5]  # strip .yaml
        if tag == "patterns":
            # patterns.yaml is the cross-tag index, not a real tag file — skip
            # it in scan_all mode to mirror evolution's tag-file treatment.
            continue
        if not scan_all and tag not in real_tags:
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
        # The generic ["patterns"] fallback means detect_tags resolved no
        # specific tag — there is no real relevance signal, so a generic prompt
        # must NOT surface arbitrary tag-file failures (would be pure noise).
        # Treat patterns-only as "no signal -> print nothing".
        if set(relevant_tags) <= {"patterns"}:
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
