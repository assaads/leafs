# Layer-4 Mental-Model Extractor — Design Spec

**Date:** 2026-08-04
**Status:** Design — pending implementation plan
**Branch:** `feat/layer4-mental-model-extractor`

## Purpose

LeaFS today captures **direct lessons** (Level 1: a specific bug fix) and detects **recurring patterns** (Level 2/3: a `fix_category`/`failure_type` that recurs ≥3×). It does **not** climb to the layer above: a *named, transferable mental model* — the general "way of thinking" that connects many bugs that are *not* the same bug but *come from the same place*, even across domains that share no vocabulary.

**Example.** Three bugs — (a) `source .env` choking on a shell-unsafe regex, (b) `ansible-pull` blocked by a dirty working tree, (c) a sync tool's `mtime` drift — share **zero keywords** but one relational skeleton: *a shared artifact crossing a tool boundary silently carries different meaning to each side.* Lexical Jaccard and standard embeddings both score ~0 overlap; only relational comparison sees the connection. The transferable mental model is **"audit the seam."** This design is the machine that produces such models and carries them all the way up to general *habits of mind* and *meta-habits*.

The gap this fills: the existing `propose_patterns`/`propose_diff_patterns` scanners are **lexical** (keyword/fingerprint/category overlap). They cannot find the `.env`/`ansible-pull`/`sync-mtime` cluster. Layer-4 adds **relational** discovery (an LLM judging structural similarity) on top of the existing recurrence machinery.

## Research foundation

A four-lane deep search (academic theory, existing AI-memory systems, organizational lessons-learned failure modes, concrete LLM abstraction mechanisms) converged on a single set of conclusions that this design implements:

1. **The discovery engine must be relational, not lexical.** Standard embeddings provably do not capture cross-domain analogical structure (Lample et al., *Analogy-Preserving Sentence Embeddings*, ACL; PatenTEB OUT-domain scores collapse to 0.172 nDCG). Only an LLM judging "do these share the same underlying failure?" — or community detection on a relation graph — finds lexically-disjoint structural matches. *(Mechanisms lane.)*
2. **Never abstract from a single instance.** Schema induction from one example is unreliable; from ≥2 it becomes robust (Gick & Holyoak 1983; Rule of Three). The meta-learning literature adds a **task-diversity guard**: require instances from ≥2 *different* subsystems or the "mental model" overfits to one codebase's idioms. *(Theory + mechanisms lanes.)*
3. **Each abstraction level must be *earned* from the one below; you cannot jump to general habits from incidents.** Promotion is gated on *future, unseen* evidence confirming the abstraction (Kolb's Active Experimentation; Argyris's falsifiability). The real validation oracle is **reinforcement-over-time** by genuinely-new incidents — a closed loop no existing system instruments. *(Failures lane — NASA's frozen-graveyard failure mode is the counter-example.)*
4. **LLM self-critique is unreliable** (95%+ false-negative rate, Stechly/PRISM 2024). Therefore validation is a **soft gate**: always propose, tag the verdict, never silently drop. The named metaphor, the evidence back-pointers, and `reinforced`-over-time are what make an abstraction trustworthy. *(Mechanisms lane.)*
5. **The named metaphor *is* the transferable part** (SECI externalization; HRO mindfulness principles). Mental models only change behavior if they reach the agent's working context — hence validated models auto-sync into CLAUDE.md, the system prompt. *(Failures lane.)*
6. **Comparison-driven derivation beats being-handed-a-rule** (the Gentner paradox: deriving a schema by comparing instances transfers ~3× better than receiving the same rule finished). This argues for the human/session *doing* the comparison (executor B), not for auto-generating finished rules. *(Theory lane.)*

Closest existing-system analogs: **Generative Agents** (Park et al.) recursive reflection tree with evidence back-pointers; **ExpeL** UPVOTE/DOWNVOTE importance-count decay; **A-Mem** backward enrichment of historical notes when a sibling arrives. LeaFS's multi-project scope uniquely enables the missing closed loop: *cross-domain transfer verification* ("this principle from domain X was confirmed useful in domain Y").

## Decisions (made in brainstorming)

| Axis | Decision |
|---|---|
| **LLM-call path** | **B (default)** — hook emits an `additionalContext` suggestion; Claude-in-session runs the comparison + schema induction. **A (opt-in)** — proposal-only to `_proposals.yaml`. **C (opt-in)** — subprocess LLM call (`claude -p` or endpoint). One pure-Python core, three swappable executors. |
| **Trigger** | **C (hybrid)** — inline refinement of existing layer-3 output (Trigger A) + throttled structural sweep (Trigger B). |
| **Validation** | **B (soft gate)** — always propose; tag `validated`/`provisional`/`weak`; `reinforced`-over-time is the real oracle. |
| **Output representation** | **C** — first-class `mental_models.yaml` (system of record) **+ auto-sync into a delimited, guarded block in CLAUDE.md**. |
| **Abstraction ceiling** | **Level 5 (all the way to meta-habits)** — three-rung ladder 4a → 4b → 5, each promotion gated on earned evidence from below. |
| **B prompt** | **User-editable** via `config/layer4_prompts/synthesize.md`, bundled default fallback. |

## Architecture

A four-stage pure-Python pipeline, each stage independently testable, wired into LeaFS's existing hook cadence.

```
 ┌─────────────┐   ┌──────────────┐   ┌──────────────┐   ┌─────────────────┐
 │ 1. DETECT   │──>│ 2. VALIDATE  │──>│ 3. SYNTHESIZE│──>│ 4. PERSIST+SYNC │
 │ recurrence  │   │ held-out     │   │ (B/A/C exec) │   │ mental_models.  │
 │ clusters    │   │ classify     │   │ name+skeleton│   │ yaml + CLAUDE.md│
 └─────────────┘   └──────────────┘   └──────────────┘   └─────────────────┘
   pure Python        pure Python        B=text / A=prop   guarded block
   (two triggers)      (soft gate)        C=subprocess
```

**The MAC/FAC mapping (preserves stdlib-only).** In executor B (default), the hook is the **MAC** — cheap, broad: it detects a recurrence cluster and emits a *suggestion* into context. Claude-in-session is the **FAC** — expensive, structural: it does the relational judgment and produces the model. The hook itself never calls an LLM (B is just emitting text), so the `stdlib only, no third-party runtime deps` invariant holds. C is the only path that touches an LLM from the hook, and it is opt-in and isolated.

### Stage 1 — DETECT (`scripts/lib/layer4_detect.py`)

Two detectors feeding one candidate queue, both pure Python:

- **Trigger A (inline):** hooks into the existing `propose_diff_patterns` / `propose_patterns` output in `run_evolution`. When a `fix_category`/`failure_type` recurs ≥3× *and* those instances span ≥2 distinct tag-groups, the cluster is handed to layer-4 as a refinement candidate. No new detection logic; layer-4 refines what layer-3 already surfaced.
- **Trigger B (sweep):** a new `propose_mental_models(tier_dir, min_count=3, min_domains=2)` scanner in `evolution.py`, run on `evolve.py`'s existing 300s cadence. Finds clusters sharing a *relational signature* across tag boundaries, independent of any pre-existing `fix_category`. This is the backstop for **novel** patterns that never tripped a category recurrence. (Relational matching within the sweep uses cheap structural heuristics to form candidate pairs; the LLM judge — executor — confirms structural similarity, mirroring MAC/FAC within the sweep itself.)

Both emit the same `CandidateCluster` contract:
```python
CandidateCluster(
    instance_ids: list[str],      # back-pointers to learning ids
    shared_tags: list[str],
    distinct_domains: int,        # must be >= min_domains
    trigger: str,                 # "inline" | "sweep"
    fingerprint: str,             # set-hash of instance_ids for dedup
)
```

**Dedup:** a set-hash fingerprint on `instance_ids` — if both triggers fire on the same cluster (or the sweep re-finds an existing one), the second detection *reinforces* the first rather than creating a duplicate. Reuses the existing `_fingerprint` pattern from `lib/storage`.

### Stage 2 — VALIDATE (`scripts/lib/layer4_validate.py`)

`validate_cluster(cluster, executor) -> (cluster, verdict)`. Soft gate.

1. Induces a tentative schema from k−1 of the cluster's instances (via the configured executor, lightly).
2. Tests: does that schema correctly classify the held-out kth instance as a member?
3. Emits a verdict:
   - `validated` — held-out classified correctly.
   - `provisional` — couldn't validate yet (<3 instances, executor unavailable, or ambiguous).
   - `weak` — failed held-out classification.

**Always returns the candidate forward.** The verdict *tags* it; never drops it. (Research: LLM self-critique is 95%+ false-negative, so silent dropping is dangerous. The real oracle is `reinforced`-over-time.)

### Stage 3 — SYNTHESIZE (`scripts/lib/layer4_executors.py`)

Three functions, one interface `synthesize(cluster, prompt) -> MentalModel`:

- **`synthesize_inline_B`** *(default)* — emits an `additionalContext` blob into the session containing the candidate cluster + the loaded prompt, asking Claude to produce `{name, relational_skeleton, defense, tell_signals}`. Claude's output is written back into the proposal. The hook itself performs no LLM call.
- **`synthesize_proposal_A`** — writes the cluster + a pre-filled comparison prompt to `_proposals.yaml` for human synthesis in a session.
- **`synthesize_api_C`** — calls an LLM via subprocess (`claude -p` or configured endpoint) and parses the JSON result. Isolated; failures never propagate (never-crash).

All three yield the same `MentalModel` dict. Selected by `layer4.executor` config.

### Stage 4 — PERSIST + SYNC (`scripts/lib/mental_models.py`, `scripts/lib/claude_md_sync.py`)

- **Persist:** writes the `MentalModel` to `mental_models.yaml` (system of record) with instance back-pointers, verdict, and `reinforced` counter. Level-5 artifacts go to `meta_habits.yaml`.
- **CLAUDE.md sync:** when a model is `validated` (4a) or promoted (4b), `claude_md_sync.sync()` regenerates the delimited block between `<!-- leafs:auto-pattern-classes -->` and `<!-- /leafs:auto-pattern-classes -->` from all validated/promoted models. **Idempotent and reversible** — re-running produces the same block; removing a model from YAML removes it from the block. **Conflict-aborting** — if hand-edits overlap the marker region, the sync aborts and writes a manual-sync proposal to `_proposals.yaml` instead.

## The promotion ladder (4a → 4b → 5)

Each rung is a distinct artifact, born `provisional`, promoted only when *future, unseen* evidence earns it. The validation oracle gets stricter per rung.

```
 Level 3 (exists):  pattern / fix_category recurrence
                       │  ≥3 instances, ≥2 domains, held-out validated
                       ▼
 Level 4a:         MentalModel — named class
                       │  validated AND reinforced across ≥2 genuinely different
                       │  domains by NEW incidents over time
                       ▼
 Level 4b:         MentalModel + disposition — general habit
                       │  ≥2 validated dispositions accumulate
                       ▼
 Level 5:          MetaHabit — way-of-thinking
                       (generated as a hypothesis; validated only when a NEW
                        disposition later forms that the MetaHabit predicted)
```

### Level 4a — `MentalModel` (the named class)

System of record: `mental_models.yaml`.
```yaml
- id: "MM-seam-mismatch"
  level: "4a"
  name: "seam-mismatch"                    # the transferable handle
  relational_skeleton: >                   # Gentner's mapped relational system
    "A producer promises X about an artifact crossing a tool boundary;
     the consumer assumes Y; X != Y."
  defense: "Audit the seam: state what the producer PROMISES vs what the consumer ASSUMES."
  tell_signals:                            # HRO-style "how to spot it"
    - "one field means different things to two sides of a boundary"
    - "symptom is cosmetic/quiet, not a crash"
    - "a fix on one side 'should have worked' but didn't"
  instance_ids: ["L-...", "L-...", "L-..."]   # evidence back-pointers
  distinct_domains: ["infra", "config", "backend"]
  validation_status: "validated"           # validated | provisional | weak
  reinforced: 2                            # ticks when a NEW incident confirms it
  created: "2026-08-04"
  last_reinforced: "2026-08-04"
```

### Level 4b — adds `disposition` (promotion, same file)

A 4a model is eligible for 4b promotion when it is `validated` AND has been reinforced by ≥2 NEW incidents from a domain *not* in its original `distinct_domains` set (the cross-domain generalization gate).
```yaml
  level: "4b"
  disposition: "Default to distrust-then-verify at every integration boundary."
  promoted_from: "4a"
  promotion_evidence:
    cross_domain_reinforcements: 2
    earliest_domains: ["infra", "config"]
    new_domains_confirmed: ["frontend"]
```

### Level 5 — `MetaHabit` (separate file: `meta_habits.yaml`, slow cadence)

Generated by `propose_meta_habits`, a periodic meta-pass that runs only when ≥2 dispositions are `validated` and on a slow counter-based cadence (~monthly). The meta-pass asks: *"what stance of thinking produced these dispositions?"*
```yaml
- id: "MH-distrust-the-channel"
  level: "5"
  stance: "At every boundary between two systems, assume they disagree about meaning until proven otherwise."
  when_to_apply: "Any integration, sync, mirror, vendoring, bind-mount, env-overlay, reverse proxy."
  derived_from_dispositions: ["MM-seam-mismatch", "MM-cached-not-correct"]
  prediction: "Future integration work will keep surfacing seam-mismatch-class traps."
  validation_status: "provisional"         # flips to validated only when a NEW
                                           # disposition forms later that this
                                           # MetaHabit would have predicted
  predictive_confirmations: []
```

**The closed loop (no existing system has this):** a MetaHabit is born a *prediction*. It only becomes `validated` when a *future* disposition forms that the MetaHabit would have predicted — i.e., the abstraction correctly anticipated a new way-of-thinking before the evidence for it existed. This is the cross-domain transfer verification the research flagged as the open lane, and LeaFS's multi-project scope is what makes it instrumentable.

## Module layout

| Module | Responsibility | Depends on |
|---|---|---|
| `scripts/lib/mental_models.py` | **Core.** `CandidateCluster`, `MentalModel`, `MetaHabit` dataclasses; load/save `mental_models.yaml` + `meta_habits.yaml`; promotion-ladder gating (4a→4b→5 thresholds); disconfirmation decay. | `lib/storage`, `lib/evolution` |
| `scripts/lib/layer4_detect.py` | **Stage 1.** `detect_inline(layer3_proposals)` + `propose_mental_models(tier_dir, …)`. Emits `CandidateCluster` list. | `lib/evolution`, `lib/mental_models` |
| `scripts/lib/layer4_validate.py` | **Stage 2.** `validate_cluster(cluster, executor) -> verdict`. Held-out classification; soft gate. | `lib/mental_models` + executor fn |
| `scripts/lib/layer4_executors.py` | **Stage 3.** `synthesize_inline_B`, `synthesize_proposal_A`, `synthesize_api_C`. One interface. | loaded prompt |
| `scripts/lib/layer4_prompts.py` | Loads B prompt from `config/layer4_prompts/synthesize.md`; bundled default fallback. | filesystem |
| `scripts/lib/claude_md_sync.py` | **Stage 4.** Idempotent, conflict-aborting block regen in CLAUDE.md. | `lib/mental_models` |
| `scripts/evolve.py` (modified) | Wires `propose_mental_models` + `propose_meta_habits` into `run_evolution` on their cadences. | the lib modules |

Dependency graph is a clean one-directional DAG (detect → validate → synthesize → persist/sync). Every module depends only on `lib/` siblings, never on a hook entrypoint → each is unit-testable in isolation via dependency injection (inject a fake executor, inject a fake `tier_dir`), matching the `propose_merges(..., model_fn=None)` pattern. Executors are the **only** place an LLM is touched, behind an interface, so B/A/C swap is a config flip with zero core changes.

## End-to-end data flow (executor B, traced)

Scenario: a 4th `.env`-style seam bug lands, completing a cluster with the `ansible-pull` dirty-tree and `sync-mtime` bugs.

```
1. User fixes a bug → bug_capture.py stamps it into pending.yaml            (EXISTING)
2. consolidate.py merges it into infra.yaml                                  (EXISTING)
3. evolve.py fires (300s throttle) → run_evolution()
      ├─ propose_diff_patterns sees category recur ≥3× → layer-3 proposal    (EXISTING)
      └─ propose_mental_models (Trigger A inline)                             (NEW)
           sees ≥3 instances spanning ≥2 domains (infra, config)
           → emits CandidateCluster{instance_ids:[L1..L4], domains:[infra,config]}
4. layer4_validate.validate_cluster(cluster, executor=inline_B)              (NEW)
      → induces tentative schema from L1,L2,L3
      → tests held-out: does schema classify L4 as member?
      → verdict "validated"  (always returns cluster; verdict tags it)
5. layer4_executors.synthesize_inline_B(cluster, prompt)                      (NEW)
      → emits additionalContext into session:
        "Candidate mental-model cluster detected. [L1..L4 summaries].
         Run this comparison, return {name, relational_skeleton, defense, tell_signals}: <prompt>"
      → Claude produces MentalModel dict → written back via lib call / proposal path
6. mental_models.save_model(MM) → mental_models.yaml                          (NEW)
7. claude_md_sync.sync() → if MM.validation_status == "validated":            (NEW)
      regenerates <!-- leafs:auto-pattern-classes --> block in CLAUDE.md
      (idempotent; aborts if hand-edits overlap markers)
```

The two slower cadences — Trigger B sweep and the Level-5 meta-pass — run on their own throttles inside `run_evolution`, not on every tool-use, so the 300s evolve hook stays cheap. Level 5 fires only when ≥2 dispositions are validated, on a consolidate-run counter (~monthly), since LeaFS cannot trust wall-clock across sessions.

## Error handling & failure modes

Every path obeys the **never-crash contract** (hook `main()` always exits 0) and the **soft-gate rule** (never silently drop a candidate).

| Failure | Behavior | Rationale |
|---|---|---|
| **B: Claude ignores the suggestion / doesn't synthesize** | Nothing written to `mental_models.yaml`. Cluster stays as a `provisional` proposal in `_proposals.yaml`. Next evolve run re-surfaces it. | No data loss; effectively falls back to A. |
| **C: subprocess LLM call fails/times out** | Caught, logged to `.layer4_error`, candidate stays provisional. Never propagates. | Never-crash; C is opt-in and isolated. |
| **Validation can't run** (<3 instances, executor unavailable) | `validation_status: "provisional"`, still proposed. | Soft gate. |
| **Held-out classification fails** | `validation_status: "weak"`, still proposed, flagged. **Not** synced to CLAUDE.md. | 95% false-negative self-critique — don't drop, don't promote. |
| **CLAUDE.md sync: hand-edits overlap markers** | Sync **aborts**; writes manual-sync proposal to `_proposals.yaml`; logs to `.layer4_sync_conflict`. | The one approved auto-mutation; must never clobber hand-edits. |
| **CLAUDE.md: markers missing** (first run, or user deleted them) | Sync **inserts** the marker block at the configured anchor once; subsequent runs require markers present or they abort-to-proposal. | Bootstraps once, then refuses to guess. |
| **Promotion gate not met** (4a→4b: needs ≥2 cross-domain reinforcements) | Stays at 4a. Counter increments; auto-promotes when a NEW incident crosses the threshold. | Each rung earned, not jumped. |
| **Disconfirmation** (a `validated` model fails to apply when invoked) | `reinforced` decremented; at 0 → status `weak`, removed from CLAUDE.md sync. Stays in YAML (recoverable). | Decay/disconfirmation guard — no frozen lessons. |
| **Duplicate cluster** (inline + sweep both fire) | Fingerprint dedup on `instance_ids`; second detection reinforces the first. | Reuses `_fingerprint` pattern. |

## Configuration surface

All knobs under a new `layer4` key in `leafs-config.yaml`. Every value has a documented default; the system works with zero config.

```yaml
layer4:
  enabled: true                          # master switch
  executor: "B"                          # "B" (inline, default) | "A" (proposal) | "C" (subprocess API)

  # Trigger C (hybrid)
  inline_trigger: true                   # A: refine existing propose_diff_patterns/patterns output
  sweep_trigger: true                    # B: throttled structural sweep
  sweep_interval: 300                    # seconds; matches evolve cadence

  # Detection gates (Rule-of-Three + domain-diversity guard)
  min_instances: 3                       # never abstract from <3 (Gick & Holyoak)
  min_domains: 2                         # meta-learning task-diversity guard

  # Validation policy (decision B)
  validation: "soft"                     # "soft" (default) | "strict" | "threshold"
                                        #   soft     = always propose, tag verdict
                                        #   strict   = drop on failed held-out
                                        #   threshold= drop only if weak AND confidence<0.5

  # Promotion ladder
  promotion_4b_reinforcements: 2         # cross-domain NEW incidents to earn 4a→4b
  meta_habits_min_dispositions: 2        # validated dispositions to trigger Level-5 pass
  meta_habits_interval_runs: 144         # consolidate-run counter (~monthly at ~5 runs/day)

  # Editable B prompt
  prompt_dir: "config/layer4_prompts"    # user-editable; missing file → bundled default
  prompt_file: "synthesize.md"

  # CLAUDE.md sync (decision: auto-sync always, guarded)
  claude_md_sync: true
  claude_md_anchor: "## Pattern Classes" # block inserted after this heading on first run
  claude_md_block_markers: ["<!-- leafs:auto-pattern-classes -->", "<!-- /leafs:auto-pattern-classes -->"]

  # Executor C only (ignored unless executor: "C")
  api_command: "claude -p"
  api_timeout: 60
```

`validation: "soft"` is the default with `"strict"` and `"threshold"` available as one-line flips — paralleling how `executor` makes B/A/C swappable. The whole system's behavior is tunable without code changes.

## Testing strategy

TDD, matching the existing flat `tests/test_*.py` layout, importing from `scripts.lib.*`. No real LLM is called in CI — executors are exercised via dependency injection (fake `synthesize` fn).

- `tests/test_layer4_detect.py` — cluster detection, domain-spanning gate (`min_domains`), fingerprint dedup, both triggers.
- `tests/test_layer4_validate.py` — held-out logic with an injected deterministic fake executor; the three verdicts; soft-gate "always proposes."
- `tests/test_mental_models.py` — save/load YAML round-trip; promotion-ladder gating (4a→4b cross-domain-reinforcement threshold; Level-5 predictive-confirmation gate); disconfirmation decay.
- `tests/test_claude_md_sync.py` — idempotent block regen; conflict-abort; marker-missing bootstrap; marker-present-required-after-first-run; reversibility (removing a model removes it from the block).
- `tests/test_layer4_executors.py` — A writes a proposal; B emits `additionalContext` of the right shape; C parses JSON and swallows subprocess failure. All via fakes.

## Global constraints honored

- **stdlib only** — no new third-party runtime deps. B emits text (no LLM in hook); A reuses the existing proposal path; C is opt-in and isolated. Mirrors `setup.py`.
- **Never-crash contract** — every hook `main()` fully `try/except`-wrapped, exits 0. Pure lib functions may raise; hook entrypoints never propagate.
- **`additionalContext` only when there is signal** — B emits nothing when no candidate cluster is detected (mirrors `retrieve.py`).
- **Proposals never auto-apply (to learnings)** — the *only* auto-mutation is the marked CLAUDE.md block (user-approved, reversible, conflict-aborting). All other output flows through `_proposals.yaml` for human approval.
- **Match existing code style** — module docstrings, `# comment` section dividers, type hints on public lib functions, `from __future__` not used. Follow `scripts/lib/evolution.py` and `scripts/lib/rewards.py`.

## Out of scope (explicit non-goals for this spec)

- **Contrastive fine-tuning of analogical embeddings** (mechanisms lane's "#3") — a future optimization once ≥50 validated clusters exist to mine positive/negative pairs. Not needed for the prototype.
- **Full GraphRAG infrastructure** (Leiden community detection on a relation graph) — the executor-B MAC/FAC split achieves structural matching without graph infra. GraphRAG-lite is a scale graduation path if the corpus grows past a few hundred lessons and B's in-session judging becomes too noisy.
- **Auto-extraction of Claude Code *skills*** from mental models — separate concern; a validated mental model could later be emitted as a `SKILL.md`, but that's a different output surface.
