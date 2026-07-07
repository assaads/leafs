"""LeaFS evolution control-plane hook (PostToolUse, throttled).

Runs lib.evolution.run_evolution on global + project tiers, persists
proposals + audit log, prints a one-line summary. Silent on success;
never raises. Throttled to one run per evolve_interval_seconds.

Never-block contract (#7): main() wraps every code path in try/except so
the hook always exits 0 — a misbehaving hook must never break the user's
Claude session. The sys.path bootstrap below is required so the import
succeeds when Claude invokes this script as a subprocess from an
arbitrary cwd (see scripts/capture.py, scripts/reward_signals.py).
"""

import json
import os
import sys
import time

# ---------------------------------------------------------------------------
# Bootstrap — make `lib` importable when invoked as a subprocess from a
# foreign cwd. MUST precede any `from lib...` import. Without this the hook
# crashes at module-LOAD time with ModuleNotFoundError before main()'s
# try/except can engage, breaking the user's session on every tool call.
# (Same fix as reward_signals.py commit 213b9577.)
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib.storage import global_learnings_dir, project_learnings_dir
from lib.config import load_config
from lib import evolution


THROTTLE_SECONDS = 300  # default; overridable via config evolve_interval_seconds


def _throttle_file():
    return os.path.join(global_learnings_dir(), ".evolve_throttle")


def is_throttled(path=None, interval=None):
    path = path or _throttle_file()
    interval = interval if interval is not None else THROTTLE_SECONDS
    try:
        last = os.path.getmtime(path)
        return (time.time() - last) < interval
    except OSError:
        return False


def _stamp_throttle(path=None):
    path = path or _throttle_file()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(str(time.time()))
    except OSError:
        pass


def run():
    cfg = load_config()
    interval = cfg.get("evolve_interval_seconds", THROTTLE_SECONDS)
    if is_throttled(interval=interval):
        return {"proposals": [], "archived": [], "decisions_added": 0, "throttled": True}

    g_dir = global_learnings_dir()
    p_dir = project_learnings_dir(os.environ.get("PWD") or None)

    proposals, archived, decisions = [], [], 0
    for tier in (g_dir, p_dir):
        if not tier or not os.path.isdir(tier):
            continue
        result = evolution.run_evolution(tier, config=cfg)
        proposals += result["proposals"]
        archived += result["archived"]
        decisions += result["decisions_added"]

    _stamp_throttle()
    return {"proposals": proposals, "archived": archived,
            "decisions_added": decisions, "throttled": False}


def main():
    try:
        # Drain stdin (PostToolUse payload) — we don't use it, but must read it.
        sys.stdin.read()
        summary = run()
        if summary["proposals"] or summary["archived"]:
            print(f"LeaFS evolution: {len(summary['proposals'])} proposals, "
                  f"{len(summary['archived'])} archived.")
    except Exception:
        pass  # never crash the hook


if __name__ == "__main__":
    main()
