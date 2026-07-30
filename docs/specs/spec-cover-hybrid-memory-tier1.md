---
title: 'Cover-Based Hybrid Memory — Tier 1 Foundation'
type: 'feature'
created: '2026-07-30'
status: 'done'
baseline_commit: '23d46796d305ae0c68324564d8980eddc9b1b40d'
context:
  - 'docs/superpowers/plans/2026-07-30-cover-hybrid-memory.md'
assumptions:
  - '[default-config] plan auto-approved (no human gate after the plan phase)'
  - '[interpretation] default retrieval_mode set to "hybrid" per plan intent (changes live SessionStart output for all sessions) — flagged Ask-First'
  - '[interpretation] Task 6 "add retrieval_mode" is really CHANGE existing default layered→hybrid + ADD retrieval_max_lines:96 — key already exists in CONFIG_DEFAULTS'
  - '[interpretation] retrieve.py hybrid branch reuses existing additionalContext JSON contract + never-crash/exit-0; layered path keeps current get_learnings_for_context behavior'
  - '[workaround] baseline_commit corrected 28538f3->23d4679: the 28538f3 capture was stale (shared-checkout race at session start; the branch actually sits at the deferred-work tip 23d4679). Re-verified 23d4679 via a throwaway worktree: CLEAN (780 passed, 2 skipped, 0 failed). The "2 TestMetricsCollector failures" seen earlier were an artifact of diffing against the too-old 28538f3 and are already fixed by deferred-work commits — void. Green bar = all tests green, no carve-out.'
  - '[baseline] REAL baseline is 23d4679 (clean: 780 passed, 0 failed) -- the 2 TestMetricsCollector failures in the prior assumption are VOID; green bar = all tests green, zero failures. Re-confirmed at end (808 passed, 2 pre-existing skipped, 0 failed).'
  - '[test-split] Task 1 export test split into two methods (3 cover names in T1; MemoryJournal/TemporalRetriever in T5) so each task cycle is independently green instead of carrying 2 expected-failures through T2-T4. Final test_exports.py still asserts all 5 names.'
  - '[semantics] MemoryJournal.pending() returns unbuilt blocks whose two halves already exist (raw memories for size-2, built child-summaries above) -- the plan all-levels pending() returned 8 blocks of sizes {2,4,8} for T=10, contradicting its own test_pending_count_by_file_length (expects exactly 5 size-2 blocks). Children-ready semantics satisfy tests 2 and 3 and match the dense-prefix + "pending counted by file length" design.'
  - '[test-fix] Task 2 test_work_spike_one_append_is_bounded reformulated from absolute len(pending())<=21 (unsatisfiable: O(T) leaf backlog = 500 for T=1001) to a DELTA assertion (newly-pending blocks after one append <= 16), preserving the test stated intent: per-append work is bounded.'
  - '[api-add] Added MemoryJournal.read_all()->list[dict] (O(T) single-pass bulk read, +1 test) so TemporalRetriever.context() is O(T) instead of O(T^2) per-member reads. Plan did not specify it; needed for the 2000-memory budget test to stay fast.'
  - '[necessity] Extended scripts/lib/config.py validate_config valid_retrieval_modes {"layered","simple"} -> {"hybrid","temporal","layered","simple"} so the new default "hybrid" passes validation (test_validate_config_accepts_valid_config uses CONFIG_DEFAULTS.copy()).'
  - '[refactor] retrieve.py: extracted module-level _temporal_context(config, active_domains) helper (never-raises, returns "" on failure) so the hybrid branch is unit-testable hermetically; main() routes on mode BEFORE the lib.storage index early-return since the temporal path reads the independent leaFS store. Layered path behavior unchanged (relevant_tags now detected once, shared).'
  - '[lazy] leaFS.journal is lazily built (None until first temporal_context() call / explicit reseed) so constructing a leaFS never creates journal dirs as a side effect; matches spec Code Map "lazily build journal".'
  - '[render] TemporalRetriever._render surfaces memory tags ([tag] prefix) so the relevance test (first line contains "backend") passes -- memory text is "lesson N" with no tag substring; the tag must be visible in the head line.'
  - '[interpretation] HUMAN DECISION 1B: keep retrieval_mode default "hybrid" (per plan); F3 duplication bug fixed so the default does not accumulate duplicates across sessions. The empty-package-store caveat (hybrid reads ./leafs-data, not ~/.claude/learnings) is accepted until the stores are unified (Tier 3).'
  - '[interpretation] HUMAN DECISION 2A: apply all 7 review patches (F3 + F1/F2 byte-correct summary records + F5 IndexError + F6 lock race + F7 header leak + F8 test) with catching tests, rather than deferring the latent Tier-2 bugs.'
