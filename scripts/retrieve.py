#!/usr/bin/env python3
"""LeaFS — Retrieval Hook (SessionStart)

Injects relevant learnings into session context on startup.
Reads JSON on stdin (may be empty), outputs hook protocol JSON.
Never crashes — all logic wrapped in try/except, exits 0.
"""

import json
import os
import sys

# Add scripts dir to path so lib.storage is importable
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib.storage import (
    global_learnings_dir,
    project_learnings_dir,
    ensure_dir,
    load_index,
    seed_tags_from_project,
    get_index_summary,
    get_learnings_for_context,
    detect_tags,
)
from lib.config import load_config


def _find_project_root():
    """Heuristic: walk up from CWD to find a directory with .claude/ or .git/."""
    path = os.getcwd()
    for _ in range(10):
        if os.path.isdir(os.path.join(path, ".claude")) or os.path.isdir(
            os.path.join(path, ".git")
        ):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return None


def _temporal_context(config, active_domains):
    """Build the (C) Hybrid temporal context for the SessionStart hook.

    Never raises: any failure (missing package, empty/unreadable store, etc.)
    returns ``""`` so ``main()``'s never-crash contract is preserved. Used when
    ``retrieval_mode`` is ``hybrid`` or ``temporal``; reads the leaFS store
    (``LEAFS_STORE_PATH`` or ``./leafs-data``), independent of the
    ``lib.storage`` learnings dirs used by the layered path.
    """
    try:
        from leafs.integration import leaFS
        from leafs.temporal import DEFAULT_BUDGET

        fs = leaFS()
        fs.sync_from_learnings()  # incremental; no duplication, picks up new lessons
        return fs.temporal_context(
            budget=config.get("retrieval_max_lines", DEFAULT_BUDGET),
            active_domains=active_domains,
        )
    except Exception:
        return ""


def main():
    try:
        # 1. Read stdin JSON (may be empty)
        raw = sys.stdin.read().strip()
        input_data = {}
        if raw:
            try:
                input_data = json.loads(raw)
            except (json.JSONDecodeError, ValueError):
                input_data = {}

        # 2. Extract prompt if present
        prompt = input_data.get("prompt", "") or ""

        # 3. Detect relevant tags from prompt (shared by both branches)
        relevant_tags = None
        if prompt:
            relevant_tags = detect_tags(text=prompt)

        # 4. Route by retrieval mode. hybrid/temporal emit a constant-size
        # temporal context from the leaFS store under the SAME
        # hookSpecificOutput.additionalContext JSON contract, then return.
        # layered/simple fall through to the existing get_learnings_for_context
        # path below. The hybrid branch is independent of the lib.storage
        # learnings dirs, so it must run before the index-based early-return.
        config = load_config()
        mode = config.get("retrieval_mode", "hybrid")
        if mode in ("hybrid", "temporal"):
            ctx = _temporal_context(config, relevant_tags)
            if ctx:
                response = {
                    "hookSpecificOutput": {
                        "hookEventName": "SessionStart",
                        "additionalContext": ctx,
                    }
                }
                print(json.dumps(response))
            return

        # 5. Ensure global learnings dir exists
        g_dir = global_learnings_dir()
        ensure_dir(g_dir)

        # 6. Ensure project learnings dir exists, seed index if missing
        project_root = _find_project_root()
        p_dir = project_learnings_dir(project_root) if project_root else None
        if project_root:
            p_learnings = os.path.join(project_root, ".claude", "learnings")
            if not os.path.isdir(p_learnings):
                # Directory doesn't exist yet — seed from project structure
                seed_tags_from_project(project_root)
                p_dir = p_learnings

        # Check if there are any learnings at all before building output
        g_index = load_index(g_dir)
        p_index = load_index(p_dir) if p_dir else {"tags": {}}
        g_has_tags = bool(g_index.get("tags"))
        p_has_tags = bool(p_index.get("tags"))

        if not g_has_tags and not p_has_tags:
            # No learnings exist — output nothing
            return

        # 7. Build output
        sections = []
        header = "LEAFS LEARNINGS INDEX"

        # 6a. Global index summary
        g_summary = get_index_summary(g_dir)
        if g_summary and g_summary != "No learnings indexed.":
            sections.append(f"[Global] {g_summary}")

        # 6b. Project index summary
        if p_dir:
            p_summary = get_index_summary(p_dir)
            if p_summary and p_summary != "No learnings indexed.":
                sections.append(f"[Project] {p_summary}")

        # 6c. Relevant detailed learnings
        relevant_parts = []

        if relevant_tags:
            # Project tier learnings matching tags
            if p_dir:
                p_learnings_text = get_learnings_for_context(p_dir, relevant_tags)
                if p_learnings_text:
                    relevant_parts.append(p_learnings_text)

            # Global tier learnings matching tags
            g_learnings_text = get_learnings_for_context(g_dir, relevant_tags)
            if g_learnings_text:
                relevant_parts.append(g_learnings_text)

        if relevant_parts:
            sections.append("[Relevant]")
            sections.extend(relevant_parts)

        if not sections:
            return

        additional_context = f"{header}\n" + "\n".join(sections)

        # 7. Print JSON response
        response = {
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": additional_context,
            }
        }
        print(json.dumps(response))

    except Exception:
        # Never crash — silent failure, exit 0
        pass


if __name__ == "__main__":
    main()