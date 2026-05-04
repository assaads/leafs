#!/usr/bin/env python3
"""
LeaFS — Consolidation Hook

Merges pending learnings into tag-indexed files.
Runs on PostToolUse hook events or standalone.
Throttled: max once per 60 seconds.
Decay runs every 10th consolidation.

Never crashes — all code wrapped in try/except, exits 0.
"""

import json
import os
import sys
import time

# Add scripts dir to path for lib imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.storage import (
    global_learnings_dir,
    project_learnings_dir,
    ensure_dir,
    consolidate_pending,
    run_decay,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

THROTTLE_SECONDS = 60
DECAY_INTERVAL = 10  # Run decay every Nth consolidation

LAST_RUN_FILE = os.path.join(
    os.path.expanduser("~"), ".claude", "learnings", ".last_consolidate"
)
RUN_COUNTER_FILE = os.path.join(
    os.path.expanduser("~"), ".claude", "learnings", ".consolidate_counter"
)


# ---------------------------------------------------------------------------
# Throttle logic
# ---------------------------------------------------------------------------

def _read_timestamp(path):
    """Read last run timestamp from file. Returns 0 on any failure."""
    try:
        with open(path, "r") as f:
            return float(f.read().strip())
    except (OSError, ValueError):
        return 0.0


def _write_timestamp(path, ts):
    """Write timestamp to file. Never raises."""
    try:
        ensure_dir(os.path.dirname(path))
        with open(path, "w") as f:
            f.write(str(ts))
    except OSError:
        pass


def _read_counter(path):
    """Read consolidation counter. Returns 0 on any failure."""
    try:
        with open(path, "r") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return 0


def _write_counter(path, count):
    """Write counter to file. Never raises."""
    try:
        ensure_dir(os.path.dirname(path))
        with open(path, "w") as f:
            f.write(str(count))
    except OSError:
        pass


def is_throttled():
    """Check if consolidation is throttled. Returns True if should skip."""
    last = _read_timestamp(LAST_RUN_FILE)
    now = time.time()
    return (now - last) < THROTTLE_SECONDS


# ---------------------------------------------------------------------------
# Main consolidation
# ---------------------------------------------------------------------------

def run_consolidation():
    """Consolidate pending learnings in both global and project tiers."""
    now = time.time()

    # --- Global tier ---
    gdir = global_learnings_dir()
    ensure_dir(gdir)
    consolidate_pending(gdir)

    # --- Project tier (if exists) ---
    pdir = project_learnings_dir()
    if pdir:
        consolidate_pending(pdir)

    # --- Decay (every Nth run) ---
    counter = _read_counter(RUN_COUNTER_FILE) + 1
    if counter >= DECAY_INTERVAL:
        run_decay(gdir)
        if pdir:
            run_decay(pdir)
        counter = 0

    _write_counter(RUN_COUNTER_FILE, counter)
    _write_timestamp(LAST_RUN_FILE, now)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    """Entry point. Handles hook input on stdin or standalone execution."""
    try:
        # Read hook input (PostToolUse sends JSON on stdin)
        # We don't use it, but consume it to avoid pipe errors
        if not sys.stdin.isatty():
            try:
                _ = sys.stdin.read()
            except Exception:
                pass

        # Check throttle
        if is_throttled():
            sys.exit(0)

        # Run consolidation
        run_consolidation()

    except Exception:
        # Never crash — swallow all errors
        pass

    sys.exit(0)


if __name__ == "__main__":
    main()