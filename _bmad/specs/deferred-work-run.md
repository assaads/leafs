# Deferred Work — leafs deferred-work run (2026-07-30)

Adversarial self-review findings for the `feat/deferred-work-resolved` branch
(T1–T5). **All items resolved** — the T4 escalation via char-shingles on
`feat/deferred-work-resolved`, and the six follow-ups on
`fix/leafs-deferred-review-items`.

## ✅ Resolved — T4 LSH false-negatives (`feat/deferred-work-resolved`, `ed8b5cc`)
Character n-gram shingles (k=5) so the LSH Jaccard tracks the char-level difflib
ratio; digest-once hashing (14.2s→2.35s/1000); regression test (fails 6/6 on the
old word-shingle impl). Includes patches #7 (coefficient cache + digest-once)
and #12 (module-level LSH import).

## ✅ Resolved — six follow-up review items (`fix/leafs-deferred-review-items`)

- **#3** `apply_many` defers JSONL audit entries until AFTER the store flush
  succeeds (new `_log` flag on `apply_lesson`); a failed flush leaves no
  over-stated audit trail. Test: `test_apply_many_no_audit_when_store_flush_fails`. (`9a61157`)
- **#4** Cross-process `flock` now tested: a child PROCESS holds LOCK_EX and the
  parent's `LOCK_EX|LOCK_NB` fails with `BlockingIOError`. Test:
  `test_flock_serializes_across_processes`. (`f37e77d`)
- **#6** Perf is now asserted in normal CI: a non-gated `TestFindDuplicatesPerfSmoke`
  (150 distinct lessons, <2s) runs every CI run; plus a gated denser-fixture test
  (~11k candidate pairs, <5s) that stresses the exact-ratio confirmation step. (`e8aaebd`)
- **#8** `transaction()` deep-snaphots `self._lessons` on entry and restores it
  (skipping the flush) if the block raises — a failed batch leaves memory + disk
  exactly as before. Tests: rollback-on-exception + in-place-mutation rollback. (`a5de9cf`)
- **#10** `candidate_pairs` partitions `[0, num_perm)` into bands via boundaries
  (every component banded); no trailing drop when num_perm isn't divisible by
  bands. Default 128/32 unchanged. (`b96db26`)
- **#11** Lockfile opened append (`"a"`) not truncate (`"w"`) — preserves any
  diagnostics; harmless for flock. (`a5de9cf`)

## Earlier applied during the T1–T5 review
- **#9** `collect_metrics` docstring 9→10 keys (`ac2b98c`).
- **#1/#2/#5/#7/#12** char-shingle proxy + digest-once perf + module import +
  regression test (`ed8b5cc`).
