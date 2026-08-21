"""
LeaFS — Tag-Indexed Auto-Learning System: Storage Operations

Core storage library for reading/writing tag-indexed learning files.

Tag files are stored as JSON (written by _write_file). ``pending.yaml`` is
hand-authored YAML (humans/AI append ``  - rule:`` items per CLAUDE.md), so
load_pending/save_pending use yaml.safe_load/yaml.safe_dump — NOT the JSON
helpers. yaml.safe_load parses both YAML and JSON, so legacy JSON pending
files still read correctly. (Bug B fix; see ~/leafs-corruption-postmortem.md.)
"""

import fcntl
import hashlib
import json
import os
import re
import glob as _glob
import shutil
import yaml  # pending.yaml is YAML; safe_load parses YAML + JSON (stdlib json.load drops YAML tiers)
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path


class PendingCorruptError(ValueError):
    """pending.yaml is structurally corrupt (dup header or parse drift).

    Raised by load_pending instead of silently last-key-wins-ing a duplicate
    `learnings:` block. Users repair with `scripts/reconcile_dup_headers.py`.
    """

# ---------------------------------------------------------------------------
# Tag detection rules
# ---------------------------------------------------------------------------
TAG_RULES = {
    "backend": ["backend/", "server/", "api/", "app/", "alembic/"],
    "frontend": ["frontend/", "src/app/", "components/", "pages/", "styles/"],
    "database": ["alembic/", "migrations/", "models/", "*.sql"],
    "auth": ["auth/", "clerk", "session", "token", "password"],
    "testing": ["test_", "tests/", "spec/", "__tests__/"],
    "infra": ["docker", "deploy", "render", ".github/", "ci", "cd"],
    "config": ["config", "settings", ".env", "ini"],
    "patterns": [],  # cross-cutting fallback
}

# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------

def global_learnings_dir():
    """Return ~/.claude/learnings/ — the global tier directory."""
    env_dir = os.environ.get("LEAFS_LEARNINGS_DIR")
    if env_dir:
        return env_dir
    return os.path.join(os.path.expanduser("~"), ".claude", "learnings")


def project_learnings_dir(project_root=None):
    """Return <project>/.claude/learnings/ or None if no project root."""
    if project_root is None:
        return None
    d = os.path.join(project_root, ".claude", "learnings")
    return d if os.path.isdir(d) else None


# ---------------------------------------------------------------------------
# Three-tier scope system
# ---------------------------------------------------------------------------

# Constant indicating local scope storage should be gitignored
LOCAL_SCOPE_GITIGNORED = True


def user_scope_dir():
    """Return ~/.claude/learnings/ — user scope storage path.

    User scope is for personal cross-project preferences and habits.
    """
    return global_learnings_dir()


def project_scope_dir(project_root):
    """Return <project>/.claude/learnings/ — project scope storage path.

    Project scope is for repo-shared learnings.

    Args:
        project_root: Path to project root directory

    Returns:
        Path to project learnings directory, or None if no project_root
    """
    if project_root is None:
        return None
    d = os.path.join(project_root, ".claude", "learnings")
    return d


def local_scope_dir(project_root):
    """Return <project>/.claude/learnings-local/ — local scope storage path.

    Local scope is for personal project-specific notes that should be gitignored.

    Args:
        project_root: Path to project root directory

    Returns:
        Path to local learnings directory, or None if no project_root
    """
    if project_root is None:
        return None
    d = os.path.join(project_root, ".claude", "learnings-local")
    return d


def classify_scope(text, project_root=None):
    """Classify learning scope as user, project, or local.

    Args:
        text: Learning text to analyze
        project_root: Optional project root path for context

    Returns:
        One of: "user", "project", "local"
    """
    if not text:
        return "user" if project_root is None else "project"

    text_lower = text.lower()

    # Local scope indicators (environment-specific, personal machine issues)
    local_signals = [
        "my machine",
        "my laptop",
        "on my",
        "local environment",
        "local docker",
        "local daemon",
        "terraform lock issue",
    ]
    for signal in local_signals:
        if signal in text_lower:
            return "local"

    # User scope indicators (cross-project preferences)
    user_signals = [
        "i prefer",
        "i always use",
        "in all my projects",
        "my preference",
    ]
    for signal in user_signals:
        if signal in text_lower:
            return "user"

    # Project scope indicators (project-specific patterns)
    if project_root:
        project_name = os.path.basename(os.path.abspath(project_root)).lower()
        project_signals = [
            "this project",
            "our project",
            project_name,
        ]
        for signal in project_signals:
            if signal in text_lower:
                return "project"
        # Default to project when project_root exists
        return "project"

    # Default to user when no project context
    return "user"


def resolve_storage_path(scope, project_root=None):
    """Resolve storage path based on scope.

    Args:
        scope: One of "user", "project", "local"
        project_root: Optional project root path

    Returns:
        Storage directory path, or None if scope cannot be resolved
    """
    if scope == "user":
        return user_scope_dir()
    elif scope == "project":
        return project_scope_dir(project_root)
    elif scope == "local":
        return local_scope_dir(project_root)
    else:
        return None


# ---------------------------------------------------------------------------
# Schema constants and normalization (v3 extended learning model)
# ---------------------------------------------------------------------------

# Valid learning type values
LEARNING_TYPE_VALUES = [
    "preference",
    "bugfix",
    "pattern",
    "reinforcement",
    "decision",
    "workaround",
]

# Valid scope values
SCOPE_VALUES = ["user", "project", "local"]

# Valid promotion state values
PROMOTION_STATE_VALUES = [
    "none",
    "pending",
    "promoted_to_markdown",
    "promoted_to_agent_memory",
]

# Valid source event values
SOURCE_EVENT_VALUES = [
    "user_prompt",
    "post_tool_use",
    "review_capture",
    "bug_capture",
    "refinement",
]

# Valid lifecycle status values (SIA pattern 2: generation lineage)
STATUS_VALUES = ["active", "stale", "deprecated", "superseded"]

# Valid lesson class values (SIA pattern 7: harness vs weight distinction)
# harness = workflow / skill / process change
# weight  = tunable config parameter (timeout, retries, model)
# process = general procedural lesson (default)
LESSON_CLASS_VALUES = ["harness", "weight", "process"]

# Valid A/B variant outcome values (SIA pattern 5: A/B variant tracking)
VARIANT_OUTCOME_VALUES = ["undecided", "winner", "loser"]

# v4 trajectory protocol: categorized failure type (WHAT went wrong).
# Distinct from failure_step_category (WHERE in the chain) added in Plan 05.
FAILURE_TYPE_VALUES = [
    "wrong_approach",
    "wrong_api_or_tool",
    "wrong_syntax",
    "wrong_assumption",
    "incomplete_solution",
    "hallucinated_info",
    "style_preference",
    "other",
]


