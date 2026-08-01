---
title: 'Three Transferable Feedback-Loop Enhancements'
type: 'feature'
created: '2026-08-01'
status: 'done'
baseline_commit: '5b993d1'
context:
  - 'docs/superpowers/plans/2026-08-01-feedback-loops-from-article.md'
assumptions:
  - '[default-config] plan auto-approved (no human gate after the plan phase)'
  - '[interpretation] single cohesive goal (port one article) not multi-goal split — 3 features share the fix_category read/write seam but ship independently; sequential task order per source plan'
  - '[adaption] B1 race-concurrency regex broadened to `[\w.]+_?lock` — original `\w+_?lock` failed `with self._lock:` (dot separator); dotted lock attribute access is the common form'
  - '[adaption] B2 detect_bug passes `tool_result + matched_signal` as classify_fix signal_text (not the regex .pattern) — matched_signal is a regex pattern string, useless as text; tool_result carries real bug keywords'
  - '[adaption] B2 null-guard test includes tool_result="adding a null check guard" so detect_bug fires (pre-existing _extract_rule returns None for bare None-checks without the word "null"; widening _extract_rule was out of scope / regression risk)'
  - '[workaround] PLAN-stage Tavily research skipped — pure stdlib, no external/version-sensitive surface'
  - '[adaption] patcher P1 coerces learning ids to str at set-insertion (by_cat[cat].add(str(lid))) rather than a type-keyed sort key — preserves insertion-count semantics while making sorted(ids) total; proposal ids become str-typed (["1","2","3"]) which matches the existing str-id fixtures'
  - '[adaption] patcher P4 classify_fix strips the combined string before pattern match (minimal fix) — the `^import \w+$` (re.M) pattern then matches `import json\n`.strip() == `import json`; no regex change needed'
  - '[no-op] patcher P8 (test_diff_categories.py) needed no change — existing test_missing_import passes signal_text, and P4 strip fix did not break any existing classification test'
  - '[patch1-interpretation] _CORRECTION_CUES broadened to include direct-correction statements (won\'t work, broke(n), regression, fails/failed, wrong, mistake, error here) so a correction phrased as a question still classifies negative; standalone "wrong" added as a cue (was only "that\'s wrong") to satisfy the "wrong. can you read it again" case'
  - '[patch3-interpretation] score_risk AND _is_risk both hardened (extracted _parse_confidence/_parse_applied helpers) — _is_risk is called inside the score_risk loop so a crash there propagates; coercing junk to 0 excludes the malformed learning rather than skipping it, which matches the documented "low-conf-no-failure excluded" contract'
  - '[patch5-interpretation] scan_all silenced via early-return in run() when set(relevant_tags) <= {"patterns"} — preferred over letting score_risk filter, because patterns-only means no real relevance signal so arbitrary tag-file failures would be noise; scan_all path in _gather_relevant_learnings retained but now unreachable for patterns-only prompts'
review_mode: 'self-review'
research_mode: 'skipped'
research_notes:
  - '[plan] skipped — pure Python stdlib, no external/version-sensitive API surface (plan mandates stdlib only)'
fraud_verdict: 'VERIFIED'
fraud_notes:
  - 'Fresh full suite: 899 passed, 3 skipped (pre-existing test_reviewer.py perf-opt-in), 0 failed — observed this run'
  - '8 clean commits on feat/feedback-loops-impl; diff stat matches claimed files (15 files, 947 insertions)'
  - 'No weakened tests (no assert True / skip / xit / commented asserts / broadened matchers in test diff)'
  - 'No debris (print(out) at pre_task_gate.py main() is the legitimate hook JSON-output contract; ^import \w+$ is a regex string, not an import)'
  - 'Stdlib-only confirmed (only re/json/os/sys imports)'
  - 'AC coverage verified: AC1 fix_category hook test (test_run_emits_warning_for_fix_category_only_learning), AC2 non-mutation test (test_propose_diff_patterns_never_mutates_tag_file asserts before==after + deep-equal), AC3 both negative/question cases, AC4 full suite green'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** LeaFS is purely *reactive* (learns only after a mistake), classifies recurring fixes with flat keyword regexes and no shared category taxonomy, and fires spurious negative rewards on conversational questions. These three gaps map to three loops from a "seven AI feedback-loop" article: an upstream pre-task risk gate (Loop 5), a formalized diff-category taxonomy with a 3×-distinct + human-approval contract (Loop 2), and a reward-signal false-positive guard (Loop 8 caveat).

