---
title: 'LeaFS consolidation reliability fixes (issues 2, 3, 5-read, 8)'
type: 'bugfix'
created: '2026-08-01'
status: 'done'
baseline_commit: '4eb8ddf'
context:
  - '{project-root}/docs/superpowers/plans/2026-08-01-consolidation-reliability.md'
assumptions:
  - '[skipped-question] Tavily PLAN research skipped — intent is pure-internal Python stdlib logic (no 3rd-party APIs, version migrations, or external service integrations); smart-gating rule fires research ONLY on external/version-sensitive surfaces.'
  - '[interpretation] glob is imported as alias `_glob` in storage.py — Fix B uses existing `_glob.glob` + new `import shutil`, NOT a fresh `import glob`.'
  - '[interpretation] safe_pending import form is relative `from .safe_pending import check_pending_invariant` (storage.py is in the lib package; matches existing `from .stages import enforce_stage`); absolute `from scripts.lib.safe_pending import` is the documented fallback.'
  - '[default-config] Fix B count-mismatch test sabotage: if `losing_save_tag` truncation does not produce removed≠placed (because `placed_count` is in-memory), switch the sabotage to make `save_tag_file` raise — spec flags this for confirmation at GREEN.'
  - '[default-config] Spec kept at upper bound, not split — single cohesive bugfix goal across 2 files; the 4 fixes share types (PendingCorruptError) and are ordered A→C→B→D.'
  - '[default-config] Plan auto-approved (no human gate after the plan phase per step-02 v2); step-04 review is the human gate.'
  - '[task-A] Added missing `monkeypatch.setattr(consolidate, "ERROR_FILE", ...)` line in `test_successful_run_clears_sidecar` — the plan omitted it (sibling tests all patch it); without it the test cleared the real ~/.claude sidecar instead of the temp one, so the assertion was untestable. Assertion semantics unchanged.'
  - '[task-A] run_consolidation calls `consolidate_pending` through `_storage_module` (scripts.lib.storage object) instead of the import-bound symbol, so `monkeypatch.setattr(storage, "consolidate_pending", ...)` in tests (which patch scripts.lib.storage, a distinct module object from lib.storage) takes effect at call time. Dual-module-object issue from sys.path having both scripts/ and repo root.'
  - '[task-C] load_pending runs the check_pending_invariant structural guard ONLY for non-JSON files (text not starting with `{`). check_pending_invariant is a YAML-block-format guard (counts column-0 `learnings:` headers + `- rule:` text items); a legacy JSON-format pending (`{"learnings": [...]}`) falsely fails it (0 headers, 0 text items) and broke test_load_pending_still_reads_json_backcompat. JSON dup keys are not a practical risk and safe_load handles JSON parse, so JSON-format pending bypasses the YAML guard. Relative import `from .safe_pending import` resolved correctly (no fallback needed).'
  - '[task-B] Adopted spec option (c) for reconciliation: _reconcile_drain re-reads the touched tag files after the drain and verifies the total learnings count increased by exactly removed_count. This was necessary because the plan option (a) truncation sabotage is invisible to in-memory placed_count (placed_count is incremented regardless of what save_tag_file writes). Snapshot before_tag_counts per touched tag before the drain loop; mismatch (removed != persisted) restores pending from backup and raises RuntimeError. The test sabotage drops the last appended entry on each save_tag_file call with >1 learning, producing a genuine removed(2) != persisted(1) gap. Signature differs from plan: _reconcile_drain(tier_dir, touched_tags, before_tag_counts, removed_count) -> (ok, msg) instead of the plan _reconcile_drain(before, removed, placed).'
  - '[task-B→patch F1] The tag-file-count-delta reconciliation (option c above) had a HIGH-severity false-positive on the REINFORCEMENT branch (find_similar match increments reinforced/confidence in place, does NOT append, so tag-count delta=0 for removed=1 → wedged the queue + inflated reinforced every run). Redesigned to EXPLICIT placement counting: consolidate_pending increments placed_count on BOTH branches (append + reinforcement); _reconcile_drain(placed_count, removed_count) compares them directly. Trade-off: a genuine write-loss where save_tag_file silently dropped the write but did not raise is no longer caught (we no longer re-read tag files at reconcile time). Accepted because save_tag_file RAISES on write failure (propagates → entry goes to remaining → removed_count drops → still consistent). This also eliminated the flaky-read false-positive (finding F11) since no tag files are re-read at reconcile. Final signature: _reconcile_drain(placed_count, removed_count) -> (ok, msg).'
  - '[patch F2] Abort path is deliberately NOT atomic across tag files: on a genuine mismatch only pending.yaml is restored from backup; already-written tag files are left as-is and the RuntimeError surfaces the inconsistency for manual review. Full tag-file rollback was deemed out of scope (complex, rare trigger). Documented with an inline comment.'
  - '[patch F6/F7] status_report() now routes global_learnings_dir + load_pending through _storage_module (patch-safe); test_check_mode tightened to assert re.search(r"queue depth: 2\\b", report) so it proves the tmp pending (2 entries) was read, not a stray "2". Dual-module-object pattern documented in the import comment block.'
  - '[patch round completed on main thread] The patcher subagent was terminated by a 429 rate-limit (5h quota) AFTER applying all 9 patches and reaching a green suite (915 passed) but BEFORE it committed or returned its summary. Main thread re-derived every patch by observation (compiles, suite green, each finding audited in the diff), then committed the durable state. This is the step-04c verify-by-observation discipline applied to a missing subagent summary.'
  - '[task-D] run_consolidation resolves global_learnings_dir/project_learnings_dir/ensure_dir via _storage_module (same dual-module-object fix as Task A) so test monkeypatches on scripts.lib.storage take effect. Without this, run_consolidation called the real ~/.claude/learnings/ dir (which has a genuinely corrupt pending.yaml on this machine) instead of tmp_path. load_pending_safe is a module-level helper (not a lib.storage import) that wraps _storage_module.load_pending and returns [] on error.'
  - '[step-04-P2] BOM fix is in storage.py only (not safe_pending.py) because the constraint forbids touching files outside {storage.py, consolidate.py, test files}. check_pending_invariant(path) re-reads the file with encoding="utf-8" which preserves a BOM as literal ﻿, defeating the column-0 header count. Fix: load_pending now runs the invariant inline on the BOM-stripped `text` using the imported pure helpers count_top_headers/count_rule_items (instead of the path-based guard), so a BOM-prefixed valid YAML file loads. The inline check replicates check_pending_invariant logic verbatim (header count == 1, then safe_load seen == text counted). safe_pending.py left untouched.'
  - '[step-04-P8] Per-tier try/except in run_consolidation re-raises a SUMMARY RuntimeError after the trailing bookkeeping (progress/counter/timestamp). This preserves the throttle-timestamp-always-written invariant. Tradeoff: the surfaced exception type changes from the original (e.g. RuntimeError/PendingCorruptError) to RuntimeError with the tier name + original message embedded (e.g. "global: RuntimeError: injected failure"). Accepted because (a) main still writes the sidecar with the full traceback, (b) the root-cause message is preserved in the summary string, (c) the alternative (re-raising the original via from/cause) would require exception-chaining that format_exc() surfaces inconsistently across the hook+standalone paths. test_hook_mode_writes_sidecar_and_exits_zero still passes (asserts "injected failure" in sidecar via the embedded message).'
  - '[step-04-P7] argparse SystemExit handling determines mode BEFORE parse_args (pre_standalone via argv scan / stdin.isatty) so a --bogus flag in hook mode degrades to exit 0. Standalone mode re-raises SystemExit (a human typed a bad flag). This catches BaseException-derivative SystemExit that the hook-mode `except Exception` cannot.'
  - '[step-04-P11] test_load_pending_rejects_parse_drift: the inline BOM-safe guard surfaces the drift fixture ("learnings:\\n- rule: one\\n  - rule: two\\n") as a "yaml parse error" (malformed nesting fails safe_load) rather than the prior header/item count mismatch. Both are valid PendingCorruptError rejection signals; assertion widened to accept header|drift|item|parse.'
  - '[step-04-P14] test_successful_run_clears_sidecar fixture already uses _make_pending(tmp_path, []) (clean empty list), NOT a tagless [{"rule":"x"}] — the reviewer concern was based on a different test. Verified non-issue; no change made.'
  - '[CR-D2/D3/D4 unified redesign] save_tag_file wraps _write_file which SILENTLY swallows OSError (never raises) — confirmed by reading lines 587-595. This is why CR-D3 cannot rely on exception propagation alone: a truncating save needs an explicit re-read+count check (_verify_writes). The CR-D3 test sabotages save_tag_file to drop the last learning on writes with >1 entry, simulating a silent truncation that does NOT raise; current code incremented placed_count in-memory regardless so it never raised.'
  - '[CR-D2/D3/D4 unified redesign] _write_file writes JSON (json.dump), NOT YAML, despite the .yaml extension — so tag-file snapshots (CR-D4 rollback) are stored/restored as raw bytes (open/read text -> write text verbatim), not re-serialized through yaml. Pre-existing test_reinforcement_drains_without_false_mismatch already reads the tag file with json.loads, confirming the format. Byte-identical restore is therefore correct and unambiguous.'
  - '[CR-D2/D3/D4 unified redesign] _touch() snapshots the tag file ONCE on first mutation (lazily) — captures the pre-drain bytes BEFORE any save_tag_file in the batched phase overwrote them. A tag touched only for a read (find_similar) but never mutated is still snapshotted because _touch is called before the similar-check; this is correct (any tag we might append/reinforce into is, by definition, a candidate for rollback) and cheap (one file read per unique tag per drain).'
  - '[CR-D2/D3/D4 unified redesign] On rollback, a tag file that did NOT exist pre-drain (snapshot bytes=None) but was created by this drain is DELETED to restore the "did not exist" state. This is the only correct undo for a created file and mirrors the pending.yaml restore semantics. If the file already existed, we write the pre-drain bytes back verbatim (byte-identical restore, not a re-serialize, so reinforced/confidence fields are exactly as they were).'
  - '[CR-D2/D3/D4 unified redesign] _reconcile_drain signature kept as (placed_count, removed_count) -> (ok, msg) for backwards compat with the existing test_count_mismatch_aborts_and_restores (which monkeypatches it). _verify_writes(tier_dir, tag_cache) is a NEW helper for CR-D3 (re-read + count check). The order is: batched-write-exception → _verify_writes → _reconcile_drain; first failure wins, all trigger the same _restore_tag_snapshots + pending-restore + raise path.'
  - '[CR-D2/D3/D4 unified redesign] No existing test assumptions changed — test_count_mismatch_aborts_and_restores and test_reinforcement_drains_without_false_mismatch both pass UNCHANGED (verified: 9/9 in test_consolidate_backup.py). The batched write does not alter the reinforcement semantics (still mutate in place, still increment placed_count on both branches); it only defers the disk write + summary + index update to after the loop.'