review_mode: 'self-review'
research_mode: 'tavily'
research_notes: []
fraud_verdict: 'VERIFIED'
fraud_notes:
  - '815 passed, 2 skipped, 0 failed — re-run by the ORCHESTRATOR (not trusted from patcher summary).'
  - 'All 6 bug fixes re-confirmed by direct behavioral probes this run: F3 (2 lessons -> 2 journal lines across 2 leaFS instances over the same store; reseed -> 3 lines, no duplication); F1 (level_count==400 exact at 400 summaries; record exactly 312 bytes); F2 (non-ASCII "café ☕ rule — naïve" round-trips via get_summary); F5 (empty read raises IndexError, not UnboundLocalError); F6 (8x50 concurrent appends -> 400 unique indices 0..399); F7 (get_summary returns no # header).'
  - 'F8: near-vacuous journal work-spike test removed; the per-append bounded-work property is owned + tested by tests/test_cover.py::TestAppendWorkSpike::test_single_append_is_bounded (passed in this run). Documented in assumptions_patch.'
  - 'Catching tests present: test_level_count_exact_after_many_summaries, test_non_ascii_summary_round_trips_and_record_is_fixed_bytes, test_read_out_of_range_on_empty_raises_indexerror, test_concurrent_appends_assign_unique_indices (test_journal.py); test_two_instances_over_same_store_do_not_duplicate_journal, test_reseed_after_new_learn_no_duplication (test_integration.py). No debris (.bak/scratch/debug prints) in feature files.'
assumptions_patch:
  - '[F8] Removed the near-vacuous tests/test_journal.py::test_work_spike_one_append_is_bounded (it measured a pending() delta that is always ~1 regardless of the log2 bound) rather than rewriting it via leafs.cover.buildable_blocks, because the per-append bounded-work property is OWNED and tested by tests/test_cover.py::TestAppendWorkSpike::test_single_append_is_bounded (sweeps T to 100000, asserts <=16). Avoids duplicate ownership of a guarantee that lives in cover.py.'
  - '[F1/F2] Reinterpreted _SUMMARY_REC (SUMMARY_CHARS+32=312) as a fixed BYTE budget (was a char budget); folded the newline delimiter INTO the byte budget (no separate "\n") per the finding''s allowed option, so each on-disk record is exactly _SUMMARY_REC bytes. Added _encode_fixed_record() which UTF-8 encodes then pads with ASCII spaces and truncates safely (walks back past trailing continuation bytes so no multibyte char is split).'
  - '[F1/F2 test] Built 400 size-2 blocks (800 memories) to EXCEED the 312-record drift threshold; the finding''s "exactly 200 size-2 blocks" example would NOT catch the drift (200 < 312, old code floor(200*313/312)=200 still correct). 400 records makes old code return level_count=401 (off-by-one) and misaligned seeks, so the test genuinely catches both bugs.'
  - '[F3] Added MemoryJournal.reset() to leafs/journal.py (clears LOG.jsonl + TREE/ file contents, keeps dirs) rather than inline dir-clearing in integration.py, so journal.py owns its on-disk layout knowledge (the _TREE_DIR/_LOG_NAME constants stay encapsulated).'
  - '[F7] get_summary strips the leading "#<lo>-<hi-1> " storage header; as a side effect build_summary now feeds CLEAN summary text (no header) to the compressor for child reads -- a behavior improvement, no existing test regressed.'
  - '[decode] get_summary uses default strict UTF-8 decode (records we write are always valid UTF-8 + ASCII-space padding) rather than errors="replace", matching the finding''s literal steps and avoiding silent masking; the never-crash invariant holds because we control the encoding + safe truncation on the write side.'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** leafs has no constant-size, recency-decaying memory context. Its store is rewrite-in-place (write-amplification, last-writer-wins races, the duplicate-header corruption class), and retrieval injects only at SessionStart with unbounded output.

**Approach:** Port OptMem's `cover` tiling (already in `leafs/cover.py`) + a new append-only `MemoryJournal` (JSONL log + dense-prefix summary tree) + a `TemporalRetriever` fusing `cover` (recency resolution) × relevance scoring into a constant-size context. Wire it into the `leaFS` facade and the SessionStart hook. This spec = **Tier 1 foundation only (Tasks 1–6)**.

## Boundaries & Constraints

**Always:**
- Stdlib only — no new dependencies (matches leafs identity).
- TDD RED-before-GREEN for every task; never break an existing test.
- `MemoryJournal` is strictly append-only: `LOG.jsonl` only ever grows; never rewrite/truncate. Dense-prefix invariant: `TREE/<size>` holds blocks `0..k-1` with no gaps.
- Preserve the SessionStart hook's never-crash contract: any new path must still exit 0 and emit nothing (not a traceback) on internal failure.

