# LeaFS v2: Hybrid Memory Architecture Design

**Version:** 2.0.0
**Created:** 2025-01-06
**Status:** Design Phase

## Executive Summary

LeaFS v2 transforms the plugin from a "YAML-only automatic learning system" into a **hybrid memory architecture** that combines:

1. **Layer A — Structured Machine Memory**: Fast, deduplicated, confidence-tracked YAML/JSON storage (existing LeaFS core)
2. **Layer B — Curated Markdown Memory**: Human-readable, reviewable knowledge in CLAUDE.md, `.claude/rules/`, `.claude/knowledge/`
3. **Layer C — Scoped Agent Memory**: Role-specific persistent memory following Claude Code's agent memory semantics

**Key principle:** LeaFS remains the automatic capture/retrieval engine, while markdown/scoped memory becomes the curated, durable, explainable knowledge layer.

---

## Current Architecture (v1/v2.0.0)

### Storage Model

```
~/.claude/learnings/              # Global tier
  index.yaml                      # Tag registry
  {tag}.yaml                      # Tag files (backend.yaml, frontend.yaml, etc.)
  leafs-config.yaml              # Configuration
  pending.yaml                    # Staging area
  _uncategorized.yaml             # Awaiting tag assignment
  _archive.yaml                   # Decayed learnings

<project>/.claude/learnings/      # Project tier (same structure)
```

### Current Learning Schema

```json
{
  "id": "L001",
  "rule": "Use http client instead of fetch",
  "type": "preference",
  "tags": ["backend"],
  "scope": "project",
  "scope_detail": "api",
  "confidence": 0.85,
  "why": "...",
  "created": "2025-01-01",
  "last_used": "2025-01-05",
  "reinforced": 2,
  "_fingerprint": "md5hash"
}
```

### Hook Architecture

| Event | Script | Purpose |
|-------|--------|---------|
| `UserPromptSubmit` | `capture.py` | Detect corrections/preferences |
| `SessionStart` | `retrieve.py` | Load relevant learnings |
| `PostToolUse` | `consolidate.py` | Merge pending into tag files |
| `PostToolUse` (Edit/Write) | `bug_capture.py` | Auto-capture bug fixes |
| `PostToolUse` (Edit/Write) | `propagate.py` | Suggest similar fixes |
| `PostToolUse` (review tools) | `review_capture.py` | Extract review findings |

### Key Functions (storage.py)

- Tag detection via directory/file patterns
- Scope detection (global vs project)
- Deduplication via fingerprint + Jaccard similarity
- Refinement check for recurrence detection
- Consolidation (pending → tag files)
- Decay (archiving old low-confidence learnings)
- Contextual retrieval by tag

---

## Proposed Architecture (v3.0.0)

### Three-Layer Memory Model

```
┌─────────────────────────────────────────────────────────────────────┐
│                         LAYER A                                       │
│              Structured Machine Memory (YAML/JSON)                   │
│                                                                       │
│  • Fast capture, deduplication, confidence tracking                 │
│  • Recurrence detection, refinement                                   │
│  • Propagation suggestions                                            │
│  • Cheap retrieval for all learnings                                 │
└─────────────────────────────────────────────────────────────────────┘
                              ↓ Promotion (configurable)
┌─────────────────────────────────────────────────────────────────────┐
│                         LAYER B                                       │
│            Curated Markdown Memory (repo-native)                      │
│                                                                       │
│  • CLAUDE.md — high-level project policy                              │
│  • .claude/rules/ — operational rules, workflows                      │
│  • .claude/knowledge/ — durable domain knowledge                     │
│  • Human-readable, git-auditable, reviewable                          │
└─────────────────────────────────────────────────────────────────────┘
                              ↓ Promotion (configurable)
┌─────────────────────────────────────────────────────────────────────┐
│                         LAYER C                                       │
│            Scoped Agent Memory (role-specific)                        │
│                                                                       │
│  • ~/.claude/agent-memory/<agent>/ — user scope                      │
│  • .claude/agent-memory/<agent>/ — project scope                     │
│  • .claude/agent-memory-local/<agent>/ — local scope                  │
│  • MEMORY.md + topic files, low-bloat                                 │
└─────────────────────────────────────────────────────────────────────┘
```

