# Cover-Based Hybrid Memory Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give leafs a constant-size, recency-decaying memory context (OptMem's `cover` algorithm) fused with leafs' existing domain/confidence relevance scoring — the **(C) Hybrid** architecture: global temporal tree for *recency resolution* + domain scoring for *relevance*, fused at retrieval time.

**Architecture:** A new append-only `MemoryJournal` (JSONL log + rebuildable summary tree) becomes the temporal backbone; `cover()` (already landed in `leafs/cover.py`) tiles it into a fixed budget; `score_learning()` ranks within each block. Retrieval picks a *constant-size* window whose resolution decays with age, with the most-relevant lesson heading each block's summary. An agent-driven `nap` produces summaries; `recall`/`zoom` give on-demand pull.

**Tech Stack:** Python ≥3.11, stdlib only (no new deps — matches leafs' identity), pytest/unittest, JSONL storage. Algorithm ported from OptMem (logic only; OptMem has no license).

---

## Scope Note (read first)

The three tiers are semi-independent subsystems that share the `cover` foundation:

- **Tier 1 — Foundation** (Tasks 1–5): execution-ready, full TDD detail. Lands the constant-context retrieval + append-only store. Produces working, testable software on its own. **Build this first, end-to-end.**
- **Tier 2 — Capabilities** (Tasks 6–9): `recall`/`zoom`, agent-driven `nap`, snapshot-T pagination. Concrete tasks; Task 8 has one decision to confirm (the `nap` trigger model).
- **Tier 3 — Discipline** (Tasks 10–11): config split + externalize-intelligence. Lighter; refactor-flavored.

If you want, Tier 2 and Tier 3 can be split into separate plan docs after Tier 1 lands. They are written here so the full arc is visible, as requested.

## File Structure

**Package (`leafs/`) — the active, clean dev surface:**
- `leafs/cover.py` — ✅ EXISTS (spike). `cover`, `tile`, `view`, `hybrid_view`, etc.
- `leafs/journal.py` — **NEW**. `MemoryJournal`: append-only JSONL log + dense-prefix summary tree + file lock. Replaces the rewrite-on-every-mutation storage model for the temporal path.
- `leafs/temporal.py` — **NEW**. `TemporalRetriever`: fuses `cover` + `score_learning`-style scoring → constant-size hybrid context. (Kept out of `retrieval.py` so the package stays decoupled from the plugin's `scripts/lib`.)
- `leafs/integration.py` — **MODIFY**. Add `temporal_context()` / `recall()` / `zoom()` to the `leaFS` facade.
- `leafs/cli.py` — **MODIFY**. Add `recall`, `zoom`, `nap` subcommands.
- `leafs/__init__.py` — **MODIFY**. Re-export `cover`, `MemoryJournal`, `TemporalRetriever`.
- `config/leafs_config.yaml` — **MODIFY**. Add `retrieval` block (mode, budget, reading-vs-storage).

**Plugin (`scripts/`) — the live SessionStart path:**
- `scripts/lib/retrieval.py` — **MODIFY**. Add `retrieve_temporal()` / `retrieve_hybrid()` reusing the package's `TemporalRetriever`.
- `scripts/retrieve.py` — **MODIFY**. Route by `retrieval_mode` config; close the known gap where it still calls the old `get_learnings_for_context`.
- `scripts/lib/config.py` — **MODIFY**. Add `retrieval_mode`, `retrieval_max_lines` to `CONFIG_DEFAULTS`.
- `scripts/lib/evolution.py` — **MODIFY** (Tier 2). Upgrade `propose_merges` → agent-driven `nap`.

**Tests:** every new module gets a `tests/test_<module>.py` written FIRST (TDD).

---

# TIER 1 — FOUNDATION (execution-ready)

## Task 1: Export `cover` from the package public API

**Files:**
- Modify: `leafs/__init__.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_cover.py` (or a new `tests/test_exports.py`):

```python
import unittest
import leafs


class TestPackageExports(unittest.TestCase):
    def test_cover_symbols_exported(self):
        for name in ("cover", "view", "hybrid_view", "MemoryJournal", "TemporalRetriever"):
            self.assertTrue(hasattr(leafs, name), f"leafs.{name} not exported")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_exports.py -q`
Expected: FAIL — `MemoryJournal`, `TemporalRetriever` not defined yet (cover/view/hybrid_view will pass after this task's edit).

- [ ] **Step 3: Add cover re-exports to `leafs/__init__.py`**

In `leafs/__init__.py`, add to the imports block:

```python
from leafs.cover import cover, hybrid_view, view
```

and extend `__all__` with `"cover"`, `"view"`, `"hybrid_view"`. (Leave `MemoryJournal`/`TemporalRetriever` for their tasks; this task's test will still fail on those until Tasks 2/4 — that's expected, or split the assertion.)

- [ ] **Step 4: Run test**

Run: `python3 -m pytest tests/test_exports.py::TestPackageExports::test_cover_symbols_exported -q`
Expected: cover/view/hybrid_view PASS; the other two fail until later tasks.

- [ ] **Step 5: Commit**

```bash
git add leafs/__init__.py tests/test_exports.py
git commit -m "feat(leafs): export cover/view/hybrid_view from package public API"
```

---

## Task 2: `MemoryJournal` — append-only JSONL log + summary tree

This is the backbone. Append-only kills the rewrite-on-every-mutation write-amplification (`docs/specs/deferred-work.md` #2), the last-writer-wins race (#3), and the `pending.yaml` duplicate-header corruption class.

**Design:** line-addressed JSONL (line number = identity = O(1) append, no index). Each line is a memory record `{"i": <int>, "ts": <iso>, "text": <str>, "tags": [...]}`. The summary tree lives in sibling files `TREE/<size>` as a dense prefix (OptMem invariant: level file holds blocks `0..k-1` with no gaps, so `len(file)` tells you how far it got — no scan).

**Files:**
- Create: `leafs/journal.py`
- Test: `tests/test_journal.py`

- [ ] **Step 1: Write the failing tests**

`tests/test_journal.py`:

```python
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from leafs.journal import MemoryJournal


class _JournalTestBase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-journal-")
        self.j = MemoryJournal(self.tmpdir)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)


class TestAppendAndRead(_JournalTestBase):
    def test_append_returns_increasing_index_and_is_positional(self):
        a = self.j.append("first", tags=["backend"])
        b = self.j.append("second", tags=["frontend"])
        self.assertEqual(a, 0)
        self.assertEqual(b, 1)
        self.assertEqual(self.j.read(0)["text"], "first")
        self.assertEqual(self.j.read(1)["text"], "second")

    def test_log_is_append_only_never_rewritten(self):
        self.j.append("x")
        size_before = Path(self.j.log_path).stat().st_size
        self.j.append("y")
        self.assertGreater(Path(self.j.log_path).stat().st_size, size_before)
        # appending never shrinks/truncates
        self.j.append("z")
        self.assertGreater(Path(self.j.log_path).stat().st_size, size_before)


class TestSummaryTree(_JournalTestBase):
    def test_pending_count_by_file_length_no_scan(self):
        for i in range(10):
            self.j.append(f"mem {i}")
        # 10 memories -> buildable size-2 blocks: [0,2),[2,4),[6,8),[8,10) = 5
        pending = self.j.pending()
        sizes = {b[1] - b[0] for b in pending}
        self.assertTrue(all(s == 2 for s in sizes))  # nothing built yet
        self.assertEqual(len(pending), 5)

    def test_dense_prefix_invariant_after_build(self):
        for i in range(8):
            self.j.append(f"mem {i}")
        # build the first size-2 summary [0,2)
        self.j.build_summary(0, 2, compressor=lambda lo, hi, recs: "SUM")
        # level file TREE/2 now has exactly 1 record (dense prefix 0..0)
        self.assertEqual(self.j.level_count(2), 1)
        # pending no longer includes [0,2)
        self.assertNotIn((0, 2), self.j.pending())
        self.assertIn((2, 4), self.j.pending())

    def test_work_spike_one_append_is_bounded(self):
        for i in range(1000):
            self.j.append(f"mem {i}")
        # appending one more creates at most ~log2 memory new buildable blocks
        before = sum(self.j.level_count(s) for s in (2, 4, 8, 16, 32))
        self.j.append("one more")
        after = sum(self.j.level_count(s) for s in (2, 4, 8, 16, 32))
        # new buildable blocks <= 16 (the documented bound)
        # (pending grows by at most ~log2; check it stays small)
        self.assertLessEqual(len(self.j.pending()), 16 + 5)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python3 -m pytest tests/test_journal.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'leafs.journal'`.

- [ ] **Step 3: Implement `leafs/journal.py`**

```python
"""MemoryJournal -- append-only JSONL memory log + dense-prefix summary tree.

The temporal backbone for the (C) Hybrid retrieval design. Append-only kills
the rewrite-on-every-mutation write amplification, the last-writer-wins race,
and the duplicate-header corruption class that plague rewrite-in-place stores
(see docs/specs/deferred-work.md #2, #3).

Line number IS identity: memory ``i`` is line ``i`` of LOG.jsonl, so append is
O(1) and positional read is a single line seek -- no index file to keep in
sync. The summary tree lives in ``TREE/<size>`` as a *dense prefix* (OptMem
invariant): ``TREE/<s>`` always holds blocks ``0..k-1`` with no gaps, so
``file_len // record_len`` is exactly "how far this level got" -- pending work
is counted by one ``stat`` per level, never a scan.

Stdlib-only. Uses a trivial fixed-width summary record (the summary text is
capped at SUMMARY_CHARS). The compressor is injected so the agent (``nap``)
can supply real LLM compression in Tier 2; tests use a fake compressor.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

__all__ = ["MemoryJournal"]

_LOG_NAME = "LOG.jsonl"
_TREE_DIR = "TREE"
SUMMARY_CHARS = 280          # one summary line, OptMem-style budget
_SUMMARY_REC = SUMMARY_CHARS + 32   # fixed-width: "#<lo>-<hi> <text>" padded


class MemoryJournal:
    """Append-only memory log + rebuildable summary tree."""

    def __init__(self, store_path: str) -> None:
        self.dir = Path(store_path)
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / _TREE_DIR).mkdir(exist_ok=True)
        self.log_path = self.dir / _LOG_NAME
        self._lock = threading.Lock()
        # Touch the log so reads of an empty journal are well-defined.
        self.log_path.touch(exist_ok=True)

    # ---- append / read -------------------------------------------------

    def append(self, text: str, tags: Optional[list] = None) -> int:
        """Append one memory; return its 0-based index. O(1)."""
        text = " ".join(str(text).split())[:SUMMARY_CHARS]
        i = self._count_lines()
        record = {"i": i, "ts": _now(), "text": text, "tags": list(tags or [])}
        with self._lock:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return i

    def read(self, i: int) -> dict:
        """Return memory #i (positional). Raises IndexError if out of range."""
        with open(self.log_path, "r", encoding="utf-8") as f:
            for lineno, line in enumerate(f):
                if lineno == i:
                    return json.loads(line)
        raise IndexError(f"memory #{i} out of range (log has {lineno + 1} lines)")

    def __len__(self) -> int:
        return self._count_lines()

    def _count_lines(self) -> int:
        """Number of memories = number of log lines."""
        if not self.log_path.exists():
            return 0
        with open(self.log_path, "r", encoding="utf-8") as f:
            return sum(1 for _ in f)

    # ---- summary tree (dense prefix) -----------------------------------

    def _tree_path(self, size: int) -> Path:
        return self.dir / _TREE_DIR / str(size)

    def level_count(self, size: int) -> int:
        """How many size-`size` blocks are built (dense prefix length)."""
        p = self._tree_path(size)
        if not p.exists():
            return 0
        return p.stat().st_size // _SUMMARY_REC

    def build_summary(self, lo: int, hi: int,
                      compressor: Callable[[int, int, list[dict]], str]) -> str:
        """Build the summary for block [lo, hi) and append it to TREE/<size>.

        Enforces the dense-prefix + in-order rule: a block may only be built
        if every smaller block before it at this level is already built, AND
        its two halves exist (raw memories for size 2, child summaries above).
        """
        size = hi - lo
        if size < 2 or (size & (size - 1)) != 0 or lo % size != 0:
            raise ValueError(f"[{lo},{hi}) is not an aligned power-of-two block")
        have = self.level_count(size)
        expected_index = lo // size
        if expected_index != have:
            raise ValueError(
                f"out-of-order build: [{lo},{hi}) is block #{expected_index} "
                f"but level {size} is only built through #{have - 1}"
            )
        if size == 2:
            children = [self.read(lo), self.read(lo + 1)]
        else:
            mid = (lo + hi) // 2
            children = [
                {"text": self.get_summary(lo, mid) or ""},
                {"text": self.get_summary(mid, hi) or ""},
            ]
        summary = compressor(lo, hi, children)[:SUMMARY_CHARS]
        record = f"#{lo}-{hi - 1} {summary}".ljust(_SUMMARY_REC)[:_SUMMARY_REC]
        with self._lock:
            with open(self._tree_path(size), "a", encoding="utf-8") as f:
                f.write(record + "\n")
        return summary

    def get_summary(self, lo: int, hi: int) -> Optional[str]:
        """Read the built summary for [lo, hi), or None if not built."""
        size = hi - lo
        idx = lo // size
        if idx >= self.level_count(size):
            return None
        p = self._tree_path(size)
        with open(p, "r", encoding="utf-8") as f:
            f.seek(idx * _SUMMARY_REC)
            chunk = f.read(_SUMMARY_REC)
        return chunk.strip()

    def pending(self) -> list[tuple[int, int]]:
        """Buildable-but-unbuilt blocks, smallest first. O(log T) stats."""
        T = len(self)
        todo: list[tuple[int, int]] = []
        size = 2
        while size <= T:
            have = self.level_count(size)
            for k in range(have, T // size):
                todo.append((k * size, (k + 1) * size))
            size *= 2
        return todo


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python3 -m pytest tests/test_journal.py -q`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add leafs/journal.py tests/test_journal.py
git commit -m "feat(leafs): add MemoryJournal append-only log + dense-prefix summary tree"
```

---

## Task 3: Seed the journal from an existing `LessonStore` (migration)

So the temporal path works on real leafs data without re-capturing everything.

**Files:**
- Modify: `leafs/journal.py` (add `seed_from_lessons`)
- Test: `tests/test_journal.py`

- [ ] **Step 1: Write the failing test**

Add to `tests/test_journal.py`:

```python
from leafs.core import LessonStore


class TestSeedFromLessons(_JournalTestBase):
    def test_seed_appends_lessons_oldest_first(self):
        store = LessonStore(tempfile.mkdtemp(prefix="leafs-seed-"))
        store.add_lesson("Old", "body", created_at="2026-01-01")
        store.add_lesson("New", "body", created_at="2026-06-01")
        n = self.j.seed_from_lessons(store.get_all_lessons())
        self.assertEqual(n, 2)
        self.assertEqual(self.j.read(0)["text"], "Old")   # oldest first
        self.assertEqual(self.j.read(1)["text"], "New")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_journal.py::TestSeedFromLessons -q`
Expected: FAIL — `AttributeError: 'MemoryJournal' object has no attribute 'seed_from_lessons'`.

- [ ] **Step 3: Implement**

Add method to `MemoryJournal`:

```python
    def seed_from_lessons(self, lessons) -> int:
        """Append lesson titles (oldest first) and return the count added.

        Idempotent-ish: callers should seed into a fresh journal or track the
        offset. Order is by ``created_at`` so high index == most recent (what
        ``cover`` treats as the present).
        """
        ordered = sorted(lessons, key=lambda l: getattr(l.metadata, "created_at", "") or "")
        for lesson in ordered:
            self.append(
                lesson.title,
                tags=list(getattr(lesson.metadata, "tags", []) or []),
            )
        return len(ordered)
```

- [ ] **Step 4: Run test**

Run: `python3 -m pytest tests/test_journal.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add leafs/journal.py tests/test_journal.py
git commit -m "feat(leafs): seed MemoryJournal from an existing LessonStore"
```

---

## Task 4: `TemporalRetriever` — the (C) Hybrid fusion

Fuses `cover()` (recency resolution) with a relevance scorer (domain/confidence, mirroring `scripts/lib/retrieval.py:score_learning`) into a constant-size context.

**Files:**
- Create: `leafs/temporal.py`
- Test: `tests/test_temporal.py`

- [ ] **Step 1: Write the failing test**

`tests/test_temporal.py`:

```python
import shutil
import tempfile
import unittest

from leafs.journal import MemoryJournal
from leafs.temporal import TemporalRetriever


class TestHybridContext(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-temporal-")
        self.j = MemoryJournal(self.tmpdir)
        for i in range(200):
            self.j.append(f"lesson {i}", tags=["backend"] if i % 2 else ["frontend"])

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_context_is_constant_size_regardless_of_store(self):
        r = TemporalRetriever(self.j, budget=96)
        ctx = r.context(active_domains=["backend"])
        # one line per block, <= budget
        self.assertLessEqual(len(ctx.splitlines()), 96)

    def test_relevance_ranks_within_block(self):
        r = TemporalRetriever(self.j, budget=1)   # force one big block
        ctx = r.context(active_domains=["backend"])
        # the heading (first line of the block) should be backend-tagged
        first = ctx.splitlines()[0]
        self.assertIn("backend", first.lower())  # summary head is most-relevant

    def test_bigger_store_same_budget(self):
        for i in range(2000):
            self.j.append(f"more {i}", tags=["backend"])
        r = TemporalRetriever(self.j, budget=96)
        self.assertLessEqual(len(r.context(active_domains=["backend"]).splitlines()), 96)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_temporal.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'leafs.temporal'`.

- [ ] **Step 3: Implement `leafs/temporal.py`**

```python
"""TemporalRetriever -- (C) Hybrid retrieval: cover (recency) x score (relevance).

``cover()`` fixes HOW MUCH detail each age-band gets (a constant-size window
whose resolution decays toward the past). A relevance scorer fixes WHICH memory
heads each block's summary (most-relevant first) -- this is where leafs'
domain-match / confidence scoring plugs in. The result is a constant-size
context regardless of store size, with the most-relevant recent context on top.

Stdlib-only. ``score`` is injectable so the plugin can pass its real
``scripts/lib/retrieval.py:score_learning`` and the package can ship a default.
"""

from __future__ import annotations

from typing import Callable, Optional

from leafs.cover import cover
from leafs.journal import MemoryJournal

__all__ = ["TemporalRetriever"]

DEFAULT_BUDGET = 96


def default_score(memory: dict, active_domains: Optional[list] = None) -> float:
    """A leafs-flavored relevance score (mirrors score_learning's weights)."""
    score = 0.0
    tags = memory.get("tags", [])
    if active_domains:
        for d in active_domains:
            if d in tags:
                score += 2.0
    return score


class TemporalRetriever:
    """Fuse the temporal cover with relevance scoring into a constant-size view."""

    def __init__(
        self,
        journal: MemoryJournal,
        budget: int = DEFAULT_BUDGET,
        score: Optional[Callable[[dict, Optional[list]], float]] = None,
    ) -> None:
        self.j = journal
        self.budget = budget
        self.score = score or default_score

    def context(self, active_domains: Optional[list] = None) -> str:
        """Return <= ``budget`` lines: the hybrid constant-size context.

        Each block renders as one line. Size-1 blocks render the raw memory;
        larger blocks render their built summary if present, else the
        highest-scoring member (the would-be summary head) marked as a draft.
        """
        T = len(self.j)
        if T == 0:
            return ""
        blocks = cover(T, self.budget)
        lines: list[str] = []
        for lo, hi in blocks:
            members = [self.j.read(i) for i in range(lo, min(hi, T))]
            if len(members) == 1:
                lines.append(_render(members[0], lo))
            else:
                summary = self.j.get_summary(lo, hi)
                if summary:
                    lines.append(f"[#{lo}-{hi - 1}] {summary}")
                else:
                    head = max(members, key=lambda m: self.score(m, active_domains))
                    lines.append(_render(head, lo, draft=True, group=(lo, hi)))
        return "\n".join(lines)

    def hybrid_blocks(self, active_domains: Optional[list] = None):
        """Return [(block, members ranked by relevance)] -- for inspection/zoom."""
        T = len(self.j)
        out = []
        for lo, hi in cover(T, self.budget):
            members = [self.j.read(i) for i in range(lo, min(hi, T))]
            members.sort(key=lambda m: self.score(m, active_domains), reverse=True)
            out.append(((lo, hi), members))
        return out


def _render(memory: dict, i: int, draft: bool = False, group=None) -> str:
    tag = " (draft summary head)" if draft else ""
    grp = f"[#{group[0]}-{group[1] - 1}] " if group else f"[#{i}] "
    return f"{grp}{memory.get('text', '')}{tag}"
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python3 -m pytest tests/test_temporal.py -q`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add leafs/temporal.py tests/test_temporal.py
git commit -m "feat(leafs): add TemporalRetriever (C) hybrid cover x relevance fusion"
```

---

## Task 5: Wire hybrid retrieval into the `leaFS` facade + export

**Files:**
- Modify: `leafs/integration.py` (add `temporal_context`)
- Modify: `leafs/__init__.py` (export `MemoryJournal`, `TemporalRetriever`)
- Test: `tests/test_integration.py` (extend)

- [ ] **Step 1: Write the failing test**

Add to `tests/test_integration.py` (or new file):

```python
import unittest
from leafs.integration import leaFS


class TestTemporalFacade(unittest.TestCase):
    def test_temporal_context_constant_size(self):
        fs = leaFS()  # uses ./leafs-data default under tmp via env in real tests
        # smoke: method exists and returns a string bounded by budget
        ctx = fs.temporal_context(budget=96)
        self.assertIsInstance(ctx, str)
        self.assertLessEqual(len(ctx.splitlines()), 96)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_integration.py::TestTemporalFacade -q`
Expected: FAIL — `AttributeError: 'leaFS' object has no attribute 'temporal_context'`.

- [ ] **Step 3: Implement**

In `leafs/integration.py`, import and add a lazily-built retriever:

```python
from leafs.journal import MemoryJournal
from leafs.temporal import TemporalRetriever, DEFAULT_BUDGET
```

In `leaFS.__init__`, after `self.store` is created:

```python
        self.journal: MemoryJournal = MemoryJournal(f"{self.store_path}/journal")
```

Add method:

```python
    def temporal_context(self, budget: int = DEFAULT_BUDGET,
                         active_domains: list | None = None,
                         reseed: bool = False) -> str:
        """Return the (C) Hybrid constant-size temporal context.

        Seeds the journal from the store on first use (or when ``reseed``).
        """
        if reseed or len(self.journal) == 0:
            # naive seed: re-seeds whole store; Tier 3 adds incremental sync
            self.journal = MemoryJournal(f"{self.store_path}/journal")
            self.journal.seed_from_lessons(self.store.get_all_lessons())
        retriever = TemporalRetriever(self.journal, budget=budget)
        return retriever.context(active_domains=active_domains)
```

In `leafs/__init__.py`, add:

```python
from leafs.journal import MemoryJournal
from leafs.temporal import TemporalRetriever
```
and extend `__all__` with `"MemoryJournal"`, `"TemporalRetriever"`.

- [ ] **Step 4: Run tests**

Run: `python3 -m pytest tests/test_integration.py tests/test_exports.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add leafs/integration.py leafs/__init__.py tests/test_integration.py
git commit -m "feat(leafs): wire temporal hybrid context into leaFS facade + exports"
```

---

## Task 6 (Tier 1 close): Route the plugin's `retrieve.py` by config

Closes the known gap where `scripts/retrieve.py` still calls the old `get_learnings_for_context` instead of layered/temporal retrieval.

**Files:**
- Modify: `scripts/lib/config.py` (`CONFIG_DEFAULTS`: add `retrieval_mode: "hybrid"`, `retrieval_max_lines: 96`)
- Modify: `scripts/retrieve.py` (dispatch by mode)

- [ ] **Step 1: Write the failing test**

`tests/test_retrieval_mode.py`:

```python
import unittest
from scripts.lib.config import load_config


class TestRetrievalConfig(unittest.TestCase):
    def test_hybrid_is_default_mode(self):
        cfg = load_config()
        self.assertEqual(cfg.get("retrieval_mode"), "hybrid")
        self.assertEqual(cfg.get("retrieval_max_lines"), 96)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_retrieval_mode.py -q`
Expected: FAIL — key absent.

- [ ] **Step 3: Add config defaults**

In `scripts/lib/config.py` `CONFIG_DEFAULTS`, add to the `retrieval` group:

```python
    "retrieval_mode": "hybrid",          # hybrid | temporal | layered
    "retrieval_max_lines": 96,           # constant reading budget (~8k tokens)
```

In `scripts/retrieve.py` `main()`, dispatch:

```python
        mode = config.get("retrieval_mode", "hybrid")
        if mode in ("hybrid", "temporal"):
            from leafs.integration import leaFS
            from leafs.temporal import DEFAULT_BUDGET
            fs = leaFS()
            ctx = fs.temporal_context(
                budget=config.get("retrieval_max_lines", DEFAULT_BUDGET),
                active_domains=detected_domains,
            )
            # emit ctx as additionalContext (existing JSON contract)
        else:
            ctx = retrieve_layered(...)  # existing path
```

- [ ] **Step 4: Run tests**

Run: `python3 -m pytest tests/test_retrieval_mode.py tests/test_retrieval.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/lib/config.py scripts/retrieve.py tests/test_retrieval_mode.py
git commit -m "feat(leafs): route SessionStart retrieval by mode (hybrid default)"
```

---

# TIER 2 — CAPABILITIES

## Task 7: `recall` — on-demand full-log search

Gives the agent runtime pull (leafs today only injects at SessionStart). leafs' scoring is better than OptMem's regex, so `recall` scores + ranks rather than regex-scans.

**Files:**
- Create: `leafs/recall.py` (`recall(journal, query, active_domains, cap)`)
- Modify: `leafs/cli.py` (`recall <query>` subcommand), `leafs/integration.py` (`recall()`)

- [ ] **Step 1: Write failing test** — `recall` returns memories whose text/tags match `query`, ranked by relevance, newest-first, capped.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** — linear scan of `LOG.jsonl`, substring/keyword match on `text`+`tags`, rank by `default_score`, cap at `cap` (default = `retrieval_max_lines`).
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** — `feat(leafs): add recall on-demand memory search`.

---

## Task 8: `zoom` — tree descent, and agent-driven `nap` merging

`zoom <lo>-<hi>` expands a block into its two halves (O(log N) agent round-trips to any memory). `nap` lets the agent produce real summaries (replacing the Tier-1 draft heads), populating `TREE/<size>`.

**Decision to confirm before building:** should `nap` be (a) a CLI command the agent is *instructed* to run (OptMem model — synchronous, the agent compresses before its next action), or (b) a `PostToolUse` hook that queues compression requests the agent answers at a checkpoint? Default recommendation: **(a)** — matches OptMem's proven "nothing runs in the background" contract and is simpler.

**Files:**
- Modify: `leafs/journal.py` (`zoom(lo, hi)` — return the two halves' summaries or raw memories)
- Create: `leafs/nap.py` (`nap_prompt(journal, lo, hi, remaining)` + `apply_nap(journal, lo, hi, summary)`)
- Modify: `leafs/cli.py` (`zoom`, `nap` subcommands), `leafs/integration.py`

- [ ] **Step 1: Write failing tests** — `zoom` returns two children; `apply_nap` writes a summary and removes the block from `pending()`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement `zoom`** in `MemoryJournal`:

```python
    def zoom(self, lo: int, hi: int) -> list:
        mid = (lo + hi) // 2
        out = []
        for a, b in ((lo, mid), (mid, hi)):
            if b - a == 1:
                out.append(self.read(a))
            else:
                s = self.get_summary(a, b)
                out.append({"block": (a, b), "summary": s} if s else {"block": (a, b), "summary": None})
        return out
```

- [ ] **Step 4: Implement `nap_prompt`** — port OptMem's compression instruction, adapted for leafs lessons:

```python
def nap_prompt(lo, hi, remaining):
    return (
        f"Compress lessons #{lo}-{hi - 1} into one line of at most {SUMMARY_CHARS} characters. "
        "Keep what has lasting effect, drop what does not. Invent nothing.\n\n"
        f"{remaining} compression(s) remain after this one.\n"
        f"Run: leafs-cli nap {lo}-{hi - 1} \"<your line>\""
    )
```

- [ ] **Step 5: Run tests, expect PASS.**
- [ ] **Step 6: Commit** — `feat(leafs): add zoom tree descent + agent-driven nap compression`.

---

## Task 9: Snapshot-`T` pagination for retrieval output

Render each page as-of a fixed `T` so a concurrent append can't shift boundaries mid-read (OptMem correctness property). Apply to `TemporalRetriever.context(part, T)`.

**Files:** Modify `leafs/temporal.py`, `leafs/cli.py`.

- [ ] **Step 1: Failing test** — a `note` between two `context(part=.., T=..)` calls with the same `T` yields identical output.
- [ ] **Step 2–5:** Implement `context(self, ..., part=0, T=None)` that snapshots `T = len(journal)` at first part and paginates; commit `feat(leafs): snapshot-T pagination for temporal context`.

---

# TIER 3 — DISCIPLINE

## Task 10: Split reading-budget vs storage-budget config

leafs conflates them today (`retrieval_max_chars` truncates output; store is unbounded). OptMem cleanly separates: storage is infinite, reading is budgeted and freely retunable.

**Files:** Modify `config/leafs_config.yaml` + `scripts/lib/config.py`.

- [ ] **Step 1: Failing test** — config has distinct `retrieval_max_lines` (reading) and no storage cap; changing `retrieval_max_lines` triggers no recomputation.
- [ ] **Step 2–4:** Add `retrieval` block to `config/leafs_config.yaml`:

```yaml
retrieval:
  mode: hybrid            # hybrid | temporal | layered
  max_lines: 96           # READING budget (~8k tokens). Retune freely; no recompute.
  entry_chars: 280        # per-memory/summary byte cap
  # NOTE: storage is unbounded and append-only. There is no storage cap by design.
```

Wire `load_config` to surface these; deprecate the conflated `retrieval_max_chars` with a migration note.
- [ ] **Step 5:** Commit `refactor(leafs): separate reading budget from storage (config)`.

---

## Task 11: Externalize intelligence — model does semantics, tool does structure

Replace the pure lexical proxies in `propose_merges`/dupe-judging with an injectable model call, with a safe lexical fallback (no API key → current behavior). Philosophy: the tool owns structure (cover, journal, pending), the model owns semantics (is this a real duplicate? what's the best summary?).

**Files:** Modify `scripts/lib/evolution.py` (`propose_merges` → `merge_with_model(model_fn)`), `leafs/temporal.py` (injectable compressor defaulting to draft).

- [ ] **Step 1: Failing test** — with a fake `model_fn`, `propose_merges` actually merges a flagged pair (today it only flags).
- [ ] **Step 2–4:** Add `model_fn: Callable[[str, str], str] | None` param; when present, produce the merged rule via the model; when `None`, keep today's flag-only behavior. Document the fallback as intentional (Tier-3 resilience).
- [ ] **Step 5:** Commit `refactor(leafs): externalize merge/dupe semantics to an injectable model call`.

---

## Self-Review (run before execution)

- **Spec coverage:** (C) Hybrid = cover (Task 4) ✓; temporal tree = journal (Task 2) ✓; domain scoring = `default_score`/injectable (Task 4) ✓; fused at retrieval = `context()` + retrieve.py (Tasks 4–6) ✓. Tier 1 deferred-work fixes: write-amp (#2, journal append) ✓, concurrency (#3, lock + append) ✓, corruption (append-only) ✓. Tier 2 = recall/zoom/nap/pagination ✓. Tier 3 = budget split + externalize ✓.
- **Placeholder scan:** Tier 1 tasks have complete code + tests + commands. Tier 2/3 steps are concrete but intentionally less verbose (flagged in Scope Note); expand to full bite-sized steps at execution time for each.
- **Type consistency:** `MemoryJournal.read(i)->dict`, `append()->int`, `pending()->list[tuple[int,int]]`, `build_summary(lo,hi,compressor)`, `TemporalRetriever.context()->str`, `hybrid_blocks()->list`. `cover()` from the spike takes `(T, budget)`. All consistent.

**One open decision** to confirm before Tier 2 Task 8: the `nap` trigger model (CLI-instructed vs hook-queued) — default recommendation is CLI-instructed (OptMem's synchronous contract).

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-07-30-cover-hybrid-memory.md`. Two execution options:

**1. Subagent-Driven (recommended)** — fresh subagent per task, review between tasks, fast iteration.
**2. Inline Execution** — execute tasks in this session with checkpoints.

Which approach? (And confirm the Tier-2 `nap` trigger decision above when we get there.)
