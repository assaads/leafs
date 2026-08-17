# LeaFS: reconcile matcher fix + pending.yaml append lock Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**⚠️ BRANCH OVERRIDE — this repo's default branch is `master`, NOT `main`.** Branch off `origin/master`, merge back to `master`, push `origin master`. Any tooling assuming `origin/main` is wrong here.

**⚠️ Deploy model override — there is NO ansible/VPS deploy for this repo.** Delivery = merge to `origin/master`. The live plugin is the marketplace clone at `~/.claude/plugins/marketplaces/leafs` (on the cloudcli container, excluded from claude-sync, updated by `git pull`). The deploy step is: `cd ~/.claude/plugins/marketplaces/leafs && git pull --ff-only && python3 -m pytest tests/ -q` (green suite in the live clone). Do NOT run ansible-pull for this repo.

**Goal:** Kill both pending.yaml corruption bugs observed live on 2026-08-16: (1) `reconcile_dup_headers.py` cannot repair the exact corruption the validator rejects (matcher mismatch + crash on unparseable blocks), and (2) concurrent sessions race on `pending.yaml` (lock-free load→append→save lost updates; interleaved writes produced `learnings: []` + indented items = parse error — twice, mid-repair, same day).

**Architecture:** (1) Make `reconcile_dup_headers.py` count headers the same way `safe_pending.count_top_headers` does (`ln.startswith("learnings:")` catches the flow-empty `learnings: []` form) and salvage unparseable blocks by dedent-reconstruction instead of crashing. (2) Add an exclusive `fcntl` file lock (`pending.yaml.lock`) around every read-modify-write of `pending.yaml` — the capture append path and `consolidate_pending`'s drain — and make `save_pending` atomic (tmp + `os.replace`) so readers never see a half-written file.

**Tech Stack:** Python 3 stdlib (fcntl, contextlib, os.replace), PyYAML, pytest. Repo layout: scripts under `scripts/`, lib under `scripts/lib/`, tests under `tests/` (pytest, plain functions, tmp_path).

**Incident facts the engineer needs (from the 2026-08-16 live session):**
- Corrupt form A: `learnings: []` line directly above a real `learnings:` block. Validator `scripts/lib/safe_pending.py::count_top_headers` counts BOTH (its matcher is `ln.startswith(f"{key}:")` — line ~44) → `PendingCorruptError`. Repair script `scripts/reconcile_dup_headers.py` line 43 uses `ln.rstrip() == f"{key}:"` → counts ONE → no-ops with `{'changed': False, 'headers_before': 1}`. Repair tool structurally cannot fix what the validator rejects.
- Corrupt form B: `learnings: []` followed by INDENTED items (no second header) — a hand-append (`>>` style, agents following the global CLAUDE.md instruction to write lessons to pending.yaml) landing after a `save_pending` empty-queue write. Whole file fails `yaml.safe_load` (flow scalar + block sequence). Today's reconcile would crash on it (`yaml.safe_load(text)` at line 63, unprotected).
- Writers that race: `scripts/capture.py` (UserPromptSubmit hook) does `pending = load_pending(tier_dir)` at line ~412, builds the learning (pending untouched in between), then `pending.append(learning); save_pending(tier_dir, pending)` at lines ~482-483. `scripts/lib/storage.py::consolidate_pending` does its own load→drain→save. Two live cloudcli sessions run these hooks on every prompt/tool-use. The observed lost-update: a lesson queued by session A vanished when session B's `save_pending` (loaded pre-A) overwrote the file.
- `save_pending` (storage.py ~746) writes in place with `open(path, "w")` — non-atomic; a reader mid-write sees truncated YAML.
- Existing tests: `tests/test_reconcile_dup_headers.py`, `tests/test_storage_pending_yaml.py` — extend both, follow their style.

**Non-goals (YAGNI):** No rewriting the global CLAUDE.md append instruction (hand-appends become SAFE once reconcile can repair + the queue drains within 60s anyway). No lock on tag files (consolidation is the only writer and races there only lose a merge, not data). No new deps.

---

### Task 1: reconcile — failing tests

**Files:**
- Modify: `tests/test_reconcile_dup_headers.py` (append tests)

- [ ] **Step 1: Write the failing tests** (append to the existing file, follow its imports — it already imports the reconcile function or invokes the script; if it invokes via subprocess, keep that style for the new cases):