### Enhanced Learning Schema

```json
{
  "id": "L001",
  "rule": "Use http client instead of fetch",
  "type": "preference",
  "scope": "user|project|local",
  "scope_detail": "api/module",
  "domains": ["backend", "http"],
  "tags": ["backend", "http"],
  "confidence": 0.85,
  "evidence": ["user_prompt", "bug_fix"],
  "raw_context": "...",
  "why": "...",
  "created_at": "2025-01-01T12:00:00Z",
  "last_seen_at": "2025-01-05T14:30:00Z",
  "recurrence_count": 2,
  "source_event": "user_prompt|post_tool_use|review_capture|bug_capture|refinement",
  "source_files": ["src/api/routes.py"],
  "agent_targets": ["backend-specialist"],
  "promotion_state": "none|pending|promoted_to_markdown|promoted_to_agent_memory",
  "promotion_targets": ["markdown:knowledge/backend", "agent_memory:backend-specialist"],
  "archived": false,
  "secret_redacted": false,

  "metrics": {
    "applied_count": 0,
    "successes": 0,
    "failures": 0,
    "time_saved_min": 0,
    "last_applied": null
  },
  "derived_from": null,
  "lineage": [{"date": "2025-01-03", "note": "refined after recurrence"}],
  "status": "active",
  "superseded_by": null,
  "provisional": false,
  "provisional_until": null,
  "validated": false,
  "lesson_class": "process",

  "_fingerprint": "md5hash"
}
```

### Lifecycle Fields (SIA-derived)

The fields above the fingerprint adapt patterns from the **Self-Improving Agent
(SIA)** literature to LeaFS' structured model:

- **`metrics`** — explicit evaluation metrics. `applied_count` is distinct from
  `recurrence_count`: recurrence = re-detected at capture; applied = deliberately
  used with an outcome logged. Updated via `record_application()`.
- **`derived_from` / `lineage[]` / `status` / `superseded_by`** — generation
  lineage. A refined learning points at its parent; `status` transitions
  `active → stale → deprecated → superseded`. (`scripts/lib/lifecycle.py`.)
- **`provisional` / `provisional_until` / `validated`** — rollback grace period.
  New learnings enter provisional for `DEFAULT_GRACE_DAYS` (7); the feedback
  agent (`scripts/feedback.py`) clears `provisional` and sets `validated` on
  review. The isolated validation gate in `lifecycle.py`
  (`should_promote` / `validate_proposed`) encodes the "validate before promote"
  rule as pure policy consumed by the feedback agent.
- **`lesson_class`** — `harness` (workflow/skill/process change) vs `weight`
  (tunable config parameter) vs `process` (default). Set at capture via
  `classify_lesson_class()`.
- **`variant_group` / `variant_outcome`** — A/B variant tracking. Competing
  approaches are grouped (`create_variant_group`); outcomes accumulate via
  `record_variant_outcome`; `promote_variant_winner` marks the winner
  `validated` and superscedes losers when every variant has ≥3 applications and
  the success-rate gap is ≥0.20.

### Feedback, Stats & Variants (shipped)

Beyond the field-level patterns above, three scripts operate over the tier:

- **Feedback agent** (`scripts/feedback.py` → `scripts/lib/feedback.py`) — SIA
  pattern 3. `scan_tier` is a pure read that flags stale lessons (active,
  older than `STALE_DAYS=30`, `applied_count==0`), near-duplicate pairs
  (Jaccard ≥ `DEDUP_THRESHOLD=0.8`), skill candidates (a fingerprint on ≥3
  learnings), and expired-provisional learnings. `apply_scan` performs the
  bounded mutations (`status → stale` + a lineage note); deletion is never
  performed. The runner supports `--apply`, `--tier global|project|both`,
  `--json`.