**Approach:** Three additive features on the existing hook + YAML-store architecture. (A) a new `UserPromptSubmit` hook that surfaces relevant PAST-FAILURE learnings before work begins. (B) a `FIX_CATEGORIES` taxonomy + classifier that stamps `fix_category` at capture time, plus a `propose_diff_patterns` evolution scanner keyed on ≥3 distinct `fix_category` instances. (C) a conversational-question guard in `rewards.classify_signal` that suppresses spurious negative rewards.

## Boundaries & Constraints

**Always:**
- stdlib only — no new third-party runtime deps (mirrors `setup.py`).
- Never-crash contract — every hook `main()` is fully try/except-wrapped, exits 0. Pure lib functions may raise; hook entrypoints never propagate.
- `additionalContext` only when there is signal — context-injection hooks print nothing when they have nothing useful to say (mirrors `retrieve.py`).
- Proposals never auto-apply — `propose_diff_patterns` returns proposal dicts persisted to `_proposals.yaml` for human review; never mutates learnings directly.
- Match existing code style — module docstrings, `# comment` dividers, type hints on public lib functions, no `from __future__`.

**Ask First:** none.

**Never:**
- No new third-party runtime dependencies.
- No auto-application of evolution proposals.
- Do not rename production functions to match the source plan's guessed names — adapt the plan to the real code (see Code Map).

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|---------------|----------------------------|----------------|
| Gate: no relevant failure | prompt tags match no risk learnings | hook prints nothing (empty string) | N/A |
| Gate: relevant recurring failure | prompt tags match a learning with `fix_category`/`failure_type` + applied≥1 or conf≥0.6 | prints `additionalContext` warning listing top risks | N/A |
| Gate: garbage stdin | `"not json{"` | prints nothing | try/except → `""`, exit 0 |
| Classify: null-guard diff | old bare deref, new adds `is None` check | `("null-guard", 0.80)` | N/A |
| Classify: trivial swap, no signal | `a=1`→`a=2`, no signal_text | `None` (do not over-classify) | N/A |
| Reward: "no" inside a question | `"actually no, can you also add a test?"` | `classify_signal` → `None` (neutral) | N/A |
| Reward: direct correction | `"no that's wrong"` | `classify_signal` → `("negative", 1.0)` | N/A |
| Diff-pattern: same id 3× | one learning with `fix_category`, id appears once | no proposal (counts distinct ids) | N/A |

</frozen-after-approval>

## Code Map

- `scripts/lib/pre_task_gate.py` -- NEW. Pure `score_risk(learnings)` + `format_warning(prompt, risk_items, max_items=3)`.
- `scripts/pre_task_gate.py` -- NEW. `UserPromptSubmit` hook entrypoint; `run(raw_stdin, tier_dir=None)` pure-testable core + never-crash `main()`.
- `scripts/lib/diff_categories.py` -- NEW. `FIX_CATEGORIES` taxonomy + `classify_fix(old_string, new_string, tool_name="", signal_text="") -> (category, confidence) | None`.
- `scripts/bug_capture.py` -- MODIFY. **Target is `detect_bug(data)` (line 79), NOT `_extract_context`.** Returns dict keys `{rule, why, type, tags, scope, confidence, files}`. Add `fix_category` there + in `_write_bug_learning` (lines 194-208). `detect_bug` already has `old_string`/`new_string` + matched BUG_SIGNAL in scope for the `classify_fix` call.
- `scripts/lib/evolution.py` -- MODIFY. Add `propose_diff_patterns(tier_dir, min_distinct=3, now=None)` next to `propose_promotions` (line 155); wire into `run_evolution` body (lines 375-401) alongside the other `try/except`-wrapped scanners. Uses `_all_learnings(tier_dir)` (yields 3-tuple) + `datetime.utcnow()`.
- `scripts/lib/rewards.py` -- MODIFY. Add `is_conversational_question(text)` + guard inside `classify_signal` (returns **tuple** `("positive"|"negative", weight)` or `None`). `re` already imported.
- `hooks/hooks.json` -- MODIFY. Register `pre_task_gate.py` under `UserPromptSubmit` (entry shape `{"hooks":[{"type":"command","command":"python3 \"${CLAUDE_PLUGIN_ROOT}/scripts/pre_task_gate.py\"","timeout":10}]}`).
- `README.md` -- MODIFY. Add rows to the "## Hooks" table (`| Event | Script | Purpose |`) and the "### Automated Evolution Control Plane" table (`| Decision | Trigger | Action |`); one sentence on the reward guard.

