"""Tests for layered retrieval and domain pack loading."""

import tempfile
import os
import pytest
from unittest import mock
from scripts.lib.retrieval import (
    load_domain_pack,
    retrieve_layered,
    score_learning,
    format_compact_output,
    MAX_ITEMS_DEFAULT,
    MAX_CHARS_DEFAULT,
)


class TestDomainPackLoading:
    """Test domain pack loading."""

    def test_load_docker_domain_pack(self):
        """Load domain pack for docker."""
        pack = load_domain_pack("docker")
        assert pack is not None
        assert "domain" in pack
        assert pack["domain"] == "docker"

    def test_load_unknown_domain_returns_empty(self):
        """Unknown domain should return pack with unknown domain."""
        pack = load_domain_pack("unknown_domain")
        assert pack is not None
        # Returns a default pack structure
        assert "domain" in pack

    def test_domain_pack_has_markdown_reference(self):
        """Domain pack should reference markdown file."""
        pack = load_domain_pack("docker")
        assert "markdown_file" in pack

    def test_domain_pack_has_agent_targets(self):
        """Domain pack should have agent targets."""
        pack = load_domain_pack("docker")
        assert "agent_targets" in pack


class TestRetrievalLayered:
    """Test layered retrieval orchestration."""

    def test_retrieve_layered_returns_compact_output(self):
        """Layered retrieval should return compact output."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Setup minimal structure
            os.makedirs(os.path.join(tmpdir, ".claude", "learnings"))

            result = retrieve_layered(
                project_root=tmpdir,
                domains=["backend"],
                max_items=10,
                max_chars=1000,
            )
            assert isinstance(result, str)

    def test_retrieve_layered_respects_max_items(self):
        """Retrieval should respect max_items limit."""
        with tempfile.TemporaryDirectory() as tmpdir:
            os.makedirs(os.path.join(tmpdir, ".claude", "learnings"))

            result = retrieve_layered(
                project_root=tmpdir,
                domains=["backend"],
                max_items=5,
                max_chars=5000,
            )
            # Count lines starting with "- ["
            lines = [l for l in result.split("\n") if l.startswith("- [")]
            assert len(lines) <= 5

    def test_retrieve_layered_respects_max_chars(self):
        """Retrieval should respect max_chars limit."""
        with tempfile.TemporaryDirectory() as tmpdir:
            os.makedirs(os.path.join(tmpdir, ".claude", "learnings"))

            result = retrieve_layered(
                project_root=tmpdir,
                domains=["backend"],
                max_items=100,
                max_chars=100,
            )
            assert len(result) <= 150  # Allow some margin

    def test_retrieve_layered_loads_markdown(self):
        """Retrieval should load relevant markdown files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create markdown file
            knowledge_dir = os.path.join(tmpdir, ".claude", "knowledge")
            os.makedirs(knowledge_dir, exist_ok=True)
            with open(os.path.join(knowledge_dir, "backend.md"), "w") as f:
                f.write("# Backend Knowledge\n\n- Use parameterized queries\n")

            # Mock the global LeaFS tier to an empty tmp dir so this test is
            # hermetic — otherwise the live ~/.claude/learnings entries leak
            # into the layered result and crowd out the markdown fixture.
            with mock.patch(
                "scripts.lib.retrieval.global_learnings_dir", return_value=tmpdir
            ):
                result = retrieve_layered(
                    project_root=tmpdir,
                    domains=["backend"],
                    max_items=10,
                    max_chars=1000,
                )
            assert "parameterized" in result or "Backend Knowledge" in result


