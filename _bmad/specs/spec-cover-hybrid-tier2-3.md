---
title: 'Cover-Based Hybrid Memory — Tier 2/3 + Review-Hardening'
type: 'feature'
created: '2026-07-30'
status: 'done'
baseline_commit: '7111acb2898845a6517269c648fc6d9259763083'
context:
  - '{project-root}/docs/superpowers/plans/2026-07-30-cover-hybrid-memory-tier2-3.md'
assumptions:
  - '[default-config] plan auto-approved (step-02 auto-approve — no human gate after the plan phase; the human checkpoint is step-04 after implementation).'
  - '[inferred-requirement] BMAD config.yaml absent in this project — implementation_artifacts resolved to _bmad/specs/ (existing specs dir); no team/user customization overrides present.'
  - '[interpretation] spec is a compact wrapper referencing the detailed plan doc rather than duplicating its ~1100 lines, to hold context-rot risk low; the plan remains the authoritative per-task contract.'
  - '[branch] task prompt said branch docs/cover-hybrid-tier2-3 but checkout was on docs/cover-hybrid-tier2-3-plan; created docs/cover-hybrid-tier2-3 from HEAD 7111acb (plan commit) so implementation lands on the named branch.'
  - '[plan-patch T1 / F11] plan literal T1 code makes read/read_all skip corrupt JSONL but leaves _count_lines/__len__ counting raw lines, so __len__ != len(read_all()) and TemporalRetriever.context() crashes (max([])) on the very corrupt-line test T1 adds. Patched _count_lines to count only valid (parseable) lines, making __len__ consistent with read_all/read — coherent with the plans reframing of read(i) as "i-th successfully-parsed record". Append now parses lines (was a raw line count) — accepted constant-factor cost; journal is not a hot path and F11 prioritizes never-crash.'
  - '[plan-patch T9 / fixture] plan T9 RED test writes .md files into the tier dir, but scripts/lib/evolution.py:propose_merges only reads .yaml tag files (via _iter_tag_files, comparing each learnings "rule" field with find_similar). .md files are invisible to the flagger, so the plans literal test would never fire a merge and could not pass even after a correct model_fn implementation. Rewrote the fixture as a .yaml tag file with two near-duplicate "rule" strings + a shared tag (Jaccard ~0.83 >= 0.5), mirroring test_evolution.py existing _tier/tmp_path convention. Test INTENT unchanged (model_fn merges a flagged pair; None preserves flag-only). Added a second test asserting model_fn=None keeps flag-only behavior.'
  - '[plan-patch T10 / clock unification] plan literal T10 has mismatched clocks: last_created_at() reads each journal records "ts" (append wall-clock _now()), but seed_from_lessons(since=) compares against the lesson metadata "created_at". Since the wall-clock (e.g. 2026-07-30) is newer than every lesson created_at, since would skip ALL lessons and n2 would stay 1 (test fails). Fix: append() gained an optional ts= param (default _now()); seed_from_lessons now stamps each record with the lessons created_at as ts, so last_created_at() and since share one clock. Seeded records now carry the lesson date (a recency-score improvement: leafs_score computes days_old from the real lesson age). Plain append() callers unaffected (ts defaults to _now()).'
  - '[interpretation] B6 (step-04 patch): leaFS.nap_queue now returns pending()[:limit] (children-ready) instead of buildable()[:limit]. This supersedes the plan Task-3 F10 premise that nap consumes buildable() (all levels) — the dense-prefix invariant requires a parent summary built FROM built children, so only children-ready blocks are compressible; apply_nap children-ready guard (P3) enforces this, and nap_queue must match it (else nap-next directs the agent at blocks nap will reject). buildable() is unchanged and still available for total-remaining-work visibility. plan test_buildable_includes_higher_levels still passes.'
review_mode: 'self-review'
research_mode: 'skipped'
research_notes:
  - '[plan] plan-research not triggered — pure stdlib internal logic (datetime/json/threading/argparse/pathlib only, OptMem algorithm ported as logic). No 3rd-party API, version, or external-service surface. Smart-gate correctly returned 0 triggers.'