## Tasks & Acceptance

**Execution (TDD — tests first, always):**

- [ ] `tests/test_pre_task_gate.py` -- test: empty→[], failure-type ranks above neutral, applied_count boosts score, low-conf-no-failure excluded, score clamped [0,1]; format_warning empty on no-risk, includes rule+PAST-FAILURE, respects max_items
- [ ] `scripts/lib/pre_task_gate.py` -- implement: `score_risk` + `format_warning` pure helpers -- verify: `pytest tests/test_pre_task_gate.py` all green -- Feature A scoring
- [ ] `tests/test_pre_task_gate_hook.py` -- test: run() no-prompt→"", emits warning when relevant failure exists, silent when none, never crashes on garbage
- [ ] `scripts/pre_task_gate.py` -- implement: `run()` + `main()` UserPromptSubmit hook -- verify: `pytest tests/test_pre_task_gate_hook.py` all green + `python -c "import json;json.load(open('hooks/hooks.json'));print('valid')"` -- Feature A hook
- [ ] `hooks/hooks.json` -- register pre_task_gate under UserPromptSubmit -- verify: `python -c "import json;json.load(open('hooks/hooks.json'));print('valid')"` prints valid -- wiring
- [x] `tests/test_diff_categories.py` -- test: null-guard/error-handling/race/off-by-one/missing-import classify correctly; no-match→None or other-fix; signal_text boosts; confidence clamped
- [x] `scripts/lib/diff_categories.py` -- implement: `FIX_CATEGORIES` + `classify_fix` -- verify: `pytest tests/test_diff_categories.py` all green -- Feature B taxonomy
- [x] `tests/test_bug_capture_category.py` -- test: `detect_bug({...null-guard edit...})["fix_category"] == "null-guard"` -- adapt symbol name to real `detect_bug`
- [x] `scripts/bug_capture.py` -- implement: call `classify_fix` in `detect_bug`, add `fix_category` to its return dict + `_write_bug_learning` -- verify: `pytest tests/test_bug_capture_category.py` green AND `pytest tests/ -k bug` no regression -- Feature B stamping
- [x] `tests/test_diff_patterns.py` -- test: no fix_category→[], under threshold→[], 3 distinct→1 diff-pattern proposal, same id 3×→[]
- [x] `scripts/lib/evolution.py` -- implement: `propose_diff_patterns` + wire into `run_evolution` -- verify: `pytest tests/test_diff_patterns.py` green AND `pytest tests/ -k "evolution or evolve or proposal"` no regression -- Feature B scanner
- [x] `tests/test_reward_guard.py` -- test: is_conversational_question (question mark/continuation/correction/empty); classify_signal negative-in-question→None, direct negative still negative, positive in question still positive
- [x] `scripts/lib/rewards.py` -- implement: `is_conversational_question` + guarded `classify_signal` -- verify: `pytest tests/test_reward_guard.py` green AND `pytest tests/test_rewards.py` no regression -- Feature C guard
- [x] `README.md` -- document pre-task gate, diff-pattern scanner, reward guard -- verify: `python -m pytest tests/ -q` all green (only pre-existing failures allowed) -- Task D docs

