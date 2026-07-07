"""Tests for v3 to v4 trajectory-protocol migration."""

import tempfile
import os
import json
import pytest
from scripts.migrate_v3_to_v4 import (
    migrate_learning,
    migrate_index,
    migrate_config,
    migrate_tier,
    is_migration_needed,
    MIGRATION_VERSION,
)


class TestMigrationDetection:
    def test_migration_needed_for_v3_index(self):
        """v3 index (version 3) needs migration to 4."""
        assert is_migration_needed({"version": 3, "tags": {}}) is True

    def test_migration_not_needed_for_v4_index(self):
        assert is_migration_needed({"version": 4, "tags": {}}) is False

    def test_migration_needed_for_unversioned_index(self):
        assert is_migration_needed({"tags": {}}) is True


class TestLearningMigration:
    def test_migrate_adds_trajectory_fields(self):
        v3 = {"id": "L001", "rule": "Use httpx", "raw_context": "no use httpx"}
        m = migrate_learning(v3)
        assert m["task_description"] is None
        assert m["failure_type"] is None
        assert m["human_correction"] == "no use httpx"  # raw_context mapped
        assert isinstance(m["session_meta"], dict)

    def test_migrate_maps_raw_context_to_human_correction(self):
        v3 = {"id": "L001", "rule": "rule text", "raw_context": "the correction"}
        m = migrate_learning(v3)
        assert m["human_correction"] == "the correction"

    def test_migrate_preserves_rule(self):
        v3 = {"id": "L001", "rule": "actionable rule", "raw_context": "fix it"}
        m = migrate_learning(v3)
        assert m["rule"] == "actionable rule"

    def test_migrate_handles_missing_raw_context(self):
        v3 = {"id": "L001", "rule": "rule text"}
        m = migrate_learning(v3)
        assert m["human_correction"] is None

    def test_migrate_preserves_unknown_fields(self):
        v3 = {"id": "L001", "rule": "x", "custom": "keep"}
        m = migrate_learning(v3)
        assert m["custom"] == "keep"


class TestIndexMigration:
    def test_migrate_index_bumps_version_to_4(self):
        m = migrate_index({"version": 3, "tags": {"backend": {"file": "backend.yaml"}}})
        assert m["version"] == 4
        assert "backend" in m["tags"]

    def test_migrate_index_unversioned_gets_4(self):
        m = migrate_index({"tags": {}})
        assert m["version"] == 4


class TestConfigMigration:
    def test_migrate_config_sets_schema_version(self):
        m = migrate_config({"propagation_enabled": True})
        assert m.get("schema_version") == 4
        assert m.get("propagation_enabled") is True  # preserved


class TestTierMigration:
    def test_migrate_tier_walks_tag_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            ldir = os.path.join(tmp, "learnings")
            os.makedirs(ldir)
            with open(os.path.join(ldir, "backend.yaml"), "w") as f:
                json.dump({"tag": "backend", "learnings": [
                    {"id": "L1", "rule": "r", "raw_context": "c"}]}, f)
            with open(os.path.join(ldir, "index.yaml"), "w") as f:
                json.dump({"version": 3, "tags": {"backend": {"file": "backend.yaml"}}}, f)
            result = migrate_tier(ldir, backup=True)
            assert result.get("migrated_count", 0) >= 1
            assert result.get("backup_created") is True
            # File actually migrated
            with open(os.path.join(ldir, "backend.yaml")) as f:
                data = json.load(f)
            assert data["learnings"][0]["human_correction"] == "c"

    def test_migrate_tier_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            ldir = os.path.join(tmp, "learnings")
            os.makedirs(ldir)
            with open(os.path.join(ldir, "index.yaml"), "w") as f:
                json.dump({"version": 4, "tags": {}}, f)
            result = migrate_tier(ldir, backup=False)
            assert result.get("migrated_count", 0) == 0  # already v4


class TestStagesBackfill:
    def test_normalize_adds_stage_fields(self):
        from scripts.lib.storage import normalize_learning
        n = normalize_learning({"id": "L1", "rule": "test"})
        assert n["stage"] == "stage0_temporary"
        assert n["validation_history"] == []

    def test_migrate_adds_stage_fields(self):
        from scripts.migrate_v3_to_v4 import migrate_learning
        m = migrate_learning({"id": "L1", "rule": "test", "raw_context": "c"})
        assert m["stage"] == "stage0_temporary"
        assert m["validation_history"] == []

    def test_normalize_computes_stage_from_existing_validation_history(self):
        from scripts.lib.storage import normalize_learning
        vh = [{"session_id": f"s{i}", "project": "p", "reward": "positive", "at": "x"}
              for i in range(6)]
        n = normalize_learning({"id": "L1", "rule": "test", "confidence": 0.8,
                                "validation_history": vh})
        # 6 sessions + conf 0.8 → stage2
        assert n["stage"] == "stage2_tested"