fraud_verdict: 'VERIFIED WITH CAVEATS'
fraud_notes:
  - 'Core claims directly observed by the main thread (step-04c): full suite re-run fresh = 861 passed, 3 skipped, exit 0; `git diff --stat` = 1190 ins / 47 del across 18 files (no surprise files); weakened-test scan clean (no skip/assert-True/commented-assert/bare-pass); no debug debris in production paths (the 5 `print()` hits are cli.py legitimate CLI output, matching existing search/list commands); all 13 review fixes present in the diff — 8 HIGH confirmed incl. E2 via `if len(memories) < snapshot_T: snapshot_T = len(memories)` (the `min(snapshot_T` grep token was absent because an if-clamp was used, not a bug); AC "all 10 met" corroborated by the independent acceptance auditor which ran the code (CLI smoke exit 0, 5 boundaries hold, revert-scan clean).'
  - 'CAVEAT (transitively relied, not independently re-derived): per-test RED-genuineness for the 24 new tests was NOT revert-verified one-by-one by the main thread — relied on the patchers RED-confirmations (TDD mandate) + a clean weakening-scan + the auditor code-level verification of T9/T10 test genuineness. No fraud signal observed on any surface.'
---

<!-- This spec is a ready-for-dev WRAPPER around the detailed plan at
     docs/superpowers/plans/2026-07-30-cover-hybrid-memory-tier2-3.md.
     The plan holds the exact per-task RED tests + GREEN implementations;
     this file adds the fable named-verification gates, the convention
     adaptations the anchor scan surfaced, and the workflow state
     (assumptions / review_mode / fraud_verdict). Do not duplicate the
     plan's code bodies here. -->

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** Tier 1 (merged on `master`) shipped an append-only `MemoryJournal`, a cover-based `TemporalRetriever`, and a `hybrid` retrieval hook — but left three review findings open (F9/F10/F11) and the Tier 2/3 capabilities (on-demand `recall`, tree `zoom`, agent-driven `nap`, snapshot-`T` pagination, split budgets, externalized merge semantics) and the store-unification caveat (hybrid reads an empty package store) unimplemented.

**Approach:** Implement the 10-task plan sequentially with TDD (RED→GREEN→commit per task). All logic is stdlib-only (no new deps); algorithms are ported from OptMem as logic only. Injectability is preserved: compressor/score/model are passed as parameters, never hard-coded.

## Boundaries & Constraints

**Always:**
- Stdlib only — `datetime`, `json`, `threading`, `argparse`, `pathlib`. No new dependencies.
- TDD RED→GREEN→commit for every task; the full suite stays green at every commit (baseline: 827 passed, 3 skipped).
- Append-only invariant on `MemoryJournal.LOG.jsonl` (`"a"` mode; rewrite only via explicit `reset()`). Byte-exact dense-prefix invariant on `TREE/<size>`.
- Never-crash invariant: `scripts/retrieve.py` stays wrapped in `try/except Exception: return ""` (exit 0, emit nothing on failure).
- Compressor/score/model are injectable — production calls them via parameters; tests pass fakes. No hard-coded LLM/API calls.
- `nap` is CLI-instructed + synchronous — the agent runs `leafs nap <range> "<summary>"` before its next action; nothing runs in the background.

**Ask First:** none — the plan is a fully-resolved implementation contract; every decision is made.

**Never:**
- Out of scope: the pre-existing package-health backlog in `docs/specs/deferred-work.md` §1–4 (stale_lessons disconnect, LessonStore write-amplification, LESSONS.md last-writer-wins, find_duplicates O(n²) perf). Separate plan.
- No background/daemon compression, no async triggers, no new external dependencies, no network calls.

</frozen-after-approval>

## Code Map