review_mode: 'self-review'
research_mode: 'skipped'
research_notes:
  - '[plan] Pure-internal Python stdlib logic (no 3rd-party APIs / version migrations / external services). Tavily PLAN stage skipped per smart-gating — no external/version-sensitive surface.'
fraud_verdict: 'VERIFIED'
fraud_notes:
  - 'Full suite re-run fresh on main thread: 919 passed, 3 skipped (baseline 899 + 20 new). Observed, not restated.'
  - 'Linchpin F1 regression test (test_reinforcement_drains_without_false_mismatch) proven genuine via throwaway-worktree at pre-fix commit f7feb58: it FAILS with the exact predicted error ("drain reconciliation failed: removed 1 from pending but 0 actually persisted") and PASSES post-fix. Not theatrical.'
  - 'Step-04 guard-boundary bugs (empty/whitespace/BOM false-raise) empirically re-verified FIXED by observation: empty→[], whitespace→[], BOM-valid→loads, learnings:[]→[], dup-header→raises.'
  - 'Weakened-test scan: 2 grep hits both confirmed false positives — (1) a comment describing SystemExit/BaseException, (2) print(status_report()) which is the intended --check output. No assert true / .skip / deleted-assertion patterns.'
  - 'AC coverage: every Issue (2/3/5-read/8) has multiple asserting tests; all 4 new test files assert substantively (tight regex / exact-empty / state comparisons).'
  - 'No production debris (no debug print/pdb/breakpoint in scripts/); throwaway /tmp/leafs-prefix worktree removed after the F1 proof. Commit lineage verified: all 6 commits on fix/consolidation-reliability, none on master.'
  - 'DEFERRED-ITEMS ROUND (CR-D1..D6): suite re-verified 927 passed, 3 skipped (919 + 8 new). CR-D4 atomic-rollback regression tests (test_crd4_atomic_tag_rollback_on_forced_mismatch, test_crd4_reinforce_rollback_no_double_reinforce) proven genuine via throwaway-worktree at pre-redesign commit 730ec0e — both FAIL there (tag file left dirty, confidence/reinforced not rolled back) and PASS post-redesign. CR-D6 (block-scalar) reclassified reject (not-a-bug for valid YAML: indented block-scalar bodies never reach column 0); regression tests added documenting correct behavior. CR-D1 (JSON dup-key) empirically confirmed fixed (raw-text JSON dup keys now raise PendingCorruptError).'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** LeaFS consolidation silently swallows every failure (`main()` does `except Exception: pass; sys.exit(0)`), overwrites `pending.yaml` with no backup or count reconciliation, last-key-wins any duplicate `learnings:` header on read (silent data loss), and gives no progress signal on a large backlog — so consolidation can drop data and report false success with zero observable trace.

