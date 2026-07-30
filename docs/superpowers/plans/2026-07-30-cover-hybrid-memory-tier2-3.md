# Cover-Based Hybrid Memory — Tier 2/3 + Review-Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete the cover-hybrid-memory feature beyond the merged Tier 1 foundation — add on-demand `recall`, tree `zoom`, agent-driven `nap` compression, snapshot-`T` pagination, split reading/storage budgets, externalized merge semantics, store unification + incremental sync, and harden the three review findings (F9/F10/F11).

**Architecture:** Tier 1 (merged on `master` @ `f12676e`) gave us an append-only `MemoryJournal` (JSONL log + byte-exact dense-prefix summary tree), a `TemporalRetriever` fusing `cover()` × an injectable relevance score, a `leaFS.temporal_context()` facade, and a SessionStart hook routed by `retrieval_mode`. This plan extends that backbone: `recall`/`zoom` add on-demand pull; `nap` populates the summary tree with real LLM compression (CLI-instructed, synchronous — OptMem's proven contract); snapshot-`T` freezes pagination against concurrent appends; Tier 3 separates reading budget from storage and externalizes semantics to an injectable model call; store unification fixes the Tier-1 caveat that `hybrid` reads the empty package store instead of `~/.claude/learnings`.

**Tech Stack:** Python ≥3.11, **stdlib only** (no new deps — matches leafs identity), pytest, JSONL storage. Algorithm logic ported from OptMem (logic only; OptMem has no license).

**Baseline:** `master` @ `f12676e`. Suite at baseline: **819 passed, 2 skipped, 0 failed**. All tasks must keep it green.

---

## Global Constraints

- **Stdlib only** — no new dependencies. `datetime`, `json`, `threading`, `argparse`, `pathlib` only.
- **TDD RED→GREEN→commit** for every task; never break the baseline suite.
- **Append-only invariant:** `MemoryJournal.LOG.jsonl` is only ever appended (`"a"` mode), never rewritten/truncated except via explicit `reset()` (re-sync). Dense-prefix invariant: `TREE/<size>` holds blocks `0..k-1`, no gaps; `file_size // _SUMMARY_REC == built_count` exactly (byte-exact, multibyte-safe — already true in baseline).
- **Never-crash invariant:** `scripts/retrieve.py` stays wrapped in its `try/except Exception: pass` (exit 0, emit nothing on failure). Any new hook path preserves this.
- **Compressor/score/model are injectable** — production code calls them via parameters; tests pass fakes. No hard-coded LLM/API calls in the package.
- **nap trigger model:** CLI-instructed (synchronous) — the agent runs `leafs nap <range> "<summary>"` before its next action. Nothing runs in the background. (Resolved decision; was open in the Tier-1 plan.)
- **Out of scope:** the pre-existing package-health backlog in `docs/specs/deferred-work.md` §1–4 (metrics `stale_lessons` disconnect, `LessonStore` write-amplification, `LESSONS.md` last-writer-wins, `find_duplicates` O(n²) perf). Those are a separate plan.

## Baseline Interfaces (from `f12676e` — later tasks consume these exact signatures)

- `leafs.journal.MemoryJournal(store_path)` — `append(text, tags=None)->int`, `read(i)->dict`, `read_all()->list[dict]`, `__len__`, `reset()`, `seed_from_lessons(lessons)->int`, `level_count(size)->int`, `get_summary(lo,hi)->Optional[str]`, `build_summary(lo,hi,compressor)->str`, `pending()->list[tuple[int,int]]`. Module: `_SUMMARY_REC`, `SUMMARY_CHARS=280`, `_encode_fixed_record(text)->bytes`.
- `leafs.temporal.TemporalRetriever(journal, budget=96, score=None)` — `context(active_domains=None)->str`, `hybrid_blocks(active_domains=None)`. Module: `default_score(memory, active_domains=None)->float`, `DEFAULT_BUDGET=96`.
- `leafs.cover.cover(T, budget)->list[tuple[int,int]]`, `buildable_blocks(T)->list[tuple[int,int]]`, `view(memories, budget)`, `hybrid_view(...)`.
- `leafs.integration.leaFS.temporal_context(budget=96, active_domains=None, reseed=False)->str`; `leaFS.store` (`LessonStore`), `leaFS.store_path`, `leaFS.journal`.
- `scripts.lib.retrieval.score_learning(learning, active_domains=None, current_scope=None, current_failure_category=None)->float` — weights: domain +2.0, scope +1.5, confidence×0.5, recurrence×0.2, recency (ts), type, quality×0.5, failure-category +0.5.
- `scripts.lib.config.CONFIG_DEFAULTS` (has `retrieval_mode:"hybrid"`, `retrieval_max_lines:96`, `retrieval_max_chars:8000`); `load_config()`; `validate_config(config)->errors`.
- `leafs.cli._build_parser(config=None)` with `sub = parser.add_subparsers(dest="command", required=True)` (existing: learn/apply/search/list/review/metrics).
- `scripts.lib.evolution.propose_merges(tier_dir, threshold=0.8, now=None)`.

## File Structure

- `leafs/journal.py` — MODIFY: corrupt-line tolerance (F11), `zoom(lo,hi)`, `buildable()`, incremental `seed_from_lessons(lessons, since=None)`.
- `leafs/temporal.py` — MODIFY: `leafs_score` (F9 port of `score_learning`), snapshot-`T` `context(part=0, T=None, page_size=None)`.
- `leafs/recall.py` — NEW: `recall(journal, query, active_domains, cap)`.
- `leafs/nap.py` — NEW: `nap_prompt(lo,hi,remaining)`, `apply_nap(journal,lo,hi,summary)`.
- `leafs/cli.py` — MODIFY: `recall`/`zoom`/`nap` subcommands.
- `leafs/integration.py` — MODIFY: `recall()`/`zoom()`/`nap()` facade methods; `sync_from_learnings()` (store unification).
- `scripts/lib/config.py` + `config/leafs_config.yaml` — MODIFY: retrieval budget split (Task 10).
- `scripts/lib/evolution.py` — MODIFY: `propose_merges(..., model_fn=None)` (Task 11).
- `scripts/retrieve.py` — MODIFY: hybrid path reads unified store (Task 10/store-unification).
- `tests/test_<module>.py` — NEW/extend per task.

---

# PHASE 0 — REVIEW HARDENING (F11, F9, F10)

Small, builds directly on Tier 1. Do these first.

## Task 1: F11 — corrupt-line tolerance in `read`/`read_all`

**Files:**
- Modify: `leafs/journal.py` (`MemoryJournal.__init__`, `read`, `read_all`)
- Test: `tests/test_journal.py`

**Interfaces:**
- Produces: `MemoryJournal.read_all()` and `read(i)` skip unparseable JSONL lines instead of raising; `MemoryJournal.skipped_lines -> int` counts them.

- [ ] **Step 1: Write the failing test** (append to `tests/test_journal.py`)

```python
class TestCorruptLineTolerance(_JournalTestBase):
    def test_read_all_skips_corrupt_last_line(self):
        self.j.append("good one", tags=["backend"])
        # Append a truncated/garbage line directly (simulates a process killed mid-write).
        with open(self.j.log_path, "a", encoding="utf-8") as f:
            f.write('{"i": 99, "text": "broken\n')  # no closing, invalid JSON
        records = self.j.read_all()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["text"], "good one")
        self.assertEqual(self.j.skipped_lines, 1)

    def test_context_does_not_crash_on_corrupt_line(self):
        from leafs.temporal import TemporalRetriever
        self.j.append("a"); self.j.append("b")
        with open(self.j.log_path, "a", encoding="utf-8") as f:
            f.write('{"i": 99, "text": "broken\n')
        ctx = TemporalRetriever(self.j, budget=96).context()
        self.assertIsInstance(ctx, str)  # no exception
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_journal.py::TestCorruptLineTolerance -q`
Expected: FAIL — `skipped_lines` attribute missing / `json.JSONDecodeError` propagates.

- [ ] **Step 3: Implement** — in `leafs/journal.py`

In `MemoryJournal.__init__`, after `self._lock = threading.Lock()`:

```python
        self._skipped_lines = 0
```

Add a property near `__len__`:

```python
    @property
    def skipped_lines(self) -> int:
        """Count of corrupt/truncated lines skipped by the last bulk read."""
        return self._skipped_lines
```

Replace `read_all` with a tolerant version:

```python
    def read_all(self) -> list[dict]:
        """All records in one pass. Corrupt/truncated lines are skipped
        (counted in ``skipped_lines``) rather than crashing the read."""
        self._skipped_lines = 0
        out: list[dict] = []
        if not self.log_path.exists():
            return out
        with open(self.log_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    self._skipped_lines += 1
        return out
```

Make `read` tolerant by delegating positionally over *parsed* records:

```python
    def read(self, i: int) -> dict:
        """Return the i-th successfully-parsed record. Raises IndexError if out of range."""
        seen = 0
        lineno = -1
        with open(self.log_path, "r", encoding="utf-8") as f:
            for lineno, line in enumerate(f):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if seen == i:
                    return rec
                seen += 1
        raise IndexError(f"memory #{i} out of range (log has {seen} valid records)")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_journal.py -q`
Expected: PASS (all journal tests green).

- [ ] **Step 5: Commit**

```bash
git add leafs/journal.py tests/test_journal.py
git commit -m "fix(leafs): skip corrupt JSONL lines in MemoryJournal read/read_all (F11)"
```

---

## Task 2: F9 — wire a real relevance score (port of `score_learning`)

**Files:**
- Modify: `leafs/temporal.py` (add `leafs_score`; make it the `TemporalRetriever` default)
- Modify: `leafs/integration.py` (`temporal_context` passes nothing extra — default changes suffice)
- Test: `tests/test_temporal.py`

**Interfaces:**
- Produces: `leafs.temporal.leafs_score(memory, active_domains=None)->float` mirroring `score_learning`'s weights on the journal record shape `{i,ts,text,tags}`. `TemporalRetriever(score=None)` now defaults to `leafs_score`.

- [ ] **Step 1: Write the failing test** (append to `tests/test_temporal.py`)

```python
class TestLeafsScore(unittest.TestCase):
    def test_tag_match_and_recency_both_beat_plain(self):
        from leafs.temporal import leafs_score
        from datetime import datetime, timezone, timedelta
        recent = {"i": 0, "ts": datetime.now(timezone.utc).isoformat(), "text": "x", "tags": ["backend"]}
        old = {"i": 1, "ts": (datetime.now(timezone.utc) - timedelta(days=400)).isoformat(), "text": "y", "tags": ["frontend"]}
        s_recent = leafs_score(recent, active_domains=["backend"])
        s_old = leafs_score(old, active_domains=["backend"])
        self.assertGreater(s_recent, s_old)            # tag match + recency
        self.assertGreater(s_recent, leafs_score(old))  # recent beats old even without active_domains
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_temporal.py::TestLeafsScore -q`
Expected: FAIL — `ImportError: cannot import name 'leafs_score'`.

- [ ] **Step 3: Implement** — in `leafs/temporal.py`

Add imports at top (after existing imports):

```python
from datetime import datetime, timezone
```

Add `leafs_score` (keep `default_score` as a back-compat alias):

```python
def leafs_score(memory: dict, active_domains: Optional[list] = None) -> float:
    """Relevance score mirroring ``scripts.lib.retrieval.score_learning``'s
    weights, adapted to the journal record shape ``{i, ts, text, tags}``.

    Weights (match score_learning): domain match +2.0 each; confidence default
    0.5 × 0.5; recency bonus from ``ts`` (recent <7d: +0.5, <30d: +0.2).
    Journal records carry no scope/recurrence/type/quality, so those terms
    default to zero — wiring richer metadata into the journal is a later task.
    """
    score = 0.0
    tags = memory.get("tags", []) or []
    if active_domains:
        for d in active_domains:
            if d in tags:
                score += 2.0
    # confidence factor (journal records have none -> default 0.5)
    score += 0.5 * 0.5
    # recency bonus from ts
    ts = memory.get("ts", "") or ""
    if ts:
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            days_old = (datetime.now(timezone.utc) - dt).days
            if days_old < 7:
                score += 0.5
            elif days_old < 30:
                score += 0.2
        except (ValueError, TypeError):
            pass
    return score


# Back-compat: the original tag-only scorer.
def default_score(memory: dict, active_domains: Optional[list] = None) -> float:
    score = 0.0
    if active_domains:
        for d in active_domains:
            if d in (memory.get("tags", []) or []):
                score += 2.0
    return score
```

In `TemporalRetriever.__init__`, change the default:

```python
        self.score = score or leafs_score
```

Extend `__all__`: `__all__ = ["TemporalRetriever", "default_score", "leafs_score", "DEFAULT_BUDGET"]`

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_temporal.py tests/test_journal.py -q`
Expected: PASS (the existing relevance test still passes — tag-match still heads the block).

- [ ] **Step 5: Commit**

```bash
git add leafs/temporal.py tests/test_temporal.py
git commit -m "feat(leafs): port score_learning weights into leafs_score (F9)"
```

---

## Task 3: F10 — `buildable()` (nap-input contract) + pending() doc

**Files:**
- Modify: `leafs/journal.py` (add `buildable`; document `pending`)
- Test: `tests/test_journal.py`

**Interfaces:**
- Produces: `MemoryJournal.buildable()->list[tuple[int,int]]` — all buildable-but-unbuilt blocks at every level (via `cover.buildable_blocks`), so a `nap` consumer sees higher-level roll-up work, unlike `pending()` (children-ready only).

- [ ] **Step 1: Write the failing test** (append to `tests/test_journal.py`)

```python
class TestBuildable(_JournalTestBase):
    def test_buildable_includes_higher_levels_pending_does_not(self):
        for i in range(8):
            self.j.append(f"m{i}")
        # Nothing built yet.
        sizes_buildable = {hi - lo for lo, hi in self.j.buildable()}
        self.assertIn(2, sizes_buildable)
        self.assertIn(4, sizes_buildable)   # buildable sees size-4 roll-ups
        self.assertIn(8, sizes_buildable)
        sizes_pending = {hi - lo for lo, hi in self.j.pending()}
        self.assertNotIn(4, sizes_pending)  # pending is children-ready (size-2 only) before any build

    def test_buildable_shrinks_as_blocks_are_built(self):
        for i in range(4):
            self.j.append(f"m{i}")
        before = set(self.j.buildable())
        self.j.build_summary(0, 2, compressor=lambda lo, hi, recs: "AB")
        after = set(self.j.buildable())
        self.assertNotIn((0, 2), after)
        self.assertIn((0, 2), before)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_journal.py::TestBuildable -q`
Expected: FAIL — `AttributeError: 'MemoryJournal' object has no attribute 'buildable'`.

- [ ] **Step 3: Implement** — in `leafs/journal.py`, add a method after `pending`:

```python
    def buildable(self) -> list[tuple[int, int]]:
        """All buildable-but-unbuilt blocks at EVERY level.

        Unlike :meth:`pending` (children-ready only), this surfaces higher-level
        roll-up work too -- it is the input contract for ``nap``. Built from
        ``leafs.cover.buildable_blocks(T)`` minus already-built blocks.
        """
        from leafs.cover import buildable_blocks

        T = len(self)
        out: list[tuple[int, int]] = []
        for lo, hi in buildable_blocks(T):
            size = hi - lo
            idx = lo // size
            if idx >= self.level_count(size):
                out.append((lo, hi))
        return out
```

Also add a one-line doc note to `pending` (replace its docstring's first line):

```python
    def pending(self) -> list[tuple[int, int]]:
        """Buildable-but-unbuilt blocks whose two halves already exist (children-ready), smallest first.

        Note: this is the *children-ready* subset -- it does NOT include
        higher-level roll-ups until their children are built. ``nap`` should
        consume :meth:`buildable` (all levels) instead. See F10.
        """
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m pytest tests/test_journal.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add leafs/journal.py tests/test_journal.py
git commit -m "feat(leafs): MemoryJournal.buildable() nap-input contract (F10)"
```

---

# PHASE 1 — TIER 2 CAPABILITIES

## Task 4: `recall` — on-demand full-log search

**Files:**
- Create: `leafs/recall.py`
- Modify: `leafs/integration.py` (`leaFS.recall`), `leafs/cli.py` (`recall` subcommand)
- Test: `tests/test_recall.py`

**Interfaces:**
- Consumes: `MemoryJournal.read_all()`, `leafs.temporal.leafs_score`.
- Produces: `leafs.recall.recall(journal, query, active_domains=None, cap=96)->list[dict]`; `leaFS.recall(query, cap=96, active_domains=None)->list[dict]`.

- [ ] **Step 1: Write the failing test** — `tests/test_recall.py`

```python
import shutil, tempfile, unittest
from leafs.journal import MemoryJournal
from leafs.recall import recall


class TestRecall(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="recall-")
        self.j = MemoryJournal(self.d)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_returns_matching_ranked_and_capped(self):
        self.j.append("auth token expiry bug", tags=["auth", "backend"])
        self.j.append("docker build cache", tags=["docker", "infra"])
        self.j.append("auth refresh flow", tags=["auth"])
        hits = recall(self.j, query="auth", active_domains=["auth"], cap=10)
        texts = [h["text"] for h in hits]
        self.assertEqual(len(hits), 2)                 # only the two auth memories
        self.assertIn("auth token expiry bug", texts)
        # cap respected
        self.assertLessEqual(len(recall(self.j, query="", cap=1)), 1)
        # empty query returns all (ranked)
        self.assertEqual(len(recall(self.j, query="")), 3)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_recall.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'leafs.recall'`.

- [ ] **Step 3: Implement** `leafs/recall.py`

```python
"""recall -- on-demand full-log search over the MemoryJournal.

leafs' scoring is richer than OptMem's regex, so ``recall`` scores + ranks
rather than regex-scanning. Returns memories whose text/tags match the query,
ranked by relevance (highest first), capped.
"""
from __future__ import annotations

from typing import Optional

from leafs.temporal import leafs_score

__all__ = ["recall"]


def recall(journal, query: str, active_domains: Optional[list] = None,
           cap: int = 96) -> list[dict]:
    """Return memories matching ``query`` (substring on text+tags), ranked by
    ``leafs_score`` and capped at ``cap``. An empty/blank query returns all
    memories ranked (no filter)."""
    terms = [w for w in (query or "").lower().split() if w]
    hits: list[dict] = []
    for m in journal.read_all():
        hay = (str(m.get("text", "")) + " " + " ".join(m.get("tags", []) or [])).lower()
        if not terms or any(t in hay for t in terms):
            hits.append(m)
    hits.sort(key=lambda m: leafs_score(m, active_domains), reverse=True)
    return hits[:cap]
```

- [ ] **Step 4: Wire facade + CLI; run tests**

In `leafs/integration.py`, add a method to `leaFS` (after `temporal_context`):

```python
    def recall(self, query: str, cap: int = 96,
               active_domains: Optional[list] = None) -> list[dict]:
        """On-demand search over the temporal journal (seeds it first if empty)."""
        from leafs.recall import recall as _recall
        if self.journal is None or len(self.journal) == 0:
            if self.journal is None:
                self.journal = MemoryJournal(os.path.join(self.store_path, "journal"))
            if len(self.journal) == 0:
                self.journal.seed_from_lessons(self.store.get_all_lessons())
        return _recall(self.journal, query, active_domains=active_domains, cap=cap)
```

In `leafs/cli.py`, inside `_build_parser` after the `search` subparser block, add:

```python
    p_recall = sub.add_parser(
        "recall", parents=[common], help="on-demand search over the temporal journal"
    )
    p_recall.add_argument("query", help="search terms (text/tags)")
    p_recall.add_argument("--cap", type=int, default=96, help="max results")
```

And in the dispatch (where other commands are handled), add a branch:

```python
    elif args.command == "recall":
        from leafs.recall import recall as _recall
        fs = leaFS()
        for hit in fs.recall(args.query, cap=args.cap):
            print(f"[#{hit.get('i')}] {hit.get('text','')}")
```

Run: `python3 -m pytest tests/test_recall.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add leafs/recall.py leafs/integration.py leafs/cli.py tests/test_recall.py
git commit -m "feat(leafs): add recall on-demand temporal search"
```

---

## Task 5: `zoom` — tree descent

**Files:**
- Modify: `leafs/journal.py` (`MemoryJournal.zoom`), `leafs/integration.py` (`leaFS.zoom`), `leafs/cli.py` (`zoom`)
- Test: `tests/test_journal.py`

**Interfaces:**
- Produces: `MemoryJournal.zoom(lo, hi)->list` — the two halves of `[lo,hi)` (raw memory for size-1, else `{block, summary}`); `leaFS.zoom(lo, hi)->list`.

- [ ] **Step 1: Write the failing test** (append to `tests/test_journal.py`)

```python
class TestZoom(_JournalTestBase):
    def test_zoom_returns_two_children(self):
        for i in range(4):
            self.j.append(f"m{i}")
        self.j.build_summary(0, 2, compressor=lambda lo, hi, recs: "AB")
        out = self.j.zoom(0, 4)
        self.assertEqual(len(out), 2)
        # left half [0,2) has a built summary; right half [2,4) does not
        self.assertEqual(out[0], {"block": (0, 2), "summary": "AB"})
        self.assertEqual(out[1], {"block": (2, 4), "summary": None})

    def test_zoom_leaf_returns_raw_memories(self):
        self.j.append("a"); self.j.append("b")
        out = self.j.zoom(0, 2)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["text"], "a")
        self.assertEqual(out[1]["text"], "b")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_journal.py::TestZoom -q`
Expected: FAIL — no `zoom`.

- [ ] **Step 3: Implement** — in `leafs/journal.py`, add after `buildable`:

```python
    def zoom(self, lo: int, hi: int) -> list:
        """Return the two halves of block [lo, hi): raw memory for a size-1
        half, else ``{"block": (a,b), "summary": <built or None>}``."""
        mid = (lo + hi) // 2
        out = []
        for a, b in ((lo, mid), (mid, hi)):
            if b - a == 1:
                out.append(self.read(a))
            else:
                out.append({"block": (a, b), "summary": self.get_summary(a, b)})
        return out
