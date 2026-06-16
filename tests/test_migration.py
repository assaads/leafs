"""Tests for v2 to v3 migration script."""

import tempfile
import os
import json
import pytest
from scripts.migrate_v2_to_v3 import (
    migrate_index,
    migrate_learning,
    migrate_config,
    migrate_tier,
    is_migration_needed,
    MIGRATION_VERSION,
)


class TestMigrationDetection:
    """Test migration need detection."""

    def test_migration_needed_for_v2_index(self):
        """V2 index (no version) needs migration."""
        index = {"tags": {"backend": {"file": "backend.yaml"}}}
        assert is_migration_needed(index) is True

    def test_migration_not_needed_for_latest_index(self):
        """Index at the latest migration version doesn't need migration."""
        index = {"version": MIGRATION_VERSION, "tags": {}}
        assert is_migration_needed(index) is False

    def test_migration_needed_for_prior_version_index(self):
        """An index below the latest version needs migration (lifecycle bump)."""
        index = {"version": MIGRATION_VERSION - 1, "tags": {}}
        assert is_migration_needed(index) is True

    def test_migration_needed_for_v2_learning(self):
        """V2 learning (global scope) needs migration."""
        learning = {"id": "L001", "rule": "test", "scope": "global"}
        assert migrate_learning(learning) is not None

    def test_migration_preserves_existing_fields(self):
        """Migration should preserve all existing fields."""
        learning = {
            "id": "L001",
            "rule": "test",
            "confidence": 0.8,
            "custom_field": "custom_value",
        }
        migrated = migrate_learning(learning)
        assert migrated.get("custom_field") == "custom_value"
        assert migrated.get("confidence") == 0.8


class TestIndexMigration:
    """Test index file migration."""

    def test_migrate_index_adds_version(self):
        """Migration should add version field."""
        index = {"tags": {"backend": {"file": "backend.yaml"}}}
        migrated = migrate_index(index)
        assert "version" in migrated
        assert migrated["version"] >= 2

    def test_migrate_index_preserves_tags(self):
        """Migration should preserve existing tags."""
        index = {
            "tags": {
                "backend": {"file": "backend.yaml", "count": 5},
                "frontend": {"file": "frontend.yaml", "count": 3},
            }
        }
        migrated = migrate_index(index)
        assert "backend" in migrated.get("tags", {})
        assert "frontend" in migrated.get("tags", {})


class TestConfigMigration:
    """Test config file migration."""

    def test_migrate_config_adds_new_keys(self):
        """Migration should add new v3 config keys."""
        old_config = {
            "propagation_enabled": True,
            "throttle_seconds": 30,
        }
        migrated = migrate_config(old_config)
        assert "markdown_promotion_enabled" in migrated
        assert "promotion_confidence_threshold" in migrated

    def test_migrate_config_preserves_old_values(self):
        """Migration should preserve existing config values."""
        old_config = {
            "propagation_enabled": False,
            "max_suggestions": 20,
        }
        migrated = migrate_config(old_config)
        assert migrated.get("propagation_enabled") is False
        assert migrated.get("max_suggestions") == 20


class TestTierMigration:
    """Test full tier directory migration."""

    def test_migrate_tier_creates_backup(self):
        """Migration should create backup of original files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create v2 structure
            learnings_dir = os.path.join(tmpdir, "learnings")
            os.makedirs(learnings_dir)

            # Create index.yaml
            index_path = os.path.join(learnings_dir, "index.yaml")
            with open(index_path, "w") as f:
                json.dump({"tags": {}}, f)

            result = migrate_tier(learnings_dir, backup=True)
            assert result.get("backup_created") is True
            # Check backup exists
            assert os.path.exists(index_path + ".backup")

    def test_migrate_tier_migrates_tag_files(self):
        """Migration should migrate all tag files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            learnings_dir = os.path.join(tmpdir, "learnings")
            os.makedirs(learnings_dir)

            # Create backend.yaml with v2 learnings
            backend_path = os.path.join(learnings_dir, "backend.yaml")
            v2_learnings = {
                "tag": "backend",
                "learnings": [
                    {"id": "L001", "rule": "test", "scope": "global"},
                ]
            }
            with open(backend_path, "w") as f:
                json.dump(v2_learnings, f)

            # Create index
            index_path = os.path.join(learnings_dir, "index.yaml")
            with open(index_path, "w") as f:
                json.dump({"tags": {"backend": {"file": "backend.yaml"}}}, f)

            result = migrate_tier(learnings_dir)
            assert result.get("migrated_count", 0) > 0


class TestIdempotency:
    """Test migration idempotency."""

    def test_migration_is_idempotent(self):
        """Running migration twice should be safe."""
        index = {"version": 2, "tags": {}}
        migrated_once = migrate_index(index)
        migrated_twice = migrate_index(migrated_once)
        assert migrated_once.get("version") == migrated_twice.get("version")

    def test_migrate_v3_learning_no_change(self):
        """Migrating already-v3 learning should not change it."""
        v3_learning = {
            "id": "L001",
            "rule": "test",
            "scope": "user",
            "domains": ["backend"],
            "promotion_state": "none",
            "created_at": "2025-01-01T00:00:00Z",
        }
        migrated = migrate_learning(v3_learning)
        assert migrated.get("scope") == "user"
        assert migrated.get("domains") == ["backend"]
        # Lifecycle fields are backfilled by normalize_learning
        assert isinstance(migrated.get("metrics"), dict)
        assert migrated.get("status") == "active"
        assert migrated.get("lesson_class") == "process"
        assert migrated.get("provisional") is False
