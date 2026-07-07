"""Tests for cross-session analytics (lib/analytics.py)."""

import os
import json
import tempfile
import pytest
from scripts.lib import analytics as an


def _tier(tmp, entries, tag="backend"):
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, f"{tag}.yaml"), "w") as f:
        json.dump({"tag": tag, "learnings": entries}, f)
    with open(os.path.join(tmp, "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {tag: {"file": f"{tag}.yaml"}}}, f)
    return tmp


def _e(lid, **kw):
    base = {"id": lid, "rule": f"r{lid}", "tags": ["backend"], "confidence": 0.5,
            "metrics": {"applied_count": 0, "successes": 0, "failures": 0,
                        "time_saved_min": 0}}
    base.update(kw)
    return base


class TestFrequency:
    def test_by_failure_type(self, tmp_path):
        tier = _tier(str(tmp_path), [
            _e("L1", failure_type="wrong_api_or_tool"),
            _e("L2", failure_type="wrong_api_or_tool"),
            _e("L3", failure_type="wrong_syntax"),
        ])
        freq = an.error_frequency_by_category(tier)
        assert freq["failure_type"]["wrong_api_or_tool"] == 2
        assert freq["failure_type"]["wrong_syntax"] == 1

    def test_by_step_category(self, tmp_path):
        tier = _tier(str(tmp_path), [
            _e("L1", failure_step_category="tool_misuse"),
            _e("L2", failure_step_category="planning_error"),
        ])
        freq = an.error_frequency_by_category(tier)
        assert freq["failure_step_category"]["tool_misuse"] == 1

    def test_by_technology(self, tmp_path):
        tier = _tier(str(tmp_path), [
            _e("L1", tags=["backend", "database"]),
            _e("L2", tags=["backend"]),
        ])
        freq = an.error_frequency_by_technology(tier)
        assert freq["backend"] == 2
        assert freq["database"] == 1


class TestCoverageGaps:
    def test_flags_category_with_failures_no_high_conf_entry(self, tmp_path):
        tier = _tier(str(tmp_path), [
            _e("L1", failure_type="wrong_api_or_tool", confidence=0.3,
               metrics={"applied_count": 3, "successes": 0, "failures": 3, "time_saved_min": 0}),
        ])
        gaps = an.coverage_gaps(tier)
        assert "wrong_api_or_tool" in gaps

    def test_no_gap_when_high_confidence_entry_exists(self, tmp_path):
        tier = _tier(str(tmp_path), [
            _e("L1", failure_type="wrong_api_or_tool", confidence=0.85,
               metrics={"applied_count": 3, "successes": 1, "failures": 2, "time_saved_min": 0}),
        ])
        gaps = an.coverage_gaps(tier)
        assert "wrong_api_or_tool" not in gaps


class TestImprovement:
    def test_returns_recent_vs_older_success_rate(self, tmp_path):
        from datetime import datetime, timedelta
        recent = (datetime.utcnow() - timedelta(days=5)).strftime("%Y-%m-%d")
        old = (datetime.utcnow() - timedelta(days=60)).strftime("%Y-%m-%d")
        tier = _tier(str(tmp_path), [
            _e("L1", created=old, metrics={"applied_count": 4, "successes": 1, "failures": 3, "time_saved_min": 0}),
            _e("L2", created=recent, metrics={"applied_count": 4, "successes": 3, "failures": 1, "time_saved_min": 0}),
        ])
        imp = an.improvement(tier, window_days=30)
        assert imp["recent_success_rate"] > imp["older_success_rate"]
        assert imp["direction"] == "improving"


class TestCrossProject:
    def test_flags_shared_failure_type_across_tiers(self, tmp_path):
        t1 = _tier(str(tmp_path / "a"), [_e("L1", failure_type="wrong_syntax")])
        t2 = _tier(str(tmp_path / "b"), [_e("L2", failure_type="wrong_syntax")])
        cross = an.cross_project_patterns([t1, t2])
        assert "wrong_syntax" in cross


class TestRealYamlTier:
    def test_real_yaml_tier_not_silently_dropped(self, tmp_path):
        """Real-YAML tier files (unquoted keys, single-quoted block strings) must be
        parsed and counted, not silently dropped. Mirrors the real
        ~/.claude/learnings/infra.yaml shape, which is NOT valid JSON. Regression for
        the json.load -> yaml.safe_load fix in _read_json (JSON-only fixtures masked
        the bug because json.load parses JSON-format tiers fine).
        """
        tier = tmp_path / "infra"
        tier.mkdir()
        # Literal real YAML text (NOT json.dump). Unquoted keys + single-quoted
        # block-style rule: string make this invalid JSON but valid YAML.
        (tier / "infra.yaml").write_text(
            "tag: infra\n"
            "auto: true\n"
            "learnings:\n"
            "- id: L003\n"
            "  rule: 'Loki 3.x removed shared_store and requires delete_request_store'\n"
            "  type: bugfix\n"
            "  tags:\n"
            "  - infra\n"
            "  - config\n"
            "  failure_type: wrong_api_or_tool\n"
            "  confidence: 0.5\n"
            "  metrics:\n"
            "    applied_count: 1\n"
            "    successes: 0\n"
            "    failures: 1\n"
            "    time_saved_min: 5\n"
        )
        # Precondition: the fixture MUST be real YAML (json.load must fail on it).
        # This is what guarantees the test catches the bug rather than masking it.
        import json as _json
        with pytest.raises(_json.JSONDecodeError):
            _json.load(open(tier / "infra.yaml"))
        # The learning's failure_type must be counted, not silently dropped.
        freq = an.error_frequency_by_category(str(tier))
        assert freq["failure_type"]["wrong_api_or_tool"] == 1


class TestPersistAndQuery:
    def test_save_and_load(self, tmp_path):
        tier = _tier(str(tmp_path), [_e("L1", failure_type="wrong_syntax")])
        an.run_analytics(tier, now="2026-07-05")
        loaded = an.load_analytics(tier)
        assert loaded["computed_at"] == "2026-07-05"
        assert "error_frequency" in loaded

    def test_query_top_recurring(self, tmp_path):
        tier = _tier(str(tmp_path), [
            _e("L1", failure_type="wrong_api_or_tool"),
            _e("L2", failure_type="wrong_api_or_tool"),
            _e("L3", failure_type="wrong_api_or_tool"),
            _e("L4", failure_type="wrong_syntax"),
        ])
        an.run_analytics(tier, now="2026-07-05")
        result = an.query(tier, "top recurring error types")
        assert "wrong_api_or_tool" in result

    def test_query_filter_by_tech(self, tmp_path):
        tier = _tier(str(tmp_path), [_e("L1", tags=["react"])])
        an.run_analytics(tier, now="2026-07-05")
        result = an.query(tier, "react")
        assert "react" in result.lower()

    def test_query_coverage_gaps(self, tmp_path):
        tier = _tier(str(tmp_path), [
            _e("L1", failure_type="wrong_api_or_tool", confidence=0.2,
               metrics={"applied_count": 2, "successes": 0, "failures": 2, "time_saved_min": 0}),
        ])
        an.run_analytics(tier, now="2026-07-05")
        result = an.query(tier, "coverage gaps")
        assert "wrong_api_or_tool" in result


class TestNeverBlocksOnCorruptYaml:
    def test_corrupt_analytics_yaml_returns_empty_not_raise(self, tmp_path):
        """A corrupt _analytics.yaml (hand-edited or partially-written) must NOT
        crash load_analytics/query. The module's docstring states 'never raises'
        and README #7 is the never-block rule. Regression for the missing
        yaml.YAMLError in the _read_json except tuple: yaml.safe_load raises
        yaml.YAMLError on corrupt YAML, which is NOT a ValueError subclass, so
        the prior (FileNotFoundError, ValueError) tuple let it propagate.
        """
        tier = tmp_path / "tier"
        tier.mkdir()
        # Corrupt YAML that yaml.safe_load rejects (verified to raise
        # yaml.parser.ParserError, a yaml.YAMLError subclass).
        corrupt = ": not valid: yaml: ]["
        import yaml as _yaml
        with pytest.raises(_yaml.YAMLError):
            _yaml.safe_load(corrupt)  # precondition: fixture is genuinely corrupt
        (tier / "_analytics.yaml").write_text(corrupt)
        # load_analytics must return its safe default ({}) — not raise.
        assert an.load_analytics(str(tier)) == {}
        # query must return its no-analytics message — not raise.
        result = an.query(str(tier), "top recurring")
        assert "No analytics yet" in result