def normalize_learning(learning):
    """Normalize a v2/v2.0 learning to v3 schema.

    Converts old field names to new ones and adds default values
    for new v3 fields.

    Args:
        learning: Existing learning dict (v2 format)

    Returns:
        Normalized learning dict with all v3 fields
    """
    normalized = dict(learning)  # Copy to avoid mutating original

    # Convert scope: "global" → "user"
    if normalized.get("scope") == "global":
        normalized["scope"] = "user"

    # Convert tags to domains (keep both for backward compat)
    if "tags" in normalized and "domains" not in normalized:
        normalized["domains"] = normalized.get("tags", []).copy()

    # Convert "created" to "created_at" (ISO format with time)
    if "created" in normalized and "created_at" not in normalized:
        created_str = normalized.get("created", "")
        try:
            # Parse date only format
            dt = datetime.strptime(created_str, "%Y-%m-%d")
            normalized["created_at"] = dt.strftime("%Y-%m-%dT00:00:00Z")
        except (ValueError, TypeError):
            # If already ISO or invalid, keep as-is or default
            normalized["created_at"] = created_str or datetime.utcnow().strftime("%Y-%m-%dT00:00:00Z")

    # Convert "last_used" to "last_seen_at"
    if "last_used" in normalized and "last_seen_at" not in normalized:
        normalized["last_seen_at"] = normalized.pop("last_used")

    # Convert "reinforced" to "recurrence_count"
    if "reinforced" in normalized and "recurrence_count" not in normalized:
        normalized["recurrence_count"] = normalized.pop("reinforced")

    # Add new v3 fields with defaults
    normalized.setdefault("domains", normalized.get("tags", []))
    normalized.setdefault("type", "preference")  # Default type
    normalized.setdefault("scope_detail", "")
    normalized.setdefault("evidence", [])
    normalized.setdefault("raw_context", normalized.get("why", ""))
    normalized.setdefault("created_at", datetime.utcnow().strftime("%Y-%m-%dT00:00:00Z"))
    normalized.setdefault("last_seen_at", datetime.utcnow().strftime("%Y-%m-%dT00:00:00Z"))
    normalized.setdefault("recurrence_count", 0)
    normalized.setdefault("source_event", "user_prompt")
    normalized.setdefault("source_files", [])
    normalized.setdefault("agent_targets", [])
    normalized.setdefault("promotion_state", "none")
    normalized.setdefault("promotion_targets", [])
    normalized.setdefault("archived", False)
    normalized.setdefault("secret_redacted", False)

    # Lifecycle fields (SIA-derived)
    # Metrics (pattern 1): applied_count is distinct from recurrence_count —
    # recurrence = re-detected at capture; applied = deliberately used + outcome logged.
    if "metrics" not in normalized or not isinstance(normalized.get("metrics"), dict):
        normalized["metrics"] = {
            "applied_count": 0,
            "successes": 0,
            "failures": 0,
            "time_saved_min": 0,
            "last_applied": None,
        }
    else:
        m = normalized["metrics"]
        m.setdefault("applied_count", 0)
        m.setdefault("successes", 0)
        m.setdefault("failures", 0)
        m.setdefault("time_saved_min", 0)
        m.setdefault("last_applied", None)

    # Lineage (pattern 2)
    normalized.setdefault("derived_from", None)
    normalized.setdefault("lineage", [])
    normalized.setdefault("status", "active")
    normalized.setdefault("superseded_by", None)

    # Provisional / rollback grace period (pattern 6)
    normalized.setdefault("provisional", False)
    normalized.setdefault("provisional_until", None)
    normalized.setdefault("validated", False)

    # Lesson class (pattern 7)
    normalized.setdefault("lesson_class", "process")

    # A/B variant tracking (pattern 5)
    normalized.setdefault("variant_group", None)
    normalized.setdefault("variant_outcome", "undecided")

    # v4 trajectory protocol (structured learning event)
    normalized.setdefault("task_description", None)
    normalized.setdefault("agent_approach", None)
    normalized.setdefault("failure_point", None)
    normalized.setdefault("human_correction", None)
    normalized.setdefault("resolution", None)

    # failure_type is a closed enum — coerce unknowns to "other"
    ft = normalized.get("failure_type")
    if ft is None:
        normalized["failure_type"] = None
    elif ft not in FAILURE_TYPE_VALUES:
        normalized["failure_type"] = "other"

    # session_meta block — backfill subkeys + timestamp from created_at
    sm = normalized.get("session_meta")
    if not isinstance(sm, dict):
        sm = {}
    sm.setdefault("agent_type", None)
    sm.setdefault("project", None)
    sm.setdefault("language_framework", None)
    sm.setdefault("timestamp", normalized.get("created_at"))
    normalized["session_meta"] = sm

    # v4 staged propagation: stage + validation_history
    vh = normalized.get("validation_history")
    if not isinstance(vh, list):
        normalized["validation_history"] = []
    # Compute stage from data when not explicitly set
    if not normalized.get("stage"):
        try:
            from .stages import compute_stage  # relative: works in hook ctx (lib.storage) AND tests (scripts.lib.storage)
            normalized["stage"] = compute_stage(normalized)
        except Exception:
            normalized.setdefault("stage", "stage0_temporary")

    # Ensure scope is valid
    if normalized.get("scope") not in SCOPE_VALUES:
        normalized["scope"] = "user"

    return normalized


def migrate_v2_to_v3_learning(learning):
    """Migrate a v2 learning record to v3 format.

    This is a specific migration helper that handles the v2→v3 transition.
    Use this for data migration scripts.

    Args:
        learning: v2 learning dict

    Returns:
        v3 learning dict
    """
    return normalize_learning(learning)


