# Deferred Work — leaFS standalone package (v0.1.0)

Surfaced by the step-04 holistic review (acceptance auditor + cross-cutting integration
reviewer). These are **not** regressions or spec violations — they are known limitations
acceptable for v0.1.0, listed here so nothing is silently shelved. Track for a future minor/major release.

## 1. `metrics.stale_lessons` ↔ reviewer time-based staleness — semantic disconnect (medium)

- **What:** `MetricsCollector.collect_metrics()["stale_lessons"]` counts lessons with
  `status == Status.STALE`. But nothing in the package ever SETS a lesson's status to STALE —
  `record_application` only promotes PROVISIONAL→DEPRECATED; `is_stale()` is a read-only
  boolean that does not mutate status. So `stale_lessons` is effectively always 0 unless a
  caller does an out-of-band `update_lesson_metadata(status="STALE")`.
- **Meanwhile** `LessonReviewer.find_stale_lessons(threshold)` computes TIME-BASED staleness
  (last_applied older than N days). The two "staleness" concepts share a name but are unrelated.
- **Failure scenario:** review report says "Stale lessons: 47" (time-based) while the
  Prometheus gauge `leafs_stale_lessons` reads 0 (status-based) → operator misreads health.
- **Documented:** `metrics.py` docstring (lines ~48-51) explicitly notes it is a
  status-distribution view, NOT time-based detection. But the shared name still misleads.
- **Suggested fix (deferred):** rename the metric key to `status_stale_lessons` (and the prom
  metric to `leafs_status_stale_lessons`) so consumers can't conflate it with the reviewer's
  time-based staleness; OR have the reviewer optionally flip `status→STALE` when
  `is_stale(threshold)` is true (couples a read-only analyzer to mutation — heavier).

## 2. O(n²) write amplification on bulk apply / add (medium, perf)

- **What:** `LessonStore._save_lessons` rewrites the ENTIRE `LESSONS.md` on every mutating op
  (`add_lesson`, `update_lesson_metadata`, `delete_lesson`). A bulk `apply()` loop over 1000
  lessons against a 1000-lesson store serializes ~1,000,000 lesson-to-markdown blobs and does
  1000 full-file writes.
- **Distinct from** the read-only `find_duplicates` O(n²) (that one is documented in the spec
  frontmatter; this one is on the WRITE path, including `learn`).
- **Acceptable for:** v0.1 interactive CLI (single lessons per invocation).
- **Suggested fix (deferred):** persistence redesign — append-only JSONL journal +
  periodic markdown compaction, or a dirty-flag batching the next save.

## 3. Concurrency: LESSONS.md last-writer-wins (low)

- **What:** no file lock around the read-modify-write in `_save_lessons`. Two `leaFS` processes
  (or two instances on the same store) both applying different lessons → the second write clobbers
  the first.
- **Acceptable for:** v0.1 single-user CLI.
- **Suggested fix (deferred):** `fcntl.flock` on the store dir, or write-to-temp + atomic
  `os.replace`, or a single-writer daemon.

## 4. `find_duplicates` O(n²·len²) — realistic-data perf (known, documented)

- **What:** `difflib.SequenceMatcher` over all ~500k pairs for 1000 lessons. The Phase-4
  length-bound pre-filter skips cross-length pairs but cannot skip same-length pairs. Measured
  ~207s for 1000 realistic varied-length lessons (spec target line 566 was <5s).
- **Status:** correctness-preserving; the opt-in perf test
  (`LEAFS_RUN_PERF_TESTS=1 pytest tests/test_reviewer.py -k perf`) passes on a bimodal-length
  fixture. The <5s/1000 target is **aspirational**, not hard-gated (logged as a spec assumption).
- **Suggested fix (deferred):** shingling + MinHash / LSH for near-duplicate detection (not a
  1-line change). Load/search/export metrics are all well under target (60ms / 0.6ms / 2.3ms).

## 5. TemporalRetriever `default_score` is tag-only, not full `score_learning` (medium)

- **What:** `leafs/temporal.py:default_score` ranks memories by tag-match only (+2.0 per
  matching active domain), mirroring only a slice of `scripts/lib/retrieval.py:score_learning`.
  Neither `leaFS.temporal_context` nor the SessionStart hook injects the real scorer, so shipped
  hybrid-mode ranking ignores confidence, recurrence, and lesson_type. The score is injectable by
  design (constructor param), so this is a wiring gap, not an architectural flaw. Surfaced by the
  cover-hybrid-memory Tier-1 adversarial review (finding F9).
- **Acceptable for:** Tier-1 foundation (constant-context retrieval works; tag relevance is a
  reasonable default).
- **Status: RESOLVED (2026-07-30)** — Tier 2/3 plan Task 2 ported `score_learning`'s weights into
  `leafs.temporal.leafs_score` (`temporal.py:31`) and made it the `TemporalRetriever` default
  (`self.score = score or leafs_score`); tag-match still heads each block. Recency made tz-safe
  (handles date-only `ts`) by review patch E1.

## 6. `MemoryJournal.pending()` children-ready semantics vs `cover.buildable_blocks` (medium)

- **What:** `pending()` returns only blocks whose two halves already exist (children-ready), so
  for an unbuilt tree it reports only size-2 leaf blocks and never size-4/8/… buildable blocks.
  This diverges from `leafs.cover.buildable_blocks` (all buildable levels) and changed the meaning
  the plan's work-spike test assumed (the Tier-1 test was weakened to a near-vacuous delta — F8).
  Surfaced by the cover-hybrid-memory Tier-1 adversarial review (finding F10).
- **Acceptable for:** Tier-1 (no `nap` consumer of `pending()` exists; the constant-context path
  does not call `build_summary`/`pending`).
- **Status: RESOLVED (2026-07-30)** — Tier 2/3 plan Task 3 added `MemoryJournal.buildable()` (all
  levels, `journal.py:366`) for total-remaining-work visibility. The Tier-2 `nap` input contract
  was settled: `nap_queue` returns `pending()` (children-ready, bottom-up, `integration.py:246`)
  so `apply_nap` never rejects a queued block; `buildable()` stays for visibility only.

## 7. `MemoryJournal.read`/`read_all` no corrupt-line tolerance (low)

- **What:** `read()`/`read_all()` do `json.loads(line)` with no per-line tolerance. A
  truncated/corrupt JSONL line (e.g. a process killed mid-append) raises `JSONDecodeError` out of
  `context()`. The hook's broad `try/except` masks it (returns ""), but the package
  `temporal_context()` itself has no resilience and no test covers a corrupt last line. Surfaced by
  the cover-hybrid-memory Tier-1 adversarial review (finding F11).
- **Acceptable for:** Tier-1 (append-only greatly reduces the corruption surface; the hook never
  crashes).
- **Status: RESOLVED (2026-07-30)** — Tier 2/3 plan Task 1 made `read()`/`read_all()` skip
  unparseable JSONL lines (counted in `skipped_lines`, mutation under `self._lock`,
  `journal.py:121`) and reframed `read(i)` as the i-th successfully-parsed record; `_count_lines`
  counts only valid lines so `__len__ == len(read_all())`. `get_summary` also decodes with
  `errors="replace"` so a truncated multibyte summary never crashes (review patch E3).
