# Deferred Work — LeaFS

Items surfaced by review but intentionally not addressed in the change that
found them. Pre-existing or acceptable-by-design; collected for later focused
attention. Append-only.

## From spec-sia-lifecycle-phase2.md (SIA lifecycle phase 2 review)

- **Constant duplication across modules** (`LESSON_CLASS_VALUES`, `STATUS_VALUES`,
  `_NON_TAG_FILES` copied in `storage.py`, `lifecycle.py`, `feedback.py`).
  *Why deferred:* intentional. `lifecycle.py`'s docstring states constants are
  duplicated "to keep this module importable standalone for classify / pure
  helpers." Dedup would trade that standalone-import property for tidiness.
  Revisit only if the values actually drift.

- **`_generate_group_id` uses uuid4 truncated to 8 hex (32 bits).**
  *Why deferred:* ~1-in-4-billion collision space; no security boundary; LeaFS is
  local single-user tooling. Acceptable for the threat model.

- **`_drain_stdin` uses `select.select` (Unix-only).**
  *Why deferred:* matches the existing `consolidate.py` pattern; LeaFS targets
  Unix-like CLI environments. Document the platform assumption if Windows support
  is ever needed.