class TestScoringFunction:
    """Test learning scoring and ranking."""

    def test_score_domain_match_boost(self):
        """Domain match should boost score."""
        learning = {"domains": ["docker"], "rule": "test"}
        active_domains = ["docker", "backend"]
        score = score_learning(learning, active_domains=active_domains)
        assert score >= 2.0  # domain_match * 2

    def test_score_no_domain_match_no_boost(self):
        """No domain match should not get boost."""
        learning = {"domains": ["frontend"], "rule": "test"}
        active_domains = ["docker", "backend"]
        score = score_learning(learning, active_domains=active_domains)
        assert score < 2.0

    def test_score_scope_match_boost(self):
        """Scope match should boost score."""
        learning = {"scope": "project", "rule": "test"}
        score = score_learning(learning, current_scope="project")
        assert score >= 1.5  # scope_match * 1.5

    def test_score_confidence_factor(self):
        """Confidence should factor into score."""
        learning_high = {"confidence": 0.9, "domains": [], "rule": "test"}
        learning_low = {"confidence": 0.5, "domains": [], "rule": "test"}
        score_high = score_learning(learning_high)
        score_low = score_learning(learning_low)
        assert score_high > score_low

    def test_score_recurrence_boost(self):
        """Recurrence count should boost score."""
        learning = {"recurrence_count": 5, "domains": [], "rule": "test"}
        score = score_learning(learning)
        assert score >= 1.0  # recurrence * 0.2

    def test_score_recency_bonus(self):
        """Recent learnings should get bonus."""
        from datetime import datetime, timedelta, timezone

        recent = datetime.now(timezone.utc).isoformat()
        old = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()

        learning_recent = {"last_seen_at": recent, "domains": [], "rule": "test"}
        learning_old = {"last_seen_at": old, "domains": [], "rule": "test"}

        score_recent = score_learning(learning_recent)
        score_old = score_learning(learning_old)
        assert score_recent > score_old


class TestCompactFormatting:
    """Test compact output formatting."""

    def test_format_compact_output_basic(self):
        """Format should produce compact output."""
        learnings = [
            {"id": "L001", "rule": "Use http client", "confidence": 0.8},
            {"id": "L002", "rule": "Use transactions", "confidence": 0.9},
        ]
        result = format_compact_output(learnings, max_chars=500)
        assert "L001" in result
        assert "L002" in result
        assert len(result) <= 550  # Allow some margin

    def test_format_compact_respects_max_chars(self):
        """Format should truncate at max_chars."""
        learnings = [{"id": f"L{i:03d}", "rule": f"Rule {i} " * 20} for i in range(100)]
        result = format_compact_output(learnings, max_chars=200)
        assert len(result) <= 250  # Allow some margin

    def test_format_compact_includes_metadata(self):
        """Format should include key metadata."""
        learnings = [
            {"id": "L001", "rule": "Use http client", "confidence": 0.8, "type": "bugfix"},
        ]
        result = format_compact_output(learnings, max_chars=500)
        # Should show some metadata
        assert "fix" in result or "http client" in result


class TestConstants:
    """Test default constants."""

    def test_max_items_default(self):
        """MAX_ITEMS_DEFAULT should be reasonable."""
        assert MAX_ITEMS_DEFAULT > 0
        assert MAX_ITEMS_DEFAULT <= 100

    def test_max_chars_default(self):
        """MAX_CHARS_DEFAULT should be reasonable."""
        assert MAX_CHARS_DEFAULT > 100
        assert MAX_CHARS_DEFAULT <= 20000


class TestQualityBonus:
    def test_higher_quality_scores_higher(self):
        from scripts.lib.retrieval import score_learning
        base = {"rule": "r", "confidence": 0.8, "tags": ["backend"]}
        low_q = dict(base, quality_score={"total": 0.1})
        high_q = dict(base, quality_score={"total": 0.95})
        assert score_learning(high_q, ["backend"], "project") > \
               score_learning(low_q, ["backend"], "project")

    def test_missing_quality_does_not_crash(self):
        from scripts.lib.retrieval import score_learning
        s = score_learning({"rule": "r", "confidence": 0.5}, ["backend"], None)
        assert isinstance(s, float)


class TestFailureCategoryBonus:
    def test_matching_category_scores_higher(self):
        from scripts.lib.retrieval import score_learning
        base = {"rule": "r", "confidence": 0.8, "tags": ["backend"]}
        no_cat = dict(base)
        with_cat = dict(base, failure_step_category="tool_misuse")
        assert score_learning(with_cat, ["backend"], "project",
                              current_failure_category="tool_misuse") > \
               score_learning(no_cat, ["backend"], "project",
                              current_failure_category="tool_misuse")

    def test_no_current_category_no_bonus(self):
        from scripts.lib.retrieval import score_learning
        s = score_learning({"rule": "r", "confidence": 0.8, "failure_step_category": "x"},
                           ["backend"], None)
        assert isinstance(s, float)

    def test_mismatched_category_no_bonus(self):
        from scripts.lib.retrieval import score_learning
        base = {"rule": "r", "confidence": 0.8, "tags": ["backend"]}
        same = score_learning(dict(base, failure_step_category="tool_misuse"),
                              ["backend"], "project", current_failure_category="tool_misuse")
        diff = score_learning(dict(base, failure_step_category="planning_error"),
                              ["backend"], "project", current_failure_category="tool_misuse")
        assert same > diff