- **Stats / dashboard** (`scripts/stats.py`) — SIA pattern 8. Read-only
  `collect_stats` totals learnings by status/class, provisional/validated
  counts, accumulated time saved, total applications, and a top-applied
  leaderboard. Formatters emit JSON or text; the runner supports `--tier` and
  `--json`. Never mutates, always exits 0.
- **Variants** — `create_variant_group` / `record_variant_outcome` /
  `promote_variant_winner` in `lifecycle.py` (SIA pattern 5), riding the
  existing `superseded` / `validated` fields plus the new
  `variant_group` / `variant_outcome` schema.

All lifecycle fields are additive, null-safe, and backfilled by
`normalize_learning()` / `extend_schema_with_defaults()` and the v2→v3 migration
(`MIGRATION_VERSION = 3`).
```

### Directory Structure

```
~/.claude/
  learnings/                          # Global structured storage (unchanged)
    index.yaml
    {domain}.yaml
    leafs-config.yaml                # Extended config (new settings)
    pending.yaml
    ...
  agent-memory/                      # User-scope agent memory (NEW)
    backend-specialist/
      MEMORY.md
      recent-learnings.md
    docker-specialist/
      MEMORY.md
      docker-gotchas.md
    ...

<project>/.claude/
  learnings/                         # Project structured storage (unchanged)
    index.yaml
    {domain}.yaml
    ...
  rules/                             # NEW — operational rules
    00-memory-operating-model.md
    10-bug-learning-workflow.md
    20-domain-routing.md
    30-memory-file-standards.md
  knowledge/                         # NEW — durable domain knowledge
    README.md
    bugs.md
    patterns.md
    decisions.md
    docker.md
    terraform.md
    kubernetes.md
    backend.md
    testing.md
    cicd.md
  agent-memory/                      # Project-scope agent memory (NEW)
    backend-specialist/
      MEMORY.md
    code-reviewer/
      MEMORY.md
      review-patterns.md
  agent-memory-local/                # Local-scope agent memory (NEW, gitignored)
    personal-notes/
      MEMORY.md
```

### Domain Pack System

Domain packs replace simple tags. Each pack includes:

- Structured learnings for the domain
- Markdown knowledge file
- Related rules
- Agent memory targets
- Retrieval priority

**Supported domains:**
- `docker` — Docker, Docker Compose, containers, images
- `terraform` — Terraform, HCL, providers, state
- `kubernetes` — K8s, manifests, Helm, CRDs
- `backend` — Server code, APIs, business logic
- `fastapi` — FastAPI-specific patterns
- `testing` — Tests, pytest, mocks, fixtures
- `cicd` — CI/CD, GitHub Actions, pipelines
- `frontend` — UI, React, components
- `database` — DB, SQL, ORM, migrations
- `auth` — Auth, sessions, tokens, RBAC
- `general` — Cross-cutting patterns

### Retrieval Pipeline (New)

Layered injection order:

1. **User-level guidance** (if relevant) — from `~/.claude/agent-memory/`
2. **Project policy** — from `CLAUDE.md` and `.claude/rules/`
3. **Domain markdown summaries** — from `.claude/knowledge/{domain}.md`
4. **Structured learnings** — from YAML storage, domain-filtered
5. **Agent memory summaries** — role-specific condensed insights

**Scoring function** for ranking learnings:

```
score = (
  domain_match * 2.0 +
  scope_match * 1.5 +
  (confidence * 0.5) +
  (recurrence_count * 0.2) +
  recency_bonus +
  path_relevance +
  exact_marker_bonus
)
```

### Promotion Pipeline (New)

**Triggers:**
- Confidence threshold reached (default: 0.85)
- Recurrence threshold reached (default: 3)
- Explicit user marker (`remember:`, `note:`)
- Type-based rules (decisions always promote)
- Domain whitelist

**Targets:**
- `CLAUDE.md` — minimal, high-level policy only
- `.claude/rules/{name}.md` — operational rules
- `.claude/knowledge/{domain}.md` — domain knowledge
- `.claude/agent-memory/{agent}/MEMORY.md` — role-specific
- `.claude/agent-memory-local/{agent}/MEMORY.md` — local notes

**Decision engine:**

```python
should_promote = (
  learning.confidence >= config.promotion_confidence_threshold or
  learning.recurrence_count >= config.promotion_recurrence_threshold or
  "remember:" in learning.raw_context or
  learning.type in ["decision", "architectural"]
)

