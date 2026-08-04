"""Configuration management for LeaFS v2.

Extracted from storage.py for better separation of concerns.
Extended with new v2/v3 configuration options.
"""

import os


# Default configuration values
CONFIG_DEFAULTS = {
    # Schema version this build understands (bumped by each migrator).
    "schema_version": 4,
    # Existing v1/v2 config (preserved for backward compatibility)
    "propagation_enabled": True,
    "throttle_seconds": 30,
    "max_suggestions": 10,
    "min_old_string_length": 5,
    "scan_timeout_seconds": 5,
    "exclude_dirs": [
        "node_modules", ".git", ".venv", "__pycache__",
        "vendor", "dist", "build", ".next", ".claude",
    ],

    # NEW: Markdown promotion
    "markdown_promotion_enabled": False,
    "markdown_bootstrap_enabled": False,
    "promotion_review_mode": "auto",  # auto | manual | off
    "promotion_confidence_threshold": 0.85,
    "promotion_recurrence_threshold": 3,

    # NEW: Agent memory
    "agent_memory_promotion_enabled": False,
    "agent_targets": {
        "backend": ["backend-specialist"],
        "docker": ["docker-specialist"],
        "terraform": ["infra-specialist"],
        "kubernetes": ["infra-specialist"],
        "testing": ["backend-specialist"],
        "cicd": ["infra-specialist"],
        "database": ["backend-specialist"],
        "auth": ["backend-specialist"],
        "frontend": ["frontend-specialist"],
    },

    # NEW: Scope
    "local_scope_enabled": True,

    # NEW: Retrieval
    "retrieval_max_items": 50,
    "retrieval_max_chars": 8000,
    "retrieval_mode": "hybrid",  # hybrid | temporal | layered | simple
    "retrieval_max_lines": 96,  # constant reading budget (~8k tokens)
    "retrieval_entry_chars": 280,   # per-memory/summary byte cap (matches journal SUMMARY_CHARS)
    # retrieval_max_chars is DEPRECATED (conflated reading+storage). The temporal
    # path uses retrieval_max_lines (reading) + retrieval_entry_chars (per-entry);
    # storage is unbounded + append-only by design.

    # NEW: Secret redaction
    "secret_redaction_enabled": True,
    "secret_patterns": [
        "(?i)(api[_-]?key|token|password|secret)[\"']?\\s*[:=]\\s*[\"']?[a-z0-9]{32,}",
        "(?i)bearer\\s+[a-z0-9]{32,}",
        "(?i)sk-[a-z0-9]{48,}",  # OpenAI-style keys
        "(?i)ghp_[a-z0-9]{36,}",  # GitHub PATs
        "(?i)xoxb-[0-9]{13,}",  # Slack bot tokens
    ],

    # NEW: Implicit reward signals
    "rewards_enabled": True,
    "reward_window_size": 10,
    "reward_confidence_delta": 0.05,
    "reward_attribution_max": 5,
    "duplicate_question_threshold": 0.75,
    "session_question_window": 20,

    # NEW: Data governance
    "governance_enabled": True,
    "governance_quality_threshold": 0.4,
    "governance_dedup_threshold": 0.9,
    "governance_one_off_detection": True,
    "preference_scope_enforced": True,

    # NEW: Evolution control plane
    "evolve_enabled": True,
    "evolve_interval_seconds": 300,
    "evolve_promotion_confidence": 0.9,
    "evolve_promotion_sessions": 5,
    "evolve_merge_threshold": 0.8,
    "evolve_pattern_min": 3,
    "evolution_stale_days": 30,
    "evolution_stale_min_confidence": 0.3,

    # NEW: Step-level attribution
    "attribution_enabled": True,
    "attribution_step_window": 25,

    # NEW: Cross-session analytics
    "analytics_enabled": True,
    "analytics_interval_seconds": 3600,
    "analytics_window_days": 30,

    # NEW: Staged propagation
    "auto_propagate": False,
    "promote_interval_seconds": 600,
    "stage0_confidence": 0.3,
    "stage1_sessions": 2,
    "stage1_confidence": 0.5,
    "stage2_sessions": 5,
    "stage2_confidence": 0.7,
    "stage3_sessions": 10,
    "stage3_projects": 3,
    "stage3_confidence": 0.9,
    "permanent_floor": 0.7,

    # NEW: Layer-4 mental-model extractor (see docs/superpowers/specs/2026-08-04-layer4-mental-model-extractor-design.md)
    "layer4_enabled": True,
    "layer4_executor": "B",                 # "B" (inline, default) | "A" (proposal) | "C" (subprocess API)
    "layer4_inline_trigger": True,          # refine existing propose_diff_patterns/patterns output
    "layer4_sweep_trigger": True,           # throttled structural sweep
    "layer4_sweep_interval": 300,           # seconds (matches evolve cadence)
    "layer4_min_instances": 3,              # never abstract from <3 (Rule of Three)
    "layer4_min_domains": 2,                # meta-learning task-diversity guard
    "layer4_validation": "soft",            # "soft" | "strict" | "threshold"
    "layer4_promotion_4b_reinforcements": 2,
    "layer4_meta_habits_min_dispositions": 2,
    "layer4_meta_habits_interval_runs": 144,
    "layer4_prompt_dir": "",                # empty → use repo-bundled default
    "layer4_prompt_file": "synthesize.md",
    "layer4_claude_md_sync": True,
    "layer4_claude_md_anchor": "## Pattern Classes",
    "layer4_api_command": "claude -p",      # executor C only
    "layer4_api_timeout": 60,
}