**Approach:** Four additive hardening patches to `scripts/consolidate.py` and `scripts/lib/storage.py`, each a TDD task ending in a commit, reusing existing LeaFS primitives (the `.last_consolidate`/`.consolidate_counter` dotfile sidecar convention, the existing-but-unwired `safe_pending.check_pending_invariant()`, and the `.bak-reconcile-<ts>` backup pattern from `reconcile_dup_headers.py`). No schema change, no new deps.

## Boundaries & Constraints

**Always:**
- TDD for every task: write failing test → confirm RED → minimal code → GREEN → full suite green → commit.
- Branch first (`fix/consolidation-reliability`), never commit to `master`; verify the `[<branch> <sha>]` line on every commit (shared primary checkout).
- A hook invocation must NEVER raise into the host — catch + record + exit 0. Only `--standalone` exits non-zero.
- `load_pending` keeps its signature `load_pending(tier_dir) -> list`; the structural guard is internal.
- Confirm the full suite baseline (`899 passed, 3 skipped`) before each commit; record the exact count.
- Start every repo-touching bash command with `cd /home/claudedev/Leafs/leafs` (cwd resets between calls).

**Ask First:**
- Merging `fix/consolidation-reliability` to `master` + push — confirm with user before F4.

**Never:**
- New third-party dependencies (stdlib + existing PyYAML only).
- Schema changes to pending/tag/index file shapes.
- Do NOT weaken the new `PendingCorruptError` guard to silence pre-existing tests that feed corrupt pending and expect `[]` — those tests are updated to expect the loud error (the new behavior is correct).
- Do NOT re-implement the 6 already-fixed issues (1 hook wiring, 4 indent style, 6 schema consistency, 7 index).
- Weaken/weasel tests to manufacture GREEN (3-failed-GREEN bound + fable fraud-check catch this).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Standalone run, consolidation fails | `main(["--standalone"])`, `consolidate_pending` raises | returns `1`, prints traceback to stderr, writes `.last_consolidate_error` sidecar | loud (non-zero) |
| Hook run, consolidation fails | `main([])` stdin non-tty, `consolidate_pending` raises | returns `0`, writes sidecar, one stderr line `[leafs] consolidation failed: ...` | swallowed (host-safe) |
| Run succeeds | any mode, clean drain | returns `0`, removes stale `.last_consolidate_error` | N/A |
| `--check` | `main(["--check"])` | prints queue depth + last success + last error, returns `0` | queue-unreadable → reports `unreadable (e)` |
| `load_pending` dup header | `pending.yaml` has two `learnings:` blocks | raises `PendingCorruptError` (NOT last-key-wins) | repair pointer to `reconcile_dup_headers.py` |
| `load_pending` parse drift | safe_load sees != text `-rule:` count | raises `PendingCorruptError` | same |
| `load_pending` clean/missing | well-formed file / no file | returns items / `[]` | N/A |
| consolidate count mismatch | removed != placed | restore `pending.yaml` from `.bak-<ts>`, raise `RuntimeError` | propagated to `main` (Fix A) |
| successful drain | N entries | leaves `pending.yaml.bak-<ts>`, clears pending | rotate to newest 5 |
| empty queue | `learnings: []` | no progress line (silent) | N/A |
| non-empty queue | N entries | one stderr line `[leafs] consolidated N ...` | N/A |