```python
class TestMatcherFix:
    """2026-08-16 incident: validator counts `learnings: []` as a header,
    reconcile didn't — repair no-oped on the exact corruption it exists for."""

    def test_repairs_flow_empty_header_above_real_block(self, tmp_path):
        f = tmp_path / "pending.yaml"
        f.write_text(
            "learnings: []\n"
            "learnings:\n"
            '  - rule: "kept lesson"\n'
            '    why: "w"\n'
            '    type: "bugfix"\n'
        )
        rep = reconcile_duplicate_headers(str(f))
        assert rep["changed"] is True
        assert rep["headers_before"] == 2
        assert rep["unioned_items"] == 1
        text = f.read_text()
        assert text.count("learnings:") == 1
        assert "kept lesson" in text

    def test_repairs_flow_empty_header_with_indented_items_no_second_header(self, tmp_path):
        """Corrupt form B: `learnings: []` + indented items = unparseable whole-file.
        Salvage must recover the items, not crash."""
        f = tmp_path / "pending.yaml"
        f.write_text(
            "learnings: []\n"
            '  - rule: "salvaged lesson"\n'
            '    why: "w"\n'
            '    type: "bugfix"\n'
        )
        rep = reconcile_duplicate_headers(str(f))
        assert rep["changed"] is True
        assert rep["unioned_items"] == 1
        assert "salvaged lesson" in f.read_text()

    def test_reconcile_is_idempotent_after_repair(self, tmp_path):
        f = tmp_path / "pending.yaml"
        f.write_text("learnings: []\nlearnings:\n  - rule: \"x\"\n")
        reconcile_duplicate_headers(str(f))
        rep2 = reconcile_duplicate_headers(str(f))
        assert rep2["changed"] is False
```

(If the existing test file imports differently — e.g. runs the script via subprocess and parses stdout — adapt the three bodies to that harness; the assertions stay identical.)

- [ ] **Step 2: Run to verify they fail**

Run: `python3 -m pytest tests/test_reconcile_dup_headers.py -k MatcherFix -v`
Expected: test 1+2 FAIL (`changed` False / exception), test 3 may pass trivially — ensure 1+2 red before implementing.

- [ ] **Step 3: Commit**

```bash
git add tests/test_reconcile_dup_headers.py
git commit -m "test(reconcile): flow-empty header variant + unparseable-block salvage (red)"
```

### Task 2: reconcile — implementation

**Files:**
- Modify: `scripts/reconcile_dup_headers.py`

- [ ] **Step 1: Fix the header matcher** — replace line 43:

```python
    hidx = [i for i, ln in enumerate(lines) if ln.rstrip() == f"{key}:"]
```

with (mirrors `safe_pending.count_top_headers` — bare header, flow-empty `key: []`, any inline value):

```python
    hidx = [i for i, ln in enumerate(lines) if ln.startswith(f"{key}:")]
```

- [ ] **Step 2: Fix the early no-op guard** — the existing early return breaks form B (a single `learnings: []` header with indented items has `len(hidx) == 1` after the matcher fix, so salvage would never run). Replace:

```python
    if len(hidx) <= 1:
        return {"changed": False, "headers_before": len(hidx), "blocks_merged": 0,
                "unioned_items": None, "safe_load_before": None, "safe_load_after": None}
```

with (only no-op when the file ALSO parses cleanly):

```python
    if len(hidx) <= 1:
        try:
            yaml.safe_load(text)
            return {"changed": False, "headers_before": len(hidx), "blocks_merged": 0,
                    "unioned_items": None, "safe_load_before": None, "safe_load_after": None}
        except yaml.YAMLError:
            pass  # single header but unparseable (form B) — fall through to salvage
```

- [ ] **Step 3: Salvage unparseable blocks** — replace the block-item parse (lines ~48-53):

```python
    blocks = []
    for bi, start in enumerate(hidx):
        end = hidx[bi + 1] if bi + 1 < len(hidx) else len(lines)
        seg = "\n".join(lines[start:end])
        items = (yaml.safe_load(seg) or {}).get(key) or []
        blocks.append(items)
```

with:

```python
    def _salvage(seg: str) -> list:
        """Recover items from an unparseable block (e.g. `key: []` header with
        indented items hand-appended after it — live corruption 2026-08-16).
        Strip header line(s), dedent the body to column 0, re-parse under a
        fresh header. Raises the original error if salvage yields nothing."""
        body = [ln for ln in seg.splitlines() if not ln.startswith(f"{key}:")]
        if not any(ln.strip() for ln in body):
            raise ValueError(f"salvage found no item lines in: {seg[:80]!r}")
        indents = [len(ln) - len(ln.lstrip()) for ln in body if ln.strip()]
        base = min(indents)
        text = f"{key}:\n" + "\n".join(
            (ln[base:] if ln.strip() else "") for ln in body
        )
        return (yaml.safe_load(text) or {}).get(key) or []

    blocks = []
    for bi, start in enumerate(hidx):
        end = hidx[bi + 1] if bi + 1 < len(hidx) else len(lines)
        seg = "\n".join(lines[start:end])
        try:
            items = (yaml.safe_load(seg) or {}).get(key) or []
        except yaml.YAMLError:
            items = _salvage(seg)
        blocks.append(items)
```

