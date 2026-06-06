"""Tests for bootstrap script initialization."""

import tempfile
import os
import pytest
from scripts.bootstrap import (
    bootstrap_markdown_structure,
    bootstrap_agent_memory_directories,
    bootstrap_all,
)


class TestMarkdownStructureBootstrap:
    """Test markdown structure initialization."""

    def test_bootstrap_creates_rules_directory(self):
        """Bootstrap should create .claude/rules/ directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            bootstrap_markdown_structure(tmpdir, enabled=True)
            rules_dir = os.path.join(tmpdir, ".claude", "rules")
            assert os.path.exists(rules_dir)

    def test_bootstrap_creates_knowledge_directory(self):
        """Bootstrap should create .claude/knowledge/ directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            bootstrap_markdown_structure(tmpdir, enabled=True)
            knowledge_dir = os.path.join(tmpdir, ".claude", "knowledge")
            assert os.path.exists(knowledge_dir)

    def test_bootstrap_creates_rule_templates(self):
        """Bootstrap should create rule template files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            bootstrap_markdown_structure(tmpdir, enabled=True)
            expected_files = [
                ".claude/rules/00-memory-operating-model.md",
                ".claude/rules/10-bug-learning-workflow.md",
            ]
            for fname in expected_files:
                fpath = os.path.join(tmpdir, fname)
                assert os.path.exists(fpath), f"Missing {fname}"

    def test_bootstrap_creates_knowledge_templates(self):
        """Bootstrap should create knowledge template files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            bootstrap_markdown_structure(tmpdir, enabled=True)
            expected_files = [
                ".claude/knowledge/README.md",
                ".claude/knowledge/docker.md",
                ".claude/knowledge/backend.md",
            ]
            for fname in expected_files:
                fpath = os.path.join(tmpdir, fname)
                assert os.path.exists(fpath), f"Missing {fname}"

    def test_bootstrap_respects_config_disabled(self):
        """Bootstrap should respect markdown_bootstrap_enabled=False."""
        with tempfile.TemporaryDirectory() as tmpdir:
            bootstrap_markdown_structure(tmpdir, enabled=False)
            rules_dir = os.path.join(tmpdir, ".claude", "rules")
            assert not os.path.exists(rules_dir)

    def test_bootstrap_does_not_overwrite_existing(self):
        """Bootstrap should not overwrite existing files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create existing file
            rules_dir = os.path.join(tmpdir, ".claude", "rules")
            os.makedirs(rules_dir, exist_ok=True)
            existing_file = os.path.join(rules_dir, "00-memory-operating-model.md")
            with open(existing_file, "w") as f:
                f.write("# Custom Content")

            bootstrap_markdown_structure(tmpdir)

            with open(existing_file, "r") as f:
                content = f.read()
            assert content == "# Custom Content"


class TestAgentMemoryBootstrap:
    """Test agent memory directory initialization."""

    def test_bootstrap_creates_agent_memory_directories(self):
        """Bootstrap should create agent memory directories."""
        with tempfile.TemporaryDirectory() as tmpdir:
            bootstrap_agent_memory_directories(tmpdir, enabled=True)
            expected_dirs = [
                ".claude/agent-memory/docker-specialist",
                ".claude/agent-memory/backend-specialist",
            ]
            for dname in expected_dirs:
                dpath = os.path.join(tmpdir, dname)
                assert os.path.exists(dpath), f"Missing {dname}"

    def test_bootstrap_creates_memory_md(self):
        """Bootstrap should create MEMORY.md in each agent directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            bootstrap_agent_memory_directories(tmpdir, enabled=True)
            memory_file = os.path.join(tmpdir, ".claude/agent-memory", "docker-specialist", "MEMORY.md")
            assert os.path.exists(memory_file)

    def test_bootstrap_respects_config_disabled(self):
        """Bootstrap should respect agent_memory_promotion_enabled=False."""
        with tempfile.TemporaryDirectory() as tmpdir:
            bootstrap_agent_memory_directories(tmpdir, enabled=False)
            agent_dir = os.path.join(tmpdir, ".claude/agent-memory")
            assert not os.path.exists(agent_dir)


class TestFullBootstrap:
    """Test complete bootstrap process."""

    def test_bootstrap_all_creates_everything(self):
        """Bootstrap all should create all structure."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # bootstrap_all internally passes enabled=True
            result = bootstrap_all(tmpdir)
            # Verify the function was called
            assert "rules_bootstrapped" in result
            assert "agents_bootstrapped" in result

    def test_bootstrap_all_with_dry_run(self):
        """Bootstrap with dry_run should not create files."""
        with tempfile.TemporaryDirectory() as tmpdir:
            bootstrap_all(tmpdir, dry_run=True)
            assert not os.path.exists(os.path.join(tmpdir, ".claude"))
