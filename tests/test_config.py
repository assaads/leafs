"""Tests for extended configuration model."""

import pytest
from scripts.lib.config import (
    load_config,
    CONFIG_DEFAULTS,
    validate_config,
    get_config_value,
)


class TestConfigDefaults:
    """Test default configuration values."""

    def test_config_defaults_contains_all_required_keys(self):
        """Verify all required config keys have defaults."""
        required_keys = [
            "propagation_enabled",
            "throttle_seconds",
            "max_suggestions",
            "min_old_string_length",
            "scan_timeout_seconds",
            "exclude_dirs",
            # NEW v2 keys
            "markdown_promotion_enabled",
            "markdown_bootstrap_enabled",
            "promotion_review_mode",
            "promotion_confidence_threshold",
            "promotion_recurrence_threshold",
            "agent_memory_promotion_enabled",
            "agent_targets",
            "local_scope_enabled",
            "retrieval_max_items",
            "retrieval_max_chars",
            "retrieval_mode",
            "secret_redaction_enabled",
            "secret_patterns",
        ]
        for key in required_keys:
            assert key in CONFIG_DEFAULTS

    def test_markdown_promotion_disabled_by_default(self):
        """Markdown promotion should be disabled by default."""
        assert CONFIG_DEFAULTS["markdown_promotion_enabled"] is False

    def test_agent_memory_promotion_disabled_by_default(self):
        """Agent memory promotion should be disabled by default."""
        assert CONFIG_DEFAULTS["agent_memory_promotion_enabled"] is False

    def test_promotion_confidence_threshold_default(self):
        """Confidence threshold should default to 0.85."""
        assert CONFIG_DEFAULTS["promotion_confidence_threshold"] == 0.85

    def test_promotion_recurrence_threshold_default(self):
        """Recurrence threshold should default to 3."""
        assert CONFIG_DEFAULTS["promotion_recurrence_threshold"] == 3

    def test_secret_redaction_enabled_by_default(self):
        """Secret redaction should be enabled by default."""
        assert CONFIG_DEFAULTS["secret_redaction_enabled"] is True

    def test_schema_version_defaults_to_4(self):
        """schema_version should default to 4 (v4 trajectory format)."""
        assert CONFIG_DEFAULTS["schema_version"] == 4

    def test_reward_config_keys_have_expected_defaults(self):
        """Implicit reward-signal config keys should exist with expected defaults."""
        assert CONFIG_DEFAULTS["rewards_enabled"] is True
        assert CONFIG_DEFAULTS["reward_window_size"] == 10
        assert CONFIG_DEFAULTS["reward_confidence_delta"] == 0.05
        assert CONFIG_DEFAULTS["reward_attribution_max"] == 5
        assert CONFIG_DEFAULTS["duplicate_question_threshold"] == 0.75
        assert CONFIG_DEFAULTS["session_question_window"] == 20

    def test_governance_config_keys_have_expected_defaults(self):
        """v4 data-governance config keys should exist with expected defaults."""
        assert CONFIG_DEFAULTS["governance_enabled"] is True
        assert CONFIG_DEFAULTS["governance_quality_threshold"] == 0.4
        assert CONFIG_DEFAULTS["governance_dedup_threshold"] == 0.9
        assert CONFIG_DEFAULTS["governance_one_off_detection"] is True
        assert CONFIG_DEFAULTS["preference_scope_enforced"] is True

    def test_load_config_exposes_governance_keys(self):
        """load_config() should expose the v4 governance keys."""
        config = load_config()
        assert config["governance_enabled"] is True
        assert config["governance_quality_threshold"] == 0.4
        assert config["governance_dedup_threshold"] == 0.9
        assert config["governance_one_off_detection"] is True
        assert config["preference_scope_enforced"] is True


class TestConfigLoading:
    """Test configuration loading and merging."""

    def test_load_config_returns_merged_config(self):
        """Config should merge defaults with user config."""
        config = load_config()
        assert config is not None
        assert isinstance(config, dict)

    def test_load_config_includes_defaults(self):
        """Loaded config should include all default keys."""
        config = load_config()
        for key in CONFIG_DEFAULTS:
            assert key in config

    def test_get_config_value_returns_default_for_missing(self):
        """get_config_value should return default for missing keys."""
        value = get_config_value("nonexistent_key", "default_value")
        assert value == "default_value"

    def test_get_config_value_returns_actual_value(self):
        """get_config_value should return actual value when present."""
        value = get_config_value("propagation_enabled", False)
        assert value is True  # From defaults