if should_promote:
  target = determine_target(learning)
  if target and not similar_exists_in_target(learning, target):
    promote_to_markdown(learning, target)
```

### Scope Semantics (New)

| Scope | Storage | Promotion Targets | Example |
|-------|---------|-------------------|---------|
| `user` | `~/.claude/learnings/` | `~/.claude/agent-memory/` | "I prefer Playwright for testing" |
| `project` | `.claude/learnings/` | `.claude/rules/`, `.claude/knowledge/` | "This project uses http client, not fetch" |
| `local` | `.claude/learnings-local/` (gitignored) | `.claude/agent-memory-local/` | "My machine has Terraform lock issue" |

---

## Migration Path

### Schema Migration (v2 → v3)

**Strategy:** Additive migration, preserve existing data

1. **Extend learning records** with new fields:
   - Add missing fields with defaults
   - Convert `scope: "global"` → `scope: "user"`
   - Convert `created` → `created_at` (ISO format)
   - Add empty `promotion_state`

2. **Migrate index.yaml**:
   - Add `version: 2`
   - Add new metadata fields

3. **Migrate config**:
   - Preserve existing settings
   - Add new defaults

4. **Create markdown structure** (optional, config-gated):
   - Bootstrap `.claude/rules/` if enabled
   - Bootstrap `.claude/knowledge/` if enabled
   - Create `MEMORY.md` for common agents if enabled

**Migration script:** `scripts/migrate_v2_to_v3.py`

### Backward Compatibility

- Old YAML files remain readable
- New fields optional (null-safe)
- Missing new config values use defaults
- Existing hooks unchanged (new hooks additive)

---

## File-by-File Change Plan

### Core Library Changes

**scripts/lib/storage.py** — Major extension:
- Add new fields to learning schema
- Add scope helpers (`user_scope_dir()`, `project_scope_dir()`, `local_scope_dir()`)
- Add domain detection (`detect_domains()`)
- Add promotion helpers (`should_promote()`, `promotion_targets()`)
- Extend `get_learnings_for_context()` with scoring
- Add markdown I/O helpers
- Add agent memory I/O helpers
- Add secret redaction (`redact_secrets()`)
- Preserve all existing functions

**scripts/lib/promotion.py** — NEW:
- Promotion decision engine
- Markdown rendering functions
- Deduplication against existing markdown
- Agent memory writer

**scripts/lib/retrieval.py** — NEW (extract from storage.py):
- Domain pack loader
- Layered retrieval orchestration
- Scoring and ranking
- Output formatter (compact, prompt-ready)

**scripts/lib/domains.py** — NEW:
- Domain detection rules
- Domain-to-agent mapping
- Domain-to-markdown mapping
- Active domain inference

**scripts/lib/config.py** — NEW (extract from storage.py):
- Extended CONFIG_DEFAULTS
- Config validation
- Config migration helper

### Script Changes

**scripts/capture.py** — Enhance:
- Capture with domain detection
- Capture with scope inference (user/project/local)
- Capture with promotion hints

**scripts/consolidate.py** — Enhance:
- Call promotion pipeline after consolidation
- Tag-based domain routing

**scripts/retrieve.py** — Major refactor:
- Use layered retrieval
- Load domain packs
- Apply scoring
- Inject markdown + agent memory summaries

**scripts/bug_capture.py** — Enhance:
- Domain detection from file paths
- Scope inference

**scripts/review_capture.py** — Enhance:
- Domain detection from review content
- Scope inference

**scripts/propagate.py** — Enhance:
- Domain-aware propagation
- Scope-aware propagation (don't propagate local to project)

**scripts/bootstrap.py** — NEW:
- Initialize markdown structure
- Create rule templates
- Create knowledge templates
- Create agent memory directories

**scripts/migrate_v2_to_v3.py** — NEW:
- Schema migration
- Config migration
- Idempotent (safe to re-run)

### Hook Changes

**hooks/hooks.json** — Add:
- Optional `Stop` hook for promotion summary
- No breaking changes to existing hooks

### Tests

Add new tests:
- `tests/test_promotion.py` — promotion decision engine
- `tests/test_domains.py` — domain detection
- `tests/test_scoped_memory.py` — scope classification
- `tests/test_markdown_io.py` — markdown writing/dedup
- `tests/test_agent_memory.py` — agent memory writer
- `tests/test_retrieval_scoring.py` — retrieval ranking
- `tests/test_secret_redaction.py` — redaction logic
- `tests/test_migration.py` — migration script
- `tests/test_config.py` — extended config

Update existing tests:
- Adapt to new schema fields
- Add scope/domain test cases

### Documentation

**README.md** — Major rewrite:
- New architecture overview
- Three-layer explanation
- Scope semantics
- Domain packs
- Promotion configuration
- Migration guide

**docs/architecture.md** — NEW:
- Detailed architecture diagrams
- Data flow explanations
- Hook timing diagrams

**docs/migration.md** — NEW:
- Step-by-step migration guide
- Rollback procedure
- Troubleshooting

**docs/configuration.md** — NEW:
- All config options
- Example configs
- Tuning guide

**docs/promotion-guide.md** — NEW:
- How promotion works
- How to customize
- Examples per domain

**.claude/rules/** — NEW (optional bootstrap):
- `00-memory-operating-model.md`
- `10-bug-learning-workflow.md`
- `20-domain-routing.md`
- `30-memory-file-standards.md`

**.claude/knowledge/** — NEW (optional bootstrap):
- `README.md`
- `bugs.md`
- `patterns.md`
- `decisions.md`
- `{domain}.md` templates

---

## Configuration Extensions

### New Config Options (leafs-config.yaml)

```yaml
# Existing (unchanged)
propagation_enabled: true
throttle_seconds: 30
max_suggestions: 10
min_old_string_length: 5
scan_timeout_seconds: 5
exclude_dirs: ["node_modules", ".git", ".venv", "__pycache__", "vendor", "dist", "build"]