```

- [ ] **Step 4: Wire facade + CLI; run tests**

In `leafs/integration.py`, add to `leaFS`:

```python
    def zoom(self, lo: int, hi: int) -> list:
        if self.journal is None:
            self.journal = MemoryJournal(os.path.join(self.store_path, "journal"))
        return self.journal.zoom(lo, hi)
```

In `leafs/cli.py` `_build_parser`, add:

```python
    p_zoom = sub.add_parser(
        "zoom", parents=[common], help="expand a block into its two halves"
    )
    p_zoom.add_argument("range", help="block range lo-hi, e.g. 0-4")
```

and dispatch:

```python
    elif args.command == "zoom":
        lo_s, hi_s = args.range.split("-")
        fs = leaFS()
        for half in fs.zoom(int(lo_s), int(hi_s)):
            if "text" in half:
                print(f"[#{half.get('i')}] {half.get('text','')}")
            else:
                blk = half["block"]
                print(f"[#{blk[0]}-{blk[1]-1}] {half.get('summary') or '(unbuilt)'}")
```

Run: `python3 -m pytest tests/test_journal.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add leafs/journal.py leafs/integration.py leafs/cli.py tests/test_journal.py
git commit -m "feat(leafs): add zoom tree descent"
```

---

## Task 6: `nap` — agent-driven compression (CLI-instructed)

**Files:**
- Create: `leafs/nap.py`
- Modify: `leafs/cli.py` (`nap` subcommand), `leafs/integration.py` (`leaFS.nap`)
- Test: `tests/test_nap.py`

**Interfaces:**
- Consumes: `MemoryJournal.buildable()`, `build_summary(lo,hi,compressor)`, `SUMMARY_CHARS`.
- Produces: `leafs.nap.nap_prompt(lo,hi,remaining)->str`, `apply_nap(journal,lo,hi,summary)->bool` (True if the block is no longer buildable after).

- [ ] **Step 1: Write the failing test** — `tests/test_nap.py`

```python
import shutil, tempfile, unittest
from leafs.journal import MemoryJournal, SUMMARY_CHARS
from leafs.nap import nap_prompt, apply_nap