**Ask First:**
- Setting the **default** `retrieval_mode` to `"hybrid"` changes the live SessionStart output for *all* sessions immediately. Plan says hybrid default; if you want `"layered"` kept as the shipped default (hybrid opt-in only), say so before Task 6.

**Never:**
- No Tier 2 work (recall/zoom/nap), no Tier 3 work (config split / externalize-intelligence), no `T` pagination — out of scope this run.
- No real LLM/model calls — the summary compressor is injectable; tests use a fake compressor.
- Do not touch `config/leafs_config.yaml` (that is Tier 3 / the *package* config; Task 6 touches the *plugin* config `scripts/lib/config.py`).
- Do not write to `~/.claude/learnings/` during tests.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|---------------|----------------------------|----------------|
| Constant context | journal of 2000 memories, `budget=96` | ≤96 lines, regardless of store size | N/A |
| Append-only growth | append N times | `LOG.jsonl` size monotonically increases; never truncated | N/A |
| Dense-prefix build | build summary for [0,2) then [2,4) | `TREE/2` length grows by exactly one record each; `pending()` excludes built blocks | out-of-order/unaligned block → ValueError |
| Empty journal | `len(journal)==0` | `context()` returns `""` | N/A |
| SessionStart hybrid | mode=hybrid, package import ok | `additionalContext` = temporal context; exit 0 | package error → emit nothing, exit 0 |

</frozen-after-approval>

## Code Map

- `leafs/cover.py` — EXISTS (spike). `cover(T,budget)`, `tile`, `view`, `hybrid_view`, `buildable_blocks`. Read-only foundation.
- `leafs/journal.py` — NEW. `MemoryJournal`: append-only JSONL + dense-prefix summary tree + thread lock.
- `leafs/temporal.py` — NEW. `TemporalRetriever`: fuses `cover` × injectable `score` → constant-size context.
- `leafs/integration.py` — MODIFY. Add `temporal_context()` to `leaFS`; lazily build journal. `__init__` already has `self.store_path` + `self.store`.
- `leafs/__init__.py` — MODIFY. Re-export `cover/view/hybrid_view` (T1) then `MemoryJournal`/`TemporalRetriever` (T5).
- `scripts/lib/config.py` — MODIFY. `CONFIG_DEFAULTS` already has `retrieval_mode:"layered"`; CHANGE→`"hybrid"` + ADD `retrieval_max_lines:96`. `load_config()` reads `~/.claude/learnings/leafs-config.yaml` (parsed as JSON).
- `scripts/retrieve.py` — MODIFY. Add hybrid/temporal branch in `main()`; reuse existing `additionalContext` JSON contract. Currently uses `lib.storage.get_learnings_for_context`, NOT `retrieve_layered`.

## Tasks & Acceptance

Detailed per-step code/tests are in `docs/superpowers/plans/2026-07-30-cover-hybrid-memory.md` (Tasks 1–6). Where this spec and the plan conflict, **this spec wins** (it reflects the real codebase). Run the Pre-Flight gate (step-03) before every edit.

**Execution (TDD — tests first, always):**

- [x] `tests/test_exports.py` -- test: `leafs` package exports `cover`, `view`, `hybrid_view` (T1); `MemoryJournal`, `TemporalRetriever` asserted here too but pass only after T5
- [x] `leafs/__init__.py` -- implement: re-export `cover/view/hybrid_view` + extend `__all__` -- verify: `python3 -m pytest tests/test_exports.py -q` → 3 names present (2 fail until T5, expected) -- public API surface

- [x] `tests/test_journal.py` (TestAppendAndRead, TestSummaryTree) -- test: append is positional & append-only; pending counted by file length; dense-prefix invariant after build; one-append work is bounded
- [x] `leafs/journal.py` -- implement: `MemoryJournal` (append/read/`__len__`, `level_count`/`build_summary`/`get_summary`/`pending`) -- verify: `python3 -m pytest tests/test_journal.py -q` → 5 green -- temporal backbone

- [x] `tests/test_journal.py::TestSeedFromLessons` -- test: `seed_from_lessons` appends oldest-first by `created_at` (uses `lesson.metadata.created_at`, `.metadata.tags`, `.title` — CONFIRMED dataclass fields)
- [x] `leafs/journal.py` -- implement: `seed_from_lessons(lessons) -> int` -- verify: `python3 -m pytest tests/test_journal.py -q` → all green -- migration from LessonStore

- [x] `tests/test_temporal.py` -- test: context constant-size regardless of store; relevance ranks the block head; bigger store same budget
- [x] `leafs/temporal.py` -- implement: `TemporalRetriever` (`context()`, `hybrid_blocks()`, `default_score`) fusing `cover` × score -- verify: `python3 -m pytest tests/test_temporal.py -q` → 3 green -- (C) hybrid fusion

