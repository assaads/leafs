"""Tests for v4 trajectory-protocol schema fields."""

import pytest
from scripts.lib.storage import (
    normalize_learning,
    extend_schema_with_defaults,
    FAILURE_TYPE_VALUES,
)


class TestFailureTypeEnum:
    def test_failure_type_values_defined(self):
        """Closed enum of failure categories."""
        expected = {
            "wrong_approach", "wrong_api_or_tool", "wrong_syntax",
            "wrong_assumption", "incomplete_solution", "hallucinated_info",
            "style_preference", "other",
        }
        assert set(FAILURE_TYPE_VALUES) == expected

    def test_failure_type_includes_other(self):
        assert "other" in FAILURE_TYPE_VALUES


class TestTrajectoryDefaults:
    def test_normalize_adds_trajectory_fields(self):
        normalized = normalize_learning({"id": "L001", "rule": "test"})
        assert normalized["task_description"] is None
        assert normalized["agent_approach"] is None
        assert normalized["failure_point"] is None
        assert normalized["failure_type"] is None
        assert normalized["human_correction"] is None
        assert normalized["resolution"] is None

    def test_normalize_adds_session_meta(self):
        normalized = normalize_learning({"id": "L001", "rule": "test"})
        sm = normalized["session_meta"]
        assert isinstance(sm, dict)
        assert sm["agent_type"] is None
        assert sm["project"] is None
        assert sm["language_framework"] is None
        assert sm["timestamp"] is not None  # falls back to created_at

    def test_normalize_session_meta_timestamp_falls_back_to_created_at(self):
        normalized = normalize_learning(
            {"id": "L001", "rule": "test", "created_at": "2026-07-05T00:00:00Z"})
        assert normalized["session_meta"]["timestamp"] == "2026-07-05T00:00:00Z"

    def test_normalize_preserves_existing_trajectory_fields(self):
        learning = {
            "id": "L001", "rule": "test",
            "failure_type": "wrong_api_or_tool",
            "human_correction": "use httpx not requests",
            "task_description": "fetch a url",
        }
        normalized = normalize_learning(learning)
        assert normalized["failure_type"] == "wrong_api_or_tool"
        assert normalized["human_correction"] == "use httpx not requests"
        assert normalized["task_description"] == "fetch a url"

    def test_normalize_coerces_invalid_failure_type_to_other(self):
        normalized = normalize_learning(
            {"id": "L001", "rule": "test", "failure_type": "bogus"})
        assert normalized["failure_type"] == "other"

    def test_normalize_keeps_none_failure_type_as_none(self):
        normalized = normalize_learning({"id": "L001", "rule": "test"})
        assert normalized["failure_type"] is None

    def test_normalize_preserves_session_meta_block(self):
        sm_in = {"agent_type": "claude-code", "project": "leafs",
                 "language_framework": "python", "timestamp": "2026-07-05T00:00:00Z"}
        normalized = normalize_learning(
            {"id": "L001", "rule": "test", "session_meta": sm_in})
        assert normalized["session_meta"] == sm_in


class TestExtendSchema:
    def test_extend_adds_trajectory_fields(self):
        extended = extend_schema_with_defaults({"id": "L001", "rule": "test"})
        assert extended["task_description"] is None
        assert extended["failure_type"] is None
        assert extended["human_correction"] is None
        assert isinstance(extended["session_meta"], dict)

    def test_extend_preserves_existing_trajectory(self):
        extended = extend_schema_with_defaults({
            "id": "L001", "rule": "test",
            "failure_type": "hallucinated_info",
            "resolution": "API returns 204 not 200",
        })
        assert extended["failure_type"] == "hallucinated_info"
        assert extended["resolution"] == "API returns 204 not 200"