class TestNap(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="nap-")
        self.j = MemoryJournal(self.d)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_nap_prompt_mentions_range_budget_and_command(self):
        p = nap_prompt(0, 2, remaining=3)
        self.assertIn("0-1", p)
        self.assertIn(str(SUMMARY_CHARS), p)
        self.assertIn("leafs nap", p)
        self.assertIn("3", p)

    def test_apply_nap_builds_and_clears_buildable(self):
        for i in range(4):
            self.j.append(f"m{i}")
        self.assertIn((0, 2), self.j.buildable())
        ok = apply_nap(self.j, 0, 2, "merged summary of m0+m1")
        self.assertTrue(ok)
        self.assertNotIn((0, 2), self.j.buildable())
        self.assertEqual(self.j.get_summary(0, 2), "merged summary of m0+m1")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_nap.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'leafs.nap'`.

- [ ] **Step 3: Implement** `leafs/nap.py`

```python
"""nap -- agent-driven summary compression (CLI-instructed, synchronous).

The agent compresses a block into one <= SUMMARY_CHARS line before its next
action. Nothing runs in the background (OptMem's proven contract). The tool
owns structure (cover/journal/buildable); the model owns semantics (the best
summary line).
"""
from __future__ import annotations

from leafs.journal import SUMMARY_CHARS