**Acceptance Criteria:**
- Given a prompt whose tags match a learning stamped with `fix_category: null-guard` (applied≥1), when the `UserPromptSubmit` hook runs, then it prints an `additionalContext` warning naming that rule.
- Given ≥3 distinct learning ids share a `fix_category`, when `run_evolution` runs, then a `diff-pattern` proposal is written to `_proposals.yaml` (never auto-applied) and no learning is mutated.
- Given a user message `"actually no, can you also handle X?"`, when `classify_signal` runs, then it returns `None` (a question, not a correction), while `"no that's wrong"` still returns `("negative", 1.0)`.
- Given the full test suite, when `python -m pytest tests/ -q` runs, then all tests pass except documented pre-existing failures.

## Design Notes

The three features share a **read/write contract seam** on `fix_category`: B stamps it (`bug_capture.detect_bug`), A reads it (gate's `_FAILURE_KEYS = ("failure_type", "fix_category")`), B's scanner counts it. The seam is *additive and optional* — A degrades gracefully via `.get()` when `fix_category` is absent, so each feature ships independently. bug_capture currently stamps **neither** `failure_type` nor `fix_category`; the gate therefore keys primarily on `fix_category` (post-B2) plus `confidence`/`applied_count`. Implementation code per task is provided verbatim in the source plan `docs/superpowers/plans/2026-08-01-feedback-loops-from-article.md` (Tasks A1–D) — use it, but adapt B2 to the real `detect_bug` symbol.

## Verification

**Commands:**
- `python -m pytest tests/test_pre_task_gate.py tests/test_pre_task_gate_hook.py tests/test_diff_categories.py tests/test_bug_capture_category.py tests/test_diff_patterns.py tests/test_reward_guard.py -v` -- expected: all new tests green
- `python -m pytest tests/ -q` -- expected: full suite green (only pre-existing failures allowed)
- `python -c "import json; json.load(open('hooks/hooks.json')); print('valid')"` -- expected: prints `valid`

## Suggested Review Order

**Feature A — proactive risk gate (Loop 5)**

- Entry point: the hook's pure-testable core that parses stdin, resolves tags, and emits the warning JSON.
  [`pre_task_gate.py:61`](../../scripts/pre_task_gate.py#L61)

- The risk scorer — confidence+recurrence blend, failure-signal filter, malformed-data hardening.
  [`lib/pre_task_gate.py:62`](../../scripts/lib/pre_task_gate.py#L62)

- Warning formatter (empty string when no signal — the additionalContext-only-when-signal contract).
  [`lib/pre_task_gate.py:94`](../../scripts/lib/pre_task_gate.py#L94)

- Hook registration under UserPromptSubmit.
  [`hooks.json:26`](../../hooks/hooks.json#L26)

**Feature B — diff-category taxonomy + 3×-distinct proposals (Loop 2)**

- The classifier — ordered taxonomy, first-match-wins, None on weak evidence.
  [`lib/diff_categories.py:54`](../../scripts/lib/diff_categories.py#L54)

- Where fix_category is stamped at capture time (adapted to the real detect_bug symbol).
  [`bug_capture.py:139`](../../scripts/bug_capture.py#L139)

- The 3×-distinct-instance scanner — counts distinct str ids, never auto-applies.
  [`lib/evolution.py:366`](../../scripts/lib/evolution.py#L366)

**Feature C — reward false-positive guard (Loop 8 caveat)**

- The conversational-question guard + its override cues (corrections still classify negative).
  [`lib/rewards.py:74`](../../scripts/lib/rewards.py#L74)

- Guarded classify_signal — suppresses negative-inside-a-question, passes positives through.
  [`lib/rewards.py:89`](../../scripts/lib/rewards.py#L89)

**Peripherals**

- Tests proving each AC end-to-end (fix_category hook test, non-mutation, override-on-question).
  [`test_pre_task_gate_hook.py:89`](../../tests/test_pre_task_gate_hook.py#L89) · [`test_diff_patterns.py:55`](../../tests/test_diff_patterns.py#L55)
