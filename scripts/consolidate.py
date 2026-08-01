#!/usr/bin/env python3
"""
LeaFS — Consolidation Hook

Merges pending learnings into tag-indexed files.
Runs on PostToolUse hook events or standalone.
Throttled: max once per 60 seconds.
Decay runs every 10th consolidation.

Never crashes — all code wrapped in try/except, exits 0.
"""

import argparse
import json
import os
import sys
import time
import traceback

# Add scripts dir to path for lib imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lib.storage import (
    global_learnings_dir,
    project_learnings_dir,
    ensure_dir,
    consolidate_pending,
    run_decay,
)
# NOTE: the top-level names above are deliberately used only at call sites that
# tests do NOT monkeypatch (e.g. run_decay). Any call site whose behavior a
# test patches via `monkeypatch.setattr(storage, ...)` on scripts.lib.storage
# MUST route through `_storage_module` below — lib.storage and
# scripts.lib.storage load as two distinct module objects (sys.path has both
# scripts/ and repo root), so the top-level import is invisible to such
# patches. status_report and run_consolidation both route this way.
from scripts.lib import storage as _storage_module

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
ERROR_FILE = os.path.join(
    os.path.expanduser("~"), ".claude", "learnings", ".last_consolidate_error"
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


def write_consolidate_error(msg, tb=""):
    """Record a consolidation failure to the error sidecar. Never raises."""
    try:
        ensure_dir(os.path.dirname(ERROR_FILE))
        with open(ERROR_FILE, "w") as f:
            f.write(f"{msg}\n{tb}")
    except OSError:
        pass


def clear_consolidate_error():
    """Remove a stale error sidecar after a successful run. Never raises."""
    try:
        if os.path.exists(ERROR_FILE):
            os.remove(ERROR_FILE)
    except OSError:
        pass


def last_consolidate_error():
    """Return the last error text, or None if no sidecar exists."""
    try:
        with open(ERROR_FILE, "r") as f:
            return f.read().strip()
    except OSError:
        return None


def status_report():
    """Human-readable queue depth + last-success + last error (Issue 2 --check)."""
    # Route dir + load_pending through _storage_module (scripts.lib.storage
    # object) so test monkeypatches on scripts.lib.storage take effect at call
    # time — the top-level `global_learnings_dir` import above is a different
    # module object (lib.storage) and is invisible to those patches. See the
    # dual-module-object note at the top of this file.
    parts = []
    try:
        gdir = _storage_module.global_learnings_dir()
        depth = len(_storage_module.load_pending(gdir))
        parts.append(f"queue depth: {depth} (global)")
    except Exception as e:
        parts.append(f"queue depth: unreadable ({e})")
    last_ts = _read_timestamp(LAST_RUN_FILE)
    parts.append(f"last success: {last_ts}")
    err = last_consolidate_error()
    parts.append(f"last error: {err if err else 'none'}")
    return "\n".join(parts)


def _log_progress(moved):
    """Emit one stderr line summarizing the drain. Hook-safe (stderr only)."""
    if moved > 0:
        sys.stderr.write(f"[leafs] consolidated {moved} pending learning(s)\n")


def load_pending_safe(tier_dir):
    """load_pending that returns [] on corruption instead of raising.

    Used only for progress counting so a corrupt file doesn't crash the
    hook before consolidate_pending raises into the Task A handler.
    """
    try:
        return _storage_module.load_pending(tier_dir)
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Main consolidation
# ---------------------------------------------------------------------------

def run_consolidation():
    """Consolidate pending learnings in both global and project tiers."""
    now = time.time()

    moved = 0
    # --- Global tier ---
    # Resolve dir helpers through _storage_module so test monkeypatches on
    # scripts.lib.storage take effect (dual-module-object issue; see import note).
    gdir = _storage_module.global_learnings_dir()
    _storage_module.ensure_dir(gdir)
    before_g = len(load_pending_safe(gdir))
    _storage_module.consolidate_pending(gdir)
    after_g = len(load_pending_safe(gdir))
    moved += max(0, before_g - after_g)

    # --- Project tier (if exists) ---
    pdir = _storage_module.project_learnings_dir()
    if pdir:
        before_p = len(load_pending_safe(pdir))
        _storage_module.consolidate_pending(pdir)
        after_p = len(load_pending_safe(pdir))
        moved += max(0, before_p - after_p)

    _log_progress(moved)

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

def main(argv=None):
    """Entry point. Hook-mode swallows+records; standalone-mode surfaces failures.

    Hook mode (no --standalone, stdin not a tty): protect the host's tool call —
    catch every error, write the .last_consolidate_error sidecar, exit 0.
    Standalone mode (--standalone OR stdin is a tty): do NOT swallow — print the
    traceback, write the sidecar, exit 1 so a human/cron/agent sees the failure.
    """
    ap = argparse.ArgumentParser(description="LeaFS consolidation hook")
    ap.add_argument("--standalone", action="store_true",
                    help="Run standalone: surface failures (non-zero exit + traceback).")
    ap.add_argument("--check", action="store_true",
                    help="Print queue depth + last success + last error, then exit.")
    args = ap.parse_args(argv)

    if args.check:
        print(status_report())
        return 0

    standalone = args.standalone or sys.stdin.isatty()

    # Consume hook stdin (PostToolUse sends JSON) to avoid pipe errors.
    if not standalone:
        try:
            _ = sys.stdin.read()
        except Exception:
            pass

    try:
        if is_throttled():
            return 0
        run_consolidation()
        clear_consolidate_error()
        return 0
    except Exception as e:
        tb = traceback.format_exc()
        write_consolidate_error(f"{type(e).__name__}: {e}", tb)
        if standalone:
            sys.stderr.write(tb)
            return 1
        # Hook mode: one stderr line, but do NOT abort the host call.
        sys.stderr.write(f"[leafs] consolidation failed: {e}\n")
        return 0


if __name__ == "__main__":
    sys.exit(main())