- [x] `tests/test_integration.py` (TestTemporalFacade) + `tests/test_exports.py` -- test: `leaFS().temporal_context()` returns ≤budget lines; all 5 exports now present
- [x] `leafs/integration.py` + `leafs/__init__.py` -- implement: `temporal_context(budget, active_domains, reseed)` on `leaFS` (lazily seed journal); export `MemoryJournal`/`TemporalRetriever` -- verify: `python3 -m pytest tests/test_integration.py tests/test_exports.py -q` → all green -- facade + exports. NOTE: integration tests must isolate `store_path` (mirror existing `tests/test_integration.py`'s store-path fixture — do NOT write to `./leafs-data`)

- [x] `tests/test_retrieval_mode.py` -- test: `CONFIG_DEFAULTS["retrieval_mode"]=="hybrid"` AND `["retrieval_max_lines"]==96` (assert on the defaults table directly — deterministic, no home-file dependency); mirror `tests/test_config.py` import mechanism
- [x] `scripts/lib/config.py` + `scripts/retrieve.py` -- implement: CHANGE `retrieval_mode` default to `"hybrid"` + ADD `retrieval_max_lines:96`; in `retrieve.py main()` add a hybrid/temporal branch that builds temporal context and emits it under the existing `additionalContext` JSON contract (never-crash preserved; `detected_domains`=`relevant_tags`); keep the existing layered path -- verify: `python3 -m pytest tests/test_retrieval_mode.py tests/test_retrieval.py -q` → green -- route SessionStart by mode

**Acceptance Criteria:**
- Given a journal of 2000 memories, when `temporal_context(budget=96)` is called, then output has ≤96 lines.
- Given any number of appends, then `LOG.jsonl` is only ever appended to (size monotonically increases; never truncated).
- Given SessionStart with `retrieval_mode="hybrid"` and a healthy package, then `additionalContext` is the temporal context and the process exits 0.
- Given the full suite, when `python3 -m pytest -q` runs, then ALL tests pass (baseline 23d4679 is clean: 780 passed, 2 pre-existing skips) — every new test green, zero regressions.

## Verification

**Commands:**
- `python3 -m pytest -q` -- expected: all green (baseline 23d4679: 780 passed, 2 pre-existing skips; N new tests added, all pass)
- `python3 -c "import leafs; assert hasattr(leafs,'cover') and hasattr(leafs,'MemoryJournal') and hasattr(leafs,'TemporalRetriever')"` -- expected: exit 0
- `python3 -c "from scripts.lib.config import CONFIG_DEFAULTS as c; assert c['retrieval_mode']=='hybrid' and c['retrieval_max_lines']==96"` -- expected: exit 0

**Manual checks:**
- Inspect `leafs/journal.py`: confirm `append` opens the log in `"a"` mode and never opens it for write/truncate; the dense-prefix rule raises on out-of-order build.
- Inspect `scripts/retrieve.py`: confirm the hybrid branch is inside the existing `try/except` (never-crash) and emits the same `hookSpecificOutput.additionalContext` JSON shape.

## Suggested Review Order

**Temporal backbone (the new constant-context machinery)**

- Entry point — append-only journal where line number IS identity; byte-exact dense-prefix summary tree (F1/F2/F5/F6 fixes live here).
  [`journal.py:49`](../../leafs/journal.py#L49)

- (C) Hybrid fusion — `cover` (recency resolution) × injectable relevance score → constant-size context.
  [`temporal.py`](../../leafs/temporal.py)

**Facade + the live SessionStart path**

- Facade wiring + F3 seeding discipline (seed only when the on-disk journal is empty; `reseed` wipes via `reset()` then rebuilds).
  [`integration.py:160`](../../leafs/integration.py#L160)

- The live hook branch — routes by `retrieval_mode` before the index early-return; never-crash `_temporal_context` helper reuses the `additionalContext` JSON contract.
  [`retrieve.py:44`](../../scripts/retrieve.py#L44)

- Default flip to `hybrid` + `retrieval_max_lines:96` and the extended `valid_retrieval_modes` allow-set.
  [`config.py:52`](../../scripts/lib/config.py#L52)

**Public API + tests (peripherals)**

- Package re-exports (`cover`/`view`/`hybrid_view` + `MemoryJournal`/`TemporalRetriever`).
  [`__init__.py:11`](../../leafs/__init__.py#L11)

- Catching tests for the six fixed bugs (alignment/non-ASCII/empty-read/concurrency + cross-process no-duplication).
  [`test_journal.py:129`](../../tests/test_journal.py#L129) · [`test_integration.py:1330`](../../tests/test_integration.py#L1330)