# NEW: Markdown promotion
markdown_promotion_enabled: false
markdown_bootstrap_enabled: false
promotion_review_mode: "auto"  # auto | manual | off
promotion_confidence_threshold: 0.85
promotion_recurrence_threshold: 3

# NEW: Agent memory
agent_memory_promotion_enabled: false
agent_targets:
  backend: ["backend-specialist"]
  docker: ["docker-specialist"]
  terraform: ["infra-specialist"]
  kubernetes: ["infra-specialist"]
  testing: ["backend-specialist"]
  cicd: ["infra-specialist"]
  database: ["backend-specialist"]
  auth: ["backend-specialist"]

# NEW: Scope
local_scope_enabled: true

# NEW: Retrieval
retrieval_max_items: 50
retrieval_max_chars: 8000
retrieval_mode: "layered"  # layered | simple

# NEW: Secret redaction
secret_redaction_enabled: true
secret_patterns:
  - "(?i)(api[_-]?key|token|password|secret)[\"']?\\s*[:=]\\s*[\"']?[a-z0-9]{32,}"
  - "(?i)bearer\\s+[a-z0-9]{32,}"
```

---

## Risks & Assumptions

### Risks

| Risk | Mitigation |
|------|------------|
| Prompt bloat from too much injection | Strict max_items/max_chars; domain filtering; compact output format |
| Markdown spam from over-promotion | Conservative defaults; promotion_review_mode; deduplication |
 Breaking existing workflows | All changes additive; optional features via config; migration script |
 Git history noise from markdown edits | Config-gated promotion; review mode; deduplication |
 Local memory accidentally committed | .gitignore for agent-memory-local/; docs warn users |
 Performance hit from layered retrieval | Lazy loading; caching; fallback to simple mode |
 Secret leakage | Redaction before storage/promotion; pattern-based detection |
 Scope confusion (user vs project vs local) | Clear docs; inference heuristics with user override |

### Assumptions

- Claude Code hook payload format stable (current events: UserPromptSubmit, SessionStart, PostToolUse, Stop)
- Plugin root available via `${CLAUDE_PLUGIN_ROOT}`
- Python 3 stdlib only (no new dependencies)
- YAML files stored with .yaml extension (actually JSON)
- Users want control over promotion (not automatic by default)

### Dependencies

- None (stdlib only)

### Breaking Changes

None planned. Migration is additive.

---

## Implementation Tasks (Summary)

### Phase 1: Foundation
1. Create branch `feat/v2`
2. Write design document (this file)
3. Implement spec (following BMAD TDD workflow)
4. Get approval

### Phase 2: Core Implementation (TDD)
1. **Domain Detection** — tests + domains.py
2. **Scope Classification** — tests + scope helpers
3. **Extended Schema** — tests + storage.py extensions
4. **Config Extensions** — tests + config.py extraction
5. **Promotion Engine** — tests + promotion.py
6. **Markdown I/O** — tests + markdown helpers
7. **Agent Memory I/O** — tests + agent memory helpers
8. **Retrieval Refactor** — tests + retrieval.py extraction
9. **Capture Enhancements** — tests + capture.py updates
10. **Bootstrap Script** — tests + bootstrap.py

### Phase 3: Integration
1. Hook updates
2. Migration script + tests
3. Documentation updates
4. README rewrite
5. Example markdown structure

### Phase 4: Verification
1. End-to-end testing
2. Migration testing (v2 → v3)
3. Performance testing
4. Security testing (secret redaction)

---

## Success Criteria

- [ ] All existing tests pass
- [ ] New tests cover new functionality (80%+ coverage)
- [ ] Migration script runs without data loss
- [ ] Markdown promotion produces clean, deduplicated output
- [ ] Agent memory files are scoped correctly
- [ ] Secret redaction prevents leakage
- [ ] Retrieval remains fast (<2s for 500 learnings)
- [ ] Prompt injection stays under token limit
- [ ] Documentation is complete and clear
- [ ] User can disable promotion features entirely

---

## Open Questions

1. **Should Stop hook be used for promotion summary?**
   - Pro: Clean end-of-session feedback
   - Con: Adds latency; may not fire if session crashes
   - **Decision:** Make optional via config

2. **Should bootstrap run automatically or require user consent?**
   - Pro: Better onboarding
   - Con: Plugin shouldn't mutate repo without permission
   - **Decision:** Config-gated, disabled by default

3. **How to handle conflicts between markdown and structured memory?**
   - Pro: Markdown as source of truth
   - Con: Structured memory may be more up-to-date
   - **Decision:** Markdown wins; mark structured as conflicting

4. **Should agent memory use MEMORY.md only or also topic files?**
   - Pro: Topic files keep MEMORY.md concise
   - Con: More complex file management
   - **Decision:** MEMORY.md for top learnings, topic files for overflow

---

## Next Steps

1. Review this design document
2. Approve or request changes
3. Create detailed TDD spec following BMAD workflow
4. Implement task-by-task with tests first
5. Migrate existing data
6. Verify and document

---

**Status:** Awaiting Approval
