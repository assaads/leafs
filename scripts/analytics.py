"""LeaFS analytics CLI + periodic hook.

Modes:
  python3 scripts/analytics.py --compute            # recompute + persist (throttled 1h)
  python3 scripts/analytics.py --query "react"      # keyword query against cache
  python3 scripts/analytics.py                      # full cached report (JSON-ish)
  python3 scripts/analytics.py --json               # machine-readable cache dump

Registered on PostToolUse (throttled) so _analytics.yaml stays fresh.
"""

import json
import os
import sys
import time

# Bootstrap — make `lib` importable when invoked as a subprocess from a
# foreign cwd (Claude's hook system). MUST precede any `from lib...` import.
# Without this the hook crashes at module-LOAD time with ModuleNotFoundError
# before main()'s try/except can engage, breaking the user's session on every
# tool call. (Same fix as capture.py / evolve.py / reward_signals.py / track_steps.py.)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib.storage import global_learnings_dir, project_learnings_dir
from lib.config import load_config
from lib import analytics

THROTTLE_SECONDS = 3600  # 1h


def _throttle_file():
    return os.path.join(global_learnings_dir(), ".analytics_throttle")


def is_throttled(path=None, interval=None):
    path = path or _throttle_file()
    interval = interval if interval is not None else THROTTLE_SECONDS
    try:
        return (time.time() - os.path.getmtime(path)) < interval
    except OSError:
        return False


def _stamp_throttle():
    path = _throttle_file()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(str(time.time()))
    except OSError:
        pass


def _ensure_cache(g_dir, project_tiers, window_days):
    """Return cached analytics for g_dir, computing + persisting on a cold cache."""
    cached = analytics.load_analytics(g_dir)
    if not cached:
        cached = analytics.run_analytics(g_dir, project_tiers=project_tiers,
                                         window_days=window_days)
    return cached


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    cfg = load_config()
    g_dir = global_learnings_dir()
    p_dir = project_learnings_dir(os.environ.get("PWD") or None)
    project_tiers = [p_dir] if p_dir and os.path.isdir(p_dir) else []
    window_days = cfg.get("analytics_window_days", 30)

    try:
        if "--compute" in argv:
            interval = cfg.get("analytics_interval_seconds", THROTTLE_SECONDS)
            if is_throttled(interval=interval):
                return
            analytics.run_analytics(g_dir, project_tiers=project_tiers,
                                    window_days=window_days)
            _stamp_throttle()
            print("LeaFS analytics: computed.")
            return

        if "--json" in argv:
            print(json.dumps(analytics.load_analytics(g_dir), indent=2))
            return

        if "--query" in argv:
            i = argv.index("--query")
            q = argv[i + 1] if i + 1 < len(argv) else ""
            _ensure_cache(g_dir, project_tiers, window_days)
            print(analytics.query(g_dir, q))
            return

        # Default: full cached report
        cached = _ensure_cache(g_dir, project_tiers, window_days)
        print(json.dumps(cached, indent=2))
    except Exception:
        pass


if __name__ == "__main__":
    main()