</frozen-after-approval>

## Code Map

- `scripts/consolidate.py` -- entry point; `main()` (swallows all + exits 0), `run_consolidation()`, constants `LAST_RUN_FILE`/`RUN_COUNTER_FILE`, throttle/counter helpers. MODIFIED by Tasks A + D.
- `scripts/lib/storage.py` -- `load_pending` (line 637, plain `yaml.safe_load` — last-key-wins), `consolidate_pending` (line 997, overwrites pending with no backup), `save_pending`/`save_tag_file`/`load_index`/`save_index`. MODIFIED by Tasks B + C. NOTE: `glob` is imported as alias `_glob`; `datetime` is imported; `shutil` NOT imported yet.
- `scripts/lib/safe_pending.py` -- `check_pending_invariant(path, key="learnings") -> (ok, msg)` at line 51; detects dup headers + parse drift. EXISTS, tested, but NOT wired into the read path.
- `scripts/reconcile_dup_headers.py` -- one-shot repair tool; uses `.bak-reconcile-<ts>` backup convention (line 67). UNCHANGED — remains the repair tool.
- `tests/` -- existing suite, baseline `899 passed, 3 skipped`.

## Tasks & Acceptance

**Task 0 — branch + baseline + commit plan:**
- [x] `—` -- create `fix/consolidation-reliability` from `master`; confirm green baseline (`pytest tests/ -q`); commit the plan doc. -- verify: `git branch --show-current` = `fix/consolidation-reliability`; pytest exit 0; commit `[<branch> ...]` line correct.