class TestConfigValidation:
    """Test configuration validation."""

    def test_validate_config_accepts_valid_config(self):
        """Valid config should pass validation."""
        config = CONFIG_DEFAULTS.copy()
        errors = validate_config(config)
        assert errors == []

    def test_validate_config_rejects_invalid_threshold(self):
        """Confidence threshold must be between 0 and 1."""
        config = CONFIG_DEFAULTS.copy()
        config["promotion_confidence_threshold"] = 1.5
        errors = validate_config(config)
        assert len(errors) > 0
        assert any("threshold" in e.lower() for e in errors)

    def test_validate_config_rejects_negative_recurrence(self):
        """Recurrence threshold must be non-negative."""
        config = CONFIG_DEFAULTS.copy()
        config["promotion_recurrence_threshold"] = -1
        errors = validate_config(config)
        assert len(errors) > 0

    def test_validate_config_rejects_invalid_review_mode(self):
        """Review mode must be one of: auto, manual, off."""
        config = CONFIG_DEFAULTS.copy()
        config["promotion_review_mode"] = "invalid"
        errors = validate_config(config)
        assert len(errors) > 0

    def test_validate_config_rejects_invalid_retrieval_mode(self):
        """Retrieval mode must be one of: layered, simple."""
        config = CONFIG_DEFAULTS.copy()
        config["retrieval_mode"] = "invalid"
        errors = validate_config(config)
        assert len(errors) > 0


class TestAgentTargetsConfig:
    """Test domain-to-agent mapping configuration."""

    def test_agent_targets_maps_domains_to_agents(self):
        """Agent targets should map domains to agent names."""
        targets = CONFIG_DEFAULTS["agent_targets"]
        assert isinstance(targets, dict)
        assert "backend" in targets
        assert "docker" in targets

    def test_backend_maps_to_backend_specialist(self):
        """Backend domain should map to backend-specialist."""
        targets = CONFIG_DEFAULTS["agent_targets"]
        assert "backend-specialist" in targets.get("backend", [])

    def test_docker_maps_to_docker_specialist(self):
        """Docker domain should map to docker-specialist."""
        targets = CONFIG_DEFAULTS["agent_targets"]
        assert "docker-specialist" in targets.get("docker", [])


class TestEvolutionConfigDefaults:
    """Verify the evolution control-plane config keys exist with expected defaults."""

    def test_evolution_config_keys_have_expected_defaults(self):
        """All evolution control-plane keys must be present in CONFIG_DEFAULTS."""
        assert CONFIG_DEFAULTS["evolve_enabled"] is True
        assert CONFIG_DEFAULTS["evolve_interval_seconds"] == 300
        assert CONFIG_DEFAULTS["evolve_promotion_confidence"] == 0.9
        assert CONFIG_DEFAULTS["evolve_promotion_sessions"] == 5
        assert CONFIG_DEFAULTS["evolve_merge_threshold"] == 0.8
        assert CONFIG_DEFAULTS["evolve_pattern_min"] == 3
        assert CONFIG_DEFAULTS["evolution_stale_days"] == 30
        assert CONFIG_DEFAULTS["evolution_stale_min_confidence"] == 0.3


class TestAttributionConfigDefaults:
    """Verify the step-attribution config keys exist with expected defaults."""

    def test_attribution_config_keys_have_expected_defaults(self):
        """Step-level attribution keys must be present in CONFIG_DEFAULTS."""
        assert CONFIG_DEFAULTS["attribution_enabled"] is True
        assert CONFIG_DEFAULTS["attribution_step_window"] == 25

    def test_load_config_exposes_attribution_keys(self):
        """load_config() should expose the step-attribution keys."""
        config = load_config()
        assert config["attribution_enabled"] is True
        assert config["attribution_step_window"] == 25


