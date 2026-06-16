"""Migration script for LeaFS v2 to v3.

Handles schema migration, config migration, and data preservation.
"""

import os
import json
import shutil
from datetime import datetime
from scripts.lib.storage import normalize_learning, load_index, save_index
from scripts.lib.config import CONFIG_DEFAULTS


# Current migration version (bumped to 3: lifecycle fields — metrics, lineage,
# provisional, lesson_class — added via normalize_learning)
MIGRATION_VERSION = 3


def is_migration_needed(index):
    """Check if migration is needed.

    Args:
        index: Index dict

    Returns:
        True if migration needed, False otherwise
    """
    version = index.get("version", 1)
    return version < MIGRATION_VERSION


def migrate_learning(learning):
    """Migrate a single learning from v2 to v3 format.

    Args:
        learning: v2 learning dict

    Returns:
        v3 learning dict
    """
    return normalize_learning(learning)


def migrate_index(index):
    """Migrate index from v2 to v3 format.

    Args:
        index: v2 index dict

    Returns:
        v3 index dict
    """
    migrated = dict(index)
    migrated["version"] = MIGRATION_VERSION
    migrated.setdefault("tags", {})
    return migrated


def migrate_config(config):
    """Migrate config from v2 to v3 format.

    Args:
        config: v2 config dict

    Returns:
        v3 config dict
    """
    # Start with v3 defaults
    migrated = dict(CONFIG_DEFAULTS)

    # Overlay existing values
    for key, value in config.items():
        if key in migrated and isinstance(value, type(migrated[key])):
            migrated[key] = value
        elif key not in migrated:
            migrated[key] = value

    return migrated


def migrate_tier(tier_dir, backup=False):
    """Migrate entire tier directory from v2 to v3.

    Args:
        tier_dir: Path to tier directory
        backup: If True, create backup before migration

    Returns:
        Dict with migration results
    """
    result = {
        "backup_created": False,
        "migrated_count": 0,
        "skipped_count": 0,
        "errors": [],
    }

    if not os.path.exists(tier_dir):
        result["errors"].append(f"Tier directory not found: {tier_dir}")
        return result

    # Load index
    index = load_index(tier_dir)

    if not is_migration_needed(index):
        result["skipped_count"] = 0  # Already migrated
        return result

    # Create backup if requested
    if backup:
        index_path = os.path.join(tier_dir, "index.yaml")
        if os.path.exists(index_path):
            backup_path = index_path + ".backup"
            shutil.copy2(index_path, backup_path)
            result["backup_created"] = True

    # Migrate index
    index = migrate_index(index)

    # Migrate all tag files
    try:
        filenames = os.listdir(tier_dir)
    except OSError:
        filenames = []

    for fname in filenames:
        if not fname.endswith(".yaml") or fname in ("index.yaml", "pending.yaml", "_uncategorized.yaml"):
            continue

        file_path = os.path.join(tier_dir, fname)

        try:
            with open(file_path, "r") as f:
                tag_data = json.load(f)

            # Migrate learnings
            learnings = tag_data.get("learnings", [])
            migrated_learnings = []
            for learning in learnings:
                migrated_learnings.append(migrate_learning(learning))
                result["migrated_count"] += 1

            tag_data["learnings"] = migrated_learnings

            # Write back
            with open(file_path, "w") as f:
                json.dump(tag_data, f, indent=2, ensure_ascii=False)
                f.write("\n")

        except Exception as e:
            result["errors"].append(f"Error migrating {fname}: {e}")

    # Save migrated index
    save_index(tier_dir, index)

    return result


def migrate_user_tier(backup=True):
    """Migrate user tier (global learnings).

    Args:
        backup: If True, create backup before migration

    Returns:
        Migration result dict
    """
    from scripts.lib.storage import global_learnings_dir

    user_dir = global_learnings_dir()
    return migrate_tier(user_dir, backup=backup)


def migrate_project_tier(project_root, backup=True):
    """Migrate project tier.

    Args:
        project_root: Path to project root
        backup: If True, create backup before migration

    Returns:
        Migration result dict
    """
    from scripts.lib.storage import project_scope_dir

    project_dir = project_scope_dir(project_root)
    if not project_dir:
        return {"errors": ["Project learnings directory not found"]}

    return migrate_tier(project_dir, backup=backup)


def migrate_all(project_root=None, backup=True):
    """Migrate all tiers.

    Args:
        project_root: Optional project root for project tier migration
        backup: If True, create backup before migration

    Returns:
        Dict with migration results
    """
    results = {
        "user": migrate_user_tier(backup=backup),
        "timestamp": datetime.utcnow().isoformat(),
    }

    if project_root:
        results["project"] = migrate_project_tier(project_root, backup=backup)

    return results


if __name__ == "__main__":
    import sys

    print(f"LeaFS v2 to v3 Migration")
    print(f"========================")

    # Migrate user tier
    print("Migrating user tier...")
    user_result = migrate_user_tier(backup=True)
    print(f"  Migrated: {user_result['migrated_count']} learnings")
    if user_result["errors"]:
        print(f"  Errors: {user_result['errors']}")

    # Check if run from project directory
    if os.path.exists(".claude/learnings"):
        print("Migrating project tier...")
        project_result = migrate_tier(".claude/learnings", backup=True)
        print(f"  Migrated: {project_result['migrated_count']} learnings")
        if project_result["errors"]:
            print(f"  Errors: {project_result['errors']}")

    print("Migration complete!")
