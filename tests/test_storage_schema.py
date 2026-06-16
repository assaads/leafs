"""Tests for extended learning schema with v3 fields."""

import pytest
from datetime import datetime
from scripts.lib.storage import (
    normalize_learning,
    migrate_v2_to_v3_learning,
    extend_schema_with_defaults,
    LEARNING_TYPE_VALUES,
    SCOPE_VALUES,
    PROMOTION_STATE_VALUES,
    SOURCE_EVENT_VALUES,
    STATUS_VALUES,
    LESSON_CLASS_VALUES,
    VARIANT_OUTCOME_VALUES,
)


class TestSchemaFields:
    """Test new learning schema fields are available."""

    def test_learning_type_values_defined(self):
        """Valid learning types should be defined."""
        expected = {"preference", "bugfix", "pattern", "reinforcement", "decision", "workaround"}
        assert set(LEARNING_TYPE_VALUES) == expected

    def test_scope_values_defined(self):
        """Valid scope values should be defined."""
        expected = {"user", "project", "local"}
        assert set(SCOPE_VALUES) == expected

    def test_promotion_state_values_defined(self):
        """Valid promotion states should be defined."""
        expected = {"none", "pending", "promoted_to_markdown", "promoted_to_agent_memory"}
        assert set(PROMOTION_STATE_VALUES) == expected

    def test_source_event_values_defined(self):
        """Valid source event values should be defined."""
        expected = {"user_prompt", "post_tool_use", "review_capture", "bug_capture", "refinement"}
        assert set(SOURCE_EVENT_VALUES) == expected


class TestLearningNormalization:
    """Test learning record normalization with new fields."""

    def test_normalize_learning_adds_new_fields(self):
        """Normalize should add all new v3 fields to v2 learning."""
        v2_learning = {
            "id": "L001",
            "rule": "Use http client",
            "type": "preference",
            "tags": ["backend"],
            "scope": "global",
            "confidence": 0.8,
            "why": "Better error handling",
            "created": "2025-01-01",
        }
        normalized = normalize_learning(v2_learning)

        # Check new fields exist
        assert "domains" in normalized
        assert "scope_detail" in normalized
        assert "evidence" in normalized
        assert "raw_context" in normalized
        assert "created_at" in normalized
        assert "last_seen_at" in normalized
        assert "recurrence_count" in normalized
        assert "source_event" in normalized
        assert "source_files" in normalized
        assert "agent_targets" in normalized
        assert "promotion_state" in normalized
        assert "promotion_targets" in normalized
        assert "archived" in normalized
        assert "secret_redacted" in normalized

    def test_normalize_converts_scope_global_to_user(self):
        """Normalize should convert 'global' scope to 'user'."""
        v2_learning = {"id": "L001", "scope": "global", "rule": "test"}
        normalized = normalize_learning(v2_learning)
        assert normalized["scope"] == "user"

    def test_normalize_converts_created_to_created_at(self):
        """Normalize should convert 'created' to 'created_at' ISO format."""
        v2_learning = {"id": "L001", "created": "2025-01-01", "rule": "test"}
        normalized = normalize_learning(v2_learning)
        assert "created_at" in normalized
        assert "T" in normalized["created_at"]  # ISO format includes time

    def test_normalize_preserves_id(self):
        """Normalize should preserve existing ID."""
        v2_learning = {"id": "L123", "rule": "test"}
        normalized = normalize_learning(v2_learning)
        assert normalized["id"] == "L123"

    def test_normalize_sets_default_promotion_state(self):
        """Normalize should set promotion_state to 'none' by default."""
        v2_learning = {"id": "L001", "rule": "test"}
        normalized = normalize_learning(v2_learning)
        assert normalized["promotion_state"] == "none"

    def test_normalize_sets_default_recurrence_count(self):
        """Normalize should set recurrence_count to 0 by default."""
        v2_learning = {"id": "L001", "rule": "test"}
        normalized = normalize_learning(v2_learning)
        assert normalized["recurrence_count"] == 0

    def test_normalize_sets_archived_to_false(self):
        """Normalize should set archived to False by default."""
        v2_learning = {"id": "L001", "rule": "test"}
        normalized = normalize_learning(v2_learning)
        assert normalized["archived"] is False

    def test_normalize_sets_secret_redacted_to_false(self):
        """Normalize should set secret_redacted to False by default."""
        v2_learning = {"id": "L001", "rule": "test"}
        normalized = normalize_learning(v2_learning)
        assert normalized["secret_redacted"] is False


class TestMigration:
    """Test v2 to v3 schema migration."""

    def test_migrate_v2_to_v3_learning(self):
        """Migrate v2 learning to v3 format."""
        v2_learning = {
            "id": "L001",
            "rule": "Use parameterized queries",
            "type": "preference",
            "tags": ["database"],
            "scope": "global",
            "confidence": 0.9,
            "why": "Prevents SQL injection",
            "created": "2025-01-01",
            "last_used": "2025-01-05",
            "reinforced": 2,
        }
        migrated = migrate_v2_to_v3_learning(v2_learning)

        # Verify migration
        assert migrated["id"] == "L001"
        assert migrated["scope"] == "user"  # global → user
        assert migrated["domains"] == ["database"]  # tags → domains
        assert migrated["recurrence_count"] == 2  # reinforced → recurrence_count
        assert migrated["last_seen_at"]  # last_used converted

    def test_migrate_preserves_unknown_fields(self):
        """Migration should preserve unknown fields."""
        v2_learning = {
            "id": "L001",
            "rule": "test",
            "custom_field": "custom_value",
        }
        migrated = migrate_v2_to_v3_learning(v2_learning)
        assert migrated.get("custom_field") == "custom_value"

    def test_migrate_handles_missing_optional_fields(self):
        """Migration should handle missing optional fields gracefully."""
        v2_learning = {"id": "L001", "rule": "test"}
        migrated = migrate_v2_to_v3_learning(v2_learning)
        assert migrated["rule"] == "test"
        assert migrated["scope"] in SCOPE_VALUES
        assert migrated["type"] in LEARNING_TYPE_VALUES or not migrated.get("type")