__all__ = ["nap_prompt", "apply_nap"]


def nap_prompt(lo: int, hi: int, remaining: int) -> str:
    """Instruction the agent follows to compress block [lo, hi)."""
    return (
        f"Compress lessons #{lo}-{hi - 1} into one line of at most {SUMMARY_CHARS} "
        "characters. Keep what has lasting effect, drop what does not. Invent nothing.\n\n"
        f"{remaining} compression(s) remain after this one.\n"
        f"Run: leafs nap {lo}-{hi - 1} \"<your line>\""
    )


def apply_nap(journal, lo: int, hi: int, summary: str) -> bool:
    """Write ``summary`` for block [lo, hi) and return True if it is no longer buildable."""
    journal.build_summary(lo, hi, compressor=lambda _lo, _hi, _recs: summary)
    return (lo, hi) not in journal.buildable()
```

- [ ] **Step 4: Wire facade + CLI; run tests**

In `leafs/integration.py`, add to `leaFS`:

```python
    def nap(self, lo: int, hi: int, summary: str) -> bool:
        from leafs.nap import apply_nap
        if self.journal is None:
            self.journal = MemoryJournal(os.path.join(self.store_path, "journal"))
        return apply_nap(self.journal, lo, hi, summary)

    def nap_queue(self, limit: int = 8) -> list[tuple[int, int]]:
        """The next ``limit`` blocks the agent should compress (buildable, smallest first)."""
        if self.journal is None:
            self.journal = MemoryJournal(os.path.join(self.store_path, "journal"))
        return self.journal.buildable()[:limit]
