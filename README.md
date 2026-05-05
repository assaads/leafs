# LeaFS — Auto-Learning System for Claude Code

Tag-indexed automatic learning system that captures corrections, preferences, and patterns from Claude Code sessions and retrieves them contextually. Also suggests propagating fixes across your codebase.

**Works alongside** existing learning systems (claude-reflect, ACE, auto-memory) — no conflicts.

## Quick Install

### Option 1: One-command marketplace add

```bash
claude plugin marketplace add assaads/leafs
```

Then enable:

```
/plugin install leafs@leafs-marketplace
```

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
2. **Consolidate** — Merges captured learnings into tag-indexed YAML files with automatic deduplication
3. **Retrieve** — On session start, loads only relevant learnings based on your current task context
4. **Propagate** — After code edits, scans for similar patterns elsewhere and suggests applying the same change

## Features

- **Fully automatic** — no manual `/reflect` or approval step needed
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

## What Gets Captured

| Signal | Example | Type | Confidence |
|--------|---------|------|------------|
| Explicit | "remember: always use parameterized queries" | preference | 95% |
| Explicit | "note: the auth middleware checks session tokens" | preference | 90% |
| Correction | "no don't use that approach, use useMemo instead" | preference | 85% |
| Correction | "that's wrong, the token check should use <= not <" | bugfix | 80% |
| Positive | "yes exactly, that's right" | reinforcement | 85% |
| Positive | "good catch" | reinforcement | 80% |
| Bug | "the bug in routes.py is wrong, fix it" | bugfix | 70% |

Questions (messages with `?`) are excluded to avoid false positives.

## Hooks

| Event | Script | Purpose |
|-------|--------|---------|
| `UserPromptSubmit` | `capture.py` | Detect corrections and preferences in user messages |
| `PostToolUse` | `consolidate.py` | Merge pending learnings into tag files |
| `PostToolUse` (Edit) | `propagate.py` | Scan for similar patterns and suggest propagation |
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

## Learning Format

Each learning stored with type, scope, and actionable rule:

```json
{
  "id": "L001",
  "rule": "Use http client instead of fetch",
  "type": "preference",
  "tags": ["backend"],
  "scope": "project",
  "scope_detail": "api",
  "confidence": 0.85,
  "raw_context": "no dont use fetch in routes.py, use the http client instead"
}
```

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

## Architecture

```
.claude-plugin/
  plugin.json                  # Plugin metadata
  marketplace.json             # Marketplace registry
hooks/
  hooks.json                   # Hook registrations
scripts/
  capture.py                   # Detection + staging
  consolidate.py               # Merge + dedup + decay
  propagate.py                 # Pattern propagation scanner
  retrieve.py                  # Context injection
  lib/
    storage.py                 # Core storage operations
```

## License

MIT