class TestSchemaExtension:
    """Test schema extension for partial records."""

    def test_extend_schema_with_defaults(self):
        """Extend partial learning with default values."""
        partial = {"id": "L001", "rule": "test"}
        extended = extend_schema_with_defaults(partial)

        # Check defaults applied
        assert extended["type"] in LEARNING_TYPE_VALUES
        assert extended["scope"] in SCOPE_VALUES
        assert extended["confidence"] >= 0
        assert extended["confidence"] <= 1
        assert extended["promotion_state"] in PROMOTION_STATE_VALUES
        assert extended["archived"] is False
        assert extended["secret_redacted"] is False

    def test_extend_does_not_override_existing(self):
        """Extend should not override existing values."""
        learning = {
            "id": "L001",
            "rule": "test",
            "confidence": 0.95,
            "archived": True,
        }
        extended = extend_schema_with_defaults(learning)
        assert extended["confidence"] == 0.95
        assert extended["archived"] is True


class TestLifecycleSchemaFields:
    """Test lifecycle fields (metrics, lineage, provisional, lesson_class)."""

    def test_status_values_defined(self):
        """Valid lifecycle status values should be defined."""
        assert set(STATUS_VALUES) == {"active", "stale", "deprecated", "superseded"}

    def test_lesson_class_values_defined(self):
        """Valid lesson class values should be defined."""
        assert set(LESSON_CLASS_VALUES) == {"harness", "weight", "process"}

    def test_normalize_adds_metrics_block(self):
        v2 = {"id": "L001", "rule": "test"}
        normalized = normalize_learning(v2)
        assert "metrics" in normalized
        m = normalized["metrics"]
        assert m["applied_count"] == 0
        assert m["successes"] == 0
        assert m["failures"] == 0
        assert m["time_saved_min"] == 0
        assert m["last_applied"] is None

    def test_normalize_adds_lineage_fields(self):
        v2 = {"id": "L001", "rule": "test"}
        normalized = normalize_learning(v2)
        assert normalized["derived_from"] is None
        assert normalized["lineage"] == []
        assert normalized["status"] == "active"
        assert normalized["superseded_by"] is None

    def test_normalize_adds_provisional_fields(self):
        v2 = {"id": "L001", "rule": "test"}
        normalized = normalize_learning(v2)
        assert normalized["provisional"] is False
        assert normalized["provisional_until"] is None
        assert normalized["validated"] is False

    def test_normalize_adds_lesson_class(self):
        v2 = {"id": "L001", "rule": "test"}
        normalized = normalize_learning(v2)
        assert normalized["lesson_class"] == "process"

    def test_extend_adds_all_lifecycle_fields(self):
        partial = {"id": "L001", "rule": "test"}
        extended = extend_schema_with_defaults(partial)
        assert "metrics" in extended
        assert "lineage" in extended
        assert "status" in extended
        assert "provisional" in extended
        assert "lesson_class" in extended

    def test_extend_preserves_existing_lesson_class(self):
        learning = {"id": "L001", "rule": "test", "lesson_class": "weight"}
        extended = extend_schema_with_defaults(learning)
        assert extended["lesson_class"] == "weight"


class TestVariantSchemaFields:
    """Test A/B variant-tracking fields (SIA pattern 5: A/B variant tracking)."""

    def test_variant_outcome_values_defined(self):
        """Valid variant outcome values should be defined."""
        assert set(VARIANT_OUTCOME_VALUES) == {"undecided", "winner", "loser"}

    def test_normalize_adds_variant_fields(self):
        """Normalize should add variant_group + variant_outcome defaults."""
        normalized = normalize_learning({"id": "L001", "rule": "test"})
        assert normalized["variant_group"] is None
        assert normalized["variant_outcome"] == "undecided"

    def test_extend_adds_variant_fields(self):
        """Extend should add variant_group + variant_outcome defaults."""
        extended = extend_schema_with_defaults({"id": "L001", "rule": "test"})
        assert extended["variant_group"] is None
        assert extended["variant_outcome"] == "undecided"

    def test_normalize_preserves_existing_variant_group(self):
        """Normalize should keep an existing variant_group, not overwrite it."""
        normalized = normalize_learning(
            {"id": "L001", "rule": "test", "variant_group": "vg-ab1"})
        assert normalized["variant_group"] == "vg-ab1"

    def test_normalize_preserves_existing_variant_outcome(self):
        """Normalize should keep an existing variant_outcome, not reset it."""
        normalized = normalize_learning(
            {"id": "L001", "rule": "test", "variant_outcome": "winner"})
        assert normalized["variant_outcome"] == "winner"

    def test_extend_preserves_existing_variant_group(self):
        """Extend should keep an existing variant_group."""
        extended = extend_schema_with_defaults(
            {"id": "L001", "rule": "test", "variant_group": "vg-ab9"})
        assert extended["variant_group"] == "vg-ab9"