- [ ] **Step 4: Guard the before-count** — line ~63 `before = len((yaml.safe_load(text) or {}).get(key) or [])` crashes on corrupt-whole-file input; wrap:

```python
    try:
        before = len((yaml.safe_load(text) or {}).get(key) or [])
    except yaml.YAMLError:
        before = -1  # unparseable pre-state; the post-state check below still guards
```

and relax the exit-2 guard in `main()` accordingly: `if rep["changed"] and not a.dry_run and rep["safe_load_after"] <= max(rep["safe_load_before"], 0):` (a before of -1 must not false-trigger the warning when items were recovered).

- [ ] **Step 5: Run tests**

Run: `python3 -m pytest tests/test_reconcile_dup_headers.py -v`
Expected: ALL PASS (old + 3 new)

- [ ] **Step 6: Commit**

```bash
git add scripts/reconcile_dup_headers.py
git commit -m "fix(reconcile): match flow-empty header like the validator + salvage unparseable blocks"
```

### Task 3: storage lock + atomic save — failing tests

**Files:**
- Modify: `tests/test_storage_pending_yaml.py` (append tests)

- [ ] **Step 1: Write the failing tests**

```python
class TestPendingLock:
    """2026-08-16 incident: concurrent sessions' load→append→save races lost
    lessons and corrupted pending.yaml. append_pending must serialize."""

    def test_append_pending_adds_item_and_single_header(self, tmp_path):
        storage.append_pending(str(tmp_path), {"rule": "r1", "type": "bugfix"})
        storage.append_pending(str(tmp_path), {"rule": "r2", "type": "bugfix"})
        pend = storage.load_pending(str(tmp_path))
        assert [p["rule"] for p in pend] == ["r1", "r2"]
        text = (tmp_path / "pending.yaml").read_text()
        assert text.count("learnings:") == 1

    def test_concurrent_appends_lose_nothing(self, tmp_path):
        """20 subprocesses x 5 appends each -> all 100 present, header count 1."""
        import subprocess, sys, textwrap
        code = textwrap.dedent(f"""
            import sys
            sys.path.insert(0, "{Path(__file__).resolve().parents[1]}")
            sys.path.insert(0, "{Path(__file__).resolve().parents[1] / 'scripts'}")
            from lib import storage
            for i in range(5):
                storage.append_pending("{tmp_path}", {{"rule": f"p{{sys.argv[1]}}-{{i}}", "type": "bugfix"}})
        """)
        procs = [subprocess.Popen([sys.executable, "-c", code, str(n)]) for n in range(20)]
        assert all(p.wait() == 0 for p in procs)
        pend = storage.load_pending(str(tmp_path))
        assert len(pend) == 100
        assert (tmp_path / "pending.yaml").read_text().count("learnings:") == 1


class TestAtomicSavePending:
    def test_save_pending_leaves_no_tmp_and_is_atomic_replace(self, tmp_path):
        storage.save_pending(str(tmp_path), [{"rule": "x", "type": "bugfix"}])
        assert list(tmp_path.glob("pending.yaml.tmp*")) == []
        assert storage.load_pending(str(tmp_path))[0]["rule"] == "x"
```