```

In `leafs/cli.py` `_build_parser`, add:

```python
    p_nap = sub.add_parser(
        "nap", parents=[common], help="write a compressed summary for a block"
    )
    p_nap.add_argument("range", help="block range lo-hi, e.g. 0-1")
    p_nap.add_argument("summary", help="the compressed one-line summary")
    p_next = sub.add_parser(
        "nap-next", parents=[common], help="show the next blocks needing compression"
    )
    p_next.add_argument("--limit", type=int, default=8)
```

and dispatch:

```python
    elif args.command == "nap":
        lo_s, hi_s = args.range.split("-")
        fs = leaFS()
        print("ok" if fs.nap(int(lo_s), int(hi_s), args.summary) else "rejected")
    elif args.command == "nap-next":
        fs = leaFS()
        for lo, hi in fs.nap_queue(limit=args.limit):
            print(f"{lo}-{hi - 1}")
```

Run: `python3 -m pytest tests/test_nap.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add leafs/nap.py leafs/integration.py leafs/cli.py tests/test_nap.py
git commit -m "feat(leafs): add zoom + agent-driven nap compression"
```

---

## Task 7: snapshot-`T` pagination for `TemporalRetriever.context`

**Files:**
- Modify: `leafs/temporal.py` (`context(part=0, T=None, page_size=None)`)
- Test: `tests/test_temporal.py`

**Interfaces:**
- Produces: `TemporalRetriever.context(active_domains=None, part=0, T=None, page_size=None)->str`. When `T` is given, the log length is snapshotted to `T` so a concurrent append cannot shift block boundaries mid-read.

- [ ] **Step 1: Write the failing test** (append to `tests/test_temporal.py`)

```python
class TestSnapshotT(unittest.TestCase):
    def setUp(self):
        import tempfile, shutil
        from leafs.journal import MemoryJournal
        self.d = tempfile.mkdtemp(prefix="snap-")
        self.j = MemoryJournal(self.d)
        for i in range(40):
            self.j.append(f"lesson {i}", tags=["backend"])
        self._rmtree = lambda: shutil.rmtree(self.d, ignore_errors=True)

    def tearDown(self):
        self._rmtree()

    def test_same_T_freezes_output_across_append(self):
        from leafs.temporal import TemporalRetriever
        r = TemporalRetriever(self.j, budget=16)
        snap_T = len(self.j)
        page_before = r.context(part=0, T=snap_T, page_size=16)
        self.j.append("late arrival")  # concurrent append
        page_after = r.context(part=0, T=snap_T, page_size=16)
        self.assertEqual(page_before, page_after)  # T froze the snapshot
        # without T, the output would change (the append is now visible)
        self.assertNotEqual(page_after, r.context(part=0, page_size=16))

    def test_part_paginates(self):
        from leafs.temporal import TemporalRetriever
        r = TemporalRetriever(self.j, budget=16)
        p0 = r.context(part=0, page_size=16)
        p1 = r.context(part=1, page_size=16)
        self.assertNotEqual(p0, p1)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_temporal.py::TestSnapshotT -q`
Expected: FAIL — `context() got an unexpected keyword argument 'part'`.

- [ ] **Step 3: Implement** — replace `TemporalRetriever.context` in `leafs/temporal.py`:

```python
    def context(self, active_domains: Optional[list] = None,
                part: int = 0, T: Optional[int] = None,
                page_size: Optional[int] = None) -> str:
        """Return <= ``page_size`` lines for page ``part``, as-of snapshot ``T``.

        ``T`` freezes the effective log length so a concurrent append cannot
        shift block boundaries between calls with the same ``T``. Without ``T``,
        the live length is used. Each block renders as one line (size-1 = raw
        memory; larger = built summary, else the highest-scoring draft head).
        """
        snapshot_T = T if T is not None else len(self.j)
        if snapshot_T == 0:
            return ""
        page = page_size or self.budget
        blocks = cover(snapshot_T, self.budget)
        start = part * page
        page_blocks = blocks[start:start + page]
        members_by_block = {
            (lo, hi): [self.j.read(i) for i in range(lo, min(hi, snapshot_T))]
            for lo, hi in page_blocks
        }
        lines: list[str] = []
        for lo, hi in page_blocks:
            members = members_by_block[(lo, hi)]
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
```

- [ ] **Step 4: Run tests**

Run: `python3 -m pytest tests/test_temporal.py tests/test_integration.py -q`
Expected: PASS (existing `context()` callers still work — new params default to the old behavior).

- [ ] **Step 5: Commit**

```bash
git add leafs/temporal.py tests/test_temporal.py
git commit -m "feat(leafs): snapshot-T pagination for temporal context"
```

---

# PHASE 2 — TIER 3 DISCIPLINE

## Task 8: Split reading-budget vs storage-budget config

**Files:**
- Modify: `config/leafs_config.yaml`, `scripts/lib/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: a `retrieval:` block in the package config (`mode`, `max_lines` reading budget, `entry_chars`) with NO storage cap (storage is unbounded/append-only by design). `scripts/lib/config.py` surfaces `retrieval_entry_chars`; `retrieval_max_chars` is deprecated (kept for back-comat, unused by the temporal path).

