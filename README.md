# LeaFS — Auto-Learning System for Claude Code

Tag-indexed automatic learning system that captures corrections, preferences, and patterns from Claude Code sessions and retrieves them contextually. Auto-captures from bug fixes and code reviews. Suggests propagating fixes across your codebase.

**Works alongside** existing learning systems (claude-reflect, ACE, auto-memory) — no conflicts.

## Quick Install

### Option 1: Marketplace install (recommended)

Run these two commands inside Claude Code:

```
/plugin marketplace add assaads/leafs
```

Then:

```
/plugin install leafs@leafs-marketplace
```

Restart Claude Code. Done.

### Option 2: Manual settings.json

Add to `~/.claude/settings.json`:

```json
{
  "enabledPlugins": {
    "leafs@leafs-marketplace": true
  },
  "extraKnownMarketplaces": {
    "leafs-marketplace": {
      "source": {
        "source": "github",
        "repo": "assaads/leafs"
      }
    }
  }
}
```

Then restart Claude Code.

### Option 3: Local directory (for development)

```bash
git clone https://github.com/assaads/leafs.git ~/.claude/plugins/cache/leafs
```

Add to `~/.claude/settings.json`:

```json
{
  "enabledPlugins": {
    "leafs@leafs-local": true
  },
  "extraKnownMarketplaces": {
    "leafs-local": {
      "source": {
        "source": "directory",
        "path": "/Users/YOU/.claude/plugins/cache/leafs"
      }
    }
  }
}
```

## How It Works

```
Capture (Hooks) → Storage (Tag-Indexed YAML) → Retrieval (SessionStart Hook)
```

1. **Capture** — Detects corrections, preferences, and explicit "remember:" markers from your messages
2. **Bug Capture** — Auto-detects bug fixes from Edit/Write diffs (fix keywords, null checks, guard-too-strict patterns)
3. **Review Capture** — Auto-extracts findings from code review tools (DeepSeek, code-review MCP)
4. **Consolidate** — Merges captured learnings into tag-indexed YAML files with automatic deduplication
5. **Refinement** — Detects when existing learnings fail to prevent a recurrence and refines them
6. **Retrieve** — On session start, loads only relevant learnings based on your current task context
7. **Propagate** — After code edits, scans for similar patterns elsewhere and suggests applying the same change

## Features

- **Fully automatic** — no manual `/reflect` or approval step needed
- **Bug fix capture** — detects bug fixes from Edit/Write tool calls automatically
- **Code review capture** — extracts findings from DeepSeek and code-review MCP tools
- **Refinement loop** — when a bug recurs despite an existing learning, refines the rule and boosts confidence
- **Tag-indexed** — learnings grouped by topic (backend, frontend, auth, testing, etc.)
- **Contextual retrieval** — only loads learnings relevant to your current task
- **Two-tier storage** — global learnings (`~/.claude/learnings/`) + project learnings (`.claude/learnings/`)
- **Propagation suggestions** — after fixing a pattern in one file, suggests applying it elsewhere
- **Learning types** — classifies as preference, bugfix, pattern, or reinforcement
- **Scope granularity** — project-wide, specific module, or specific file
- **Auto-tag discovery** — new tags created automatically when patterns emerge
- **Deduplication** — similar learnings merged, not duplicated
- **Decay** — old low-confidence unreinforced learnings auto-archived
- **On/off toggle** — propagation can be disabled via config file
- **Zero dependencies** — Python stdlib only, no pip installs
- **Test suite** — 45 unit tests, runnable via `python3 -m pytest tests/`

## What Gets Captured

| Signal | Example | Type | Confidence |
|--------|---------|------|------------|
| Explicit | "remember: always use parameterized queries" | preference | 95% |
| Explicit | "note: the auth middleware checks session tokens" | preference | 90% |
| Correction | "no don't use that approach, use useMemo instead" | preference | 85% |
| Correction | "I'd rather use Playwright for browser testing" | preference | 80% |
| Correction | "that's not right, the endpoint should return 200" | preference | 80% |
| Positive | "yes exactly, that's right" | reinforcement | 85% |
| Positive | "that's exactly what I need" | reinforcement | 85% |
| Positive | "looks good to me" | reinforcement | 65% |
| Positive | "shipped it" | reinforcement | 75% |
| Bug text | "the bug in routes.py is wrong, fix it" | bugfix | 70% |
| Bug fix edit | Edit with "fix", "null check", "off-by-one" in diff | bugfix | 85% |
| Guard fix edit | Edit replacing `raise 403` with graceful handling | bugfix | 70% |
| Code review | DeepSeek/code-review tool finding with "bug" or "issue" | bugfix | 75% |