(Adapt imports to the test file's existing import style — `from scripts.lib import storage` vs `from lib import storage` — match what's there; the file already tests `load_pending`/`save_pending` so the import exists. `Path` is already imported by the test module's pathlib usage — keep consistent.)

- [ ] **Step 2: Run to verify they fail**

Run: `python3 -m pytest tests/test_storage_pending_yaml.py -k 'PendingLock or AtomicSavePending' -v`
Expected: FAIL — `append_pending` missing (AttributeError), atomic test may pass trivially (keep it green-blocking for Task 4).

- [ ] **Step 3: Commit**

```bash
git add tests/test_storage_pending_yaml.py
git commit -m "test(storage): pending append lock + atomic save (red)"
```

### Task 4: storage lock + atomic save — implementation

**Files:**
- Modify: `scripts/lib/storage.py`

- [ ] **Step 1: Add imports** (top of storage.py, with the existing stdlib imports):

```python
import fcntl
from contextlib import contextmanager
```

- [ ] **Step 2: Add lock + append_pending** (place directly above `def save_pending`):

```python
@contextmanager
def pending_lock(tier_dir):
    """Exclusive cross-process lock serializing pending.yaml read-modify-write.

    Two live sessions run capture (append) and consolidate (drain) hooks
    concurrently; the unlocked load→append→save race lost lessons and produced
    dup-header / flow-empty+indented corruption (2026-08-16, twice, live).
    """
    ensure_dir(tier_dir)
    lock_path = os.path.join(tier_dir, "pending.yaml.lock")
    fh = open(lock_path, "a+")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield
    finally:
        fh.close()  # closing releases the flock


def append_pending(tier_dir, learning):
    """Append one learning under the exclusive lock (atomic vs other sessions)."""
    with pending_lock(tier_dir):
        pending = load_pending(tier_dir)
        pending.append(learning)
        save_pending(tier_dir, pending)
```

- [ ] **Step 3: Make save_pending atomic** — replace its body's `with open(path, "w", ...) as f:` write with tmp+replace, keeping the never-raise contract:

```python
def save_pending(tier_dir, learnings):
    """Write pending.yaml with list of learnings (YAML, single header).

    Atomic (tmp + os.replace): concurrent readers never observe a truncated
    file, and a crash mid-write cannot destroy the previous queue.
    """
    path = os.path.join(tier_dir, "pending.yaml")
    try:
        ensure_dir(os.path.dirname(path))
        tmp = path + f".tmp-{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            yaml.safe_dump(
                {"learnings": learnings},
                f,
                sort_keys=False,
                allow_unicode=True,
                default_flow_style=False,
            )
        os.replace(tmp, path)
    except OSError:
        pass
```

- [ ] **Step 4: Route the writers through the lock.**

(a) `scripts/lib/storage.py::consolidate_pending` — wrap its pending read-modify-write span in the lock. Shape (adapt names to the actual body — read the function first; the invariant is: the `load_pending` call and the `save_pending` that empties the queue MUST be inside ONE `pending_lock` scope, tag-file writes may stay outside):

```python
    with pending_lock(tier_dir):
        pending = load_pending(tier_dir)
        # ... existing drain logic that decides which items move where ...
        save_pending(tier_dir, remaining)  # or [] when fully drained
    # ... existing tag-file writes, index updates ...
```

If the existing body interleaves tag-file writes between load and save, hoist only the pending load/append-bookkeeping into the lock and keep writes after — but the queue-emptying `save_pending` must happen inside the same lock as the `load_pending` that read the queue, or a concurrent `append_pending` between them gets silently drained unread.

(b) `scripts/capture.py` — delete the early `pending = load_pending(tier_dir)` line (~412, comment `# Load existing pending` above it too; `pending` is unused until the append) and replace the final two lines:

```python
    pending.append(learning)
    save_pending(tier_dir, pending)
```

with:

```python
    append_pending(tier_dir, learning)
```

(adding `append_pending` to the existing `from lib.storage import (...)` block at capture.py ~line 25).

- [ ] **Step 5: Run tests**

Run: `python3 -m pytest tests/test_storage_pending_yaml.py tests/test_reconcile_dup_headers.py -v`
Expected: ALL PASS — the 100-append concurrency test is the money shot.

- [ ] **Step 6: Commit**

```bash
git add scripts/lib/storage.py scripts/capture.py
git commit -m "fix(storage): fcntl lock around pending read-modify-write + atomic save_pending"
```

### Task 5: README note + full suite

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Append a short "Concurrency" subsection** (find the section covering pending.yaml/consolidation — if none, add under a new `## Concurrency` heading near the storage docs):

```markdown
## Concurrency

Multiple live sessions write `pending.yaml` concurrently (capture appends on
UserPromptSubmit; consolidate drains on PostToolUse). All read-modify-write is
serialized through an exclusive `fcntl` lock on `pending.yaml.lock`
(`storage.pending_lock` / `storage.append_pending`), and `save_pending` is an
atomic tmp+`os.replace`. Hand-appends (agents following user CLAUDE.md
instructions) can still interleave textually — `reconcile_dup_headers.py`
detects and repairs every known corruption form, including the flow-empty
`learnings: []` header variants.
```

- [ ] **Step 2: Full suite + live smoke**

Run: `python3 -m pytest tests/ -q`
Expected: green (pre-existing failures must be compared against clean `origin/master` first — if red there too, not yours).

Smoke against the LIVE queue (safe — the drain is idempotent): `cd ~/.claude/plugins/marketplaces/leafs && python3 scripts/consolidate.py --check` — reports queue depth + last error, no mutation.

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs(readme): pending.yaml concurrency model (lock + atomic save + reconcile)"
```

### Task 6: ship (merge to master + marketplace update — NO ansible)

- [ ] Self-review `git diff origin/master...HEAD`, merge to `master` + push `origin master` per the ship skill (branch override: master, not main).
- [ ] Deploy = update the live marketplace clone: `cd ~/.claude/plugins/marketplaces/leafs && git pull --ff-only`, then verify LIVE: `python3 -m pytest tests/ -q` green in the clone, `python3 scripts/consolidate.py --check` clean, and after a few tool uses in any session `~/.claude/learnings/pending.yaml` still has exactly one `learnings:` header (`grep -c '^learnings:' ~/.claude/learnings/pending.yaml` → 1).
- [ ] Do NOT run ansible-pull for this repo (it deploys ccc, not leafs).