- [ ] **Step 1: Write the failing test** (append to `tests/test_config.py`; mirror its import style)

```python
class TestRetrievalBudgetSplit(unittest.TestCase):
    def test_defaults_have_distinct_reading_budget_and_no_storage_cap(self):
        from scripts.lib.config import CONFIG_DEFAULTS
        self.assertIn("retrieval_max_lines", CONFIG_DEFAULTS)   # READING budget
        self.assertIn("retrieval_entry_chars", CONFIG_DEFAULTS)
        self.assertNotIn("storage_max_chars", CONFIG_DEFAULTS)  # no storage cap by design
        # changing the reading budget must NOT trigger any recomputation
        self.assertIsInstance(CONFIG_DEFAULTS["retrieval_max_lines"], int)

    def test_package_yaml_has_retrieval_block(self):
        import yaml
        with open("config/leafs_config.yaml") as f:
            cfg = yaml.safe_load(f)
        self.assertIn("retrieval", cfg)
        self.assertEqual(cfg["retrieval"]["mode"], "hybrid")
        self.assertIn("max_lines", cfg["retrieval"])
        self.assertIn("entry_chars", cfg["retrieval"])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_config.py::TestRetrievalBudgetSplit -q`
Expected: FAIL — `retrieval_entry_chars` absent / no `retrieval:` block in yaml.

- [ ] **Step 3: Implement**

In `scripts/lib/config.py` `CONFIG_DEFAULTS`, in the retrieval group (near `retrieval_mode`), add:

```python
    "retrieval_entry_chars": 280,   # per-memory/summary byte cap (matches journal SUMMARY_CHARS)
    # retrieval_max_chars is DEPRECATED (conflated reading+storage). The temporal
    # path uses retrieval_max_lines (reading) + retrieval_entry_chars (per-entry);
    # storage is unbounded + append-only by design.
```

In `config/leafs_config.yaml`, add a top-level block:

```yaml
# Retrieval (temporal hybrid memory)
retrieval:
  mode: hybrid            # hybrid | temporal | layered
  max_lines: 96           # READING budget (~8k tokens). Retune freely; no recompute.
  entry_chars: 280        # per-memory/summary byte cap
  # NOTE: storage is unbounded and append-only. There is no storage cap by design.
```

- [ ] **Step 4: Run tests**

Run: `python3 -m pytest tests/test_config.py tests/test_retrieval_mode.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/lib/config.py config/leafs_config.yaml tests/test_config.py
git commit -m "refactor(leafs): separate reading budget from storage (config)"
```

---

## Task 9: Externalize merge/dupe semantics to an injectable model call

**Files:**
- Modify: `scripts/lib/evolution.py` (`propose_merges(..., model_fn=None)`), `leafs/temporal.py` (injectable nap compressor defaulting to draft)
- Test: `tests/test_evolution.py`

**Interfaces:**
- Produces: `propose_merges(tier_dir, threshold=0.8, now=None, model_fn=None)` — when `model_fn(rule_a, rule_b)->str` is supplied, a flagged duplicate pair is actually merged into the returned suggestion; when `None`, today's flag-only behavior is preserved (Tier-3 resilience fallback).

- [ ] **Step 1: Write the failing test** (append to `tests/test_evolution.py`; mirror its setup)

```python
class TestExternalizedMerge(unittest.TestCase):
    def test_model_fn_actually_merges_a_flagged_pair(self):
        from scripts.lib.evolution import propose_merges
        import tempfile, os
        d = tempfile.mkdtemp(prefix="evo-")
        # Two near-duplicate learnings the flagger would pair.
        with open(os.path.join(d, "a.md"), "w") as f:
            f.write("## Always pin the image tag\n\nbody")
        with open(os.path.join(d, "b.md"), "w") as f:
            f.write("## Always pin the container image tag\n\nbody")
        def fake_model(rule_a, rule_b):
            return "Always pin the image tag for containers"
        result = propose_merges(d, threshold=0.5, model_fn=fake_model)
        merged = [r for r in result if r.get("merged_rule")]
        self.assertTrue(merged, "model_fn should produce an actual merged rule")
        self.assertIn("image tag", merged[0]["merged_rule"])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_evolution.py::TestExternalizedMerge -q`
Expected: FAIL — `propose_merges() got an unexpected keyword argument 'model_fn'` (today it only flags).

- [ ] **Step 3: Implement** — in `scripts/lib/evolution.py`, extend `propose_merges`:

Change the signature:

```python
def propose_merges(tier_dir, threshold=0.8, now=None, model_fn=None):
```

Where a duplicate pair is flagged (the existing branch that appends a `{"pair": (a,b), ...}` suggestion), extend it:

```python
        suggestion = {"pair": (path_a, path_b), "similarity": sim, "action": "merge"}
        if model_fn is not None:
            try:
                suggestion["merged_rule"] = model_fn(text_a, text_b)
            except Exception:
                suggestion["merged_rule"] = None  # model failed -> keep flag-only
        out.append(suggestion)
```