Questions (messages with `?`) are excluded to avoid false positives.

### Implicit Reward Signals

LeaFS also learns from *implicit* signals — no explicit "remember:" needed.
Each user message is scanned for reward signals:

**Negative** (lowers confidence, bumps failures):
- Correction words: "no", "wrong", "actually", "try again", "that's not right"
- "You already told me this" (retrieval gave irrelevant context)
- Duplicate / near-identical question in the same session (prior answer unhelpful)

**Positive** (raises confidence, bumps successes):
- "thanks", "perfect", "that works", "great", "looks good", "shipped"

Signals are attributed to the learnings whose tags match the current prompt
(cap 5 per message) and adjust confidence by ±`reward_confidence_delta`
(default 0.05, clamped 0..1). Each signal appends to the learning's
`reward_window` (capped at 10) so `dynamic_accuracy` tracks recent
performance. Disable with `rewards_enabled: false` in the config. Negative
reward signals inside conversational questions are suppressed (a question like
"actually no, can you also X?" is not a correction), per the Loop 8 caveat
against treating a single weak signal as ground truth.

### Data Governance

Not every correction is worth remembering. At consolidation each learning is:

- **Quality-scored** on specificity, generality, clarity, verifiability (0..1).
  Below `governance_quality_threshold` (default 0.4) it's flagged `low_quality`.
- **One-off detected** — rules tied to a specific version / absolute path / line
  number with no generalizable principle are forced to `scope: local`
  (`session-only` tag) so they never propagate.
- **Preference-scoped** — `type: preference` entries are clamped to project/local;
  preferences never go global.
- **Secret-redacted** — credentials / tokens in any text field (incl. trajectory
  fields) are replaced with `[REDACTED]`.
- **Deduped** — a new entry >0.9 similar to an existing one reinforces it instead
  of creating a duplicate.

Retrieval ranking folds `quality_score.total` into the relevance score.

### Automated Evolution Control Plane

A throttled background pass (every `evolve_interval_seconds`, default 300s)
makes six automated decisions on the learning store:

| Decision | Trigger | Action |
|----------|---------|--------|
| **Promotion** | confidence ≥ 0.9 + validated + applied ≥ 5 sessions | Propose → permanent rule (human review) |
| **Merge** | similarity ≥ 0.8 + overlapping tags | Propose merged entry (human review) |
| **Contradiction** | same tag, opposite guidance, topically similar | Flag — present both, store resolution |
| **Refinement** | accuracy < 0.5 + confidence < 0.5 + used ≥ 3x | Flag `needs_refinement` |
| **Pattern** | same failure_type ≥ 3x | Propose candidate pattern entry |
| **Diff-pattern** | `fix_category` recurs across ≥3 distinct instances | Propose standing-rule entry → human review |
| **Stale archive** | unused 30d + confidence < 0.3 | Move to `_archive.yaml` (recoverable) |

Proposals land in `~/.claude/learnings/_proposals.yaml`. Every decision is
appended to `~/.claude/learnings/_decisions.yaml` for audit. Only archival
mutates the store, and it is reversible (`_archive.yaml`).

### Layer 4: Mental-Model Extraction

