#!/usr/bin/env python3
"""LeaFS step-tracking hook (PostToolUse).

Appends each tool call as a step to a capped session log so that the next
UserPromptSubmit correction (handled by capture.py) can attribute the failure
to a specific step + category. Silent; never raises.

Never-block contract (#7): main() wraps every code path in try/except so the
hook always exits 0 — a misbehaving hook must never break the user's Claude
session. The sys.path bootstrap below is required so the import succeeds when
Claude invokes this script as a subprocess from an arbitrary cwd (see
scripts/capture.py, scripts/evolve.py, scripts/reward_signals.py).
"""

import json
import os
import sys

# ---------------------------------------------------------------------------
# Bootstrap — make `lib` importable when invoked as a subprocess from a
# foreign cwd. MUST precede any `from lib...` import. Without this the hook
# crashes at module-LOAD time with ModuleNotFoundError before main()'s
# try/except can engage, breaking the user's session on every tool call.
# (Same fix as reward_signals.py commit 213b9577, evolve.py.)
#
# AUTHORIZED DEVIATION FROM PLAN: the plan code block literally shows
#     from scripts.lib.storage import global_learnings_dir
#     from scripts.lib.attribution import parse_step
# That is the KNOWN-BROKEN pattern. Replaced with the sibling bootstrap
# below + `from lib...` imports, mirroring capture.py / evolve.py.
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib.storage import global_learnings_dir
from lib.attribution import parse_step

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
    path = _state_file()
    steps = _load(path)
    step["step_index"] = _next_index(steps)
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
