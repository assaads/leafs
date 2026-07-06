"""LeaFS v3 → v4 migration: trajectory-protocol schema bump.

Adds the v4 trajectory fields (task_description, agent_approach,
failure_point, failure_type, human_correction, resolution, session_meta)
to every learning. Best-effort: the verbatim correction text in
`raw_context` is copied to `human_correction`; all other trajectory
fields default to None. No fields are removed.

Standalone — run manually:
    python3 scripts/migrate_v3_to_v4.py            # migrate global tier
    python3 scripts/migrate_v3_to_v4.py --all      # global + project tiers
"""

import json
import os
import shutil
from datetime import datetime

import yaml

MIGRATION_VERSION = 4
TRAJECTORY_FIELDS = [
    "task_description", "agent_approach", "failure_point",
    "failure_type", "human_correction", "resolution",
]

_NON_TAG_FILES = ("index.yaml", "pending.yaml", "_uncategorized.yaml",
                  "_archive.yaml", "config.yaml", "leafs-config.yaml",
                  "patterns.yaml")


def is_migration_needed(index):
    """True if the index version is below v4 (or unversioned)."""
    if not isinstance(index, dict):
        return True
    version = index.get("version")
    if version is None:
        return True
    try:
        return int(version) < MIGRATION_VERSION
    except (TypeError, ValueError):
        return True


def migrate_learning(learning):
    """Add v4 trajectory fields to one learning (best-effort)."""
    if not isinstance(learning, dict):
        return learning
    out = dict(learning)
    for field in TRAJECTORY_FIELDS:
        out.setdefault(field, None)
    # Best-effort: verbatim correction text → human_correction
    if not out.get("human_correction") and out.get("raw_context"):
        out["human_correction"] = out["raw_context"]
    # session_meta block
    sm = out.get("session_meta")
    if not isinstance(sm, dict):
        sm = {}
    sm.setdefault("agent_type", None)
    sm.setdefault("project", None)
    sm.setdefault("language_framework", None)
    sm.setdefault("timestamp", out.get("created_at") or out.get("created"))
    out["session_meta"] = sm
    # v4 staged propagation backfill
    if not isinstance(out.get("validation_history"), list):
        out["validation_history"] = []
    try:
        from scripts.lib.stages import compute_stage
        out.setdefault("stage", compute_stage(out))
    except Exception:
        out.setdefault("stage", "stage0_temporary")
    return out


def migrate_index(index):
    """Bump index version to 4, preserving tags."""
    if not isinstance(index, dict):
        index = {}
    out = dict(index)
    out["version"] = MIGRATION_VERSION
    out.setdefault("tags", index.get("tags", {}) if isinstance(index, dict) else {})
    out.setdefault("last_updated", datetime.utcnow().strftime("%Y-%m-%d"))
    return out


def migrate_config(config):
    """Stamp config with schema_version = 4 (preserves everything else)."""
    if not isinstance(config, dict):
        config = {}
    out = dict(config)
    out["schema_version"] = MIGRATION_VERSION
    return out


def _read_json(path):
    # yaml.safe_load parses BOTH JSON and YAML tier files. The store is
    # mixed-format (some tiers are real YAML: infra.yaml, config.yaml,
    # pending.yaml); json.load would silently drop those tiers.
    try:
        with open(path) as f:
            return yaml.safe_load(f)
    except (FileNotFoundError, ValueError, yaml.YAMLError):
        return None


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def migrate_tier(tier_dir, backup=True):
    """Migrate every tag file + index in one tier directory.

    Returns a summary dict: {migrated_count, backup_created, version}.
    Idempotent: if index.version >= 4, only the index is re-stamped and
    no learnings are rewritten.
    """
    summary = {"migrated_count": 0, "backup_created": False, "version": MIGRATION_VERSION}
    if not os.path.isdir(tier_dir):
        return summary

    index_path = os.path.join(tier_dir, "index.yaml")
    index = _read_json(index_path) or {"tags": {}}
    skip = not is_migration_needed(index)

    if backup and not skip:
        backup_dir = tier_dir + ".v3-backup"
        if not os.path.exists(backup_dir):
            shutil.copytree(tier_dir, backup_dir)
            summary["backup_created"] = True

    migrated_count = 0
    if not skip:
        for fname in sorted(os.listdir(tier_dir)):
            if not fname.endswith(".yaml") or fname in _NON_TAG_FILES:
                continue
            fpath = os.path.join(tier_dir, fname)
            data = _read_json(fpath)
            if not isinstance(data, dict) or not isinstance(data.get("learnings"), list):
                continue
            changed = False
            for i, l in enumerate(data["learnings"]):
                # Re-migrate is safe: setdefault no-ops on already-v4 entries.
                before = dict(l)
                data["learnings"][i] = migrate_learning(l)
                if data["learnings"][i] != before:
                    changed = True
                migrated_count += 1
            if changed:
                _write_json(fpath, data)

    _write_json(index_path, migrate_index(index))
    summary["migrated_count"] = migrated_count
    return summary


def global_tier_dir():
    return os.path.expanduser("~/.claude/learnings")


def migrate_all(backup=True):
    """Migrate global tier. (Project tiers migrated on demand by caller.)"""
    return migrate_tier(global_tier_dir(), backup=backup)


if __name__ == "__main__":
    import sys
    backup = "--no-backup" not in sys.argv
    print(json.dumps(migrate_all(backup=backup), indent=2))
