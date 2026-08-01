# Deferred Work — cover-hybrid Tier 2/3 run (2026-07-30)

Items triaged as `defer` during the step-03b adversarial self-review of
`docs/cover-hybrid-tier2-3` (spec: `spec-cover-hybrid-tier2-3.md`). These are
NOT regressions caused by this change that block it; they are pre-existing
issues amplified by it, or genuine future enhancements. Surfaced again at step-05.

## D1 — snapshot-T / pagination not wired through the facade + hook [low]
`TemporalRetriever.context(active_domains, part, T, page_size)` (Task 7) is
delivered and tested at the retriever layer, but `leaFS.temporal_context()` and
`scripts/retrieve.py._temporal_context()` (the only production SessionStart path)
do not forward `part`/`T`/`page_size`. So pagination is currently reachable only
by direct `TemporalRetriever` callers (the tests). This satisfies Task 7's
stated contract (the method + its tests) but does not yet deliver multi-page
context to the live hook.
**Future:** when multi-page / append-safe context is needed at SessionStart,
forward the params through the facade and teach the hook which page to render.

## D2 — O(N^2) seeding structure is pre-existing (Tier 1) [low]
`MemoryJournal.append()` calls `_count_lines()` to find the next index, and
`_count_lines()` scans the whole log. Seeding N lessons is therefore O(N^2) in
the number of memories. This structure predates this change (Tier 1); the F11
patch (Task 1) additionally made `_count_lines` parse each line (json.loads) to
count only *valid* records (required so `__len__ == len(read_all())`). The added
per-line parse cost is the price of the F11 never-crash invariant.
**Future:** make `append()` O(1) amortized via a cross-process-safe count
(track on-disk length, invalidate under the existing flock) — a separate design
task with cross-process consistency implications, out of scope for this plan.

## D3 — unbounded LOG.jsonl growth (availability) [low]
Storage is unbounded + append-only by design (`config/leafs_config.yaml`).
Combined with the (now-fixed) O(T^2) `context()` this amplified cost on
SessionStart. Patch #2 (context → O(T)) removes the amplification. The
underlying unbounded-append posture + absence of a growth alarm / `skipped_lines`
metric remains a pre-existing posture, not introduced here.
**Future:** add a size/growth alarm and/or a `skipped_lines` metric if runaway
log growth becomes a real operational concern.

## Step-04 review deferred items (2026-07-30)

### D4 — `reset()` not held under `self._lock` [low, pre-existing]
`MemoryJournal.reset()` (Tier 1) unlinks `LOG.jsonl` + `TREE/*` and re-touches
the log without acquiring `self._lock`, so it races in-process with a concurrent
`append()`/`build_summary()` (a concurrent append can write to the unlinked
inode). Pre-existing Tier-1 code, unchanged by this work; the threading.Lock is
in-process only (cross-process safety is via flock, separate).
**Future:** hold `self._lock` across reset()'s unlink+touch.

### D5 — `seed_from_lessons` same-title-same-day distinct-lesson collision [low]
The P1/B2 fix dedups by (normalized-title, created_at). Two genuinely-distinct
lessons sharing the same title AND the same date-granular `created_at` collide
and the second is dropped (the common same-day-different-title and idempotent
cases are handled). A robust fix needs a stable lesson identity plumbed into
`seed_from_lessons` (lesson id), not title+date.
**Future:** dedup by stable lesson id when one is available; fall back to
(title, created_at) otherwise.