def extend_schema_with_defaults(learning):
    """Extend a partial learning record with default values.

    Use this when creating new learnings to ensure all fields exist.

    Args:
        learning: Partial learning dict

    Returns:
        Learning dict with all v3 fields populated
    """
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    extended = {
        "id": learning.get("id"),
        "rule": learning.get("rule", ""),
        "type": learning.get("type", "preference"),
        "scope": learning.get("scope", "project"),
        "scope_detail": learning.get("scope_detail", ""),
        "domains": learning.get("domains", learning.get("tags", [])),
        "tags": learning.get("tags", learning.get("domains", [])),  # Keep both
        "confidence": learning.get("confidence", 0.5),
        "evidence": learning.get("evidence", []),
        "raw_context": learning.get("raw_context", learning.get("why", "")),
        "why": learning.get("why", ""),
        "created_at": learning.get("created_at", now),
        "last_seen_at": learning.get("last_seen_at", now),
        "recurrence_count": learning.get("recurrence_count", 0),
        "source_event": learning.get("source_event", "user_prompt"),
        "source_files": learning.get("source_files", []),
        "agent_targets": learning.get("agent_targets", []),
        "promotion_state": learning.get("promotion_state", "none"),
        "promotion_targets": learning.get("promotion_targets", []),
        "archived": learning.get("archived", False),
        "secret_redacted": learning.get("secret_redacted", False),
        # Lifecycle fields (SIA-derived)
        "metrics": learning.get("metrics") if isinstance(learning.get("metrics"), dict) else {
            "applied_count": 0,
            "successes": 0,
            "failures": 0,
            "time_saved_min": 0,
            "last_applied": None,
        },
        "derived_from": learning.get("derived_from"),
        "lineage": learning.get("lineage", []),
        "status": learning.get("status", "active"),
        "superseded_by": learning.get("superseded_by"),
        "provisional": learning.get("provisional", False),
        "provisional_until": learning.get("provisional_until"),
        "validated": learning.get("validated", False),
        "lesson_class": learning.get("lesson_class", "process"),
        # v4 trajectory protocol
        "task_description": learning.get("task_description"),
        "agent_approach": learning.get("agent_approach"),
        "failure_point": learning.get("failure_point"),
        "failure_type": learning.get("failure_type"),
        "human_correction": learning.get("human_correction"),
        "resolution": learning.get("resolution"),
        "session_meta": learning.get("session_meta") if isinstance(learning.get("session_meta"), dict) else {},
        "stage": learning.get("stage", "stage0_temporary"),
        "validation_history": learning.get("validation_history")
            if isinstance(learning.get("validation_history"), list) else [],
        # A/B variant tracking (SIA pattern 5)
        "variant_group": learning.get("variant_group"),
        "variant_outcome": learning.get("variant_outcome", "undecided"),
    }

    # Preserve any unknown fields
    for k, v in learning.items():
        if k not in extended:
            extended[k] = v

    return extended


# ---------------------------------------------------------------------------
# Secret redaction
# ---------------------------------------------------------------------------

# Secret patterns for redaction (regex patterns)
SECRET_PATTERNS = [
    r"(?i)(api[_-]?key|token|password|secret)[\"']?\s*[:=]\s*[\"']?[a-z0-9]{8,}",
    r"(?i)bearer\s+[a-z0-9]{20,}",
    r"(?i)sk-[a-z0-9]{20,}",  # OpenAI-style keys
    r"(?i)ghp_[a-z0-9]{20,}",  # GitHub PATs
    r"(?i)xoxb-[0-9]{10,}",  # Slack bot tokens
    r"(?i)AKIA[0-9A-Z]{16,}",  # AWS access keys
    r"(?i)ya9\.[a-z0-9]{20,}",  # Google OAuth
]


def redact_secrets(text, return_modified=False, is_learning=False):
    """Redact secrets from text.

    Args:
        text: Text to redact
        return_modified: If True, return (modified, result) tuple
        is_learning: If True, treat input as learning dict and mark secret_redacted

    Returns:
        Redacted text, or (modified, text) tuple if return_modified=True
    """
    if is_learning and isinstance(text, dict):
        # Redact secrets in learning fields
        learning = dict(text)
        modified = False

        # Check rule field
        rule = learning.get("rule", "")
        redacted_rule = _redact_text(rule)
        if redacted_rule != rule:
            learning["rule"] = redacted_rule
            modified = True

        # Check why/raw_context + v4 trajectory text fields
        for field in ["why", "raw_context", "human_correction",
                      "resolution", "task_description", "agent_approach"]:
            value = learning.get(field, "")
            redacted_value = _redact_text(value)
            if redacted_value != value:
                learning[field] = redacted_value
                modified = True

        # Mark as redacted if any secrets found
        if modified:
            learning["secret_redacted"] = True

        return learning if not return_modified else (True, learning)

    # Regular text redaction
    redacted = _redact_text(text)
    modified = redacted != text

    if return_modified:
        return (modified, redacted)
    return redacted


def _redact_text(text):
    """Internal: Apply all secret patterns to text.

    Args:
        text: Text to redact

    Returns:
        Redacted text
    """
    if not text:
        return text

    result = text
    for pattern in SECRET_PATTERNS:
        result = re.sub(pattern, "[REDACTED]", result)

    return result


def ensure_dir(path):
    """mkdir -p equivalent. Never raises."""
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Low-level I/O
# ---------------------------------------------------------------------------

