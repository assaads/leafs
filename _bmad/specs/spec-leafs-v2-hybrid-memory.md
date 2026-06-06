---
title: 'LeaFS v2 Hybrid Memory System'
type: 'feature'
created: '2025-01-06'
status: 'done'
baseline_commit: '035e686391efb013e59d6c4aa0654e6d4c291bd1'
context: ['docs/leafs-v2-hybrid-memory-design.md']
---

## Intent

**Problem:** LeaFS v2 stores all learnings in structured YAML only. High-value insights remain trapped in machine-readable format, lack auditability in git, and don't integrate with Claude Code's native memory layers (CLAUDE.md, rules/, scoped agent memory). Users can't easily review, edit, or share learned knowledge.

**Approach:** Transform LeaFS into a hybrid memory system with three layers: (A) structured machine memory for fast capture/deduplication, (B) curated markdown memory for human-readable durable knowledge, and (C) scoped agent memory for role-specific learning. LeaFS remains the automatic capture/retrieval engine; markdown/scoped memory becomes the curated, explainable layer. Promote high-signal learnings to markdown/agent memory via configurable pipeline.

## Boundaries & Constraints

**Always:**
- Preserve backward compatibility with existing YAML storage
- Keep all changes additive (no breaking changes)
- Use Python stdlib only (no new dependencies)
- Follow existing code style (scripts/lib/storage.py patterns)
- Markdown promotion and agent memory features are opt-in via config
- Local scope storage (agent-memory-local/) must be gitignored

**Ask First:**
- Default confidence threshold for promotion (0.85)
- Default recurrence threshold for promotion (3)
- Whether to bootstrap markdown structure automatically
- Domain-to-agent mapping for agent memory promotion

**Never:**
- Store raw secrets, API keys, tokens, or passwords
- Automatically mutate repos without user consent (markdown_promotion_enabled=false by default)
- Dump all learnings into markdown (promote only high-signal)
- Make generic dumps to every agent memory (role-specific only)
- Exceed retrieval token limits (enforce max_items/max_chars)

## Code Map

- `hooks/hooks.json` -- Hook registration (add Stop hook optionally)
- `scripts/lib/storage.py` -- Core storage: extend schema, add scope/domain helpers, secret redaction
- `scripts/lib/promotion.py` -- NEW: Promotion decision engine, markdown rendering, agent memory writer
- `scripts/lib/domains.py` -- NEW: Domain detection, domain-to-agent mapping
- `scripts/lib/config.py` -- NEW: Extract config from storage.py, add new options
- `scripts/lib/retrieval.py` -- NEW: Layered retrieval, scoring, ranking
- `scripts/capture.py` -- Add domain detection, scope inference, promotion hints
- `scripts/consolidate.py` -- Trigger promotion after consolidation
- `scripts/retrieve.py` -- Use layered retrieval, load domain packs, inject markdown summaries
- `scripts/bug_capture.py` -- Add domain detection, scope inference
- `scripts/review_capture.py` -- Add domain detection, scope inference
- `scripts/propagate.py` -- Make scope/domain-aware
- `scripts/bootstrap.py` -- NEW: Initialize markdown structure, agent memory directories
- `scripts/migrate_v2_to_v3.py` -- NEW: Schema migration script

## Tasks & Acceptance

**Execution (TDD — tests first, always):**

**Domain Detection Foundation:**
- [x] `tests/test_domains.py` -- test: detect domains from file paths (docker, terraform, kubernetes, backend, testing, cicd, frontend, database, auth, general), detect domains from prompt text, map domains to agent targets, infer active domains from context
- [x] `scripts/lib/domains.py` -- implement: domain detection rules, domain-to-agent mapping, active domain inference -- core domain pack system

**Scope Classification:**
- [x] `tests/test_scoped_memory.py` -- test: classify scope (user/project/local) from context, resolve correct storage paths per scope, prevent local scope from committing to git
- [x] `scripts/lib/storage.py` -- implement: scope helpers (user_scope_dir, project_scope_dir, local_scope_dir), scope inference logic -- three-tier scope separation

**Extended Schema & Config:**
- [x] `tests/test_storage_schema.py` -- test: new learning fields (scope, domains, promotion_state, etc.), migration from v2 schema, default values for missing fields
- [x] `tests/test_config.py` -- test: extended config defaults, validation, agent targets mapping
- [x] `scripts/lib/config.py` -- implement: extract config from storage.py, add new config options (markdown_promotion_enabled, promotion thresholds, etc.), config validation -- extended configuration model
- [x] `scripts/lib/storage.py` -- implement: extend learning schema with new fields, add timestamp conversion (created→created_at), preserve backward compatibility -- enhanced learning model

**Secret Redaction:**
- [x] `tests/test_secret_redaction.py` -- test: detect and redact API keys, tokens, passwords, Bearer tokens, preserve learning structure after redaction
- [x] `scripts/lib/storage.py` -- implement: secret pattern detection, redaction function, mark learning as secret_redacted -- security safeguard

**Promotion Engine:**
- [x] `tests/test_promotion.py` -- test: promotion decision (confidence threshold, recurrence threshold, type-based, explicit markers), promotion target determination, markdown deduplication, agent memory target mapping
- [x] `scripts/lib/promotion.py` -- implement: promotion decision engine, markdown rendering (CLAUDE.md, rules/, knowledge/), agent memory writer, deduplication against existing markdown -- markdown promotion pipeline

