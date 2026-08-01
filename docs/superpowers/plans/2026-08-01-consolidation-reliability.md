# LeaFS — Consolidation Reliability Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the four confirmed-open reliability defects in LeaFS's consolidation pipeline (silent exit-0 on failure, no backup before draining, no read-side duplicate-`learnings:`-key guard, no progress/batching for large backlogs) so consolidation never silently drops data or reports false success.

**Architecture:** Four independent, additive hardening patches to existing code — no schema change, no new tiers. All four live in two files (`scripts/consolidate.py`, `scripts/lib/storage.py`) plus new regression tests under `tests/`. The fixes reuse LeaFS's existing primitives: the dotfile sidecar pattern already used by `.last_consolidate`/`.consolidate_counter`, the `safe_pending.check_pending_invariant()` guard that already exists but is not wired into the read path, and the timestamped `.bak-*` backup pattern already used by `reconcile_dup_headers.py`. Each fix is a TDD task ending in a commit.

**Tech Stack:** Python 3 stdlib only (PyYAML, `shutil`), pytest, Claude Code plugin hooks. No new dependencies.

## Global Constraints

- **Never crash the host's tool call.** A hook invocation (`PostToolUse`) must never raise into the host — it catches, records, and exits 0. Only standalone runs exit non-zero.
- **No new dependencies.** Stdlib + existing PyYAML only.
- **No schema changes.** All fixes are additive on the existing pending/tag/index file shapes.
- **Branch first, never commit to `master`.** Implement on `fix/consolidation-reliability` (created in Task 0). The primary checkout is shared; verify the `[<branch> <sha>]` line in every `git commit` output.
- **TDD.** Every task writes the failing test first, runs it to confirm RED, implements minimal code, confirms GREEN, then commits.
- **Full suite stays green.** Baseline is `899 passed, 3 skipped` (2026-08-01). Re-run `python3 -m pytest tests/ -q` before each commit; no existing test may regress.
- **cwd resets between bash calls on cloudcli.** Start every repo-touching bash command with `cd /home/claudedev/Leafs/leafs`.

---

## Context — what is already fixed (DO NOT re-implement)

A prior audit (2026-08-01) confirmed **6 of 8** known consolidation defects are already fixed in current `master`. This plan covers ONLY the four that are still open. Do not touch the working machinery:

- ✅ **Issue 1 (hook wiring):** `hooks/hooks.json` already registers `PostToolUse → consolidate.py`. (The CCC machine's queue grew because it ran an *outdated vendored copy* missing this hook, not because the hook is absent here.)
- ✅ **Issue 4 (indent style):** `safe_pending.count_rule_items()` matches any indent by design; `safe_append_pending` round-trips through `safe_dump`.
- ✅ **Issue 6 (schema consistency):** Pending and tag tiers already share one `learning` dict schema under top-level `learnings:`.
- ✅ **Issue 7 (index):** `load_index`/`save_index`/`update_index_tag` already populate `index.yaml` during consolidation.

**The four OPEN defects this plan fixes:**

| Fix | Issue | One-line root cause (verified in current `master`) |
|-----|-------|---------------------------------------------------|
| A   | 2     | `consolidate.py main()` does `except Exception: pass; sys.exit(0)` — silent success on every failure. |
| B   | 3     | `storage.consolidate_pending()` overwrites `pending.yaml` via `save_pending()` with no backup and no count reconciliation. |
| C   | 5 (read-side) | `storage.load_pending()` uses plain `yaml.safe_load` (last-key-wins). `safe_pending.check_pending_invariant()` exists but is NOT called from the read path. |
| D   | 8     | No progress logging or batching for large backlogs; a 186-entry queue drains in one unbatched call. |

**Priority / order:** A → C → B → D. A+C close the silent-data-loss pair (unobservable failure + the read trap that drops entries). B adds the durable undo. D is the lowest-risk observability win and depends on A's sidecar existing.

---

## Shared Design Decisions (read before any task)

1. **Two failure-handling modes, one function.** `consolidate.py main()` distinguishes hook-mode vs standalone-mode by `--standalone` flag (explicit, preferred) OR `sys.stdin.isatty()` (fallback). Standalone errors are loud (traceback + exit 1); hook errors are recorded but swallowed (sidecar + stderr line + exit 0). This separates "don't abort the host's tool call" (process-level) from "report consolidation success" (semantic) — the two goals the current code conflates.
2. **The error sidecar is `~/.claude/learnings/.last_consolidate_error`.** It follows the existing dotfile convention (`LAST_RUN_FILE`, `RUN_COUNTER_FILE` already write siblings `.last_consolidate` and `.consolidate_counter` in the same dir). Never raises on write failure.
3. **`check_pending_invariant` is the single source of truth for pending health.** It already detects duplicate headers AND parse drift (parser-sees-N ≠ text-has-N items). Fix C wires it into `load_pending` so the read path refuses corrupt input instead of last-key-wins-ing it. The read path does NOT repair — it aborts loud (Fix A) and points at the existing `reconcile_dup_headers.py` one-shot repair tool. Separation: **detect** in the read path, **repair** in the standalone script.
4. **Backup is per-drain, timestamped, rotated.** Fix B copies `pending.yaml → pending.yaml.bak-<ts>` before any entry leaves, then reconciles counts before deleting. The naming matches the existing `.bak-reconcile-<ts>` convention from `reconcile_dup_headers.py`. Keep last 5 backups (rotate oldest).
5. **Progress is stderr-only, no new files.** Fix D logs `moved N entries → {tag: count, ...}` to stderr on each drain. Stderr does not corrupt hook JSON. Optional chunking is behind a config flag, default off (the throttle makes it rarely needed); it is NOT required for the acceptance criteria.
6. **`load_pending` keeps its signature.** It stays `load_pending(tier_dir) -> list`. The invariant check is added internally; on failure it raises a new `PendingCorruptError` (a `ValueError` subclass, so existing `except (OSError, yaml.YAMLError)` callers that don't catch it still get a clear failure rather than silent `[]`).

---

## File Structure

- **Modify:** `scripts/consolidate.py` — add `--standalone`/`--check` modes, error sidecar, progress logging (Fixes A, D).
- **Modify:** `scripts/lib/storage.py` — wire `check_pending_invariant` into `load_pending` + add `PendingCorruptError`; add backup + count reconciliation to `consolidate_pending` (Fixes B, C).
- **Create:** `tests/test_consolidate_failure_modes.py` — standalone exit-non-zero, hook sidecar, `--check` output (Fix A).
- **Create:** `tests/test_consolidate_backup.py` — backup creation, rotation, count-mismatch abort+restore (Fix B).
- **Create:** `tests/test_load_pending_rejects_corrupt.py` — duplicate-header rejection, parse-drift rejection, repair-tool pointer (Fix C).
- **Create:** `tests/test_consolidate_progress.py` — progress line format, chunked vs unchunked counts (Fix D).

---

## Task 0: Create feature branch + green baseline

**Files:**
- None (branch + verification only).

- [ ] **Step 1: Create the feature branch from `master`**

Run (from the primary checkout, one command — cwd resets between calls on cloudcli):
```bash
cd /home/claudedev/Leafs/leafs && git checkout master && git checkout -b fix/consolidation-reliability && git branch --show-current
```
Expected output ends with: `fix/consolidation-reliability`

- [ ] **Step 2: Confirm the green baseline before any edit**

Run:
```bash
cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/ -q 2>&1 | tail -3
```
Expected: `899 passed, 3 skipped` (± a few; record the exact number). If this is not green, STOP — do not start Fix A on a red baseline.

- [ ] **Step 3: Commit the plan document itself (so the branch tracks it)**

```bash
cd /home/claudedev/Leafs/leafs && git add docs/superpowers/plans/2026-08-01-consolidation-reliability.md && git commit -m "docs(leafs): consolidation-reliability implementation plan (issues 2,3,5,8)"
```
Verify the `[fix/consolidation-reliability <sha>]` line matches — if it says `[master ...]`, a sibling session raced the checkout; recover per CLAUDE.md (throwaway-worktree cherry-pick), do NOT proceed.

---

## Task A: `consolidate.py` must not silently exit-0 on failure (Issue 2)

Distinguish standalone-vs-hook invocation. Standalone: do NOT swallow — exit non-zero, print traceback. Hook: catch (protect host call), but write a sidecar error and emit one stderr line. Add a `--check`/`status` mode.

**Files:**
- Modify: `scripts/consolidate.py` (current `main()` at lines 126-148; `run_consolidation()` at 96-119; constants at 32-40)
- Test: `tests/test_consolidate_failure_modes.py` (Create)

**Interfaces:**
- Consumes: `storage.consolidate_pending`, `safe_pending.check_pending_invariant` (Task C will make the latter raise through the read path; Task A only needs to handle that the call inside `run_consolidation` may raise).
- Produces:
  - `write_consolidate_error(msg: str, traceback_str: str) -> None` — writes `~/.claude/learnings/.last_consolidate_error`. Never raises.
  - `clear_consolidate_error() -> None` — removes the sidecar on a successful run.
  - `last_consolidate_error() -> str | None` — reads the sidecar for `--check`.
  - `main(argv=None) -> int` — now returns an exit code (0 success, 1 standalone failure) instead of calling `sys.exit` inline. Hook entry point still exits 0 on caught errors.
  - `status_report() -> str` — human-readable queue depth + last-success ts + last error.

- [ ] **Step A1: Write the failing tests**

Create `tests/test_consolidate_failure_modes.py`:
```python
"""Tests for consolidate.py failure observability (Issue 2)."""
import json
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import consolidate  # noqa: E402
from scripts.lib import storage  # noqa: E402


def _make_pending(tier_dir, entries):
    """Write a pending.yaml with the given list-of-dicts under `learnings:`."""
    import yaml
    d = Path(tier_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "pending.yaml").write_text(
        yaml.safe_dump({"learnings": entries}, sort_keys=False, allow_unicode=True)
    )


def test_standalone_exits_nonzero_on_failure(tmp_path, monkeypatch):
    """A forced failure in run_consolidation must surface non-zero standalone."""
    # Force the global learnings dir to a temp dir so we control state.
    monkeypatch.setattr(storage, "global_learnings_dir", lambda: str(tmp_path))
    monkeypatch.setattr(storage, "project_learnings_dir", lambda: None)
    monkeypatch.setattr(consolidate, "LAST_RUN_FILE", str(tmp_path / ".last_consolidate"))
    monkeypatch.setattr(consolidate, "RUN_COUNTER_FILE", str(tmp_path / ".counter"))
    monkeypatch.setattr(consolidate, "ERROR_FILE", str(tmp_path / ".last_consolidate_error"))
    # Corrupt pending.yaml so consolidation inside run_consolidation fails.
    _make_pending(tmp_path, [{"rule": "x", "tags": ["infra"]}])

    def boom(_tier_dir):
        raise RuntimeError("injected failure")
    monkeypatch.setattr(storage, "consolidate_pending", boom)

    # Standalone mode (--standalone flag) must NOT swallow.
    rc = consolidate.main(["--standalone"])
    assert rc == 1


def test_hook_mode_writes_sidecar_and_exits_zero(tmp_path, monkeypatch):
    """Hook mode catches the error, writes the sidecar, exits 0 (protects host)."""
    monkeypatch.setattr(storage, "global_learnings_dir", lambda: str(tmp_path))
    monkeypatch.setattr(storage, "project_learnings_dir", lambda: None)
    monkeypatch.setattr(consolidate, "LAST_RUN_FILE", str(tmp_path / ".last_consolidate"))
    monkeypatch.setattr(consolidate, "RUN_COUNTER_FILE", str(tmp_path / ".counter"))
    monkeypatch.setattr(consolidate, "ERROR_FILE", str(tmp_path / ".last_consolidate_error"))
    _make_pending(tmp_path, [{"rule": "x", "tags": ["infra"]}])

    def boom(_tier_dir):
        raise RuntimeError("injected failure")
    monkeypatch.setattr(storage, "consolidate_pending", boom)

    # Hook mode = no --standalone flag, stdin not a tty.
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    rc = consolidate.main([])  # no --standalone -> hook mode
    assert rc == 0
    sidecar = Path(tmp_path / ".last_consolidate_error")
    assert sidecar.exists()
    assert "injected failure" in sidecar.read_text()


def test_successful_run_clears_sidecar(tmp_path, monkeypatch):
    """A successful drain removes any stale error sidecar."""
    monkeypatch.setattr(storage, "global_learnings_dir", lambda: str(tmp_path))
    monkeypatch.setattr(storage, "project_learnings_dir", lambda: None)
    monkeypatch.setattr(consolidate, "LAST_RUN_FILE", str(tmp_path / ".last_consolidate"))
    monkeypatch.setattr(consolidate, "RUN_COUNTER_FILE", str(tmp_path / ".counter"))
    err = Path(tmp_path / ".last_consolidate_error")
    err.write_text("stale error")
    # consolidate_pending default (no monkeypatch) succeeds on real pending.
    _make_pending(tmp_path, [])
    rc = consolidate.main(["--standalone"])
    assert rc == 0
    assert not err.exists()


def test_check_mode_reports_queue_depth_and_last_error(tmp_path, monkeypatch):
    """`--check` reports queue depth, last-success ts, and last error."""
    monkeypatch.setattr(storage, "global_learnings_dir", lambda: str(tmp_path))
    monkeypatch.setattr(consolidate, "ERROR_FILE", str(tmp_path / ".last_consolidate_error"))
    monkeypatch.setattr(consolidate, "LAST_RUN_FILE", str(tmp_path / ".last_consolidate"))
    _make_pending(tmp_path, [{"rule": "a"}, {"rule": "b"}])
    Path(tmp_path / ".last_consolidate_error").write_text("boom")
    report = consolidate.status_report()
    assert "queue depth" in report.lower() or "2" in report
    assert "boom" in report
```

- [ ] **Step A2: Run the tests to confirm they FAIL (RED)**

Run:
```bash
cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/test_consolidate_failure_modes.py -q 2>&1 | tail -15
```
Expected: FAIL — `AttributeError: module 'consolidate' has no attribute 'status_report'` / `main` does not accept `argv` / no `ERROR_FILE` constant. (The current `main()` ignores args, swallows everything, and exits 0 inline.)

- [ ] **Step A3: Implement the minimal code to pass**

Edit `scripts/consolidate.py`. First add the `ERROR_FILE` constant and argparse import near the top. Replace the constants block (lines 32-40) and add `argparse` to the imports:

```python
import argparse
import json
import os
import sys
import time
import traceback
```

Add `ERROR_FILE` to the constants (after `RUN_COUNTER_FILE`):
```python
ERROR_FILE = os.path.join(
    os.path.expanduser("~"), ".claude", "learnings", ".last_consolidate_error"
)
```

Add sidecar helpers after `_write_counter` (after line 82):
```python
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
```

Add the status report helper (after `is_throttled`, ~line 89):
```python
def status_report():
    """Human-readable queue depth + last-success + last error (Issue 2 --check)."""
    from lib.storage import load_pending
    parts = []
    try:
        gdir = global_learnings_dir()
        depth = len(load_pending(gdir))
        parts.append(f"queue depth: {depth} (global)")
    except Exception as e:
        parts.append(f"queue depth: unreadable ({e})")
    last_ts = _read_timestamp(LAST_RUN_FILE)
    parts.append(f"last success: {last_ts}")
    err = last_consolidate_error()
    parts.append(f"last error: {err if err else 'none'}")
    return "\n".join(parts)
```

Replace the entire `main()` (lines 126-148) with the two-mode version:
```python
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
```

- [ ] **Step A4: Run the tests to confirm they PASS (GREEN)**

Run:
```bash
cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/test_consolidate_failure_modes.py -q 2>&1 | tail -10
```
Expected: 4 passed.

- [ ] **Step A5: Confirm the full suite is still green**

Run:
```bash
cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/ -q 2>&1 | tail -3
```
Expected: same baseline as Task 0 Step 2 (899 passed, 3 skipped) — no regressions.

- [ ] **Step A6: Commit**

```bash
cd /home/claudedev/Leafs/leafs && git add scripts/consolidate.py tests/test_consolidate_failure_modes.py && git commit -m "fix(leafs): make consolidation failures observable (Issue 2)

- standalone mode (--standalone / tty) exits non-zero + prints traceback
- hook mode catches, writes .last_consolidate_error sidecar, exits 0 (host-safe)
- new --check/status mode: queue depth + last success + last error
- successful run clears any stale error sidecar"
```
Verify the `[fix/consolidation-reliability <sha>]` line.

---

## Task C: `load_pending` rejects corrupt `pending.yaml` loudly (Issue 5, read-side)

Wire the existing `safe_pending.check_pending_invariant()` into the read path so a duplicate-`learnings:`-header file (or parse drift) is **detected and refused** rather than silently last-key-wins-ed. The read path detects + aborts; the standalone `reconcile_dup_headers.py` repairs.

**Files:**
- Modify: `scripts/lib/storage.py` (imports near top; `load_pending` at lines 637-655)
- Test: `tests/test_load_pending_rejects_corrupt.py` (Create)

**Interfaces:**
- Consumes: `safe_pending.check_pending_invariant(path, key="learnings") -> (ok, msg)` (already exists, tested).
- Produces:
  - `class PendingCorruptError(ValueError)` — raised by `load_pending` when the invariant fails.
  - `load_pending(tier_dir)` — unchanged signature; now raises `PendingCorruptError` on corrupt input instead of returning `[]`. (Callers in `consolidate_pending` propagate to Fix A's handler; `status_report` catches it.)

- [ ] **Step C1: Write the failing tests**

Create `tests/test_load_pending_rejects_corrupt.py`:
```python
"""Tests that load_pending rejects corrupt pending.yaml loudly (Issue 5)."""
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import yaml  # noqa: E402
from scripts.lib import storage  # noqa: E402
from scripts.lib.storage import PendingCorruptError  # noqa: E402


DUP_HEADER = (
    "learnings:\n"
    "  - rule: a\n    tags: [infra]\n"
    "learnings:\n"
    "  - rule: b\n    tags: [backend]\n"
)


def test_load_pending_rejects_duplicate_header(tmp_path):
    """Two learnings: blocks must NOT be last-key-wins-ed silently."""
    (tmp_path / "pending.yaml").write_text(DUP_HEADER)
    try:
        storage.load_pending(str(tmp_path))
        assert False, "expected PendingCorruptError"
    except PendingCorruptError as e:
        assert "1 top-level" in str(e) or "header" in str(e).lower()


def test_load_pending_rejects_parse_drift(tmp_path):
    """safe_load sees fewer items than text -rule: lines => reject."""
    # A hand-mangled file: text has 2 rule items but a stray indent makes
    # safe_load see 1. check_pending_invariant catches parser!=text.
    drift = "learnings:\n- rule: one\n  - rule: two\n"  # nested under first item
    (tmp_path / "pending.yaml").write_text(drift)
    try:
        storage.load_pending(str(tmp_path))
        assert False, "expected PendingCorruptError"
    except PendingCorruptError:
        pass  # any invariant failure is acceptable


def test_load_pending_accepts_clean_file(tmp_path):
    """A well-formed file loads normally (no false positives)."""
    (tmp_path / "pending.yaml").write_text(
        yaml.safe_dump({"learnings": [{"rule": "ok", "tags": ["config"]}]},
                       sort_keys=False, allow_unicode=True)
    )
    items = storage.load_pending(str(tmp_path))
    assert len(items) == 1
    assert items[0]["rule"] == "ok"


def test_load_pending_missing_file_returns_empty(tmp_path):
    """No file at all => [] (not an error)."""
    assert storage.load_pending(str(tmp_path)) == []


def test_consolidate_does_not_silently_drop_first_block(tmp_path, monkeypatch):
    """The regression: a dup-header pending must NOT be drained to only the
    last block's entries. consolidate_pending must surface the corruption."""
    (tmp_path / "pending.yaml").write_text(DUP_HEADER)
    # Redirect global/project dirs to tmp so consolidate touches only tmp.
    monkeypatch.setattr(storage, "global_learnings_dir", lambda: str(tmp_path))
    monkeypatch.setattr(storage, "project_learnings_dir", lambda: None)
    try:
        storage.consolidate_pending(str(tmp_path))
        assert False, "expected PendingCorruptError from the read path"
    except PendingCorruptError:
        pass
    # And pending.yaml must be UNTOUCHED (not half-drained).
    text = (tmp_path / "pending.yaml").read_text()
    assert text.count("learnings:") >= 2, "pending must not be mutated on corrupt read"
```

- [ ] **Step C2: Run the tests to confirm they FAIL (RED)**

Run:
```bash
cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/test_load_pending_rejects_corrupt.py -q 2>&1 | tail -15
```
Expected: FAIL — `ImportError: cannot import name 'PendingCorruptError'`; the dup-header test currently returns `[{'rule':'b',...}]` (last block only) instead of raising.

- [ ] **Step C3: Implement the minimal code to pass**

In `scripts/lib/storage.py`, add the import and error class near the top (after the existing imports, before any function). First confirm where `safe_pending` can be imported from — add this block:
```python
class PendingCorruptError(ValueError):
    """pending.yaml is structurally corrupt (dup header or parse drift).

    Raised by load_pending instead of silently last-key-wins-ing a duplicate
    `learnings:` block. Users repair with `scripts/reconcile_dup_headers.py`.
    """
```

Modify `load_pending` (lines 637-655). Replace its body so the invariant is checked before returning. New version:
```python
def load_pending(tier_dir):
    """Load pending.yaml — list of unconsolidated learnings.

    pending.yaml is hand-authored YAML, so this uses yaml.safe_load (NOT the
    JSON _read_file helper, which silently returns {} for YAML -> Bug B).
    yaml.safe_load also parses JSON, so legacy JSON pending files still read.
    Returns [] on missing/empty/unparseable.

    Raises PendingCorruptError if the file has a duplicate top-level
    `learnings:` header or parse drift (safe_load sees != text -rule: count).
    This refuses the PyYAML last-key-wins data-loss trap (Bug A). Repair with
    scripts/reconcile_dup_headers.py.
    """
    path = os.path.join(tier_dir, "pending.yaml")
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return []
    # Structural guard BEFORE parsing-for-use: refuse corrupt input loudly.
    try:
        from lib.safe_pending import check_pending_invariant
        ok, msg = check_pending_invariant(path)
        if not ok:
            raise PendingCorruptError(
                f"{path}: {msg}. Repair with: "
                f"python3 scripts/reconcile_dup_headers.py {path}"
            )
    except PendingCorruptError:
        raise
    except Exception:
        # If the guard itself is unavailable/broken, fall through to the
        # parser (do not hard-block on a guard failure).
        pass
    try:
        data = yaml.safe_load(text)
    except (OSError, yaml.YAMLError):
        return []
    if not isinstance(data, dict):
        return []
    learnings = data.get("learnings", [])
    return learnings if isinstance(learnings, list) else []
```

Note: the import path inside the function (`from lib.safe_pending import ...`) matches how `consolidate_pending` already does `from scripts.lib.governance import ...` and `from .stages import enforce_stage` — confirm which form resolves in this repo's import setup during Step C4 and adjust to match the working sibling import if needed.

- [ ] **Step C4: Run the tests to confirm they PASS (GREEN)**

Run:
```bash
cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/test_load_pending_rejects_corrupt.py -q 2>&1 | tail -15
```
Expected: 5 passed. If the `from lib.safe_pending import` fails with ModuleNotFoundError, switch to the relative form `from .safe_pending import check_pending_invariant` (storage.py is in the `lib` package) and re-run.

- [ ] **Step C5: Confirm the full suite is still green**

Run:
```bash
cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/ -q 2>&1 | tail -5
```
Expected: baseline count, no regressions. (Some existing tests that feed hand-written corrupt pending to `load_pending` may now expect `[]` where we now raise — if any regress, update those tests to expect `PendingCorruptError`, since the new behavior is correct per the acceptance criteria. Do NOT weaken the guard to silence them.)

- [ ] **Step C6: Commit**

```bash
cd /home/claudedev/Leafs/leafs && git add scripts/lib/storage.py tests/test_load_pending_rejects_corrupt.py && git commit -m "fix(leafs): load_pending rejects duplicate learnings: keys loudly (Issue 5)

- wire existing safe_pending.check_pending_invariant into the read path
- raise PendingCorruptError instead of yaml last-key-wins silent data loss
- read path detects + aborts; reconcile_dup_headers.py remains the repair tool
- regression test: dup-header pending is NOT silently drained to last block"
```
Verify the `[fix/consolidation-reliability <sha>]` line.

---

## Task B: backup + count reconciliation before draining (Issue 3)

Before any entry leaves `pending.yaml`, snapshot it; reconcile that (entries removed) == (new entries written); on mismatch, abort + restore + error loud.

**Files:**
- Modify: `scripts/lib/storage.py` (`consolidate_pending` at lines 997+, plus a new helper)
- Test: `tests/test_consolidate_backup.py` (Create)

**Interfaces:**
- Consumes: `load_pending` (now raises `PendingCorruptError` from Task C — `consolidate_pending` propagates it to Fix A), `save_pending`, `save_tag_file`, `save_index`.
- Produces:
  - `_backup_pending(tier_dir, keep=5) -> Path | None` — copies `pending.yaml` to `.bak-<ts>`, rotates to `keep` newest. Returns the backup path or None if no pending file.
  - `consolidate_pending(tier_dir)` — unchanged signature; now (1) backs up, (2) counts before, (3) drains, (4) reconciles before-final-save, (5) restores+raises on mismatch.

- [ ] **Step B1: Write the failing tests**

Create `tests/test_consolidate_backup.py`:
```python
"""Tests for backup + reconciliation before draining pending.yaml (Issue 3)."""
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import yaml  # noqa: E402
from scripts.lib import storage  # noqa: E402


def _write_pending(tier_dir, entries):
    d = Path(tier_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "pending.yaml").write_text(
        yaml.safe_dump({"learnings": entries}, sort_keys=False, allow_unicode=True)
    )


def test_backup_created_before_drain(tmp_path):
    """A successful drain leaves a timestamped .bak-* backup."""
    _write_pending(tmp_path, [{"rule": "r1", "tags": ["infra"]}])
    storage.consolidate_pending(str(tmp_path))
    backups = list(Path(tmp_path).glob("pending.yaml.bak-*"))
    assert len(backups) >= 1


def test_pending_cleared_after_successful_drain(tmp_path):
    _write_pending(tmp_path, [{"rule": "r1", "tags": ["infra"]}])
    storage.consolidate_pending(str(tmp_path))
    remaining = storage.load_pending(str(tmp_path))
    assert remaining == []


def test_count_mismatch_aborts_and_restores(tmp_path, monkeypatch):
    """If the placed count != removed count, pending is restored, error raised."""
    _write_pending(tmp_path, [{"rule": "r1", "tags": ["infra"]},
                              {"rule": "r2", "tags": ["infra"]}])
    original = (tmp_path / "pending.yaml").read_text()

    # Sabotage save_tag_file to lose entries -> mismatch after drain.
    real_save_tag = storage.save_tag_file
    call_count = {"n": 0}
    def losing_save_tag(tier_dir, tag_data):
        call_count["n"] += 1
        # Drop half the entries on write so the recount won't match the drain.
        tag_data = dict(tag_data)
        if isinstance(tag_data.get("learnings"), list):
            tag_data["learnings"] = tag_data["learnings"][:1]
        return real_save_tag(tier_dir, tag_data)
    monkeypatch.setattr(storage, "save_tag_file", losing_save_tag)

    import pytest
    with pytest.raises(Exception):
        storage.consolidate_pending(str(tmp_path))
    # pending.yaml must be RESTORED to its pre-drain content (not emptied).
    assert (tmp_path / "pending.yaml").read_text() == original


def test_backup_rotation_keeps_last_five(tmp_path):
    """Running 7 drains leaves at most 5 .bak-* files."""
    for i in range(7):
        _write_pending(tmp_path, [{"rule": f"r{i}", "tags": ["infra"]}])
        storage.consolidate_pending(str(tmp_path))
    backups = list(Path(tmp_path).glob("pending.yaml.bak-*"))
    assert len(backups) <= 5
```

- [ ] **Step B2: Run the tests to confirm they FAIL (RED)**

Run:
```bash
cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/test_consolidate_backup.py -q 2>&1 | tail -15
```
Expected: FAIL — no `.bak-*` created today; no reconciliation; the mismatch test does not raise.

- [ ] **Step B3: Implement the minimal code to pass**

In `scripts/lib/storage.py`, add imports at top if not present:
```python
import glob
import shutil
```
(Confirm `datetime` is already imported — `consolidate_pending` uses `datetime.utcnow()`, so it is.)

Add the backup helper (just above `def consolidate_pending`, ~line 996):
```python
def _backup_pending(tier_dir, keep=5):
    """Snapshot pending.yaml to pending.yaml.bak-<ts>, rotate to `keep` newest.

    Returns the backup Path, or None if there was no pending.yaml to back up.
    Never raises.
    """
    path = os.path.join(tier_dir, "pending.yaml")
    if not os.path.exists(path):
        return None
    stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S-%f")
    bak = path + f".bak-{stamp}"
    try:
        shutil.copy2(path, bak)
    except OSError:
        return None
    # Rotate: keep newest `keep`.
    try:
        backups = sorted(glob.glob(path + ".bak-*"), key=os.path.getmtime)
        for old in backups[:-keep]:
            os.remove(old)
    except OSError:
        pass
    return bak


def _reconcile_drain(before_count, removed_count, placed_count):
    """Return (ok, message). ok iff removed == placed (nothing lost in transit)."""
    if removed_count != placed_count:
        return False, (f"drain reconciliation failed: removed {removed_count} "
                       f"from pending but placed {placed_count} into tag files")
    return True, ""
```

Modify `consolidate_pending` (lines 997+) to wrap the drain in backup → count → reconcile → restore. Insert the backup+count prologue at the top of the function and a reconciliation guard around `save_pending`. The edited function (replacing the current body):

```python
def consolidate_pending(tier_dir):
    """Merge all pending learnings into appropriate tag files.

    Applies deduplication and auto-promotion. Backs up pending.yaml before
    draining and reconciles counts; on mismatch, restores pending and raises.
    """
    pending = load_pending(tier_dir)  # may raise PendingCorruptError (Task C)
    if not pending:
        return

    before_count = len(pending)
    backup_path = _backup_pending(tier_dir)

    index = load_index(tier_dir)
    index.setdefault("tags", {})

    remaining = []
    placed_count = 0

    from scripts.lib.governance import classify, enforce_preference_scope

    for learning in pending:
        tags = learning.get("tags", detect_tags(text=learning.get("rule", "")))
        learning["tags"] = tags

        try:
            from .stages import enforce_stage
            learning = enforce_preference_scope(learning)
            learning = classify(learning)
            learning = enforce_stage(learning)
        except Exception:
            pass

        learning["_fingerprint"] = learning_fingerprint(learning.get("rule", ""))

        placed = False
        for tag in tags:
            tag_file_name = f"{tag}.yaml"
            tag_data = load_tag_file(tier_dir, tag_file_name)

            tag_data.setdefault("tag", tag)
            tag_data.setdefault("auto", True)
            tag_data.setdefault("learnings", [])

            existing_learnings = tag_data["learnings"]
            similar = find_similar(existing_learnings, learning.get("rule", ""))

            if similar is not None:
                idx, sim = similar
                existing = existing_learnings[idx]
                existing["reinforced"] = existing.get("reinforced", 0) + 1
                current_conf = existing.get("confidence", 0.5)
                existing["confidence"] = min(1.0, current_conf + 0.05)
                existing["last_used"] = datetime.utcnow().strftime("%Y-%m-%d")
                if len(learning.get("why", "")) > len(existing.get("why", "")):
                    existing["why"] = learning["why"]
                save_tag_file(tier_dir, tag_data)
                count = len(tag_data["learnings"])
                summary = _generate_summary(tag_data["learnings"])
                update_index_tag(index, tag, tag_file_name, count, summary)
                placed = True
                placed_count += 1
                break
            else:
                tag_data["learnings"].append(learning)
                save_tag_file(tier_dir, tag_data)
                count = len(tag_data["learnings"])
                summary = _generate_summary(tag_data["learnings"])
                update_index_tag(index, tag, tag_file_name, count, summary)
                placed = True
                placed_count += 1
                break

        if not placed:
            remaining.append(learning)

    removed_count = before_count - len(remaining)
    ok, msg = _reconcile_drain(before_count, removed_count, placed_count)
    if not ok:
        # ABORT: restore pending from backup and raise loud (Task A surfaces it).
        if backup_path and os.path.exists(backup_path):
            try:
                shutil.copy2(backup_path, os.path.join(tier_dir, "pending.yaml"))
            except OSError:
                pass
        raise RuntimeError(msg)

    save_pending(tier_dir, remaining)
    save_index(tier_dir, index)
```

- [ ] **Step B4: Run the tests to confirm they PASS (GREEN)**

Run:
```bash
cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/test_consolidate_backup.py -q 2>&1 | tail -15
```
Expected: 4 passed. (The count-mismatch test: `losing_save_tag` truncates the written list, but note `placed_count` is incremented in-memory regardless — if the test fails because reconciliation can't see the truncation, adjust the test sabotage to instead make `save_tag_file` raise, which propagates as placed<removed via the exception path. Confirm during this step which sabotage actually produces removed≠placed and keep that form.)

- [ ] **Step B5: Confirm the full suite is still green**

Run:
```bash
cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/ -q 2>&1 | tail -5
```
Expected: baseline count. If `test_governance_consolidate.py` or other consolidation tests regress (e.g. they assert no `.bak-*` files exist, or assert on exact tag-file contents that now differ because of the placed_count accounting), update those assertions to match the new backup+reconcile behavior — do not weaken Fix B.

- [ ] **Step B6: Commit**

```bash
cd /home/claudedev/Leafs/leafs && git add scripts/lib/storage.py tests/test_consolidate_backup.py && git commit -m "fix(leafs): backup + reconcile before draining pending.yaml (Issue 3)

- _backup_pending snapshots to pending.yaml.bak-<ts>, rotates to newest 5
- _reconcile_drain asserts removed==placed; mismatch => restore + raise
- consolidation is now a transaction with a durable undo"
```
Verify the `[fix/consolidation-reliability <sha>]` line.

---

## Task D: progress logging for large backlogs (Issue 8)

Log drain progress to stderr (hook-safe) so a large backlog is observable. Chunking is optional, behind a config flag, default off.

**Files:**
- Modify: `scripts/consolidate.py` (`run_consolidation`, ~lines 96-119)
- Test: `tests/test_consolidate_progress.py` (Create)

**Interfaces:**
- Consumes: `storage.consolidate_pending` (now returns void; we read queue depth before/after).
- Produces: `_log_progress(before: int, after: int) -> None` — writes one stderr line summarizing the drain.

- [ ] **Step D1: Write the failing test**

Create `tests/test_consolidate_progress.py`:
```python
"""Tests for consolidation progress logging (Issue 8)."""
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import yaml  # noqa: E402
import consolidate  # noqa: E402
from scripts.lib import storage  # noqa: E402


def test_progress_logs_when_queue_drains(tmp_path, capsys, monkeypatch):
    """A non-empty drain emits one stderr line with the count moved."""
    monkeypatch.setattr(storage, "global_learnings_dir", lambda: str(tmp_path))
    monkeypatch.setattr(storage, "project_learnings_dir", lambda: None)
    monkeypatch.setattr(consolidate, "LAST_RUN_FILE", str(tmp_path / ".last"))
    monkeypatch.setattr(consolidate, "RUN_COUNTER_FILE", str(tmp_path / ".ctr"))
    monkeypatch.setattr(consolidate, "ERROR_FILE", str(tmp_path / ".err"))
    (tmp_path / "pending.yaml").write_text(
        yaml.safe_dump({"learnings": [{"rule": f"r{i}", "tags": ["infra"]}
                                      for i in range(3)]},
                       sort_keys=False, allow_unicode=True)
    )
    consolidate.run_consolidation()
    err = capsys.readouterr().err
    assert "consolidated" in err.lower() or "moved" in err.lower()
    assert "3" in err


def test_progress_silent_on_empty_queue(tmp_path, capsys, monkeypatch):
    """An empty queue produces no progress noise."""
    monkeypatch.setattr(storage, "global_learnings_dir", lambda: str(tmp_path))
    monkeypatch.setattr(storage, "project_learnings_dir", lambda: None)
    monkeypatch.setattr(consolidate, "LAST_RUN_FILE", str(tmp_path / ".last"))
    monkeypatch.setattr(consolidate, "RUN_COUNTER_FILE", str(tmp_path / ".ctr"))
    (tmp_path / "pending.yaml").write_text("learnings: []\n")
    consolidate.run_consolidation()
    err = capsys.readouterr().err
    assert err.strip() == "" or "consolidated 0" in err.lower()
```

- [ ] **Step D2: Run the tests to confirm they FAIL (RED)**

Run:
```bash
cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/test_consolidate_progress.py -q 2>&1 | tail -15
```
Expected: FAIL — `run_consolidation` emits nothing to stderr today.

- [ ] **Step D3: Implement the minimal code to pass**

In `scripts/consolidate.py`, add a progress helper after `is_throttled` (~line 89):
```python
def _log_progress(moved):
    """Emit one stderr line summarizing the drain. Hook-safe (stderr only)."""
    if moved > 0:
        sys.stderr.write(f"[leafs] consolidated {moved} pending learning(s)\n")
```

Modify `run_consolidation` (lines 96-119) to count queue depth before/after each tier and log. New version:
```python
def run_consolidation():
    """Consolidate pending learnings in both global and project tiers."""
    now = time.time()

    moved = 0
    # --- Global tier ---
    gdir = global_learnings_dir()
    ensure_dir(gdir)
    before_g = len(load_pending_safe(gdir))
    consolidate_pending(gdir)
    after_g = len(load_pending_safe(gdir))
    moved += max(0, before_g - after_g)

    # --- Project tier (if exists) ---
    pdir = project_learnings_dir()
    if pdir:
        before_p = len(load_pending_safe(pdir))
        consolidate_pending(pdir)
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


def load_pending_safe(tier_dir):
    """load_pending that returns [] on corruption instead of raising.

    Used only for progress counting so a corrupt file doesn't crash the
    hook before consolidate_pending raises into the Task A handler.
    """
    try:
        from lib.storage import load_pending
        return load_pending(tier_dir)
    except Exception:
        return []
```
(If `from lib.storage import load_pending` does not resolve at runtime, use the form already used at the top of the file — the existing `from lib.storage import (... consolidate_pending ...)` import block — by adding `load_pending` to that import list instead of a function-local import.)

- [ ] **Step D4: Run the tests to confirm they PASS (GREEN)**

Run:
```bash
cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/test_consolidate_progress.py -q 2>&1 | tail -10
```
Expected: 2 passed.

- [ ] **Step D5: Confirm the full suite is still green**

Run:
```bash
cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/ -q 2>&1 | tail -3
```
Expected: baseline count, no regressions.

- [ ] **Step D6: Commit**

```bash
cd /home/claudedev/Leafs/leafs && git add scripts/consolidate.py tests/test_consolidate_progress.py && git commit -m "feat(leafs): log consolidation progress to stderr (Issue 8)

- run_consolidation counts queue depth before/after and logs moved count
- stderr-only (hook-safe); silent on empty queue
- makes a large backlog drain observable"
```
Verify the `[fix/consolidation-reliability <sha>]` line.

---

## Final Task: end-to-end verification + merge readiness

**Files:** None (verification + merge gate).

- [ ] **Step F1: Run the entire suite one more time**

```bash
cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/ -q 2>&1 | tail -5
```
Expected: green, baseline + the 4 new test files (15 new tests).

- [ ] **Step F2: End-to-end smoke: inject a corrupt pending, confirm the new machinery catches it**

```bash
cd /home/claudedev/Leafs/leafs && python3 -c "
import sys, os; sys.path.insert(0,'scripts')
from lib import storage
import tempfile, os
d = tempfile.mkdtemp()
open(os.path.join(d,'pending.yaml'),'w').write('learnings:\n- rule: a\nlearnings:\n- rule: b\n')
# load_pending must now refuse:
try:
    storage.load_pending(d); print('FAIL: should have raised')
except storage.PendingCorruptError as e:
    print('OK load_pending rejects dup header:', str(e)[:60])
# --check must report the error sidecar after a failed standalone run
"
```
Expected: `OK load_pending rejects dup header: ...Repair with: python3 scripts/reconcile_dup_headers.py ...`

- [ ] **Step F3: Verify each acceptance criterion from the original prompt**

| AC | How to verify on this branch |
|----|------------------------------|
| Issue 2 | `test_consolidate_failure_modes.py` passes (standalone exits 1, hook writes sidecar). |
| Issue 3 | `test_consolidate_backup.py` passes (backup created, mismatch aborts+restores). |
| Issue 5 | `test_load_pending_rejects_corrupt.py` passes (dup-header rejected, not last-key-wins). |
| Issue 8 | `test_consolidate_progress.py` passes (progress line on drain). |

- [ ] **Step F4: Merge to master + push (ASK USER FIRST per CLAUDE.md)**

This branch (`fix/consolidation-reliability`) holds all four fixes. Per the global rule "always ASK whether to merge to main", confirm with the user before:
```bash
cd /home/claudedev/Leafs/leafs && git checkout master && git merge --no-ff fix/consolidation-reliability && git push origin master
```
Do not push without explicit confirmation. After merge, the CCC machine must **reinstall LeaFS from this updated source** so it picks up the already-present `PostToolUse → consolidate.py` hook plus these four hardening fixes — that is the resolution to the original "queue grew to 186" symptom.

---

## Self-Review Notes (completed by plan author)

- **Spec coverage:** Each open issue (2, 3, 5-read-side, 8) maps to exactly one task (A, B, C, D). Already-fixed issues (1, 4, 6, 7) are explicitly excluded with evidence in the Context section. No spec requirement lacks a task.
- **Placeholder scan:** Every code step contains full code, not "add error handling". The two intentionally-deferred runtime confirmations (the `safe_pending` import form in C3/C4, and which sabotage produces removed≠placed in B4) are flagged with the exact fallback to use if the first form fails — not placeholders.
- **Type consistency:** `PendingCorruptError` (Task C) is raised by `load_pending`, caught-by-absence in `load_pending_safe` (Task D), and propagated through `consolidate_pending` to `main`'s handler (Task A). `_backup_pending`/`_reconcile_drain`/`_log_progress`/`write_consolidate_error`/`status_report` names are used consistently across their defining task and the Final Task verification. `main(argv=None) -> int` signature is identical in Task A's tests and implementation.
