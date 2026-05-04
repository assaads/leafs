# LeaFS — Auto-Learning System for Claude Code

Tag-indexed automatic learning system that captures corrections, feedback, and patterns from Claude Code sessions and retrieves them contextually.

**Works alongside** existing learning systems (claude-reflect, ACE, auto-memory) — no conflicts.

## How It Works

```
Capture (Hooks) → Storage (Tag-Indexed YAML) → Retrieval (SessionStart Hook)
```

1. **Capture** — Detects corrections, positive feedback, and explicit "remember:" markers from your messages
2. **Consolidate** — Merges captured learnings into tag-indexed YAML files with automatic deduplication
3. **Retrieve** — On session start, loads only relevant learnings based on your current task context

## Features

- **Fully automatic** — no manual `/reflect` or approval step needed
- **Tag-indexed** — learnings grouped by topic (backend, frontend, auth, testing, etc.)
- **Contextual retrieval** — only loads learnings relevant to your current task
- **Two-tier storage** — global learnings (`~/.claude/learnings/`) + project learnings (`.claude/learnings/`)
- **Auto-tag discovery** — new tags created automatically when patterns emerge
- **Deduplication** — similar learnings merged, not duplicated
- **Decay** — old low-confidence unreinforced learnings auto-archived
- **Zero dependencies** — Python stdlib only, no pip installs

## Installation

### Option 1: As a Claude Code Plugin (recommended)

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
        "path": "/path/to/leafs"
      }
    }
  }
}
```

Replace `/path/to/leafs` with the actual path where you cloned this repo.

### Option 2: Direct Installation

1. Clone this repo to a permanent location:
   ```bash
   git clone https://github.com/assaads/leafs.git ~/.claude/plugins/cache/leafs
   ```

2. Add to `~/.claude/settings.json`:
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

3. Restart Claude Code.

## What Gets Captured

| Signal | Example | Confidence |
|--------|---------|------------|
| Explicit | "remember: always use parameterized queries" | 95% |
| Explicit | "note: the auth middleware checks session tokens" | 90% |
| Correction | "no don't use that approach, use useMemo instead" | 85% |
| Correction | "that's wrong, the token check should use <= not <" | 80% |
| Positive | "yes exactly, that's right" | 85% |
| Positive | "good catch" | 80% |
| Bug | "the bug in routes.py is wrong, fix it" | 70% |

Questions (messages with `?`) are excluded to avoid false positives.

## Storage Structure

```
~/.claude/learnings/              # Global tier
  index.yaml                      # Tag registry (loaded every session)
  backend.yaml                    # Backend-tagged learnings
  frontend.yaml                   # Frontend-tagged learnings
  auth.yaml                       # Auth-tagged learnings
  patterns.yaml                   # Cross-cutting patterns
  pending.yaml                    # Staging area
  _uncategorized.yaml             # Awaiting tag assignment
  _archive.yaml                   # Decayed learnings

<project>/.claude/learnings/      # Project tier (same structure)
```

## Learning Format

Each learning stored as:
```json
{
  "id": "L001",
  "rule": "Token expiry check must use <= not <",
  "why": "Edge case: token created at exact expiry second was accepted",
  "tags": ["backend", "auth", "token"],
  "scope": "project",
  "confidence": 0.9,
  "reinforced": 2,
  "created": "2026-05-04"
}
```

## Auto-Tag Discovery

LeaFS scans your project structure on first run and seeds initial tags:

- `backend/` → backend
- `frontend/` → frontend
- `alembic/`, `models/` → database
- `.github/` → infra
- `tests/` → testing

New tags auto-created when 2+ learnings share a pattern that doesn't fit existing tags.

## Hooks

| Event | Script | Purpose |
|-------|--------|---------|
| `UserPromptSubmit` | `capture.py` | Detect corrections in user messages |
| `PostToolUse` | `consolidate.py` | Merge pending into tag files |
| `SessionStart` | `retrieve.py` | Load relevant learnings into context |

## Architecture

```
.claude-plugin/plugin.json    # Plugin metadata
hooks/hooks.json              # Hook registrations
scripts/
  capture.py                  # Detection + staging
  consolidate.py              # Merge + dedup + decay
  retrieve.py                 # Context injection
  lib/
    storage.py                # Core storage operations
```

## License

MIT
