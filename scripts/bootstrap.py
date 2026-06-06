"""Bootstrap script for LeaFS v2 markdown structure.

Creates initial .claude/rules/ and .claude/knowledge/ structure.
"""

import os
from scripts.lib.config import load_config


RULE_TEMPLATES = {
    "00-memory-operating-model.md": """# Memory Operating Model

LeaFS v2 uses a hybrid memory architecture with three layers:

1. **Structured Machine Memory** (YAML) — Fast capture, deduplication, confidence tracking
2. **Curated Markdown Memory** (this directory) — Human-readable, reviewable knowledge
3. **Scoped Agent Memory** (../agent-memory/) — Role-specific learning

## Scope

- `user` = personal cross-project preferences
- `project` = repo-shared learnings
- `local` = personal project-specific notes (gitignored)

## Promotion

High-signal learnings are automatically promoted from structured storage to these markdown files.
""",

    "10-bug-learning-workflow.md": """# Bug Learning Workflow

When a bug is fixed, LeaFS automatically:

1. **Captures** the fix pattern from code diffs
2. **Normalizes** it into a learning with context
3. **Detects recurrence** if similar bugs appear
4. **Refines** the learning pattern if it recurs
5. **Promotes** high-value patterns to markdown

## Manual Capture

To manually add a bug learning:
1. Run capture with explicit context
2. Tag with relevant domain (docker, backend, etc.)
3. LeaFS will handle consolidation and promotion
""",

    "20-domain-routing.md": """# Domain Routing

LeaFS routes learnings to domain-specific knowledge:

- `docker.md` — Container, compose, image patterns
- `terraform.md` — HCL, providers, state patterns
- `kubernetes.md` — Manifests, Helm, ingress patterns
- `backend.md` — API, server, business logic patterns
- `testing.md` — Pytest, mocks, fixtures patterns
- `cicd.md` — Workflows, pipelines, CI patterns

## Active Domains

Only active domains (based on changed files) are injected during retrieval.
""",

    "30-memory-file-standards.md": """# Memory File Standards

## Format

- One learning per bullet point
- Include ID for traceability: `- [L001] rule text`
- Keep entries concise and actionable
- Add type badges: `[pref]`, `[fix]`, `[pattern]`

## Metadata

Include short context when helpful:
```
- [L001|fix] Add null check before access (auth) — Prevents NPE in middleware
```

## Deduplication

Similar entries are automatically merged. Manual edits are preserved.
""",
}

KNOWLEDGE_TEMPLATES = {
    "README.md": """# Knowledge Base

This directory contains domain-specific knowledge extracted from the codebase.

Each file represents a domain and contains:
- High-value patterns learned from bugs and fixes
- Architectural decisions and rationale
- Domain-specific best practices

## Files
""",
    "bugs.md": """# Bug Patterns

Common bug patterns and their fixes.
""",
    "patterns.md": """# Design Patterns

Reusable design patterns and conventions.
""",
    "decisions.md": """# Architectural Decisions

Key technical decisions and their rationale.
""",
    "docker.md": """# Docker

Container patterns and Docker conventions.
""",
    "terraform.md": """# Terraform

Infrastructure as code patterns.
""",
    "kubernetes.md": """# Kubernetes

K8s deployment and configuration patterns.
""",
    "backend.md": """# Backend

API, server, and business logic patterns.
""",
    "testing.md": """# Testing

Test patterns and conventions.
""",
    "cicd.md": """# CI/CD

Pipeline and automation patterns.
""",
}

AGENT_MEMORY_TEMPLATE = """# Agent Memory

This file contains condensed knowledge for the {agent} agent.

## Recent Learnings

<!-- High-signal learnings will be added here automatically -->

## Scope

This memory contains role-specific knowledge relevant to {agent} tasks.
"""


def bootstrap_markdown_structure(project_root, enabled=None):
    """Bootstrap markdown structure for project.

    Args:
        project_root: Path to project root
        enabled: Whether to enable (None = check config)

    Returns:
        True if bootstrapped, False if skipped
    """
    if enabled is None:
        config = load_config()
        enabled = config.get("markdown_bootstrap_enabled", False)

    if not enabled:
        return False

    # Create directories
    rules_dir = os.path.join(project_root, ".claude", "rules")
    knowledge_dir = os.path.join(project_root, ".claude", "knowledge")
    os.makedirs(rules_dir, exist_ok=True)
    os.makedirs(knowledge_dir, exist_ok=True)

    # Create rule files (skip if exists)
    for fname, content in RULE_TEMPLATES.items():
        fpath = os.path.join(rules_dir, fname)
        if not os.path.exists(fpath):
            with open(fpath, "w") as f:
                f.write(content)

    # Create knowledge files (skip if exists)
    for fname, content in KNOWLEDGE_TEMPLATES.items():
        fpath = os.path.join(knowledge_dir, fname)
        if not os.path.exists(fpath):
            with open(fpath, "w") as f:
                f.write(content)

    return True


def bootstrap_agent_memory_directories(project_root, enabled=None):
    """Bootstrap agent memory directories.

    Args:
        project_root: Path to project root
        enabled: Whether to enable (None = check config)

    Returns:
        True if bootstrapped, False if skipped
    """
    if enabled is None:
        config = load_config()
        enabled = config.get("agent_memory_promotion_enabled", False)

    if not enabled:
        return False

    # Create agent memory directories
    agents = [
        "docker-specialist",
        "infra-specialist",
        "backend-specialist",
        "frontend-specialist",
        "code-reviewer",
    ]

    for agent in agents:
        agent_dir = os.path.join(project_root, ".claude", "agent-memory", agent)
        os.makedirs(agent_dir, exist_ok=True)

        # Create MEMORY.md
        memory_path = os.path.join(agent_dir, "MEMORY.md")
        if not os.path.exists(memory_path):
            with open(memory_path, "w") as f:
                f.write(AGENT_MEMORY_TEMPLATE.format(agent=agent))

    return True


def bootstrap_all(project_root, dry_run=False):
    """Bootstrap all structure.

    Args:
        project_root: Path to project root
        dry_run: If True, only report what would be created

    Returns:
        Dict with results
    """
    if dry_run:
        return {
            "rules": list(RULE_TEMPLATES.keys()),
            "knowledge": list(KNOWLEDGE_TEMPLATES.keys()),
            "agents": ["docker-specialist", "infra-specialist", "backend-specialist"],
        }

    rules_ok = bootstrap_markdown_structure(project_root, enabled=True)
    agents_ok = bootstrap_agent_memory_directories(project_root, enabled=True)

    return {
        "rules_bootstrapped": rules_ok,
        "agents_bootstrapped": agents_ok,
    }