Above pattern detection, LeaFS extracts **transferable mental models** — the
general "way of thinking" that connects many bugs that aren't the same bug
but come from the same place, even across domains that share no vocabulary.
Example: `.env` parsing, `ansible-pull` dirty-tree, and sync-`mtime` drift
share zero keywords but one relational skeleton ("a shared artifact crossing
a tool boundary silently means different things to each side"). Layer-4
clusters such incidents and names the class ("audit the seam"), then promotes
proven ones to general habits (4b) and meta-habits (5).

- **Three executors** (`layer4_executor`): `B` (default — Claude-in-session
  does the synthesis via an injected prompt), `A` (proposal-only, you
  synthesize), `C` (subprocess LLM call).
- **Soft validation gate** (`layer4_validation: "soft"`): always proposes;
  tags `validated` / `provisional` / `weak`; never silently drops.
- **Auto-sync**: validated models are written into a guarded
  `<!-- leafs:auto-pattern-classes -->` block in `~/.claude/CLAUDE.md`
  (idempotent, conflict-aborting — your hand-edits outside the markers are
  never touched).
- **Editable prompt**: `config/layer4_prompts/synthesize.md` (override via
  `layer4_prompt_dir`).

See `docs/superpowers/specs/2026-08-04-layer4-mental-model-extractor-design.md`.

### Step-Level Failure Attribution

When a correction is captured, LeaFS attributes it to the most recent step in
the agent's tool-call chain and categorizes *where* the reasoning went wrong:

| Category | Example trigger |
|----------|-----------------|
| `requirements_misunderstanding` | "you misunderstood", "not what I asked" |
| `planning_error` | "wrong approach", "should have" |
| `execution_error` | "typo", "right idea but", "off by" |
| `knowledge_gap` | "didn't know about", "missing context" |
| `tool_misuse` | "wrong function", "deprecated", "used the wrong" |
| `style_convention_violation` | "convention", "naming", "lint" |

Distinct from `failure_type` (WHAT was wrong): `failure_step_category` is WHERE.
A `PostToolUse` hook (`track_steps.py`) keeps a capped session step-log; at the
next correction, `capture.py` attributes to the most recent step + classifies
the category. Retrieval then prioritizes learnings whose category matches the
current task's likely failure category.

### Cross-Session Analytics

A throttled background pass (every `analytics_interval_seconds`, default 1h)
computes aggregates across sessions and stores them in
`~/.claude/learnings/_analytics.yaml`:

- **Error frequency by category** — `failure_type` and `failure_step_category` counts
- **Error frequency by technology** — counts per tag/domain ("React: 8, Python: 3")
- **Coverage gaps** — failure categories with no high-confidence entry → candidate to create
- **Improvement** — recent vs older success rate (improving / flat / worsening)
- **Cross-project patterns** — failure types shared across projects → global-propagation candidate
- **Time saved** — accumulated `metrics.time_saved_min`

Query it from the CLI:

```
python3 scripts/analytics.py --query "top recurring error types"
python3 scripts/analytics.py --query "react"
python3 scripts/analytics.py --query "coverage gaps"
python3 scripts/analytics.py --json          # full machine-readable dump
```

Analytics never run on the retrieval path — retrieval stays <100ms.

### Staged Propagation

New learnings enter at **Stage 0** and earn wider reach by being validated in
real sessions (not by time):

| Stage | Reach | Gate |
|-------|-------|------|
| `stage0_temporary` | session-only (local) | new; confidence 0.3 |
| `stage1_validated` | project | ≥2 validating sessions + confidence > 0.5 |
| `stage2_tested` | global (cross-project, overlapping tech tags) | ≥5 sessions + confidence > 0.7 |
| `stage3_permanent` | global rule, **permanent floor 0.7** | ≥10 sessions + ≥3 projects + confidence > 0.9 |

Each reward signal attributed to an entry also records a `validation_history`
entry (one per session). A throttled `PostToolUse` hook (`promote_stages.py`)
recomputes stages, maps stage→scope (so retrieval reach expands automatically),
and writes promotion proposals to `_proposals.yaml`. Stage 2+ promotions are
flagged for human review unless `auto_propagate: true` (default false).

## Hooks

| Event | Script | Purpose |
|-------|--------|---------|
| `UserPromptSubmit` | `capture.py` | Detect corrections, preferences in user messages |
| `UserPromptSubmit` | `pre_task_gate.py` | Surfaces relevant PAST-FAILURE learnings before work begins (Loop 5 upstream filter) |
| `PostToolUse` | `consolidate.py` | Merge pending learnings into tag files |
| `PostToolUse` (Edit/Write) | `propagate.py` | Scan for similar patterns and suggest propagation |
| `PostToolUse` (Edit/Write) | `bug_capture.py` | Auto-capture bug fixes from code diffs |
| `PostToolUse` (review tools) | `review_capture.py` | Auto-capture findings from code reviews |
| `SessionStart` | `retrieve.py` | Load relevant learnings into context |

## Storage Structure

```
~/.claude/learnings/              # Global tier
  index.yaml                      # Tag registry (loaded every session)
  backend.yaml                    # Backend-tagged learnings
  frontend.yaml                   # Frontend-tagged learnings
  auth.yaml                       # Auth-tagged learnings
  patterns.yaml                   # Cross-cutting patterns
  leafs-config.yaml               # Configuration (on/off toggle)
  pending.yaml                    # Staging area
  _uncategorized.yaml             # Awaiting tag assignment
  _archive.yaml                   # Decayed learnings

<project>/.claude/learnings/      # Project tier (same structure)
```

## Concurrency

Multiple live sessions write `pending.yaml` concurrently (capture appends on
UserPromptSubmit; consolidate drains on PostToolUse). The capture /
consolidate / refine writers are serialized through an exclusive `fcntl` lock
on `pending.yaml.lock` (`storage.pending_lock` / `storage.append_pending`),
`save_pending` is an atomic tmp+`os.replace`, and `reconcile_dup_headers.py`
takes its own exclusive lock on the target file's `<path>.lock` while
repairing — which for `pending.yaml` is the *same* `pending.yaml.lock`
(`reconcile <target>.lock` intentionally equals `storage.pending_lock`'s lock
name; rename neither without the other), so a repair cannot interleave with a
live session's locked append/drain. Hand-appends (agents following user CLAUDE.md instructions) can
still interleave textually — `reconcile_dup_headers.py` detects and repairs
the corruption forms observed to date (duplicate headers, flow-empty
`learnings: []` header variants); it refuses — leaving the file untouched and
exiting 2 — when salvage cannot recover items.

## Learning Format

Each learning stores a v4 trajectory record — the structured context of the
learning event — alongside the actionable rule:

```json
{
  "id": "L001",
  "rule": "Use httpx instead of requests for internal services",
  "type": "preference",
  "tags": ["backend"],
  "scope": "project",
  "confidence": 0.85,
  "task_description": null,
  "agent_approach": null,
  "failure_point": null,
  "failure_type": "wrong_api_or_tool",
  "human_correction": "no, don't use requests, use the http client",
  "resolution": "Switched to httpx client",
  "session_meta": {
    "agent_type": "claude-code",
    "project": "leafs",
    "language_framework": "python",
    "timestamp": "2026-07-05T00:00:00Z"
  }
}
```

`failure_type` is a closed taxonomy:

| Value | Meaning |
|-------|---------|
| `wrong_approach` | Strategy/steps chosen were wrong from the start |
| `wrong_api_or_tool` | Right task, wrong API/library/tool |
| `wrong_syntax` | Right tool, syntax/usage error |
| `wrong_assumption` | Built on a false premise |
| `incomplete_solution` | Correct direction, missing cases |
| `hallucinated_info` | Invented a fact/API that doesn't exist |
| `style_preference` | Worked, but violates convention |
| `other` | Doesn't fit above |

## Propagation Config

Edit `~/.claude/learnings/leafs-config.yaml`:

```json
{
  "propagation_enabled": true,
  "throttle_seconds": 30,
  "max_suggestions": 10,
  "min_old_string_length": 5,
  "scan_timeout_seconds": 5,
  "exclude_dirs": ["node_modules", ".git", ".venv", "__pycache__", "vendor", "dist", "build"]
}
```

Set `propagation_enabled: false` to disable propagation suggestions.

## Auto-Tag Discovery

LeaFS scans your project structure on first run and seeds initial tags:

- `backend/` → backend
- `frontend/` → frontend
- `alembic/`, `models/` → database
- `.github/` → infra
- `tests/` → testing

New tags auto-created when 2+ learnings share a pattern that doesn't fit existing tags.

## Memory Health

Two read-mostly scripts surface and (optionally) clean up memory health. Both
always exit 0 and never raise — safe to run from a hook or cron.

- **`python3 scripts/feedback.py [--apply] [--tier global|project|both] [--json]`**
  — scans for stale lessons (active, older than 30 days, never applied),
  near-duplicate pairs, repeated-pattern skill candidates, and
  expired-provisional learnings. Without `--apply` it only prints a report;
  with `--apply` it sets flagged lessons to `status: stale` with a lineage
  note (deletion is never performed).
- **`python3 scripts/stats.py [--tier global|project|both] [--json]`**
  — read-only dashboard: total learnings, breakdowns by status and lesson
  class, provisional/validated counts, accumulated time saved, total
  applications, and a top-applied leaderboard.

Scheduling these (cron or a Claude Code hook) is an opt-in decision separate
from the scripts themselves.

## Architecture

```
.claude-plugin/
  plugin.json                  # Plugin metadata
  marketplace.json             # Marketplace registry
hooks/
  hooks.json                   # Hook registrations
scripts/
  capture.py                   # Text-based detection + staging
  bug_capture.py               # Auto-capture from bug fix diffs
  review_capture.py            # Auto-capture from code review feedback
  consolidate.py               # Merge + dedup + decay + refinement
  feedback.py                  # Memory-health scan + bounded cleanup (--apply/--json)
  stats.py                     # Read-only memory dashboard (--json)
  propagate.py                 # Pattern propagation scanner
  retrieve.py                  # Context injection
  lib/
    storage.py                 # Core storage: tags, dedup, refinement check
    lifecycle.py               # Metrics, lineage, provisional, validation gate, variants
    feedback.py                # Feedback scanner + apply (stale/dup/skills/expired-provisional)
tests/
  test_bug_capture.py          # Bug capture tests (9)
  test_review_capture.py       # Review capture tests (9)
  test_capture_patterns.py     # Enhanced pattern tests (12)
  test_storage_refinement.py   # Refinement check tests (6)
  test_hooks_registration.py   # Hook wiring tests (9)
```

## License

MIT
