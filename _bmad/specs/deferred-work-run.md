# Deferred Work — leafs deferred-work run (2026-07-30)

Open items surfaced by the consolidated adversarial self-review of the
`feat/deferred-work-resolved` branch (T1–T5). None block the branch from
merging except the **T4 escalation**, which needs a product decision.

## 🛑 Escalation (needs human decision) — T4 LSH false-negatives

`reviewer.find_duplicates` now uses word-shingle MinHash+LSH as a *proxy* for
the authoritative `difflib` char-ratio metric. The proxy is loose: a pair with
difflib ratio **0.84** (a real duplicate, ≥0.7) can have word-shingle Jaccard
**0.20**, giving only ~5% LSH recall — i.e. silently dropped ~95% of the time.
The old all-pairs scan reliably found these. The plan accepted this
probabilistically (assumption `[t4-probabilistic]`), but the loss is larger
than assumed for short lessons with word substitutions (e.g. "always **check**
the config file" vs "always **verify** the config file"). No test exercises
this false-negative window (review finding #5).

**Options:** (a) accept as-is (documented probabilistic loss); (b) revert T4 to
exact all-pairs (keep correctness, `<5s/1000` becomes aspirational per spec);
(c) switch the proxy to **character**-shingles (Jaccard tracks difflib closely)
and re-tune. If (a)/(c), also apply held patches #7 (cache hash fns) and #12
(module-level LSH import).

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
- **#6** Perf test is gated (`LEAFS_RUN_PERF_TESTS`) and the fixture is sparse
  (by design, `[t4-perf-fixture]`), so `<5s/1000` is not asserted in normal CI.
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