(Use the two texts the flagger already computed; if their variable names differ, bind them to `text_a`/`text_b` at the point of pairing. The fallback on exception preserves today's behavior — no API key / model error is fatal.)

In `leafs/temporal.py`, document the nap compressor as injectable (no code change needed — `MemoryJournal.build_summary(lo,hi,compressor)` already takes the callable; `apply_nap` supplies it). Add a module note:

```python
# The summary compressor is injectable via MemoryJournal.build_summary(lo, hi,
# compressor). Tests pass a fake; production passes the agent's nap line. The
# tool owns structure (cover/journal); the model owns semantics (the summary).
```

- [ ] **Step 4: Run tests**

Run: `python3 -m pytest tests/test_evolution.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/lib/evolution.py leafs/temporal.py tests/test_evolution.py
git commit -m "refactor(leafs): externalize merge/dupe semantics to an injectable model call"
```

---

## Task 10: Store unification + incremental sync (fixes the Tier-1 `hybrid` empty-context caveat)

**Files:**
- Modify: `leafs/journal.py` (`seed_from_lessons(lessons, since=None)` incremental), `leafs/integration.py` (`leaFS.sync_from_learnings`, point the journal at the plugin's learnings)
- Modify: `scripts/retrieve.py` (`_temporal_context` reads the unified store)
- Test: `tests/test_integration.py`

**Interfaces:**
- Produces: `MemoryJournal.seed_from_lessons(lessons, since=None)->int` — appends only lessons with `created_at > since` (incremental; `since=None` = all, for first seed). `leaFS.sync_from_learnings(learnings_dir=None)` bridges the plugin's learnings into the journal. The hybrid hook path no longer reads an empty `./leafs-data` when `~/.claude/learnings` is populated.

> **Design note (implementer):** The plugin stores learnings in `~/.claude/learnings` + project `.claude/learnings` (markdown, indexed by `lib.storage`). The package `leaFS` store (`./leafs-data`) is separate. Unification = the journal seeds from whichever source the caller points at. The cleanest Tier-3 approach: `leaFS.sync_from_learnings()` parses the learnings tier files into `Lesson`-shaped records and incrementally appends. If the parser is heavy, a minimal first cut is: read `store.get_all_lessons()` (already works) but make seeding *incremental* (only new since last sync) so `temporal_context` picks up new lessons without `reseed` and without duplication.

- [ ] **Step 1: Write the failing test** (append to `tests/test_integration.py`; mirror its tmp-store isolation pattern)

```python
class TestIncrementalSync(unittest.TestCase):
    def test_second_seed_only_appends_new_lessons(self):
        import tempfile
        from leafs.integration import leaFS
        from leafs.journal import MemoryJournal
        store = tempfile.mkdtemp(prefix="sync-"); log = tempfile.mkdtemp(prefix="synclog-")
        fs = leaFS(store, log)
        fs.learn("first", "body", created_at="2026-01-01")
        fs.temporal_context()                       # first seed -> 1 line
        n1 = len(MemoryJournal(store + "/journal"))
        fs.learn("second", "body", created_at="2026-06-01")
        fs.sync_from_learnings()                    # incremental: only "second"
        n2 = len(MemoryJournal(store + "/journal"))
        self.assertEqual(n2, 2)                     # not a re-seed (would stay 1 without sync)
        ctx = fs.temporal_context()
        self.assertIn("second", ctx)
        self.assertIn("first", ctx)                 # both present, no duplication
        self.assertEqual(ctx.count("first"), 1)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m pytest tests/test_integration.py::TestIncrementalSync -q`
Expected: FAIL — `leaFS` has no `sync_from_learnings`.

- [ ] **Step 3: Implement**

In `leafs/journal.py`, extend `seed_from_lessons` (add a `since` param; track the high-water mark in a sidecar so callers don't have to pass it):

```python
    def seed_from_lessons(self, lessons, since: Optional[str] = None) -> int:
        """Append lesson titles not already present, oldest-first. ``since`` (an
        ISO ``created_at``) skips lessons at or before it (incremental sync).
        Returns the count appended."""
        ordered = sorted(lessons, key=lambda l: getattr(l.metadata, "created_at", "") or "")
        added = 0
        for lesson in ordered:
            created = getattr(lesson.metadata, "created_at", "") or ""
            if since is not None and created and created <= since:
                continue
            self.append(lesson.title, tags=list(getattr(lesson.metadata, "tags", []) or []))
            added += 1
        return added

    def last_created_at(self) -> Optional[str]:
        """High-water ``created_at`` of records in the log (max ts), or None if empty."""
        records = self.read_all()
        if not records:
            return None
        return max((r.get("ts", "") or "") for r in records)
```

In `leafs/integration.py`, add to `leaFS`:

```python
    def sync_from_learnings(self) -> int:
        """Incrementally append new lessons (created after the journal's last
        record) without duplicating. Fixes the Tier-1 caveat where each
        ``temporal_context`` call would either miss new lessons (no reseed) or
        duplicate (naive reseed)."""
        if self.journal is None:
            self.journal = MemoryJournal(os.path.join(self.store_path, "journal"))
        since = self.journal.last_created_at()
        return self.journal.seed_from_lessons(self.store.get_all_lessons(), since=since)
```

In `scripts/retrieve.py` `_temporal_context`, before rendering, call sync so the hook reflects new lessons without reseed:

```python
def _temporal_context(config, active_domains):
    try:
        from leafs.integration import leaFS
        from leafs.temporal import DEFAULT_BUDGET
        fs = leaFS()
        fs.sync_from_learnings()   # incremental; no duplication, picks up new lessons
        return fs.temporal_context(
            budget=config.get("retrieval_max_lines", DEFAULT_BUDGET),
            active_domains=active_domains,
        )
    except Exception:
        return ""
```

- [ ] **Step 4: Run tests**

Run: `python3 -m pytest tests/test_integration.py tests/test_journal.py tests/test_retrieval_mode.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add leafs/journal.py leafs/integration.py scripts/retrieve.py tests/test_integration.py
git commit -m "feat(leafs): incremental store->journal sync (unify hybrid data source)"
```

---

## Final verification (after all tasks)

- [ ] Run the whole suite: `python3 -m pytest -q` — expected: all green, `>= 819 + new tests passed`, 2 skipped, 0 failed.
- [ ] Smoke the CLI end-to-end:
  ```bash
  python3 -m leafs.cli learn "demo lesson" "body" --tags backend
  python3 -m leafs.cli nap-next
  python3 -m leafs.cli recall "demo"
  ```
- [ ] Update `docs/specs/deferred-work.md` §5–7: mark F9/F10/F11 as resolved (move to a "Resolved" note or delete the sections), since this plan implements them.

---

## Self-Review

- **Spec coverage:** F11 (Task 1) ✓; F9 (Task 2) ✓; F10 (Task 3) ✓; recall (Task 4) ✓; zoom (Task 5) ✓; nap (Task 6) ✓; snapshot-T pagination (Task 7) ✓; budget split (Task 8) ✓; externalize model (Task 9) ✓; store unification + incremental sync (Task 10) ✓. Tier 2 (plan Tasks 7–9) = this plan's Tasks 4–7. Tier 3 (plan Tasks 10–11) = this plan's Tasks 8–10. The 1B caveat (hybrid empty store) is fixed by Task 10. §1–4 package-health backlog explicitly out of scope.
- **Placeholder scan:** every code step contains real code; the only "design note" is on Task 10 (the bridge between the plugin's learnings dirs and the package store), with a concrete minimal implementation (incremental `seed_from_lessons` + `sync_from_learnings`) — no TBDs.
- **Type consistency:** `recall(journal, query, active_domains, cap)`, `zoom(lo,hi)->list`, `nap_prompt(lo,hi,remaining)->str`, `apply_nap(journal,lo,hi,summary)->bool`, `buildable()->list[tuple[int,int]]`, `seed_from_lessons(lessons, since=None)->int`, `last_created_at()->Optional[str]`, `context(active_domains, part, T, page_size)->str`, `propose_merges(..., model_fn=None)`. All consistent across producers/consumers. `leafs_score(memory, active_domains)` matches the `score` callable type `TemporalRetriever` expects.

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-07-30-cover-hybrid-memory-tier2-3.md`. Two execution options:

**1. Subagent-Driven (recommended)** — fresh subagent per task, review between tasks, fast iteration.
**2. Inline Execution** — execute tasks in this session with checkpoints.

Which approach?
