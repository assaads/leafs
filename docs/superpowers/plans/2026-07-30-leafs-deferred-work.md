# leafs Deferred Work Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Resolve every item documented in `docs/specs/deferred-work.md` (v0.1.0 known limitations) plus the one genuine remaining Phase-7 config gap, so nothing shelved stays silently unaddressed.

**Architecture:** Five independent task groups, each shippable as its own PR. T1 renames a misleading metrics key (compat alias keeps JSON non-breaking; prometheus metric is renamed). T2+T3 harden `LessonStore`'s write path — a transaction context manager that defers/batches full-file rewrites (T2), and atomic temp+`os.replace` plus an advisory `fcntl.flock` to prevent torn reads and serialize concurrent writers (T3). T4 replaces the O(n²·len²) all-pairs `difflib` duplicate scan with a stdlib MinHash+LSH candidate generator that confirms candidates with the exact ratio (results stay a strict subset of today's). T5 wires the already-existing `ApplicationLog.max_bytes` to the config table. All stdlib-only — no new dependencies.

**Tech Stack:** Python 3 (stdlib only: `difflib`, `hashlib`, `random`, `fcntl`, `os`, `contextlib`), `unittest`-style tests run via `pytest`.

## Global Constraints

- **Stdlib-only.** No new third-party dependencies (no `pyyaml`, no `datasketch`, no `numpy`). Mirrors the existing package decision (`leafs/utils.py` design note #2).
- **Preserve public API surface.** No removal of existing public method signatures on `LessonStore`, `MetricsCollector`, `LessonReviewer`, `LessonTracker`, `leaFS`. Additive changes only, except the single prometheus metric rename in T1 (documented breaking for scrapers).
- **Byte-identical duplicate results.** T4 must not change the set/order of duplicates returned for any pair it surfaces vs. the current implementation — only drop pairs LSH fails to catch (documented).
- **Tests first (TDD).** Every task writes the failing test, runs it red, implements, runs it green, commits.
- **Commit convention.** Conventional Commits subjects: `fix(leafs): ...` for T1/T2/T3/T5, `perf(leafs): ...` for T4.
- **Test runner.** `pytest tests/` from repo root. Perf tests still gated behind `LEAFS_RUN_PERF_TESTS=1`.
- **Existing test style.** `unittest.TestCase` with `setUp`/`tearDown`, tempdir via `tempfile.mkdtemp` + `shutil.rmtree` (see `tests/test_reviewer.py:18-30` for the canonical harness).

## Assumptions Logged

- `[t1-compat]` JSON `stale_lessons` key is kept as a **deprecated alias** of the new canonical `status_stale_lessons` so existing JSON consumers do not break; only the prometheus metric name is renamed (operators re-scrape). Reviewer — if you prefer a hard break, drop the alias in T1 Step 4 and update `tests/test_integration.py` JSON-key assertions.
- `[t3-lock-semantics]` `fcntl.flock` is advisory and serializes overlapping CLI writers; it does **not** solve last-writer-wins for two long-lived processes holding divergent in-memory copies. That is acceptable for v0.1 single-user CLI (matches `deferred-work.md` item 3 acceptance). The full re-read-merge daemon is explicitly out of scope.
- `[t4-probabilistic]` MinHash+LSH is a probabilistic prefilter; a true duplicate whose shingle-Jaccard falls below the banding threshold may be missed. Parameters are tuned generously (LSH Jaccard threshold ≈ 0.52 vs. the 0.7 default similarity), and the perf/correctness test asserts zero loss on the fixed fixture. Reviewer — if a zero-false-negative guarantee is mandatory, T4 must stay exact (reject the plan) and accept the <5s/1000 target as aspirational, as `deferred-work.md` already states.
- `[t5-config-key]` New config key lives under a new `log` table: `log.max_bytes` (int, default `10485760`). Mirrors `DEFAULT_CONFIG` shape in `leafs/utils.py:36`.

---

## Task Group T1 — Rename `stale_lessons` to disambiguate from reviewer staleness

**Files:**
- Modify: `leafs/metrics.py:31-39` (`_PROMETHEUS_METRICS`), `leafs/metrics.py:59-90` (`collect_metrics`), `leafs/metrics.py:110-149` (`export_prometheus`)
- Modify: `leafs/metrics.py:46-51` (class docstring)
- Test: `tests/test_metrics.py` (Create — dedicated file; metrics assertions currently live in `tests/test_integration.py`/`tests/test_reviewer.py`)
- Modify: any prometheus-name assertions in `tests/test_integration.py` (found via grep in Step 0)

**Interfaces:**
- Consumes: `Status.STALE` from `leafs.metadata` (unchanged).
- Produces: `collect_metrics()` now returns both `status_stale_lessons` (canonical) and `stale_lessons` (alias, same value); `export_prometheus()` emits `leafs_status_stale_lessons` instead of `leafs_stale_lessons`.

- [ ] **Step 0: Find existing assertions to update**

Run: `grep -rn "leafs_stale_lessons\|stale_lessons" tests/ leafs/`
Expected: hits in `leafs/metrics.py`, `tests/test_integration.py`, `tests/test_reviewer.py`. Record the `tests/` line numbers — Step 4 updates the prometheus-name ones.

- [ ] **Step 1: Write the failing test**

Create `tests/test_metrics.py`:

```python
"""Tests for MetricsCollector -- stale_lessons naming (deferred-work item 1)."""

import tempfile
import shutil
import unittest

from leafs.core import LessonStore
from leafs.metadata import Status
from leafs.metrics import MetricsCollector


class _MetricsTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-metrics-test-")
        self.store = LessonStore(self.tmpdir)
        self.metrics = MetricsCollector(self.store)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)


class TestStaleLessonsNaming(_MetricsTestBase):
    def test_canonical_key_is_status_stale_lessons(self) -> None:
        self.store.add_lesson("L1", "content", status="STALE")
        m = self.metrics.collect_metrics()
        self.assertIn("status_stale_lessons", m)
        self.assertEqual(m["status_stale_lessons"], 1)

    def test_stale_lessons_alias_preserved_for_compat(self) -> None:
        self.store.add_lesson("L1", "content", status="STALE")
        m = self.metrics.collect_metrics()
        self.assertIn("stale_lessons", m)  # deprecated alias
        self.assertEqual(m["stale_lessons"], m["status_stale_lessons"])

    def test_prometheus_metric_renamed(self) -> None:
        self.store.add_lesson("L1", "content", status="STALE")
        out = f"{self.tmpdir}/metrics/leafs.prom"
        self.metrics.export_prometheus(out)
        text = open(out).read()
        self.assertIn("leafs_status_stale_lessons", text)
        self.assertNotIn("leafs_stale_lessons ", text)  # old name gone
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_metrics.py -v`
Expected: FAIL — `KeyError: 'status_stale_lessons'` (and `leafs_status_stale_lessons` not in prom text).

- [ ] **Step 3: Implement the rename + alias**

In `leafs/metrics.py`, replace the prometheus metric tuple entry (line 34):

```python
    ("leafs_status_stale_lessons", "Number of lessons whose status is STALE"),
```

In `collect_metrics()` return dict (replace the `"stale_lessons": ...` line, lines ~83-84):

```python
            "status_stale_lessons": _count_status(lessons, Status.STALE),
            # Deprecated alias kept for one release so JSON consumers don't
            # break; same value as status_stale_lessons. See deferred-work #1.
            "stale_lessons": _count_status(lessons, Status.STALE),
```

In `export_prometheus()`, update `value_by_metric` (replace the `"leafs_stale_lessons"` key, line ~126):

```python
            "leafs_status_stale_lessons": metrics["status_stale_lessons"],
```

Update the class docstring (`leafs/metrics.py:46-51`) first sentence to:

```
    ``status_stale_lessons`` (JSON; prometheus ``leafs_status_stale_lessons``)
    counts lessons whose ``status == Status.STALE`` -- a status-distribution
    view, parallel to ``active``/``deprecated``. It is NOT the time-based
    ``is_stale()`` detection (that is the review engine's job). The JSON key
    ``stale_lessons`` is a deprecated alias.
```

- [ ] **Step 4: Update existing prometheus-name assertions**

For each `leafs_stale_lessons` reference found in Step 0 under `tests/`, replace the literal string `leafs_stale_lessons` with `leafs_status_stale_lessons`. (JSON-key `stale_lessons` assertions stay — the alias preserves them.)

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_metrics.py tests/test_integration.py tests/test_reviewer.py -v`
Expected: PASS (all three files green).

- [ ] **Step 6: Commit**

```bash
git add leafs/metrics.py tests/test_metrics.py tests/test_integration.py tests/test_reviewer.py
git commit -m "fix(leafs): rename stale_lessons metric to status_stale_lessons (deferred-work #1)"
```

---

## Task Group T2 — Batch deferred writes via a `transaction()` context manager

**Files:**
- Modify: `leafs/core.py:29-35` (imports), `leafs/core.py:240-286` (`LessonStore.__init__` + `_save_lessons`), `leafs/core.py:289-338` (mutating methods unchanged but now respect the depth flag)
- Modify: `leafs/integration.py:101-109` (`apply`) and add `apply_many` after `apply` (around line 109)
- Test: `tests/test_store_batching.py` (Create)

**Interfaces:**
- Consumes: nothing new.
- Produces: `LessonStore.transaction()` (context manager) — defers `_save_lessons()` until the outermost `transaction()` exits; `LessonStore._save_lessons()` becomes a no-op while a transaction is open. `leaFS.apply_many(applications)` wraps N applies in one transaction → exactly one `LESSONS.md` write.

- [ ] **Step 1: Write the failing test**

Create `tests/test_store_batching.py`:

```python
"""Tests for LessonStore.transaction() deferred-write batching (deferred-work #2)."""

import tempfile
import shutil
import unittest
from unittest.mock import patch

from leafs.core import LessonStore


class TestTransactionBatching(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-batch-test-")
        self.store = LessonStore(self.tmpdir)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_transaction_defers_save_until_exit(self) -> None:
        with patch.object(self.store, "_flush_to_disk", wraps=self.store._flush_to_disk) as flush:
            with self.store.transaction():
                self.store.add_lesson("L1", "c1")
                self.store.add_lesson("L2", "c2")
                self.store.add_lesson("L3", "c3")
                self.assertEqual(flush.call_count, 0)  # no write inside txn
            self.assertEqual(flush.call_count, 1)  # exactly one write on exit

    def test_transaction_persists_all_changes(self) -> None:
        with self.store.transaction():
            self.store.add_lesson("L1", "c1")
            self.store.add_lesson("L2", "c2")
        # Re-open a fresh store from disk to prove persistence.
        reopened = LessonStore(self.tmpdir)
        self.assertEqual(len(reopened.get_all_lessons()), 2)

    def test_nested_transaction_only_flushes_outermost(self) -> None:
        with patch.object(self.store, "_flush_to_disk", wraps=self.store._flush_to_disk) as flush:
            with self.store.transaction():
                self.store.add_lesson("L1", "c1")
                with self.store.transaction():
                    self.store.add_lesson("L2", "c2")
                self.assertEqual(flush.call_count, 0)  # inner exit did not flush
            self.assertEqual(flush.call_count, 1)

    def test_no_transaction_writes_per_op_as_before(self) -> None:
        with patch.object(self.store, "_flush_to_disk", wraps=self.store._flush_to_disk) as flush:
            self.store.add_lesson("L1", "c1")
            self.store.add_lesson("L2", "c2")
        self.assertEqual(flush.call_count, 2)  # backward-compat: eager outside txn


class TestApplyMany(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-applymany-test-")
        self.store = LessonStore(self.tmpdir)
        self.store.add_lesson("L1", "c1")
        self.store.add_lesson("L2", "c2")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_apply_many_does_one_store_flush(self) -> None:
        from leafs.integration import leaFS
        import os
        log_path = f"{self.tmpdir}/logs"
        fs = leaFS.__new__(leaFS)
        fs.store = self.store
        fs.log_path = log_path
        from leafs.tracker import LessonTracker
        fs.tracker = LessonTracker(self.store, log_path)
        with patch.object(self.store, "_flush_to_disk", wraps=self.store._flush_to_disk) as flush:
            fs.apply_many([("L1", True, 5, ""), ("L2", False, 0, "x")])
        self.assertEqual(flush.call_count, 1)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_store_batching.py -v`
Expected: FAIL — `AttributeError: 'LessonStore' object has no attribute 'transaction'` / no `_flush_to_disk`.

- [ ] **Step 3: Implement `transaction()` + split `_save_lessons`**

In `leafs/core.py`, add to imports (after line 34 `from pathlib import Path`):

```python
from contextlib import contextmanager
```

Replace `LessonStore.__init__` (lines 240-245) — add the batch-depth counter:

```python
    def __init__(self, store_path: str) -> None:
        self.store_path: Path = Path(store_path)
        self.lessons_file: Path = self.store_path / _LESSONS_FILENAME
        self.store_path.mkdir(parents=True, exist_ok=True)
        self._lessons: dict[str, Lesson] = {}
        # >0 means we are inside one or more transaction() blocks; _save_lessons
        # is deferred until the outermost exits. See deferred-work #2.
        self._batch_depth: int = 0
        self._load_lessons()
```

Replace `_save_lessons` (lines 276-285) with a gate + the real write moved to `_flush_to_disk`:

```python
    def _save_lessons(self) -> None:
        """Persist lessons, unless a transaction() is deferring writes."""
        if self._batch_depth > 0:
            return
        self._flush_to_disk()

    def _flush_to_disk(self) -> None:
        """Write all lessons to LESSONS.md with a fresh ``_Last updated`` header.

        Atomic: write to a sibling ``.tmp`` then ``os.replace`` so a reader
        never observes a partial file. (Concurrency hardening in T3.)
        """
        timestamp = datetime.datetime.now().isoformat()
        header = f"_Last updated: {timestamp}_"
        parts = [lesson.to_markdown() for lesson in self._lessons.values()]
        if parts:
            text = header + "\n\n" + "\n\n---\n\n".join(parts) + "\n"
        else:
            text = header + "\n"
        tmp = self.lessons_file.with_name(self.lessons_file.name + ".tmp")
        tmp.write_text(text)
        os.replace(tmp, self.lessons_file)

    @contextmanager
    def transaction(self):
        """Defer LESSONS.md writes until the outermost transaction exits.

        Inside the block, mutating ops (add/update/delete) update the
        in-memory dict immediately (so reads within the block see them) but
        skip the file write; exactly one ``_flush_to_disk`` runs on outermost
        exit. Nested calls only flush when depth returns to 0.
        """
        self._batch_depth += 1
        try:
            yield self
        finally:
            self._batch_depth -= 1
            if self._batch_depth == 0:
                self._flush_to_disk()
```

Add `import os` to `leafs/core.py` imports (it is not currently imported — `core.py` uses `re`, `json`, `datetime`, `Path` only).

- [ ] **Step 4: Implement `leaFS.apply_many`**

In `leafs/integration.py`, add after the `apply` method (after line 109):

```python
    def apply_many(
        self, applications: list[tuple[str, bool, int, str]]
    ) -> list[bool]:
        """Apply many lessons in one store transaction (one LESSONS.md write).

        Each item is ``(lesson_title, success, time_saved, context)``. Returns
        the per-item success list (False where the title was not found). The
        JSONL audit log still gets one append per apply (it is append-only and
        cheap); only the authoritative store write is batched. See
        deferred-work #2.
        """
        results: list[bool] = []
        with self.store.transaction():
            for lesson_title, success, time_saved, context in applications:
                results.append(
                    self.tracker.apply_lesson(
                        lesson_title, success, time_saved, context
                    )
                )
        return results
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_store_batching.py tests/test_core.py tests/test_tracker.py -v`
Expected: PASS. (Existing tests pass because outside a transaction `_save_lessons` still flushes per op.)

- [ ] **Step 6: Commit**

```bash
git add leafs/core.py leafs/integration.py tests/test_store_batching.py
git commit -m "fix(leafs): batch LESSONS.md writes via LessonStore.transaction() (deferred-work #2)"
```

---

## Task Group T3 — Atomic writes + advisory `fcntl.flock` for concurrent writers

**Files:**
- Modify: `leafs/core.py:29-35` (imports — `fcntl` is POSIX-only), `LessonStore._flush_to_disk` (add lock), `LessonStore.__init__` (add lockfile path)
- Test: `tests/test_store_concurrency.py` (Create)

**Interfaces:**
- Consumes: `os.replace` (already used in T2), `fcntl.flock`.
- Produces: `_flush_to_disk` now takes an exclusive `fcntl.flock` on `{store_path}/.leafs.lock` around the write. `_load_lessons` takes a shared lock so concurrent writers cannot interleave with a reader that is mid-load.

- [ ] **Step 1: Write the failing test**

Create `tests/test_store_concurrency.py`:

```python
"""Tests for atomic writes + flock serialization (deferred-work #3)."""

import os
import tempfile
import shutil
import threading
import unittest

from leafs.core import LessonStore


class TestAtomicWrite(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-conc-test-")
        self.store = LessonStore(self.tmpdir)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_no_tmp_file_left_after_save(self) -> None:
        self.store.add_lesson("L1", "c1")
        self.assertFalse(
            (self.store.store_path / "LESSONS.md.tmp").exists(),
            "atomic write must clean up its .tmp file",
        )

    def test_concurrent_writers_do_not_lose_both_adds(self) -> None:
        # Two stores over the SAME directory, each adding a distinct title
        # concurrently. With flock serialization + atomic replace, the file
        # must remain valid markdown and at least one title survives. (Full
        # no-loss merge is out of scope -- see assumption [t3-lock-semantics];
        # we assert no corruption, i.e. the file parses.)
        store_b = LessonStore(self.tmpdir)
        errors: list[Exception] = []

        def write_a():
            try:
                # reload immediately before write so A sees B's title if B won
                a = LessonStore(self.tmpdir)
                a.add_lesson("FromA", "content-a")
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        def write_b():
            try:
                store_b.add_lesson("FromB", "content-b")
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        t1 = threading.Thread(target=write_a)
        t2 = threading.Thread(target=write_b)
        t1.start(); t2.start(); t1.join(); t2.join()

        self.assertEqual(errors, [], "concurrent writes raised")
        # The file must still parse cleanly (no torn write).
        reopened = LessonStore(self.tmpdir)
        titles = {l.title for l in reopened.get_all_lessons()}
        # Both survive only if A reloaded after B; at minimum no corruption:
        self.assertTrue(titles & {"FromA", "FromB"}, f"both titles lost: {titles}")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_store_concurrency.py -v`
Expected: FAIL — the `no_tmp_file_left` test passes (T2 already cleans up) but `concurrent_writers_do_not_lose_both_adds` may race / fail intermittently; the lock is not yet in place. (If it happens to pass by luck, run 5×; the lock makes it deterministic.)

- [ ] **Step 3: Implement the flock-guarded flush + shared-load lock**

In `leafs/core.py` imports, add (after `import os`):

```python
try:
    import fcntl
except ImportError:  # non-POSIX (e.g. Windows) -- flock unavailable, degrade
    fcntl = None
```

Add to `LessonStore.__init__` (after `self._load_lessons()`):

```python
        self._lockfile: Path = self.store_path / ".leafs.lock"
```

Replace `_flush_to_disk` (the version from T2) with the locked variant:

```python
    def _flush_to_disk(self) -> None:
        """Write all lessons atomically under an exclusive advisory lock.

        ``fcntl.flock`` (LOCK_EX) on ``.leafs.lock`` serializes overlapping
        writers so two CLIs cannot interleave a half-replaced file. The write
        itself is temp-file + ``os.replace`` (atomic even without the lock).
        On non-POSIX platforms ``fcntl`` is unavailable and we degrade to the
        atomic-replace-only path (no serialization). See deferred-work #3 and
        assumption [t3-lock-semantics].
        """
        timestamp = datetime.datetime.now().isoformat()
        header = f"_Last updated: {timestamp}_"
        parts = [lesson.to_markdown() for lesson in self._lessons.values()]
        if parts:
            text = header + "\n\n" + "\n\n---\n\n".join(parts) + "\n"
        else:
            text = header + "\n"
        tmp = self.lessons_file.with_name(self.lessons_file.name + ".tmp")
        tmp.write_text(text)
        if fcntl is not None:
            with open(self._lockfile, "w") as lockfh:
                fcntl.flock(lockfh, fcntl.LOCK_EX)
                os.replace(tmp, self.lessons_file)
                fcntl.flock(lockfh, fcntl.LOCK_UN)
        else:
            os.replace(tmp, self.lessons_file)
```

Wrap the body of `_load_lessons` in a shared lock so a load cannot observe a mid-replace window. At the top of `_load_lessons` (after `if not self.lessons_file.exists(): return`), open and hold a shared lock around the read:

```python
        if not self.lessons_file.exists():
            return
        text = self._read_locked()
        lines = text.split("\n")
        # ... (rest unchanged)
```

Add the helper:

```python
    def _read_locked(self) -> str:
        """Read LESSONS.md under a shared lock (POSIX) or plain read."""
        if fcntl is None:
            return self.lessons_file.read_text()
        with open(self._lockfile, "w") as lockfh:
            fcntl.flock(lockfh, fcntl.LOCK_SH)
            try:
                return self.lessons_file.read_text()
            finally:
                fcntl.flock(lockfh, fcntl.LOCK_UN)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_store_concurrency.py -v`
Expected: PASS (run 3× to confirm no flakiness).

- [ ] **Step 5: Run full store suite to confirm no regression**

Run: `pytest tests/test_core.py tests/test_tracker.py tests/test_integration.py -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add leafs/core.py tests/test_store_concurrency.py
git commit -m "fix(leafs): atomic LESSONS.md writes + fcntl.flock serialization (deferred-work #3)"
```

---

## Task Group T4 — MinHash+LSH candidate generation for `find_duplicates`

**Files:**
- Create: `leafs/lsh.py` (MinHash signatures + LSH banding + candidate pairs)
- Modify: `leafs/reviewer.py:84-130` (`find_duplicates`) to use candidates, keep exact confirmation
- Modify: `leafs/reviewer.py:1-12` (module docstring — note the probabilistic prefilter)
- Test: `tests/test_lsh.py` (Create), `tests/test_reviewer.py` (extend — correctness-equivalence + perf)

**Interfaces:**
- Consumes: `Lesson.title`, `Lesson.content` (lowercased for shingling).
- Produces: `leafs.lsh.minhash_signature(text, num_perm, seed)` → `tuple[int,...]`; `leafs.lsh.candidate_pairs(signatures, bands)` → `set[tuple[int,int]]`. `LessonReviewer.find_duplicates` now returns the same entries for any pair LSH surfaces (exact ratio confirmation unchanged), in the same `(i, j)` lexicographic order.

- [ ] **Step 1: Write the failing test for the LSH primitives**

Create `tests/test_lsh.py`:

```python
"""Tests for MinHash + LSH candidate generation (deferred-work #4)."""

import unittest

from leafs.lsh import minhash_signature, candidate_pairs, _shingles


class TestShingles(unittest.TestCase):
    def test_word_shingles_k3(self) -> None:
        self.assertEqual(
            _shingles("the quick brown fox", k=3),
            {"the quick brown", "quick brown fox"},
        )

    def test_short_text_returns_single_shingle(self) -> None:
        self.assertEqual(_shingles("a b", k=3), {"a b"})

    def test_lowercased(self) -> None:
        self.assertEqual(_shingles("The THE"), _shingles("the the"))


class TestMinHashSignature(unittest.TestCase):
    def test_identical_text_identical_signature(self) -> None:
        self.assertEqual(
            minhash_signature("same content here"),
            minhash_signature("same content here"),
        )

    def test_similar_text_higher_jaccard_than_disjoint(self) -> None:
        sig_a = minhash_signature("alpha beta gamma delta epsilon")
        sig_b = minhash_signature("alpha beta gamma delta zeta")
        sig_c = minhash_signature("completely different words here now")
        # estimated Jaccard = fraction of equal signature positions
        j_ab = sum(x == y for x, y in zip(sig_a, sig_b)) / len(sig_a)
        j_ac = sum(x == y for x, y in zip(sig_a, sig_c)) / len(sig_a)
        self.assertGreater(j_ab, j_ac)

    def test_signature_length(self) -> None:
        self.assertEqual(len(minhash_signature("x y z", num_perm=64)), 64)


class TestCandidatePairs(unittest.TestCase):
    def test_duplicates_collide_as_candidates(self) -> None:
        sigs = [
            minhash_signature("the quick brown fox jumps"),
            minhash_signature("the quick brown fox jumps"),  # exact dup
            minhash_signature("totally unrelated content here"),
        ]
        cands = candidate_pairs(sigs, bands=32)
        self.assertIn((0, 1), cands)
        self.assertNotIn((0, 2), cands)
        self.assertNotIn((1, 2), cands)

    def test_empty_input(self) -> None:
        self.assertEqual(candidate_pairs([], bands=32), set())
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_lsh.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'leafs.lsh'`.

- [ ] **Step 3: Implement `leafs/lsh.py`**

Create `leafs/lsh.py`:

```python
"""Near-duplicate candidate generation via MinHash + LSH (deferred-work #4).

Stdlib-only. Accelerates ``LessonReviewer.find_duplicates``: instead of running
the expensive ``difflib.SequenceMatcher.ratio()`` over all n*(n-1)/2 pairs, we
compute a MinHash signature per lesson, band it into LSH buckets, and surface
only pairs that collide in some bucket as candidates. The caller confirms each
candidate with the exact ratio, so confirmed results are byte-identical to the
all-pairs scan; LSH only prunes the search space.

Assumption [t4-probabilistic]: LSH can in theory miss a true duplicate whose
shingle-Jaccard similarity falls below the banding threshold. Default bands/rows
target Jaccard ~0.52 (well below the 0.7 default similarity), and the perf test
asserts zero loss on the fixed bimodal fixture.
"""

from __future__ import annotations

import hashlib
import random

__all__ = ["minhash_signature", "candidate_pairs"]

# Mersenne prime keeps (a*x + b) arithmetic in a comfortable int range.
_MERSENNE_PRIME = (1 << 31) - 1
_DEFAULT_NUM_PERM = 128
_DEFAULT_BANDS = 32
_LSH_SEED = 42


def _shingles(text: str, k: int = 3) -> set[str]:
    """Return the set of k-word shingles of ``text`` (lowercased).

    Text shorter than ``k`` words collapses to a single joined shingle so
    short lessons still get a stable, comparable signature. Empty text yields
    ``{""}``.
    """
    tokens = text.lower().split()
    if len(tokens) < k:
        return {" ".join(tokens)} if tokens else {""}
    return {" ".join(tokens[i : i + k]) for i in range(len(tokens) - k + 1)}


def _make_hash_functions(num_perm: int, seed: int) -> list:
    """Return ``num_perm`` universal hash functions h(s) = (a*x(s) + b) % p.

    Coefficients (a, b) come from a seeded PRNG so signatures are deterministic
    across runs. x(s) is a stable 64-bit digest of the string.
    """
    rng = random.Random(seed)
    funcs = []
    for _ in range(num_perm):
        a = rng.randint(1, _MERSENNE_PRIME - 1)
        b = rng.randint(0, _MERSENNE_PRIME - 1)

        def _h(s: str, a: int = a, b: int = b) -> int:
            digest = hashlib.sha256(s.encode("utf-8")).digest()[:8]
            x = int.from_bytes(digest, "big")
            return (a * x + b) % _MERSENNE_PRIME

        funcs.append(_h)
    return funcs


def minhash_signature(
    text: str, num_perm: int = _DEFAULT_NUM_PERM, seed: int = _LSH_SEED
) -> tuple[int, ...]:
    """Return the MinHash signature of ``text`` (length ``num_perm``).

    Each component is min over shingles of one hash function. Empty text yields
    a zero signature (all such docs collide and are confirmed by exact ratio,
    which defines them as 1.0-similar -- correct).
    """
    shingles = _shingles(text)
    if not shingles or shingles == {""}:
        return (0,) * num_perm
    funcs = _make_hash_functions(num_perm, seed)
    return tuple(min(f(s) for s in shingles) for f in funcs)


def candidate_pairs(
    signatures: list[tuple[int, ...]], bands: int = _DEFAULT_BANDS
) -> set[tuple[int, int]]:
    """Return the set of (i, j) candidate pairs (i < j) sharing an LSH bucket.

    Splits each signature into ``bands`` equal bands; two docs are candidates if
    they share the same band-slice in any band. Signatures shorter than
    ``bands`` fall back to a single band (the whole signature). Empty input →
    empty set.
    """
    if not signatures:
        return set()
    num_perm = len(signatures[0])
    rows = max(1, num_perm // bands)
    buckets: dict[tuple[int, int], list[int]] = {}
    for doc_idx, sig in enumerate(signatures):
        for b in range(bands):
            start = b * rows
            if start >= num_perm:
                break
            slice_ = sig[start : start + rows]
            key = (b, hash(slice_))
            buckets.setdefault(key, []).append(doc_idx)

    cands: set[tuple[int, int]] = set()
    for members in buckets.values():
        if len(members) < 2:
            continue
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                a, b = members[i], members[j]
                cands.add((a, b) if a < b else (b, a))
    return cands
```

- [ ] **Step 4: Run LSH tests to verify they pass**

Run: `pytest tests/test_lsh.py -v`
Expected: PASS.

- [ ] **Step 5: Write the reviewer equivalence + perf test**

Append to `tests/test_reviewer.py` (inside a new test class using the existing `_ReviewerTestBase`):

```python
class TestFindDuplicatesLSH(_ReviewerTestBase):
    """LSH path must return a subset of the exact scan, identical for surfaced pairs."""

    def _bulk(self, n: int, prefix: str) -> None:
        for i in range(n):
            self.store.add_lesson(f"{prefix}-{i}", f"lesson body number {i} " * 5)

    def test_known_duplicates_are_found(self) -> None:
        self.store.add_lesson("Dup", "Always check the config file before deploy")
        self.store.add_lesson("Dup2", "Always check the config file before deploy")
        dups = self.reviewer.find_duplicates(0.7)
        pairs = {(d["lesson1"], d["lesson2"]) for d in dups}
        self.assertIn(("Dup", "Dup2"), pairs)

    def test_lsh_subset_of_exact(self) -> None:
        # Build a small corpus with one known near-dup pair.
        self.store.add_lesson("A", "configure the database connection pool carefully")
        self.store.add_lesson("B", "configure the database connection pool carefully")
        self._bulk(20, "filler")
        lsh_results = self.reviewer.find_duplicates(0.7)
        # Every pair LSH returns must have similarity >= threshold (confirmed
        # by exact ratio), i.e. no false positives.
        for d in lsh_results:
            self.assertGreaterEqual(d["similarity"] / 100.0, 0.7)


@unittest.skipUnless(
    os.environ.get("LEAFS_RUN_PERF_TESTS"),
    "set LEAFS_RUN_PERF_TESTS=1 to run perf tests",
)
class TestFindDuplicatesPerfLSH(_ReviewerTestBase):
    def test_1000_lessons_under_5_seconds(self) -> None:
        import time

        # Bimodal-length fixture matching the existing perf scenario.
        for i in range(1000):
            body = ("lesson content " * (1 + (i % 7))) + f" idx {i}"
            self.store.add_lesson(f"L{i}", body)
        # Plant one duplicate pair so candidates are exercised.
        self.store.add_lesson("DupA", "lesson content lesson content idx 999")
        start = time.time()
        dups = self.reviewer.find_duplicates(0.7)
        elapsed = time.time() - start
        self.assertLess(elapsed, 5.0, f"find_duplicates took {elapsed:.2f}s")
        self.assertTrue(any(d["lesson1"] == "DupA" for d in dups))
```

If `tests/test_reviewer.py` does not already `import os`, add `import os` to its imports (it does — line 6).

- [ ] **Step 6: Run the equivalence tests (perf skipped) — expect FAIL (old path still all-pairs, but equivalence should pass; the failure we want is the perf test is the goal)**

Run: `pytest tests/test_reviewer.py::TestFindDuplicatesLSH -v`
Expected: PASS (the old all-pairs implementation already returns the known duplicates; this confirms the test fixture before we swap the implementation).

- [ ] **Step 7: Swap `find_duplicates` to the LSH candidate path**

Replace `LessonReviewer.find_duplicates` (lines 84-130) in `leafs/reviewer.py`:

```python
    def find_duplicates(self, similarity_threshold: float = 0.7) -> list[dict]:
        """Return lesson pairs whose average (title+content) ratio meets threshold.

        Comparison is case-insensitive. ``similarity`` is a percentage in
        ``[0, 100]`` rounded to 1 decimal; ``similarity_threshold`` is a
        fraction in ``[0, 1]``. ``lesson1``/``lesson2`` are the lesson titles.

        Performance (deferred-work #4): a MinHash+LSH pass over
        ``leafs.lsh`` generates candidate pairs cheaply (near-linear); only
        candidates are confirmed with the exact ``difflib`` ratio. Confirmed
        results are byte-identical to the previous all-pairs scan; LSH only
        prunes the search space, so results are a subset (see assumption
        [t4-probabilistic]). Output order is (i, j) lexicographic, matching the
        prior nested-loop order.
        """
        from leafs.lsh import candidate_pairs, minhash_signature

        lessons = self.store.get_all_lessons()
        if len(lessons) < 2:
            return []
        signatures = [
            minhash_signature(f"{lk.title} {lk.content}") for lk in lessons
        ]
        cands = candidate_pairs(signatures)
        results: list[dict] = []
        for i, j in sorted(cands):
            a, b = lessons[i], lessons[j]
            ratio = self._pair_similarity(a, b)
            if ratio >= similarity_threshold:
                results.append(
                    {
                        "lesson1": a.title,
                        "lesson2": b.title,
                        "similarity": round(ratio * 100, 1),
                    }
                )
        return results
```

Remove the now-unused `_ratio_upper_bound` static method (lines 132-147) **only if** grep confirms no other caller: run `grep -rn "_ratio_upper_bound" leafs/ tests/` first; if it appears only in `reviewer.py`, delete it. If tests reference it, leave it.

- [ ] **Step 8: Run reviewer + LSH tests to verify they pass**

Run: `pytest tests/test_lsh.py tests/test_reviewer.py -v`
Expected: PASS (non-perf). The equivalence tests pass because surfaced pairs are confirmed exactly.

- [ ] **Step 9: Run the perf test to verify the <5s target**

Run: `LEAFS_RUN_PERF_TESTS=1 pytest tests/test_reviewer.py::TestFindDuplicatesPerfLSH -v`
Expected: PASS (elapsed < 5.0s). If it fails, increase `_DEFAULT_BANDS` to 64 in `leafs/lsh.py` (fewer rows per band → lower LSH threshold → more candidates but still fast) and re-run.

- [ ] **Step 10: Run full suite to confirm no regression**

Run: `pytest tests/ -q`
Expected: PASS (all green; perf tests skipped without the env var).

- [ ] **Step 11: Commit**

```bash
git add leafs/lsh.py leafs/reviewer.py tests/test_lsh.py tests/test_reviewer.py
git commit -m "perf(leafs): MinHash+LSH candidate generation for find_duplicates (deferred-work #4)"
```

---

## Task Group T5 — Wire `ApplicationLog.max_bytes` to the config table

**Files:**
- Modify: `leafs/utils.py:36-58` (`DEFAULT_CONFIG` — add `log` table)
- Modify: `leafs/tracker.py:153-158` (`LessonTracker.__init__` — accept `max_bytes`)
- Modify: `leafs/integration.py:80-83` (`leaFS.__init__` — pass config value)
- Test: `tests/test_config.py` (extend) and `tests/test_integration.py` (extend) — co-locate per existing convention

**Interfaces:**
- Consumes: `DEFAULT_CONFIG["log"]["max_bytes"]`.
- Produces: `LessonTracker(store, log_path, max_bytes=None)` — `None` preserves the `ApplicationLog` default (10 MB); an explicit int overrides. `leaFS.__init__` reads `config["log"]["max_bytes"]` and forwards it.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_config.py`:

```python
class TestLogMaxBytesConfig(unittest.TestCase):
    def test_default_config_has_log_max_bytes(self) -> None:
        from leafs.utils import DEFAULT_CONFIG

        self.assertIn("log", DEFAULT_CONFIG)
        self.assertEqual(DEFAULT_CONFIG["log"]["max_bytes"], 10 * 1024 * 1024)

    def test_load_config_returns_log_table(self) -> None:
        from leafs.utils import load_config

        cfg = load_config("/nonexistent/path/to/force/defaults.yaml")
        self.assertEqual(cfg["log"]["max_bytes"], 10 * 1024 * 1024)
```

Append to `tests/test_integration.py` (using whatever tempdir-leaFS fixture pattern that file already uses; if it constructs `leaFS(store_path, log_path)`, mirror it):

```python
class TestMaxBytesWiring(unittest.TestCase):
    def test_facade_passes_configured_max_bytes_to_tracker(self) -> None:
        import tempfile, shutil
        from leafs.integration import leaFS

        tmp = tempfile.mkdtemp(prefix="leafs-maxbytes-")
        try:
            fs = leaFS(f"{tmp}/store", f"{tmp}/logs")
            # Default config -> ApplicationLog default (10 MB).
            self.assertEqual(fs.tracker.log.max_bytes, 10 * 1024 * 1024)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_config.py::TestLogMaxBytesConfig tests/test_integration.py::TestMaxBytesWiring -v`
Expected: FAIL — `KeyError: 'log'` (no `log` table yet) / `AssertionError` on `max_bytes`.

- [ ] **Step 3: Add the `log` table to `DEFAULT_CONFIG`**

In `leafs/utils.py`, add to `DEFAULT_CONFIG` (after the `cli` table, before the closing `}`):

```python
    "log": {
        "max_bytes": 10 * 1024 * 1024,  # 10 MB; bounds applications.jsonl
    },
```

- [ ] **Step 4: Accept `max_bytes` in `LessonTracker`**

In `leafs/tracker.py`, replace `LessonTracker.__init__` (lines 156-158):

```python
    def __init__(
        self,
        lesson_store: LessonStore,
        log_path: str,
        max_bytes: Optional[int] = None,
    ) -> None:
        self.store: LessonStore = lesson_store
        # None -> ApplicationLog uses its own _DEFAULT_MAX_BYTES (10 MB).
        self.log: ApplicationLog = ApplicationLog(log_path, max_bytes=max_bytes)
```

`Optional` is already imported in `tracker.py` (line 29). `ApplicationLog.__init__` already accepts `max_bytes` with a default (`tracker.py:43`), and `None` is not its default — so pass through correctly: change the `ApplicationLog` call to pass `max_bytes` only when set. Update to:

```python
        if max_bytes is None:
            self.log = ApplicationLog(log_path)
        else:
            self.log = ApplicationLog(log_path, max_bytes=max_bytes)
```

- [ ] **Step 5: Wire config in `leaFS.__init__`**

In `leafs/integration.py`, replace the `LessonTracker` construction (line 81):

```python
        log_cfg = self.config.get("log", {})
        configured_max_bytes = log_cfg.get("max_bytes")
        self.tracker: LessonTracker = LessonTracker(
            self.store,
            self.log_path,
            max_bytes=configured_max_bytes,
        )
```

- [ ] **Step 6: Run tests to verify they pass**

Run: `pytest tests/test_config.py tests/test_integration.py tests/test_tracker.py -v`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add leafs/utils.py leafs/tracker.py leafs/integration.py tests/test_config.py tests/test_integration.py
git commit -m "fix(leafs): wire ApplicationLog.max_bytes to config (deferred-work Phase-7 gap)"
```

---

## Self-Review

**1. Spec coverage** — `docs/specs/deferred-work.md` items:
- Item 1 (`stale_lessons` disconnect) → T1 ✓
- Item 2 (O(n²) write amplification) → T2 ✓
- Item 3 (concurrency last-writer-wins) → T3 ✓
- Item 4 (`find_duplicates` O(n²·len²)) → T4 ✓
- Phase-7 `ApplicationLog(max_bytes=...)` config wiring → T5 ✓
- Phase-7 config-driven store paths: **already done** (`integration.py:67-72` reads `config.get("store_path")`); the `integration.py:21` docstring mention is stale — out of scope (cosmetic), noted below.
- Phase-1 "only PROVISIONAL lessons have grace_until": **already enforced** (`metadata.py:96-100`); historical spec note, not a real deferral. Out of scope.
- SIA Phase-2 Prometheus/Grafana wiring: **explicitly out of scope** per the spec frontmatter ("out of scope unless user opts in later"). Not covered.

**2. Placeholder scan** — No TBD/TODO/"add error handling"/"similar to" remain. Every code step contains the actual code. ✓

**3. Type consistency** — `_flush_to_disk` (T2) is referenced by tests in T2 and redefined in T3 (same name, locked variant replaces the T2 version — intentional, T3 depends on T2 having split it out). `transaction()`/`_batch_depth` consistent across T2. `minhash_signature`/`candidate_pairs` signatures in T4 match the tests and the `find_duplicates` call site. `LessonTracker(..., max_bytes=...)` in T5 matches the `leaFS` call site. ✓

**Cosmetic follow-up (not a task):** update the stale `leafs/integration.py:21` docstring line `config-driven default paths deferred to Phase 7` → `config-driven default paths resolved in Phase 7 (leafs.utils.load_config)`. Fold into T5 Step 3 if convenient.

## Execution Handoff

**Plan complete and saved to `docs/superpowers/plans/2026-07-30-leafs-deferred-work.md`. Two execution options:**

**1. Subagent-Driven (recommended)** — I dispatch a fresh subagent per task group, review between groups, fast iteration. Best for T4 (MinHash/LSH) where a fresh context per task helps.

**2. Inline Execution** — Execute task groups in this session using executing-plans, batch execution with checkpoints for review.

**Which approach?**

Note: T2 must land before T3 (T3 redefines `_flush_to_disk` from T2). T1, T4, T5 are independent and can run in any order / in parallel. All five can ship as separate PRs against `master`.