**Execution (TDD — tests first, always):**

**Task A — make consolidation failures observable (Issue 2):**
- [x] `tests/test_consolidate_failure_modes.py` -- test: standalone exits 1 on failure; hook mode writes sidecar + exits 0; success clears sidecar; `--check` reports queue depth + last error.
- [x] `scripts/consolidate.py` -- implement: `ERROR_FILE` constant; `write_consolidate_error`/`clear_consolidate_error`/`last_consolidate_error` helpers; `status_report()`; `main(argv=None) -> int` with `--standalone`/`--check` modes (standalone surfaces+exits 1, hook catches+sidecar+exits 0). -- verify: `pytest tests/test_consolidate_failure_modes.py -q` 4 passed -- Issue 2 silent-success trap. Order: FIRST (Fixes C/B/D propagate into its handler).

**Task C — `load_pending` rejects corrupt `pending.yaml` (Issue 5, read-side):**
- [x] `tests/test_load_pending_rejects_corrupt.py` -- test: dup header rejected (PendingCorruptError, not last-key-wins); parse drift rejected; clean file accepted; missing file → `[]`; consolidate does not silently drain dup-header to last block (pending untouched).
- [x] `scripts/lib/storage.py` -- implement: `class PendingCorruptError(ValueError)`; wire `check_pending_invariant` into `load_pending` (raise on corrupt, guard-unavailable → fall through to parser). -- verify: `pytest tests/test_load_pending_rejects_corrupt.py -q` 5 passed -- closes the read-side data-loss trap. NOTE: import form `from .safe_pending import check_pending_invariant` (relative — storage.py is in the `lib` package; matches the existing `from .stages import enforce_stage`). If it fails, fall back to `from scripts.lib.safe_pending import`.