- `docs/superpowers/plans/2026-07-30-cover-hybrid-memory-tier2-3.md` — the authoritative per-task implementation contract (exact tests + code). Anchor-verified against HEAD `7111acb`.
- `leafs/journal.py` — MODIFY T1/T3/T5/T10. `MemoryJournal` (init, read, read_all, pending, build_summary(lo,hi,compressor)->str, get_summary->Optional[str], level_count, seed_from_lessons, SUMMARY_CHARS=280, _SUMMARY_REC=312). Add skipped_lines/buildable/zoom/last_created_at/seed_from_lessons(since=).
- `leafs/temporal.py` — MODIFY T2/T7/T9. `TemporalRetriever(journal,budget=96,score=None)` (self.score=score or default_score), `context(active_domains=None)`, `default_score`, `_render(memory,i,draft=False,group=None)`, `cover` imported. Lacks datetime/timezone import (T2 adds it).
- `leafs/cover.py` — READ-ONLY dependency. `cover(T,budget)->list[(lo,hi)]`, `buildable_blocks(T)->list[(lo,hi)]` (size=2,4,8…; k in range(T//size)).
- `leafs/recall.py` — NEW T4. `recall(journal,query,active_domains,cap)->list[dict]`.
- `leafs/nap.py` — NEW T6. `nap_prompt(lo,hi,remaining)->str`, `apply_nap(journal,lo,hi,summary)->bool`.
- `leafs/integration.py` — MODIFY T4/T5/T6/T10. `class leaFS(store_path=None,log_path=None)`; attrs store/store_path/journal; `temporal_context(budget,active_domains,reseed=False)`; `learn(title,content,**metadata)`; `import os`, `from leafs.journal import MemoryJournal`. Add recall/zoom/nap/nap_queue/sync_from_learnings.
- `leafs/cli.py` — MODIFY T4/T5/T6. `_build_parser(config=None)`; `sub=add_subparsers(dest="command",required=True)`; `common` parent parser; dispatch is an `if cmd=="...": ... return` chain (NOT elif); call site `leaFS(args.store, args.log)`.
- `scripts/lib/config.py` + `config/leafs_config.yaml` — MODIFY T8. CONFIG_DEFAULTS has retrieval_mode/retrieval_max_lines(96)/retrieval_max_chars/retrieval_max_items(50). YAML has NO retrieval block yet (T8 adds it).
- `scripts/lib/evolution.py` — MODIFY T9. `propose_merges(tier_dir,threshold=0.8,now=None)`; duplicate branch appends `{"pair":(a,b),...}`; compared texts via `a.get("rule","")`; similarity via `find_similar` (from scripts.lib.storage). Add `model_fn=None`.
- `scripts/retrieve.py` — MODIFY T10. `_temporal_context(config,active_domains)` wrapped try/except returning "".
- `tests/test_journal.py` — `_JournalTestBase(unittest.TestCase)` with `self.tmpdir` + `self.j` (NO self.d); unittest style.
- `tests/test_temporal.py`, `tests/test_integration.py` — unittest.TestCase style.
- `tests/test_config.py`, `tests/test_evolution.py` — **pytest plain classes (no unittest import)**.

## Tasks & Acceptance

> Exact RED tests + GREEN code for each task live in the plan (see Code Map). Each task below names its `verify:` observation (the fable named-verification gate — step-04c re-runs these as its claim set). Convention adaptations from the anchor scan apply where noted in Design Notes.

**Execution (TDD — tests first, always):**

- [x] T1 `tests/test_journal.py::TestCorruptLineTolerance` -- test: read_all/read skip corrupt JSONL; skipped_lines counts them; context() does not crash on a corrupt line
- [x] T1 `leafs/journal.py` -- implement: tolerant read_all (try/except JSONDecodeError, count in _skipped_lines) + tolerant read (i-th parsed record) + skipped_lines property -- verify: `pytest tests/test_journal.py::TestCorruptLineTolerance -q` exit 0 AND `pytest tests/test_journal.py -q` all green -- F11 review hardening
- [x] T2 `tests/test_temporal.py::TestLeafsScore` -- test: tag-match+recency beats plain; leafs_score exists
- [x] T2 `leafs/temporal.py` -- implement: leafs_score(memory,active_domains) mirroring score_learning weights (domain +2.0, conf×0.5, recency from ts); make TemporalRetriever default; keep default_score alias; ADD `from datetime import datetime,timezone`; extend __all__ -- verify: `pytest tests/test_temporal.py::TestLeafsScore -q` exit 0 AND `pytest tests/test_temporal.py tests/test_journal.py -q` green -- F9
- [x] T3 `tests/test_journal.py::TestBuildable` -- test: buildable() includes higher-level roll-ups that pending() does not; buildable shrinks as blocks are built
- [x] T3 `leafs/journal.py` -- implement: buildable()->list[(lo,hi)] via cover.buildable_blocks minus built; doc pending() -- verify: `pytest tests/test_journal.py::TestBuildable -q` exit 0 AND `pytest tests/test_journal.py -q` green -- F10 nap-input contract
- [x] T4 `tests/test_recall.py` -- test: returns matching+ranked+capped; empty query returns all ranked
- [x] T4 `leafs/recall.py` + `leafs/integration.py` + `leafs/cli.py` -- implement: recall(journal,query,active_domains,cap); leaFS.recall facade (lazy-seed); CLI `recall` subparser + `if cmd=="recall":` dispatch (leaFS(args.store,args.log)) -- verify: `pytest tests/test_recall.py -q` exit 0 -- on-demand search
- [x] T5 `tests/test_journal.py::TestZoom` -- test: zoom returns two children (raw for size-1, {block,summary} else)
- [x] T5 `leafs/journal.py` + `leafs/integration.py` + `leafs/cli.py` -- implement: zoom(lo,hi); leaFS.zoom; CLI `zoom range` -- verify: `pytest tests/test_journal.py::TestZoom -q` exit 0 AND `pytest tests/test_journal.py -q` green -- tree descent
- [x] T6 `tests/test_nap.py` -- test: nap_prompt mentions range/budget/command; apply_nap builds + clears buildable
- [x] T6 `leafs/nap.py` + `leafs/integration.py` + `leafs/cli.py` -- implement: nap_prompt/apply_nap; leaFS.nap/nap_queue; CLI `nap` + `nap-next` -- verify: `pytest tests/test_nap.py -q` exit 0 -- agent-driven compression
- [x] T7 `tests/test_temporal.py::TestSnapshotT` -- test: same T freezes output across append; part paginates
- [x] T7 `leafs/temporal.py` -- implement: context(active_domains,part=0,T=None,page_size=None) snapshotting effective length to T -- verify: `pytest tests/test_temporal.py::TestSnapshotT -q` exit 0 AND `pytest tests/test_temporal.py tests/test_integration.py -q` green -- pagination
- [x] T8 `tests/test_config.py::TestRetrievalBudgetSplit` -- test: distinct reading budget + entry_chars; no storage cap; yaml retrieval block
- [x] T8 `scripts/lib/config.py` + `config/leafs_config.yaml` -- implement: retrieval_entry_chars in CONFIG_DEFAULTS; retrieval: block (mode/max_lines/entry_chars) in YAML. **pytest-style test (plain assert, no unittest)** -- verify: `pytest tests/test_config.py::TestRetrievalBudgetSplit -q` exit 0 AND `pytest tests/test_config.py tests/test_retrieval_mode.py -q` green -- budget split
- [x] T9 `tests/test_evolution.py::TestExternalizedMerge` -- test: model_fn merges a flagged pair; None preserves flag-only
- [x] T9 `scripts/lib/evolution.py` + `leafs/temporal.py` (module note) -- implement: propose_merges(...,model_fn=None) writes merged_rule on flag when model_fn supplied; exception->None fallback. **pytest-style test (plain assert)** -- verify: `pytest tests/test_evolution.py::TestExternalizedMerge -q` exit 0 AND `pytest tests/test_evolution.py -q` green -- externalize model
- [x] T10 `tests/test_integration.py::TestIncrementalSync` -- test: second seed appends only new; no duplication
- [x] T10 `leafs/journal.py` + `leafs/integration.py` + `scripts/retrieve.py` -- implement: seed_from_lessons(since=) + last_created_at(); leaFS.sync_from_learnings(); _temporal_context calls sync before render -- verify: `pytest tests/test_integration.py::TestIncrementalSync -q` exit 0 AND `pytest tests/test_integration.py tests/test_journal.py tests/test_retrieval_mode.py -q` green -- store unification

**Acceptance Criteria:**
- Given the Tier-1 suite is green, when all 10 tasks land, then the full suite is green (`pytest -q` ≥ 827 + new tests passed, 3 skipped, 0 failed) AND the CLI smoke (`learn`/`nap-next`/`recall`) runs end-to-end.
- Given a corrupt/truncated JSONL line, when any read path runs, then it is skipped (counted) rather than crashing the hook.
- Given new lessons after the first seed, when `temporal_context` runs, then they appear without duplication and without a manual `reseed`.

## Design Notes

Anchor-verified adaptations to the plan's literal snippets (these are convention-matching, not design changes):

1. **CLI dispatch shape (T4/T5/T6):** `cli.py` uses an `if cmd == "<name>": ...; return` chain (a local `cmd` var), NOT `elif args.command`. Add new `if cmd == "recall":`/`"zoom":`/`"nap":`/`"nap-next":` blocks before the terminal `except Exception`. Use the existing call site `leaFS(args.store, args.log)`, not `leaFS()`, so `--store`/`--log` keep working.
2. **pytest-style test files (T8/T9):** `test_config.py` and `test_evolution.py` are plain pytest classes with bare `assert` and no `unittest` import. Write `TestRetrievalBudgetSplit` and `TestExternalizedMerge` as plain classes using `assert` (not `unittest.TestCase`/`self.assertX`), matching each file's convention. The other three test files (journal/temporal/integration) are `unittest.TestCase` — keep those as the plan writes them.
3. **temporal.py imports (T2):** add `from datetime import datetime, timezone` (the file currently only imports `typing` + `leafs.cover`). `leafs_score` needs both.
4. **`learn` is `**metadata` (T10):** `fs.learn("x","body",created_at="...")` works because `created_at` flows through `**metadata`; no signature edit. The seed uses `.title` + `getattr(lesson.metadata,"created_at","")` / `getattr(lesson.metadata,"tags",[])`.
5. **YAML retrieval block (T8):** there is no existing `retrieval:` block to edit — ADD it as a new top-level key.
6. **`_JournalTestBase` (T1/T3/T5):** exposes `self.tmpdir` + `self.j` (no `self.d`). The plan's appended classes use only `self.j` — correct as-is.

## Verification

**Commands:**
- `python3 -m pytest -q` -- expected: all green, ≥ 827 + new tests passed, 3 skipped, 0 failed (run after every task; required at every commit).
- `python3 -m leafs.cli learn "demo lesson" "body" --tags backend && python3 -m leafs.cli nap-next && python3 -m leafs.cli recall "demo"` -- expected: end-to-end CLI smoke succeeds (final verification).

**Manual checks (if no CLI):** none — every task has a pytest `verify:` gate above.

## Suggested Review Order

> Relative links resolve from this spec's directory (`_bmad/specs/`). Ctrl+click (Cmd+click on macOS) a stop to jump to it.

**Entry point — `leaFS` facade (orchestration hub)**

- The SessionStart hook + CLI enter here; incremental `sync_from_learnings` unifies the hybrid data source (fixes the Tier-1 empty-store caveat).
  [`integration.py:208`](../../leafs/integration.py#L208)

- `recall`/`zoom`/`nap`/`nap_queue` facades seed-then-search over the journal.
  [`integration.py:218`](../../leafs/integration.py#L218)

**Core store — `MemoryJournal`**

- F11 corrupt-line tolerance: `read_all` skips unparseable lines; `skipped_lines` mutated under the lock.
  [`journal.py:121`](../../leafs/journal.py#L121)

- `read(i)` reframed as the i-th *parsed* record — keeps `__len__ == len(read_all())`.
  [`journal.py:103`](../../leafs/journal.py#L103)

- Incremental + idempotent seed: membership dedup on the *normalized* title (review patch B2).
  [`journal.py:200`](../../leafs/journal.py#L200)

- `buildable()` — all unbuilt levels (F10; total-remaining-work visibility; nap uses `pending()`).
  [`journal.py:366`](../../leafs/journal.py#L366)

- `zoom()` — power-of-two-validated descent; size-1 returns the raw memory.
  [`journal.py:384`](../../leafs/journal.py#L384)

- `get_summary()` — decodes `errors="replace"` so a truncated multibyte summary never crashes.
  [`journal.py:265`](../../leafs/journal.py#L265)

**Retrieval & scoring — `temporal`**

- F9: `leafs_score` ports `score_learning` weights; recency is tz-safe (date-only `ts` works).
  [`temporal.py:31`](../../leafs/temporal.py#L31)

- `context()` — snapshot-`T` pagination; clamps `T` to records (never-crash); single `read_all` (O(T)).
  [`temporal.py:97`](../../leafs/temporal.py#L97)

**Tier-2 capabilities — new modules**

- `recall` — on-demand, ranked, capped full-log search.
  [`recall.py:16`](../../leafs/recall.py#L16)

- `nap` — CLI-instructed compression; `apply_nap` guards children-ready (dense-prefix) + rejects empties.
  [`nap.py:25`](../../leafs/nap.py#L25)

**Externalized model & config split**

- `propose_merges(model_fn=…)` actually merges a flagged pair when a model is injected; default stays flag-only (injectable, no hard-coded LLM).
  [`evolution.py:182`](../../scripts/lib/evolution.py#L182)

- Reading budget (`max_lines`) split from per-entry cap (`entry_chars`); no storage cap by design.
  [`config.py:54`](../../scripts/lib/config.py#L54)

**Hook wiring & CLI**

- `retrieve.py` hybrid path syncs before render so new lessons appear without `reseed`.
  [`retrieve.py:58`](../../scripts/retrieve.py#L58)

- `recall`/`zoom`/`nap`/`nap-next` subcommands; inclusive range notation round-trips with `nap-next`.
  [`cli.py:114`](../../leafs/cli.py#L114)

**Docs — findings closed by this plan**

- F9/F10/F11 marked RESOLVED here (§5/6/7), with pointers to the implementing code.
  [`deferred-work.md:57`](../../docs/specs/deferred-work.md#L57)
