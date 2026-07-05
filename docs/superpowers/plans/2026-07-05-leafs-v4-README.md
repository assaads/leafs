# LeaFS v4 — Next-Generation Self-Learning Upgrade: Plan Index

Seven phased implementation plans upgrading LeaFS (currently v3) toward the
agentic self-evolution architecture. Each plan is independently executable and
testable; each produces working software on its own.

## Build order (respect dependencies)

| # | Plan | Spec upgrade | Depends on |
|---|------|--------------|------------|
| 01 | [Trajectory Protocol (foundation)](./2026-07-05-leafs-v4-01-trajectory-protocol.md) | #1 | — |
| 02 | [Implicit Reward Signals](./2026-07-05-leafs-v4-02-implicit-rewards.md) | #2 | 01 (`session_meta`, `human_correction`) |
| 03 | [Data Governance Layer](./2026-07-05-leafs-v4-03-governance.md) | #4 | 01 (v4 fields for redaction) |
| 04 | [Evolution Control Plane](./2026-07-05-leafs-v4-04-evolution-control-plane.md) | #3 | 01 (`failure_type`), 02 (`reward_window`/`dynamic_accuracy`), 03 (`quality_score`) |
| 05 | [Step-Level Failure Attribution](./2026-07-05-leafs-v4-05-step-attribution.md) | #5 | 01 (`failure_type` for fallback mapping) |
| 06 | [Cross-Session Analytics](./2026-07-05-leafs-v4-06-cross-session-analytics.md) | #6 | 01 (`failure_type`), 05 (`failure_step_category`) |
| 07 | [Staged Propagation](./2026-07-05-leafs-v4-07-staged-propagation.md) | #7 | 01 (schema), 02 (rewards → validations), 04 (`_proposals.yaml`/`_decisions.yaml`) |

Build in numeric order. 01 is the foundation — everything reads its fields.

## Shared design decisions (apply across all plans)

1. **No GPU / no network / stdlib only.** "Semantic similarity" is always lexical (Jaccard + token overlap), reusing `storage._jaccard_similarity` / `find_similar`. No embeddings.
2. **Additive schema bumps.** New fields are nullable defaults via `normalize_learning` / `extend_schema_with_defaults`. Old code is unaffected; migration is best-effort and idempotent.
3. **Trajectory protocol (#1) is the foundation.** `failure_type`, `human_correction`, `session_meta`, `task_description`, etc. are read by Plans 04, 05, 06.
4. **`failure_type` ≠ `failure_step_category`.** WHAT was wrong (Plan 01) vs WHERE in the chain (Plan 05). Both stored, both used in retrieval.
5. **Heavy work is periodic, never on retrieval.** Retrieval stays `<100ms`. Analytics, evolution, stage-promotion run as throttled `PostToolUse` hooks.
6. **Observable by default.** Every automated decision is appended to `~/.claude/learnings/_decisions.yaml`. Proposals land in `_proposals.yaml`.
7. **Never raise, never block.** Every hook is silent + try/except + exit 0.
8. **Backward compatible.** Nothing existing is removed. `migrate_v3_to_v4.py` backfills new fields.

## New files added across all plans

```
scripts/
  migrate_v3_to_v4.py          # Plan 01 — v3→v4 schema migration
  reward_signals.py            # Plan 02 — UserPromptSubmit reward hook
  evolve.py                    # Plan 04 — PostToolUse evolution hook
  track_steps.py               # Plan 05 — PostToolUse step accumulator
  analytics.py                 # Plan 06 — analytics CLI + PostToolUse hook
  promote_stages.py            # Plan 07 — PostToolUse stage-promotion hook
  lib/
    rewards.py                 # Plan 02 — reward classification + persistence
    governance.py              # Plan 03 — quality/scope/priority
    evolution.py               # Plan 04 — scanners + orchestrator
    attribution.py             # Plan 05 — step attribution
    analytics.py               # Plan 06 — compute + query
    stages.py                  # Plan 07 — stage computation + enforcement
tests/
    test_trajectory_schema.py test_migration_v4.py test_trajectory_capture.py
    test_rewards.py test_reward_signals.py
    test_governance.py test_governance_consolidate.py
    test_evolution.py test_evolve_hook.py
    test_attribution.py test_track_steps.py test_attribution_capture.py
    test_analytics.py test_analytics_cli.py
    test_stages.py test_stages_wiring.py test_promote_stages.py
```

## New schema fields (v4)

From Plan 01 (trajectory): `task_description`, `agent_approach`, `failure_point`,
`failure_type` (enum), `human_correction`, `resolution`, `session_meta{}`.
From Plan 02: `reward_window[]`.
From Plan 03: `quality_score{}`, `one_off`, `low_quality`, `original_scope`.
From Plan 05: `failure_step_category`, `failure_step_index`.
From Plan 07: `stage` (enum), `validation_history[]`.

## New config keys

`schema_version: 4`; rewards (`rewards_enabled`, `reward_window_size`,
`reward_confidence_delta`, `reward_attribution_max`, `duplicate_question_threshold`,
`session_question_window`); governance (`governance_enabled`,
`governance_quality_threshold`, `governance_dedup_threshold`,
`governance_one_off_detection`, `preference_scope_enforced`); evolution
(`evolve_enabled`, `evolve_interval_seconds`, `evolve_promotion_confidence`,
`evolve_promotion_sessions`, `evolve_merge_threshold`, `evolve_pattern_min`,
`evolution_stale_days`, `evolution_stale_min_confidence`); attribution
(`attribution_enabled`, `attribution_step_window`); analytics (`analytics_enabled`,
`analytics_interval_seconds`, `analytics_window_days`); stages (`auto_propagate`,
`promote_interval_seconds`, `stage0_confidence`, `stage1_sessions`,
`stage1_confidence`, `stage2_sessions`, `stage2_confidence`, `stage3_sessions`,
`stage3_projects`, `stage3_confidence`, `permanent_floor`).

## Honest cross-plan gaps (documented inside each plan)

- Plan 02: "task abandoned mid-way" and "output accepted/used in commit" are not
  detectable from a single UserPromptSubmit payload — deferred to Stop-hook / git-diff work.
- Plan 03: strict >0.9 dedup-into-existing is shared with Plan 04's auto-merge.
- Plan 04: "accuracy *was above* 0.7" needs accuracy history (arrives with Plan 06 snapshots).
- Plan 05: a "step" is a tool call only; reasoning-only turns aren't visible to hooks.
- Plan 06: time-to-resolution is proxied by success-rate-over-buckets + `time_saved_min`.

These are flagged in each plan's Self-Review, not hidden.