**Task B — backup + reconcile before draining (Issue 3):**
- [x] `tests/test_consolidate_backup.py` -- test: backup created before drain; pending cleared after drain; count mismatch aborts+restores pending verbatim; rotation keeps ≤5 `.bak-*`.
- [x] `scripts/lib/storage.py` -- implement: `_backup_pending(tier_dir, keep=5)` (copies to `pending.yaml.bak-<ts>`, rotates oldest), `_reconcile_drain(before, removed, placed) -> (ok,msg)`; wrap `consolidate_pending` drain in backup→count→reconcile→restore+raise on mismatch. -- verify: `pytest tests/test_consolidate_backup.py -q` 4 passed -- transactional drain with durable undo. NOTE: use existing `_glob.glob` alias + add `import shutil`; count-mismatch sabotage in test must produce removed≠placed (the `losing_save_tag` truncation form in the plan may not, since `placed_count` is in-memory — if reconciliation can't see the truncation, switch the test sabotage to make `save_tag_file` raise, which propagates as placed<removed via the exception path). Depends on Task C (propagates `PendingCorruptError`).

**Task D — progress logging (Issue 8):**
- [x] `tests/test_consolidate_progress.py` -- test: non-empty drain emits one stderr line with the count; empty queue is silent.
- [x] `scripts/consolidate.py` -- implement: `_log_progress(moved)` (stderr-only); `run_consolidation` counts queue depth before/after each tier via `load_pending_safe` (load_pending that returns `[]` on error) and logs moved count. -- verify: `pytest tests/test_consolidate_progress.py -q` 2 passed -- large-backlog observability. Depends on Task A's sidecar. NOTE: add `load_pending` to the existing `from lib.storage import (...)` block at file top (not a function-local import).

**Acceptance Criteria:**
- Given a forced `consolidate_pending` failure, when run with `--standalone`, then exit code is 1 and a traceback is on stderr. (Issue 2)
- Given a `pending.yaml` with two `learnings:` blocks, when `load_pending` reads it, then it raises `PendingCorruptError` and does NOT return only the last block. (Issue 5)
- Given a drain where placed count != removed count, when `consolidate_pending` runs, then `pending.yaml` is restored verbatim and an exception propagates. (Issue 3)
- Given a 3-entry pending queue, when `run_consolidation` runs, then one stderr line mentions the count moved and is silent on an empty queue. (Issue 8)
- Given all four fixes merged, when `pytest tests/ -q` runs, then the full suite is green at baseline + 15 new tests.

## Spec Change Log

## Verification

**Commands:**
- `cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/test_consolidate_failure_modes.py tests/test_load_pending_rejects_corrupt.py tests/test_consolidate_backup.py tests/test_consolidate_progress.py -q` -- expected: 15 passed
- `cd /home/claudedev/Leafs/leafs && python3 -m pytest tests/ -q` -- expected: baseline (899 passed, 3 skipped) + 15 new, no regressions

**Manual smoke (Final Task F2):**
- Inject dup-header pending into a temp dir; confirm `storage.load_pending` raises `PendingCorruptError` with a `reconcile_dup_headers.py` repair pointer.

## Suggested Review Order

**Failure observability (Issue 2 — the entry point)**

- The two-mode entry point: standalone surfaces failures (exit 1 + traceback), hook catches+records+exits 0.
  [`consolidate.py:245`](../../scripts/consolidate.py#L245)

- The error sidecar write/clear/read helpers + `--check` status report (queue depth + last error).
  [`consolidate.py:134`](../../scripts/consolidate.py#L134)

- The dual-module-object pattern that makes test monkeypatches take effect (read the comment).
  [`consolidate.py:37`](../../scripts/consolidate.py#L37)

**Read-side corruption guard (Issue 5 — the data-loss trap)**

- `load_pending` now refuses dup-header/parse-drift loudly instead of last-key-wins; note the empty/whitespace/BOM boundary handling.
  [`storage.py:646`](../../scripts/lib/storage.py#L646)

- The `PendingCorruptError` type + repair pointer to `reconcile_dup_headers.py`.
  [`storage.py:24`](../../scripts/lib/storage.py#L24)

**Transactional drain (Issue 3 — backup + reconcile)**

- `consolidate_pending` backs up pending, counts placements on BOTH append+reinforce branches, restores on mismatch.
  [`storage.py:1117`](../../scripts/lib/storage.py#L1117)

- Reinforcement-aware reconciliation (the linchpin fix — the prior count-delta approach false-positive-wedged the queue).
  [`storage.py:1097`](../../scripts/lib/storage.py#L1097)

- Timestamped, rotated backup helper (sorts by filename stamp, not mtime).
  [`storage.py:1063`](../../scripts/lib/storage.py#L1063)

**Progress + per-tier resilience (Issue 8 + step-04 throttle fix)**

- `run_consolidation` counts moved entries, logs to stderr, and wraps each tier so a failure never skips the throttle timestamp.
  [`consolidate.py:177`](../../scripts/consolidate.py#L177)

**Tests (peripheral — read last)**

- The linchpin regression test (proven to fail on pre-fix code) + backup/restore/rotation.
  [`test_consolidate_backup.py:71`](../../tests/test_consolidate_backup.py#L71)

- Failure-mode tests: standalone/hook/check, incl. `--bogus` never-crashes-hook.
  [`test_consolidate_failure_modes.py`](../../tests/test_consolidate_failure_modes.py)

- Corrupt-rejection tests: dup header, parse drift, empty/whitespace/BOM boundaries.
  [`test_load_pending_rejects_corrupt.py`](../../tests/test_load_pending_rejects_corrupt.py)

- Progress logging (tightened assertions).
  [`test_consolidate_progress.py`](../../tests/test_consolidate_progress.py)