**Retrieval Layered:**
- [x] `tests/test_retrieval.py` -- test: domain pack loading, layered retrieval order, scoring function (domain match, scope match, confidence, recency, recurrence), compact output formatting
- [x] `scripts/lib/retrieval.py` -- implement: domain pack loader, layered retrieval orchestration, scoring and ranking, compact formatter -- upgraded retrieval pipeline

**Capture Enhancements:**
- [ ] `tests/test_capture_domains.py` -- test: capture with domain detection, capture with scope inference, capture with promotion hints
- [ ] `scripts/capture.py` -- implement: domain detection integration, scope inference integration, add promotion hints to captured learnings -- enhanced capture

**Consolidation & Retrieve Updates:**
- [ ] `tests/test_consolidation_promotion.py` -- test: promotion triggered after consolidation, learning marked as promoted
- [ ] `scripts/consolidate.py` -- implement: call promotion pipeline after consolidation, update promotion_state -- integration
- [ ] `tests/test_retrieve_layered.py` -- test: retrieve uses layered retrieval, markdown summaries injected, agent memory loaded
- [ ] `scripts/retrieve.py` -- implement: use retrieval lib, load domain packs, inject markdown + agent memory summaries -- integration

**Bug/Review Capture & Propagation:**
- [ ] `tests/test_bug_capture_domains.py` -- test: bug capture with domain detection from file paths, scope inference
- [ ] `scripts/bug_capture.py` -- implement: domain detection from file paths, scope inference -- domain-aware bug capture
- [ ] `tests/test_review_capture_domains.py` -- test: review capture with domain detection from content
- [ ] `scripts/review_capture.py` -- implement: domain detection from review content -- domain-aware review capture
- [ ] `tests/test_propagate_scoped.py` -- test: propagation respects scope (local→project blocked), domain-aware propagation
- [ ] `scripts/propagate.py` -- implement: scope checking before propagation, domain filtering -- scope-aware propagation

**Bootstrap & Migration:**
- [x] `tests/test_bootstrap.py` -- test: bootstrap creates .claude/rules/ structure, bootstrap creates .claude/knowledge/ structure, bootstrap creates agent-memory directories, bootstrap respects config gates
- [x] `scripts/bootstrap.py` -- implement: markdown structure initialization, rule templates, knowledge templates, agent memory directory creation, config-gated execution -- optional initialization helper
- [x] `tests/test_migration.py` -- test: v2→v3 schema migration, config migration, idempotency, no data loss
- [x] `scripts/migrate_v2_to_v3.py` -- implement: schema migration, config migration, rollback safety -- backward compatibility

**Acceptance Criteria:**
- Given an existing LeaFS v2 installation with learnings, when migration script runs, then all learnings preserved with new fields populated, old files remain readable
- Given a learning with confidence 0.9 and recurrence 3, when promotion runs and enabled, then learning promoted to appropriate markdown file and marked as promoted
- Given docker-related work, when session starts, then docker domain pack loaded and docker knowledge injected
- Given a user correction "use http client not fetch", when captured, then learning tagged with backend domain, scoped appropriately, promotion hint added
- Given a secret in captured text, when learning stored, then secret redacted and learning marked as secret_redacted
- Given local-scope learning, when propagation runs, then no propagation suggested outside local scope
- Given markdown promotion disabled, when consolidation runs, then no markdown files created or modified
- Given 1000 learnings across domains, when retrieval runs for backend work, then only backend-relevant learnings injected under token limit

## Design Notes

**Domain Pack Design:** Each domain (docker, terraform, kubernetes, backend, testing, cicd, frontend, database, auth, general) has associated YAML learnings, optional markdown knowledge file, agent memory targets, and retrieval priority. Domain detection uses file paths, prompt text, and directory patterns. Multiple domains can be active for a single task.

**Scope Semantics:** User scope = personal cross-project preferences stored in ~/.claude/. Project scope = repo-shared learnings in .claude/. Local scope = personal project-specific notes in .claude/learnings-local/ (gitignored). Scope inference uses project name, "this project" phrase, environment-specific keywords.

**Promotion Decision:** Learning promotes if: confidence >= threshold (0.85), recurrence >= threshold (3), type is decision/architectural, or contains explicit marker ("remember:"). Targets determined by domain mapping and scope. Markdown deduplicated against existing entries by fingerprint similarity.

**Retrieval Scoring:** score = domain_match*2 + scope_match*1.5 + confidence*0.5 + recurrence*0.2 + recency_bonus + path_relevance. Results sorted, limited by max_items/max_chars.

**Migration Strategy:** Additive only. Old schema fields preserved. New fields added with defaults. Timestamp format converted. Config merged with new defaults. Idempotent migration script safe to re-run.

## Verification

**Commands:**
- `python3 -m pytest tests/ -v` -- expected: all tests pass (45 existing + 20+ new)
- `python3 scripts/migrate_v2_to_v3.py && python3 -m pytest tests/test_migration.py` -- expected: migration tests pass
- `python3 scripts/bootstrap.py --dry-run` -- expected: shows what would be created without creating

**Manual checks:**
- Inspect .claude/knowledge/ after bootstrap — expected: template files created
- Inspect .claude/agent-memory/ after promotion — expected: MEMORY.md files with concise learnings
- Check .gitignore includes .claude/agent-memory-local/ and .claude/learnings-local/
- Test retrieval with docker work — expected: docker knowledge injected, no frontend
- Test redaction with secret text — expected: markdown shows [REDACTED] not raw secret