### D6 — `propose_merges` int-vs-str id TypeError [low, pre-existing]
`pair = tuple(sorted([a.get("id"), b.get("id")]))` raises `TypeError` if two ids
have incompatible types (int vs str); swallowed by `run_evolution`'s broad
`except`, silently losing that run's merge proposals. Pre-existing flagger
logic (not introduced by T9's `model_fn` addition); mixed id types are unusual.
**Future:** coerce ids to `str` before `sorted`, or `key=str`.

### D7 — `seed_from_lessons(since=)` param is now dead [low]
P1 changed dedup to membership-based, making the `since` high-water parameter
unused (membership is the authority). Retained in the signature for back-compat
with the plan's documented interface; `sync_from_learnings` still computes and
passes it (harmlessly discarded). Documented in the method docstring.
**Future:** either remove `since` (and update the plan interface) or give it a
real role. Low priority — it is documented, not misleading at the code level.

## 2026-08-01 — feedback-loops-from-article (self-review deferrals)

Four issues surfaced by adversarial self-review, classified `defer` (not caused by this change / need data to fix / out of scope for this loop):

- **diff_categories broad-regex false positives** (`scripts/lib/diff_categories.py`): `error-handling`/`resource-leak`/`logic-inversion` patterns key off syntax tokens (`try:`, `with open`, `if not`) so they fire on ordinary NEW (non-fix) code. Because `fix_category` feeds `propose_diff_patterns` (3× recurrence → proposal), this can stamp nearly every Edit and generate noise proposals. Needs taxonomy tuning against real fix data — tightening risks under-classifying genuine fixes.
- **pre_task_gate per-prompt full-scan + dead-code guard** (`scripts/pre_task_gate.py:74`): `detect_tags` always returns ≥ `['patterns']`, never `[]`, so the `if not relevant_tags: return` guard is dead and the hook JSON-parses every tag file on every prompt (10s timeout). Mitigated by the patterns-only early-return patch, but the full-scan for real-tag prompts still grows with the store. Consider a cached index or a prompt-relevance pre-filter.
- **pre_task_gate global+project dedup** (`scripts/pre_task_gate.py:84`): a learning present in both tiers surfaces twice (duplicate bullets). Dedup by `id` before `format_warning`.
- **propose_patterns sibling counts duplicates** (`scripts/lib/evolution.py:341`): the pre-existing `propose_patterns` (failure_type) counts `len(list)` including duplicate appearances, unlike the new `propose_diff_patterns` which correctly requires distinct ids. Extract a shared distinct-count helper.

### 2026-08-01 — feedback-loops-from-article (step-04 review deferrals)

- **classify_signal crashes on non-string input** (`scripts/lib/rewards.py:101`): `classify_signal(123)` raises TypeError (the `if not text` guard passes truthy ints, then `p.search(int)` fails). Defensive gap only — all current callers pass str (user-message text). Add `isinstance(text, str)` guard if a non-str caller appears.
- **format_warning KeyError on partial dicts** (`scripts/lib/pre_task_gate.py:100`): indexes `item['rule']`/`item['reason']` directly. Only reachable via score_risk output (always sets both); use `.get(..., '')` if a future caller passes partial dicts.

---

# Deferred Work — consolidation-reliability run (2026-08-01)

Items triaged as `defer` during the step-03b same-model adversarial self-review of
`spec-consolidation-reliability.md`. Pre-existing issues amplified by this change,
or genuine future enhancements. Surfaced again at step-05.

## CR-D1 — JSON-format pending dup-key bypass [low]
`load_pending` skips `check_pending_invariant` for any file starting with `{`
(the guard is YAML-block-format-only). A JSON-format `pending.yaml` with duplicate
top-level `learnings` keys would undergo the same last-key-wins silent data loss
the guard prevents for YAML. Accepted as a residual risk: JSON pending is a legacy
format, JSON dup-keys are not a practical corruption vector, and the implementer
logged it as an explicit design decision. Future: extend `check_pending_invariant`
to detect JSON dup-keys (PyYAML duplicate-key detection or a JSON-aware scanner).

## CR-D2 — `_generate_summary` O(N*k) per-append in consolidate_pending [low]
For each pending learning, the loop calls `save_tag_file` + `_generate_summary`
(iterates all learnings in the tag) on every append/reinforce. Draining N entries
into one tag is O(N*k) where k is the growing tag size. Pre-existing perf shape
(not introduced by this change); queue sizes are small in practice. Future: batch
the drain (compute the final tag list once, save+summarize once per tag).

## CR-D3 — count-reconciliation cannot catch disk-level write-loss [low]
Issue 3's count reconciliation is now reinforcement-aware placement counting
(`placed_count` incremented in-memory before `save_tag_file` persists). If
`save_tag_file` silently truncates/drops the write without raising, `placed_count`
was already incremented, so `_reconcile_drain` sees placed==removed and does NOT
detect the write-loss. The BACKUP half of Issue 3 is fully functional (the primary
data-loss guard); this residual gap affects only the count-reconciliation-for-
write-loss sub-goal. Forced tradeoff: the prior tag-file-count-delta approach
false-positive-wedged the queue on every reinforcement (the F1 bug). The test
proves the restore machinery via a forced monkeypatch. (Acceptance auditor AA-2,
classified defer not intent_gap — reverting would re-introduce the wedge.)

## CR-D4 — reconcile-mismatch recovery is non-atomic across tag files [low]
On a reconcile mismatch, pending.yaml is restored from backup but tag files
already mutated (appended/reinforced before the mismatch) are NOT rolled back
(F2 documented this). Practical consequence: the next run re-places entries that
are still in tag files → duplicate append or double-reinforcement (confidence
inflates 0.05/retry). Mitigation: a genuine mismatch is now rare (requires
save_tag_file to raise mid-loop, which routes the entry to `remaining` and keeps
counts consistent). Full tag-file rollback was deemed out of scope. (edge-case
hunter EC-M3 / blind hunter BH-4.)

## CR-D5 — JSON-format pending duplicate-key bypass [low]  (re-flagged CR-D1)
Edge-case hunter empirically confirmed: `load_pending` on a JSON pending with
duplicate top-level `learnings` keys silently returns only the last block
(last-key-wins), bypassing the YAML-only structural guard. Same decision as
CR-D1: legacy format, not a practical corruption vector. Future: extend
`check_pending_invariant` to detect JSON dup-keys.

## CR-D6 — count_top_headers false-positive on block-scalar `learnings:` [low]
A pending entry with a `why: |` block scalar whose body contains an un-indented
`learnings:` line inflates the header count and false-raises PendingCorruptError.
Pre-existing in `scripts/lib/safe_pending.py` (not this change's code); rare
legal YAML. (edge-case hunter EC-L1.)
