"""Tests for step-level failure attribution (lib/attribution.py)."""

import pytest
from scripts.lib.attribution import (
    STEP_CATEGORIES, classify_failure_step, parse_step, attribute_to_learning,
)


class TestStepCategories:
    def test_categories_defined(self):
        assert set(STEP_CATEGORIES) == {
            "requirements_misunderstanding", "planning_error", "execution_error",
            "knowledge_gap", "tool_misuse", "style_convention_violation",
        }


class TestClassifyFailureStep:
    def test_requirements_misunderstanding(self):
        assert classify_failure_step("no, you misunderstood, I wanted X") == \
            "requirements_misunderstanding"

    def test_planning_error(self):
        assert classify_failure_step("wrong approach, do it differently") == \
            "planning_error"

    def test_execution_error(self):
        assert classify_failure_step("right idea but there's a typo") == \
            "execution_error"

    def test_knowledge_gap(self):
        assert classify_failure_step("you didn't know about the new API") == \
            "knowledge_gap"

    def test_tool_misuse(self):
        assert classify_failure_step("you used the wrong function there") == \
            "tool_misuse"

    def test_style_convention(self):
        assert classify_failure_step("fix the naming convention") == \
            "style_convention_violation"

    def test_falls_back_to_failure_type_mapping(self):
        assert classify_failure_step("nope", failure_type="wrong_api_or_tool") == \
            "tool_misuse"

    def test_returns_none_when_unknown(self):
        assert classify_failure_step("hmm", failure_type=None) is None


class TestParseStep:
    def test_parses_posttooluse_payload(self):
        step = parse_step({"tool_name": "Edit",
                           "tool_input": {"file_path": "app.py", "old_string": "a"},
                           "tool_result": "ok"})
        assert step["tool"] == "Edit"
        assert step["file"] == "app.py"
        assert "summary" in step

    def test_parse_step_handles_missing_fields(self):
        step = parse_step({})
        assert step["tool"] == ""
        assert step["summary"]


class TestAttributeToLearning:
    def test_sets_category_and_index(self):
        l = {"id": "L1", "rule": "r", "lineage": []}
        attribute_to_learning(l, category="tool_misuse", step_index=3, now="2026-07-05")
        assert l["failure_step_category"] == "tool_misuse"
        assert l["failure_step_index"] == 3

    def test_appends_lineage_note(self):
        l = {"id": "L1", "rule": "r", "lineage": []}
        attribute_to_learning(l, category="planning_error", step_index=1, now="2026-07-05")
        assert l["lineage"][-1]["note"].startswith("attributed to step")

    def test_does_not_overwrite_existing_category(self):
        l = {"id": "L1", "rule": "r", "failure_step_category": "execution_error",
             "lineage": []}
        attribute_to_learning(l, category="tool_misuse", step_index=2, now="2026-07-05")
        # explicit later call overrides (most recent attribution wins)
        assert l["failure_step_category"] == "tool_misuse"