def _read_file(path):
    """Read JSON file, return dict or {} on any failure."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError, ValueError):
        return {}


def _write_file(path, data):
    """Write formatted JSON. Never raises."""
    try:
        ensure_dir(os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Index operations
# ---------------------------------------------------------------------------

def load_index(tier_dir):
    """Load index.yaml from tier directory."""
    return _read_file(os.path.join(tier_dir, "index.yaml"))


def save_index(tier_dir, index):
    """Write index.yaml to tier directory."""
    index["last_updated"] = datetime.utcnow().strftime("%Y-%m-%d")
    _write_file(os.path.join(tier_dir, "index.yaml"), index)


def update_index_tag(index, tag_name, file_name, count, summary):
    """Add or update a tag entry in the index."""
    index.setdefault("version", 1)
    index.setdefault("tags", {})
    index["tags"][tag_name] = {
        "file": file_name,
        "count": count,
        "summary": summary,
    }
    return index


# ---------------------------------------------------------------------------
# Tag file operations
# ---------------------------------------------------------------------------

def load_tag_file(tier_dir, tag_file):
    """Load a tag file (e.g. backend.yaml) from tier directory."""
    return _read_file(os.path.join(tier_dir, tag_file))


def save_tag_file(tier_dir, tag_data):
    """Write a tag file. tag_data must include 'tag' key for filename."""
    tag_name = tag_data.get("tag", "unknown")
    file_name = f"{tag_name}.yaml"
    _write_file(os.path.join(tier_dir, file_name), tag_data)
    return file_name


# ---------------------------------------------------------------------------
# Pending learnings (staging area before consolidation)
# ---------------------------------------------------------------------------

def load_pending(tier_dir):
    """Load pending.yaml — list of unconsolidated learnings.

    pending.yaml is hand-authored YAML, so this uses yaml.safe_load (NOT the
    JSON _read_file helper, which silently returns {} for YAML -> Bug B).
    yaml.safe_load also parses JSON, so legacy JSON pending files still read.
    Returns [] on missing/empty/unparseable.

    Raises PendingCorruptError if the file has a duplicate top-level
    `learnings:` header or parse drift (safe_load sees != text -rule: count).
    This refuses the PyYAML last-key-wins data-loss trap (Bug A). Repair with
    scripts/reconcile_dup_headers.py.
    """
    path = os.path.join(tier_dir, "pending.yaml")
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return []
    # P1/P2: an empty/whitespace-only file is a crash-truncation, not
    # corruption — return [] per the documented contract. Strip a leading
    # UTF-8 BOM first so a BOM-prefixed valid YAML file doesn't false-trip
    # the column-0 header count (BOM makes `learnings:` not start at col 0).
    text = text.lstrip("﻿").lstrip()
    if not text:
        return []
    # Structural guard BEFORE parsing-for-use: refuse corrupt input loudly.
    # check_pending_invariant is a YAML-block-format guard (counts
    # `learnings:` column-0 headers + `- rule:` text items). It does not apply
    # to legacy JSON-format pending files (`{"learnings": [...]}`), which
    # yaml.safe_load also parses; for JSON we rely on safe_load directly and
    # only run the dup-header/drift guard on YAML text.
    #
    # P2: run the invariant on the BOM-stripped `text` directly (importing the
    # pure text helpers) rather than the path-based check_pending_invariant,
    # because the path-based guard re-reads the file with encoding="utf-8"
    # which preserves a BOM as a literal ﻿ — the BOM then defeats the
    # column-0 header count (0 headers) even though the file is valid YAML.
    if not text.startswith("{"):
        try:
            from .safe_pending import count_top_headers, count_rule_items
            headers = count_top_headers(text)
            if headers != 1:
                raise PendingCorruptError(
                    f"{path}: expected 1 top-level `learnings:` header, "
                    f"got {headers}. Repair with: "
                    f"python3 scripts/reconcile_dup_headers.py '{path}'"
                )
            try:
                _seen = len((yaml.safe_load(text) or {}).get("learnings") or [])
            except yaml.YAMLError as e:
                raise PendingCorruptError(f"{path}: yaml parse error: {e}")
            _counted = count_rule_items(text)
            if _seen != _counted:
                raise PendingCorruptError(
                    f"{path}: safe_load sees {_seen} entries but text has "
                    f"{_counted} `- rule:` items. Repair with: "
                    f"python3 scripts/reconcile_dup_headers.py '{path}'"
                )
        except PendingCorruptError:
            raise
        except ImportError:
            # If the guard module is unavailable, fall through to the parser
            # (do not hard-block on a missing dependency).
            pass
    else:
        # CR-D1: JSON-format pending. The YAML-block guard above does not apply,
        # but a duplicate top-level `learnings` key is the same last-key-wins
        # data-loss class (json/yaml.safe_load keep only the last block). Detect
        # it via object_pairs_hook (returns pairs as a list instead of collapsing
        # into a dict) and refuse it loudly.
        try:
            import json
            pairs = json.JSONDecoder(object_pairs_hook=list).decode(text)
            if isinstance(pairs, list):
                dup = [k for k, _ in pairs if k == "learnings"]
                if len(dup) > 1:
                    raise PendingCorruptError(
                        f"{path}: duplicate top-level `learnings` key in JSON "
                        f"({len(dup)} occurrences). Repair with: "
                        f"python3 scripts/reconcile_dup_headers.py '{path}'"
                    )
        except PendingCorruptError:
            raise
        except (ValueError, json.JSONDecodeError):
            # Not valid JSON — fall through to yaml.safe_load, which handles
            # both YAML and JSON and returns [] on unparseable input below.
            pass
    try:
        data = yaml.safe_load(text)
    except (OSError, yaml.YAMLError):
        return []
    if not isinstance(data, dict):
        return []
    learnings = data.get("learnings", [])
    return learnings if isinstance(learnings, list) else []


@contextmanager
def pending_lock(tier_dir):
    """Exclusive cross-process lock serializing pending.yaml read-modify-write.

    Two live sessions run capture (append) and consolidate (drain) hooks
    concurrently; the unlocked load→append→save race lost lessons and produced
    dup-header / flow-empty+indented corruption (2026-08-16, twice, live).
    """
    ensure_dir(tier_dir)
    lock_path = os.path.join(tier_dir, "pending.yaml.lock")
    try:
        fh = open(lock_path, "a+")
        fcntl.flock(fh, fcntl.LOCK_EX)
    except OSError:
        # Cannot open/flock the lock file (e.g. read-only tier dir). Degrade
        # to UNLOCKED mode instead of raising — this preserves the pre-lock
        # failure envelope, where save_pending silently no-ops on read-only
        # dirs. (Also note: reconcile_dup_headers locks the same
        # `pending.yaml.lock` name — do not rename either side.)
        yield
        return
    try:
        yield
    finally:
        fh.close()  # closing releases the flock


def append_pending(tier_dir, learning):
    """Append one learning under the exclusive lock (atomic vs other sessions).

    Returns the new pending list length. Write failures are silent: if the
    disk is unwritable, save_pending's never-raise contract swallows the
    OSError (there is no failure channel) and the returned length reflects
    the in-memory append, not a confirmed disk write.
    """
    with pending_lock(tier_dir):
        pending = load_pending(tier_dir)
        pending.append(learning)
        save_pending(tier_dir, pending)
        return len(pending)


def save_pending(tier_dir, learnings):
    """Write pending.yaml with list of learnings (YAML, single header).

    Atomic (tmp + fsync + os.replace): concurrent readers never observe a
    truncated file, and the tmp file is best-effort unlinked if the dump or
    replace fails (no debris). Never raises (OSError swallowed).
    """
    path = os.path.join(tier_dir, "pending.yaml")
    tmp = path + f".tmp-{os.getpid()}"
    try:
        ensure_dir(os.path.dirname(path))
        with open(tmp, "w", encoding="utf-8") as f:
            yaml.safe_dump(
                {"learnings": learnings},
                f,
                sort_keys=False,
                allow_unicode=True,
                default_flow_style=False,
            )
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Uncategorized learnings (auto-promoted to new tag files)
# ---------------------------------------------------------------------------

def load_uncategorized(tier_dir):
    """Load _uncategorized.yaml."""
    return _read_file(os.path.join(tier_dir, "_uncategorized.yaml"))


def save_uncategorized(tier_dir, data):
    """Write _uncategorized.yaml."""
    _write_file(os.path.join(tier_dir, "_uncategorized.yaml"), data)


# ---------------------------------------------------------------------------
# ID generation
# ---------------------------------------------------------------------------

def generate_id(tier_dir):
    """Generate the next sequential learning ID (L001, L002, ...).

    Scans ALL tag files + pending + uncategorized to find the max existing ID.
    """
    max_num = 0
    pattern = re.compile(r"^L(\d+)$")

    def _scan_learnings(learnings):
        nonlocal max_num
        for l in learnings:
            lid = l.get("id", "")
            m = pattern.match(lid)
            if m:
                max_num = max(max_num, int(m.group(1)))

    # Scan all .yaml files in tier_dir
    try:
        for fname in os.listdir(tier_dir):
            if not fname.endswith(".yaml"):
                continue
            data = _read_file(os.path.join(tier_dir, fname))
            if "learnings" in data:
                _scan_learnings(data["learnings"])
    except OSError:
        pass

    return f"L{max_num + 1:03d}"


# ---------------------------------------------------------------------------
# Deduplication
# ---------------------------------------------------------------------------

def learning_fingerprint(rule):
    """MD5-based fingerprint for dedup. Returns hex string."""
    normalized = re.sub(r"\s+", " ", rule.strip().lower())
    return hashlib.md5(normalized.encode("utf-8")).hexdigest()


def _word_set(text):
    """Extract a set of meaningful words from text."""
    return set(re.findall(r"[a-z0-9_]+", text.lower()))


def _jaccard_similarity(set_a, set_b):
    """Jaccard similarity between two sets."""
    if not set_a or not set_b:
        return 0.0
    intersection = len(set_a & set_b)
    union = len(set_a | set_b)
    return intersection / union if union > 0 else 0.0


def find_similar(learnings, rule, threshold=0.8):
    """Find a similar learning in the list.

    Returns (index, similarity) or None.
    Uses fingerprint exact match first, then word overlap.
    """
    fp = learning_fingerprint(rule)
    rule_words = _word_set(rule)

    best_idx = None
    best_sim = 0.0

    for i, l in enumerate(learnings):
        existing_rule = l.get("rule", "")

        # Exact fingerprint match
        if l.get("_fingerprint") == fp:
            return (i, 1.0)

        # Word overlap similarity
        existing_words = _word_set(existing_rule)
        sim = _jaccard_similarity(rule_words, existing_words)

        if sim > best_sim:
            best_sim = sim
            best_idx = i

    if best_sim >= threshold:
        return (best_idx, best_sim)

    return None


# ---------------------------------------------------------------------------
# Refinement check
# ---------------------------------------------------------------------------

def refinement_check(tier_dir, rule, why, threshold=0.6):
    """Check if a similar learning exists and whether it needs refinement.

    Searches all tag files and pending at a lower threshold than dedup.
    Returns None if no similar learning found.
    Returns ("refine", existing_learning) if similar but insufficient.
    Returns ("skip", existing_learning) if existing rule would have prevented.
    """
    # Whole body under the exclusive pending lock: the pending read-modify-write
    # (load -> conditional reinforce -> save back) must not interleave with a
    # concurrent append_pending / consolidate_pending (2026-08-16 race).
    with pending_lock(tier_dir):
        from datetime import datetime, timezone

        all_learnings = []
        tag_data_cache = {}  # tag_file -> tag_data (avoid TOCTOU re-load)

        # Collect from tag files
        index = load_index(tier_dir)
        for tag_info in index.get("tags", {}).values():
            tag_file = tag_info.get("file", "")
            if tag_file:
                tag_data = load_tag_file(tier_dir, tag_file)
                tag_data_cache[tag_file] = tag_data
                for i, learning in enumerate(tag_data.get("learnings", [])):
                    all_learnings.append(("tag", tag_file, learning, i))

        # Collect from pending
        pending = load_pending(tier_dir)
        for i, learning in enumerate(pending):
            all_learnings.append(("pending", None, learning, i))

        if not all_learnings:
            return None

        # Find similar at lower threshold
        rules_only = [l[2] for l in all_learnings]
        similar = find_similar(rules_only, rule, threshold=threshold)

        if similar is None:
            return None

        idx, sim_score = similar
        source, tag_file, existing, entry_idx = all_learnings[idx]

        # Check if existing rule would have prevented the current issue
        existing_words = _word_set(existing.get("rule", ""))
        new_context_words = _word_set(why + " " + rule)

        overlap = len(existing_words & new_context_words)
        coverage = overlap / len(existing_words) if existing_words else 0

        if coverage >= 0.5:
            # Same concept area — existing rule should have caught this but didn't
            old_conf = existing.get("confidence", 0.5)
            existing["confidence"] = min(1.0, old_conf + 0.10)
            old_why = existing.get("why", "")
            # Cap why field growth — keep last refinement only
            refined_marker = " [Refined:"
            if refined_marker in old_why:
                base_why = old_why[:old_why.index(refined_marker)]
            else:
                base_why = old_why
            existing["why"] = base_why + f" [Refined: bug recurred despite learning — {why}]"
            existing["last_used"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            existing["reinforced"] = existing.get("reinforced", 0) + 1

            if len(rule) > len(existing.get("rule", "")):
                existing["rule"] = rule

            # Save back using cached tag_data (no re-load)
            if source == "tag" and tag_file:
                td = tag_data_cache[tag_file]
                if 0 <= entry_idx < len(td.get("learnings", [])):
                    td["learnings"][entry_idx] = existing
                save_tag_file(tier_dir, td)
            elif source == "pending":
                if 0 <= entry_idx < len(pending):
                    pending[entry_idx] = existing
                save_pending(tier_dir, pending)

            return ("refine", existing)
        else:
            return ("skip", existing)


# ---------------------------------------------------------------------------
# Tag detection
# ---------------------------------------------------------------------------

def detect_tags(file_paths=None, tool_name=None, error_pattern=None, text=None):
    """Detect relevant tags from various signals. Returns sorted list of tags."""
    detected = set()
    signals = []

    if file_paths:
        signals.extend(file_paths)
    if tool_name:
        signals.append(tool_name)
    if error_pattern:
        signals.append(error_pattern)
    if text:
        signals.append(text)

    combined = " ".join(str(s) for s in signals).lower()

    for tag, patterns in TAG_RULES.items():
        if tag == "patterns":
            continue
        for pat in patterns:
            pat_lower = pat.lower()
            # Glob-style wildcard matching
            if "*" in pat_lower:
                regex = re.compile(re.escape(pat_lower).replace(r"\*", ".*"))
                if regex.search(combined):
                    detected.add(tag)
                    break
            elif pat_lower in combined:
                detected.add(tag)
                break

    # If nothing matched, use patterns as fallback
    if not detected and text:
        detected.add("patterns")

    return sorted(detected) if detected else ["patterns"]


# ---------------------------------------------------------------------------
# Scope detection
# ---------------------------------------------------------------------------

def detect_scope(text, project_root=None):
    """Determine if a learning is project-scoped or global.

    Returns "project" if project_root is provided and text references
    project-local concepts; otherwise "global".
    """
    if not project_root:
        return "global"

    project_name = os.path.basename(os.path.abspath(project_root)).lower()
    text_lower = text.lower() if text else ""

    # Heuristics suggesting project scope
    project_signals = [
        project_name in text_lower,
        "this project" in text_lower,
        "our" in text_lower,
        ".env" in text_lower,
        "render" not in text_lower,
        "docker" not in text_lower,
    ]

    # If most signals are project-local
    if sum(project_signals) >= 2:
        return "project"
    return "global"


# ---------------------------------------------------------------------------
# Consolidation
# ---------------------------------------------------------------------------

def _generate_summary(learnings):
    """Generate a short summary string from a list of learnings."""
    if not learnings:
        return ""
    # Extract first few words from each rule, combine into a summary
    keywords = []
    for l in learnings[:8]:
        rule = l.get("rule", "")
        words = re.findall(r"[A-Za-z_]{3,}", rule)
        keywords.extend(words[:4])
    # Deduplicate while preserving order
    seen = set()
    unique = []
    for w in keywords:
        w_lower = w.lower()
        if w_lower not in seen:
            seen.add(w_lower)
            unique.append(w)
    return ", ".join(unique[:12]) if unique else ""


def _promote_uncategorized(tier_dir, index, uncategorized, idx):
    """Promote an uncategorized learning to its own tag file.

    Moves the learning from _uncategorized into a new/existing tag file
    based on its detected tags.
    """
    learning = uncategorized["learnings"].pop(idx)

    # Determine target tag
    tags = learning.get("tags", [])
    target_tag = tags[0] if tags else "patterns"

    tag_file_name = f"{target_tag}.yaml"
    tag_data = load_tag_file(tier_dir, tag_file_name)

    tag_data.setdefault("tag", target_tag)
    tag_data.setdefault("auto", True)
    tag_data.setdefault("learnings", [])

    # Add learning with fingerprint
    learning["_fingerprint"] = learning_fingerprint(learning.get("rule", ""))
    tag_data["learnings"].append(learning)

    save_tag_file(tier_dir, tag_data)

    # Update index
    count = len(tag_data["learnings"])
    summary = _generate_summary(tag_data["learnings"])
    update_index_tag(index, target_tag, tag_file_name, count, summary)

    return target_tag


def _backup_pending(tier_dir, keep=5):
    """Snapshot pending.yaml to pending.yaml.bak-<ts>, rotate to `keep` newest.

    Returns the backup path string, or None if there was no pending.yaml to
    back up. Never raises.
    """
    # P5: clamp keep to >= 1 so a caller passing keep=0 cannot delete the
    # backup just created for the current operation (default 5; this only
    # prevents the foot-gun where keep=0 would remove ALL backups and return
    # a path that no longer exists).
    keep = max(keep, 1)
    path = os.path.join(tier_dir, "pending.yaml")
    if not os.path.exists(path):
        return None
    stamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S-%f")
    bak = path + f".bak-{stamp}"
    try:
        shutil.copy2(path, bak)
    except OSError:
        return None
    # P4: rotate by the filename stamp (bak-<ts>) lexicographically, NOT by
    # mtime — copy2 copies the source's mtime onto each .bak-* file, so all
    # backups share near-identical mtimes and the rotation is non-
    # deterministic (may delete the newest). The filename stamp is monotonic
    # and stable.
    try:
        backups = sorted(_glob.glob(path + ".bak-*"))
        for old in backups[:-keep]:
            os.remove(old)
    except OSError:
        pass
    return bak


def _reconcile_drain(placed_count, removed_count):
    """Verify the drain persisted every removed entry (reinforcement-aware).

    `consolidate_pending` increments `placed_count` on BOTH placement branches:
    append (new learning) and reinforcement (fingerprint match increments
    `reinforced`/`confidence` in place — does NOT grow the learnings list).
    The previous tag-file-count-delta check missed reinforcements (delta 0 for
    a removed=1) and false-positive wedged the queue on every run. Explicit
    placement counting is accurate for both branches.

    Returns (ok, message). NOTE: with the batched transactional drain, a
    genuine write-loss (save_tag_file silently dropped the write) is caught
    earlier by `_verify_writes` (CR-D3 re-read check); this helper is now the
    second-line placement/removed sanity check.
    """
    if placed_count != removed_count:
        return False, (f"drain reconciliation failed: removed {removed_count} "
                       f"from pending but {placed_count} placed into tag files")
    return True, ""


def _verify_writes(tier_dir, tag_cache):
    """CR-D3: re-read each touched tag file and confirm the persisted learnings
    count matches the in-memory count we intended to write.

    `save_tag_file` wraps `_write_file` which SILENTLY swallows OSError and
    never raises — so an in-memory `placed_count` was already incremented
    regardless of what reached disk. The previous reconcile (placed==removed)
    could not detect a silent truncation. Since the batched drain now writes
    each tag file exactly once, this re-read is cheap and unambiguous: compare
    `len(reloaded.learnings)` to the in-memory `len(tag_cache[tag].learnings)`
    we just wrote. Returns (ok, message).
    """
    for tag, tag_data in tag_cache.items():
        intended = len(tag_data.get("learnings", []))
        reloaded = load_tag_file(tier_dir, f"{tag}.yaml")
        persisted = len(reloaded.get("learnings", []))
        if persisted != intended:
            return False, (f"write-loss detected for tag '{tag}': intended "
                           f"{intended} learnings on disk but reloaded "
                           f"{persisted}")
    return True, ""


def _restore_tag_snapshots(tier_dir, tag_snapshots):
    """CR-D4: restore every touched tag file to its pre-drain state, making the
    drain a true transaction with a durable undo.

    `tag_snapshots[tag] = (pre_drain_bytes_or_None, pre_drain_count)`. If the
    snapshot bytes are None the tag file did not exist before this drain (we
    created it) -> delete it. Otherwise write the bytes back verbatim. Errors
    are best-effort (mirror _backup_pending's swallow-OSError philosophy) but
    we re-attempt every file rather than aborting the rollback midway.
    """
    for tag, (pre_bytes, _pre_count) in tag_snapshots.items():
        path = os.path.join(tier_dir, f"{tag}.yaml")
        try:
            if pre_bytes is None:
                # We created this file during the drain; remove it to restore
                # the pre-drain "did not exist" state.
                if os.path.exists(path):
                    os.remove(path)
            else:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(pre_bytes)
        except OSError:
            pass


def consolidate_pending(tier_dir):
    """Merge all pending learnings into appropriate tag files.

    Applies deduplication and auto-promotion. The drain is a BATCHED
    TRANSACTIONAL write:

    - CR-D2 (perf): placements accumulate in-memory per tag (`tag_cache`);
      each tag file is written ONCE after the loop (one _generate_summary +
      one save_tag_file per tag), not once per append.
    - CR-D3 (correctness): after the batched writes, each touched tag file is
      re-read and its persisted learnings count is checked against what we
      intended (`_verify_writes`). This catches a silent save_tag_file
      write-loss that the in-memory placed_count could not see.
    - CR-D4 (atomicity): each touched tag file is snapshotted BEFORE the
      drain mutates it; on ANY failure (write-loss, reconcile mismatch, or a
      raised save_tag_file mid-batch), ALL touched tag files are restored
      from their snapshots AND pending.yaml is restored from its backup, then
      a RuntimeError is raised. The drain is fully undoable — a retry will
      not double-append or double-reinforce.
    """
    # Whole drain under the exclusive pending lock: the load->drain->save span
    # (including the CR-D4 rollback that restores pending.yaml from its backup)
    # must not interleave with a concurrent append_pending — an append landing
    # between load and the queue-emptying save would be silently drained unread
    # (2026-08-16 lost-update race). Coarser lock, but every pending.yaml write
    # site in this function is covered.
    with pending_lock(tier_dir):
        pending = load_pending(tier_dir)  # may raise PendingCorruptError (Task C)
        if not pending:
            return

        before_count = len(pending)
        backup_path = _backup_pending(tier_dir)

        index = load_index(tier_dir)
        index.setdefault("tags", {})

        remaining = []
        # placed_count: reinforcement-aware placement counter (append + reinforce).
        placed_count = 0
        # CR-D2: accumulate per-tag state in memory; write once per tag after loop.
        tag_cache = {}
        # CR-D4: snapshot each touched tag file's pre-drain bytes for rollback.
        # tag -> (pre_drain_bytes_or_None, pre_drain_count)
        tag_snapshots = {}

        from scripts.lib.governance import classify, enforce_preference_scope

        def _touch(tag):
            """Lazily load + snapshot a tag the first time this drain mutates it."""
            if tag in tag_cache:
                return
            tag_data = load_tag_file(tier_dir, f"{tag}.yaml")
            tag_data.setdefault("tag", tag)
            tag_data.setdefault("auto", True)
            tag_data.setdefault("learnings", [])
            tag_cache[tag] = tag_data
            # Snapshot the raw pre-drain bytes once (None => file did not exist).
            path = os.path.join(tier_dir, f"{tag}.yaml")
            try:
                if os.path.exists(path):
                    with open(path, "r", encoding="utf-8") as f:
                        pre_bytes = f.read()
                    pre_count = len(tag_data.get("learnings", []))
                else:
                    pre_bytes = None
                    pre_count = 0
            except OSError:
                pre_bytes = None
                pre_count = 0
            tag_snapshots[tag] = (pre_bytes, pre_count)

        for learning in pending:
            tags = learning.get("tags", detect_tags(text=learning.get("rule", "")))
            learning["tags"] = tags

            # v4 governance: quality scoring, one-off detection, preference scope, stage.
            # enforce_stage skips scope-override for preferences so governance's
            # preference-scope (Plan 03) survives. Order matches Plan 07 Task 3.
            try:
                from .stages import enforce_stage
                learning = enforce_preference_scope(learning)
                learning = classify(learning)
                learning = enforce_stage(learning)
            except Exception:
                pass

            # Add fingerprint
            learning["_fingerprint"] = learning_fingerprint(learning.get("rule", ""))

            # Try each detected tag (mutate tag_cache only — NO writes in the loop).
            placed = False
            for tag in tags:
                _touch(tag)
                tag_data = tag_cache[tag]
                existing_learnings = tag_data["learnings"]
                similar = find_similar(existing_learnings, learning.get("rule", ""))

                if similar is not None:
                    # Reinforce existing learning in place (learnings list does
                    # NOT grow — count it as a placement so reconcile matches).
                    idx, sim = similar
                    existing = existing_learnings[idx]
                    existing["reinforced"] = existing.get("reinforced", 0) + 1
                    current_conf = existing.get("confidence", 0.5)
                    existing["confidence"] = min(1.0, current_conf + 0.05)
                    existing["last_used"] = datetime.utcnow().strftime("%Y-%m-%d")
                    if len(learning.get("why", "")) > len(existing.get("why", "")):
                        existing["why"] = learning["why"]
                    placed = True
                    placed_count += 1
                    break
                else:
                    # Append new learning to the in-memory tag state.
                    tag_data["learnings"].append(learning)
                    placed = True
                    placed_count += 1
                    break

            if not placed:
                remaining.append(learning)

        # --- CR-D2 batched write phase: one save + summary + index per tag. -----
        failure_msg = None
        try:
            for tag, tag_data in tag_cache.items():
                tag_file_name = f"{tag}.yaml"
                save_tag_file(tier_dir, tag_data)
                count = len(tag_data["learnings"])
                summary = _generate_summary(tag_data["learnings"])
                update_index_tag(index, tag, tag_file_name, count, summary)
        except Exception as exc:
            # A raised save_tag_file (or any mid-batch failure) triggers the
            # transactional rollback below (CR-D4).
            failure_msg = f"batched tag write raised: {exc!r}"

        # --- CR-D3 write-loss verification (re-read each touched tag). ----------
        if failure_msg is None:
            ok, msg = _verify_writes(tier_dir, tag_cache)
            if not ok:
                failure_msg = msg

        # --- placement/removed sanity check (reinforcement-aware). -------------
        if failure_msg is None:
            removed_count = before_count - len(remaining)
            ok, msg = _reconcile_drain(placed_count, removed_count)
            if not ok:
                failure_msg = msg

        # --- CR-D4 atomic rollback on any failure. -----------------------------
        if failure_msg is not None:
            # Restore every touched tag file to its pre-drain state, then restore
            # pending.yaml from its backup, then surface the failure loud.
            _restore_tag_snapshots(tier_dir, tag_snapshots)
            if backup_path and os.path.exists(backup_path):
                try:
                    with open(backup_path, "rb") as bf:
                        backup_bytes = bf.read()
                    dst = os.path.join(tier_dir, "pending.yaml")
                    tmp = dst + f".tmp-{os.getpid()}"
                    with open(tmp, "wb") as tf:
                        tf.write(backup_bytes)
                    os.replace(tmp, dst)  # atomic restore — no torn pending.yaml
                except OSError:
                    pass
            raise RuntimeError(failure_msg)

        # Success: persist the drained pending + updated index.
        save_pending(tier_dir, remaining)
        save_index(tier_dir, index)


# ---------------------------------------------------------------------------
# Decay
# ---------------------------------------------------------------------------

def run_decay(tier_dir, max_age_days=30, min_confidence=0.5):
    """Archive old, low-confidence learnings.

    Learnings older than max_age_days with confidence below min_confidence
    are removed from their tag files.
    """
    now = datetime.utcnow()
    cutoff = now - timedelta(days=max_age_days)
    index = load_index(tier_dir)
    index.setdefault("tags", {})

    try:
        filenames = os.listdir(tier_dir)
    except OSError:
        return

    for fname in filenames:
        if not fname.endswith(".yaml") or fname in ("index.yaml", "pending.yaml", "_uncategorized.yaml"):
            continue

        tag_data = _read_file(os.path.join(tier_dir, fname))
        learnings = tag_data.get("learnings", [])
        if not learnings:
            continue

        kept = []
        for l in learnings:
            created_str = l.get("created", "")
            confidence = l.get("confidence", 0.5)
            reinforced = l.get("reinforced", 0)

            try:
                created = datetime.strptime(created_str, "%Y-%m-%d")
            except (ValueError, TypeError):
                # Can't parse date — keep it
                kept.append(l)
                continue

            # Keep if: recently used, high confidence, reinforced, or not old enough
            if reinforced >= 3:
                kept.append(l)
                continue

            if confidence >= min_confidence:
                kept.append(l)
                continue

            if created >= cutoff:
                kept.append(l)
                continue

            # Decay this learning — don't add to kept
            pass

        if len(kept) != len(learnings):
            tag_data["learnings"] = kept
            _write_file(os.path.join(tier_dir, fname), tag_data)

            # Update index
            tag_name = tag_data.get("tag", fname.replace(".yaml", ""))
            count = len(kept)
            summary = _generate_summary(kept)
            update_index_tag(index, tag_name, fname, count, summary)

    save_index(tier_dir, index)


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------

def get_learnings_for_context(tier_dir, relevant_tags=None):
    """Get formatted learnings string for context injection.

    If relevant_tags is provided, only returns learnings matching those tags.
    Otherwise returns all learnings from the index.
    """
    index = load_index(tier_dir)
    tags = index.get("tags", {})
    if not tags:
        return ""

    lines = []

    for tag_name, tag_info in sorted(tags.items()):
        # Filter by relevant tags if specified
        if relevant_tags and tag_name not in relevant_tags:
            continue

        tag_file = tag_info.get("file", f"{tag_name}.yaml")
        tag_data = load_tag_file(tier_dir, tag_file)
        learnings = tag_data.get("learnings", [])

        if not learnings:
            continue

        lines.append(f"## {tag_name}")
        for l in learnings:
            rule = l.get("rule", "")
            why = l.get("why", "")
            conf = l.get("confidence", 0)
            lid = l.get("id", "???")
            ltype = l.get("type", "")
            scope_detail = l.get("scope_detail", "")

            entry = f"- [{lid}] {rule}"

            # Add type badge if available
            if ltype:
                type_labels = {
                    "preference": "pref",
                    "bugfix": "fix",
                    "pattern": "pattern",
                    "reinforcement": "ok",
                }
                badge = type_labels.get(ltype, ltype)
                entry = f"- [{lid}|{badge}] {rule}"

            # Add scope if specific (skip project-wide/global to save space)
            if scope_detail and scope_detail not in ("project-wide", "global"):
                entry += f" (scope: {scope_detail})"

            if why:
                entry += f" — {why}"
            lines.append(entry)
        lines.append("")

    return "\n".join(lines).strip()


def get_index_summary(tier_dir):
    """Get a compressed index summary for session start.

    Returns a short string like:
    "backend(12): Auth tokens, API patterns | frontend(8): React components"
    """
    index = load_index(tier_dir)
    tags = index.get("tags", {})
    if not tags:
        return "No learnings indexed."

    parts = []
    for name, info in sorted(tags.items()):
        count = info.get("count", 0)
        summary = info.get("summary", "")
        if summary:
            parts.append(f"{name}({count}): {summary}")
        else:
            parts.append(f"{name}({count})")

    return " | ".join(parts)


# ---------------------------------------------------------------------------
# Project tag seeding
# ---------------------------------------------------------------------------

def seed_tags_from_project(project_root):
    """Scan project directory structure and create initial tag index.

    Returns the created index dict.
    """
    if not project_root or not os.path.isdir(project_root):
        return {"version": 1, "tags": {}}

    tier_dir = os.path.join(project_root, ".claude", "learnings")
    ensure_dir(tier_dir)

    index = load_index(tier_dir)
    index.setdefault("version", 1)
    index.setdefault("tags", {})
    index["project"] = os.path.basename(os.path.abspath(project_root))

    # Scan for directories matching tag rules
    detected_tags = set()
    try:
        entries = os.listdir(project_root)
    except OSError:
        entries = []

    for entry in entries:
        entry_lower = entry.lower()
        for tag, patterns in TAG_RULES.items():
            if tag == "patterns":
                continue
            for pat in patterns:
                pat_clean = pat.rstrip("/").lower()
                if "*" in pat_clean:
                    continue  # Skip glob patterns for dir scanning
                if entry_lower == pat_clean:
                    detected_tags.add(tag)
                    break

    # Create empty tag files for detected tags
    for tag in sorted(detected_tags):
        tag_file_name = f"{tag}.yaml"
        tag_path = os.path.join(tier_dir, tag_file_name)

        if not os.path.exists(tag_path):
            tag_data = {
                "tag": tag,
                "auto": True,
                "learnings": [],
            }
            _write_file(tag_path, tag_data)

        update_index_tag(index, tag, tag_file_name, 0, "")

    save_index(tier_dir, index)
    return index


# ---------------------------------------------------------------------------
# Convenience: init a tier directory
# ---------------------------------------------------------------------------

def init_tier(tier_dir, project_name=None):
    """Initialize a fresh tier directory with index.yaml."""
    ensure_dir(tier_dir)
    index = load_index(tier_dir)
    if not index:
        index = {
            "version": 1,
            "tags": {},
            "last_updated": datetime.utcnow().strftime("%Y-%m-%d"),
        }
        if project_name:
            index["project"] = project_name
        save_index(tier_dir, index)
    return index


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

CONFIG_DEFAULTS = {
    "propagation_enabled": True,
    "throttle_seconds": 30,
    "max_suggestions": 10,
    "min_old_string_length": 5,
    "scan_timeout_seconds": 5,
    "exclude_dirs": [
        "node_modules", ".git", ".venv", "__pycache__",
        "vendor", "dist", "build", ".next", ".claude",
    ],
}


def load_config():
    """Load leafs-config.yaml. Returns dict with defaults for missing keys."""
    config_path = os.path.join(
        os.path.expanduser("~"), ".claude", "learnings", "leafs-config.yaml"
    )
    data = _read_file(config_path)
    merged = dict(CONFIG_DEFAULTS)
    if data:
        for k, v in data.items():
            merged[k] = v
    return merged


def save_config(config):
    """Save config to leafs-config.yaml."""
    config_path = os.path.join(
        os.path.expanduser("~"), ".claude", "learnings", "leafs-config.yaml"
    )
    _write_file(config_path, config)