class TestAnalyticsConfigDefaults:
    """Verify the cross-session analytics config keys exist with expected defaults."""

    def test_analytics_config_keys_have_expected_defaults(self):
        """Cross-session analytics keys must be present in CONFIG_DEFAULTS."""
        assert CONFIG_DEFAULTS["analytics_enabled"] is True
        assert CONFIG_DEFAULTS["analytics_interval_seconds"] == 3600
        assert CONFIG_DEFAULTS["analytics_window_days"] == 30

    def test_load_config_exposes_analytics_keys(self):
        """load_config() should expose the cross-session analytics keys."""
        config = load_config()
        assert config["analytics_enabled"] is True
        assert config["analytics_interval_seconds"] == 3600
        assert config["analytics_window_days"] == 30


class TestStagedPropagationConfigDefaults:
    """Verify the staged-propagation config keys exist with expected defaults."""

    def test_staged_propagation_config_keys_have_expected_defaults(self):
        """Staged-propagation keys must be present in CONFIG_DEFAULTS."""
        assert CONFIG_DEFAULTS["auto_propagate"] is False
        assert CONFIG_DEFAULTS["promote_interval_seconds"] == 600
        assert CONFIG_DEFAULTS["stage0_confidence"] == 0.3
        assert CONFIG_DEFAULTS["stage1_sessions"] == 2
        assert CONFIG_DEFAULTS["stage1_confidence"] == 0.5
        assert CONFIG_DEFAULTS["stage2_sessions"] == 5
        assert CONFIG_DEFAULTS["stage2_confidence"] == 0.7
        assert CONFIG_DEFAULTS["stage3_sessions"] == 10
        assert CONFIG_DEFAULTS["stage3_projects"] == 3
        assert CONFIG_DEFAULTS["stage3_confidence"] == 0.9
        assert CONFIG_DEFAULTS["permanent_floor"] == 0.7

    def test_load_config_exposes_staged_propagation_keys(self):
        """load_config() should expose the staged-propagation keys."""
        config = load_config()
        assert config["auto_propagate"] is False
        assert config["promote_interval_seconds"] == 600
        assert config["stage0_confidence"] == 0.3
        assert config["stage1_sessions"] == 2
        assert config["stage1_confidence"] == 0.5
        assert config["stage2_sessions"] == 5
        assert config["stage2_confidence"] == 0.7
        assert config["stage3_sessions"] == 10
        assert config["stage3_projects"] == 3
        assert config["stage3_confidence"] == 0.9
        assert config["permanent_floor"] == 0.7


class TestLogMaxBytesConfig:
    """deferred-work Phase-7: ApplicationLog.max_bytes wired to config."""

    def test_default_config_has_log_max_bytes(self):
        from leafs.utils import DEFAULT_CONFIG

        assert "log" in DEFAULT_CONFIG
        assert DEFAULT_CONFIG["log"]["max_bytes"] == 10 * 1024 * 1024

    def test_load_config_returns_log_table(self):
        from leafs.utils import load_config

        cfg = load_config("/nonexistent/path/to/force/defaults.yaml")
        assert cfg["log"]["max_bytes"] == 10 * 1024 * 1024


class TestRetrievalBudgetSplit:
    def test_defaults_have_distinct_reading_budget_and_no_storage_cap(self):
        from scripts.lib.config import CONFIG_DEFAULTS
        assert "retrieval_max_lines" in CONFIG_DEFAULTS   # READING budget
        assert "retrieval_entry_chars" in CONFIG_DEFAULTS
        assert "storage_max_chars" not in CONFIG_DEFAULTS  # no storage cap by design
        # changing the reading budget must NOT trigger any recomputation
        assert isinstance(CONFIG_DEFAULTS["retrieval_max_lines"], int)

    def test_package_yaml_has_retrieval_block(self):
        import yaml
        with open("config/leafs_config.yaml") as f:
            cfg = yaml.safe_load(f)
        assert "retrieval" in cfg
        assert cfg["retrieval"]["mode"] == "hybrid"
        assert "max_lines" in cfg["retrieval"]
        assert "entry_chars" in cfg["retrieval"]


def test_layer4_defaults_present():
    from scripts.lib.config import CONFIG_DEFAULTS
    assert CONFIG_DEFAULTS["layer4_enabled"] is True
    assert CONFIG_DEFAULTS["layer4_executor"] == "B"
    assert CONFIG_DEFAULTS["layer4_validation"] == "soft"
    assert CONFIG_DEFAULTS["layer4_claude_md_sync"] is True
    assert CONFIG_DEFAULTS["layer4_min_instances"] == 3
    assert CONFIG_DEFAULTS["layer4_min_domains"] == 2
