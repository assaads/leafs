# Deferred Work — leafs deferred-work run (2026-07-30)

Open items surfaced by the consolidated adversarial self-review of the
`feat/deferred-work-resolved` branch (T1–T5). **The T4 escalation is RESOLVED
(option 1 applied).** Remaining items are accepted limitations.

## ✅ Resolved — T4 LSH false-negatives (user chose option 1, commit `ed8b5cc`)

Switched `_shingles` to **character** n-grams (k=5) so the LSH Jaccard tracks
the char-level `difflib` ratio. The word-substitution pair (ratio 0.84,
word-Jaccard 0.25 → ~5% recall) now has char-Jaccard 0.51 and is found
reliably. A regression test proves it (fails 6/6 on the old word-shingle impl,
passes 6/6 on char-shingles). Perf held: digest each shingle ONCE and reuse
across all `num_perm` functions (was 128× redundant sha256) → 14.2s→2.35s for
1000 lessons. Includes held patches #7 (coefficient cache + digest-once) and
#12 (module-level LSH import).

## Deferred (accepted limitations; revisit later)

- **#3** `apply_many` writes JSONL audit entries *before* the batched
  `LESSONS.md` flush — reverses tracker.py's "metadata-first, audit-after"
  ordering. Only matters if `_flush_to_disk` fails mid-batch (rare); the audit
  log can briefly over-state the store. Fix = buffer audit entries until after
  the flush (non-trivial).
- **#4** The `fcntl.flock` cross-process serialization is **untested**: the
  concurrency test uses threads in one process, and `flock` is per-process, so
  it exercises zero serialization (passes on `os.replace` atomicity alone).
  Atomicity IS covered; true cross-process locking needs a subprocess test.
- **#6** Perf test is gated (`LEAFS_RUN_PERF_TESTS`), so `<5s/1000` is not
  asserted in normal CI. The fixture uses distinct per-lesson content (sparse
  candidates) — realistic for a mostly-distinct lesson store; a corpus with
  heavy structural similarity would generate more candidates.
- **#8** `transaction()` has no rollback on mid-batch exception: a failing op
  mid-`apply_many` still flushes the partial state of prior ops. Plan did not
  specify rollback.
- **#10** `candidate_pairs` uses `rows = num_perm // bands`; if they don't
  divide evenly, trailing signature components are dropped from all bands
  (latent — defaults 128/32 divide evenly).
- **#11** Lockfile opened mode `"w"` (truncate) — unconventional but harmless
  for `flock` (lock is on the open file description, not contents).

## Applied during review
- **#9** `collect_metrics` docstring "9-key" → 10-key (commit `ac2b98c`).
- **#1/#2/#5/#7/#12** char-shingle proxy + digest-once perf + module import +
  regression test (commit `ed8b5cc`).