def load_config():
    """Load leafs-config.yaml.

    Returns dict with defaults for missing keys.
    Merges user config with defaults.
    """
    def _read_file(path):
        """Read JSON file, return dict or {} on any failure."""
        import json
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError, ValueError):
            return {}

    config_path = os.path.join(
        os.path.expanduser("~"), ".claude", "learnings", "leafs-config.yaml"
    )
    data = _read_file(config_path)
    merged = dict(CONFIG_DEFAULTS)
    if data:
        for k, v in data.items():
            # Deep merge for agent_targets
            if k == "agent_targets" and isinstance(v, dict):
                merged[k].update(v)
            else:
                merged[k] = v
    return merged


def save_config(config):
    """Save config to leafs-config.yaml."""
    import json

    config_path = os.path.join(
        os.path.expanduser("~"), ".claude", "learnings", "leafs-config.yaml"
    )

    def _write_file(path, data):
        """Write formatted JSON. Never raises."""
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
                f.write("\n")
        except OSError:
            pass

    _write_file(config_path, config)


def validate_config(config):
    """Validate configuration values.

    Returns list of error messages (empty if valid).
    """
    errors = []

    # Validate promotion_confidence_threshold
    threshold = config.get("promotion_confidence_threshold", 0.85)
    if not isinstance(threshold, (int, float)) or not (0 <= threshold <= 1):
        errors.append("promotion_confidence_threshold must be between 0 and 1")

    # Validate promotion_recurrence_threshold
    recurrence = config.get("promotion_recurrence_threshold", 3)
    if not isinstance(recurrence, int) or recurrence < 0:
        errors.append("promotion_recurrence_threshold must be a non-negative integer")

    # Validate promotion_review_mode
    mode = config.get("promotion_review_mode", "auto")
    valid_modes = {"auto", "manual", "off"}
    if mode not in valid_modes:
        errors.append(f"promotion_review_mode must be one of: {', '.join(valid_modes)}")

    # Validate retrieval_mode
    retrieval_mode = config.get("retrieval_mode", "hybrid")
    valid_retrieval_modes = {"hybrid", "temporal", "layered", "simple"}
    if retrieval_mode not in valid_retrieval_modes:
        errors.append(f"retrieval_mode must be one of: {', '.join(valid_retrieval_modes)}")

    # Validate retrieval_max_items
    max_items = config.get("retrieval_max_items", 50)
    if not isinstance(max_items, int) or max_items < 1:
        errors.append("retrieval_max_items must be a positive integer")

    # Validate retrieval_max_chars
    max_chars = config.get("retrieval_max_chars", 8000)
    if not isinstance(max_chars, int) or max_chars < 100:
        errors.append("retrieval_max_chars must be at least 100")

    return errors


def get_config_value(key, default=None):
    """Get a specific config value.

    Args:
        key: Configuration key
        default: Default value if key not found

    Returns:
        Configuration value or default
    """
    config = load_config()
    return config.get(key, default)
