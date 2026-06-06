"""Tests for three-tier scope classification (user/project/local)."""

import os
import tempfile
import pytest
from scripts.lib.storage import (
    user_scope_dir,
    project_scope_dir,
    local_scope_dir,
    classify_scope,
    resolve_storage_path,
    LOCAL_SCOPE_GITIGNORED,
)


class TestScopeDirectoryHelpers:
    """Test scope directory path resolution."""

    def test_user_scope_dir_returns_global_path(self):
        """User scope returns ~/.claude/learnings/."""
        result = user_scope_dir()
        assert result.endswith(os.path.join(".claude", "learnings"))

    def test_project_scope_dir_requires_project_root(self):
        """Project scope requires project_root argument."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result = project_scope_dir(tmpdir)
            assert result.endswith(os.path.join(".claude", "learnings"))

    def test_project_scope_dir_with_none_returns_none(self):
        """Project scope returns None when no project_root provided."""
        result = project_scope_dir(None)
        assert result is None

    def test_local_scope_dir_requires_project_root(self):
        """Local scope requires project_root argument."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result = local_scope_dir(tmpdir)
            assert result.endswith(os.path.join(".claude", "learnings-local"))

    def test_local_scope_dir_with_none_returns_none(self):
        """Local scope returns None when no project_root provided."""
        result = local_scope_dir(None)
        assert result is None

    def test_local_scope_is_marked_gitignored(self):
        """Local scope has constant indicating it should be gitignored."""
        assert LOCAL_SCOPE_GITIGNORED is True


class TestScopeClassification:
    """Test scope inference from context."""

    def test_classify_user_scope_from_personal_preference(self):
        """Classify as user scope for personal cross-project preference."""
        text = "I prefer Playwright for browser testing"
        result = classify_scope(text)
        assert result == "user"

    def test_classify_user_scope_from_cross_project_statement(self):
        """Classify as user scope for cross-project patterns."""
        text = "In all my projects I use parameterized queries"
        result = classify_scope(text)
        assert result == "user"

    def test_classify_project_scope_from_this_project(self):
        """Classify as project scope for 'this project' references."""
        text = "This project uses the shared http client"
        result = classify_scope(text, project_root="/proj")
        assert result == "project"

    def test_classify_project_scope_from_project_name(self):
        """Classify as project scope when project name mentioned."""
        text = "Leafs should use docker-compose"
        result = classify_scope(text, project_root="/home/user/Leafs")
        assert result == "project"

    def test_classify_local_scope_from_environment_specific(self):
        """Classify as local scope for environment-specific issues."""
        text = "Terraform backend lock issue on my machine"
        result = classify_scope(text, project_root="/proj")
        assert result == "local"

    def test_classify_local_scope_from_personal_machine(self):
        """Classify as local scope for 'my machine' references."""
        text = "On my laptop the port is already in use"
        result = classify_scope(text, project_root="/proj")
        assert result == "local"

    def test_classify_local_scope_from_local_env(self):
        """Classify as local scope for local environment keywords."""
        text = "Local docker daemon is not responding"
        result = classify_scope(text, project_root="/proj")
        assert result == "local"

    def test_classify_project_as_default(self):
        """Classify as project when context unclear but project_root exists."""
        text = "Use parameterized queries"
        result = classify_scope(text, project_root="/proj")
        assert result == "project"

    def test_classify_user_as_default_without_project(self):
        """Classify as user when no project_root provided."""
        text = "Use parameterized queries"
        result = classify_scope(text)
        assert result == "user"


class TestStoragePathResolution:
    """Test storage path resolution based on scope."""

    def test_resolve_user_scope_path(self):
        """Resolve storage path for user scope."""
        result = resolve_storage_path("user")
        assert result.endswith(os.path.join(".claude", "learnings"))

    def test_resolve_project_scope_path(self):
        """Resolve storage path for project scope."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result = resolve_storage_path("project", project_root=tmpdir)
            assert result.endswith(os.path.join(".claude", "learnings"))

    def test_resolve_local_scope_path(self):
        """Resolve storage path for local scope."""
        with tempfile.TemporaryDirectory() as tmpdir:
            result = resolve_storage_path("local", project_root=tmpdir)
            assert result.endswith(os.path.join(".claude", "learnings-local"))

    def test_resolve_local_returns_none_without_project_root(self):
        """Local scope returns None when no project_root provided."""
        result = resolve_storage_path("local", project_root=None)
        assert result is None

    def test_resolve_project_returns_none_without_project_root(self):
        """Project scope returns None when no project_root provided."""
        result = resolve_storage_path("project", project_root=None)
        assert result is None

    def test_resolve_unknown_scope_returns_none(self):
        """Unknown scope returns None."""
        result = resolve_storage_path("unknown")
        assert result is None


class TestLocalScopeGitignoreProtection:
    """Test protections for local scope to prevent accidental commits."""

    def test_local_scope_directory_is_gitignored(self):
        """Verify local scope directory should be in .gitignore."""
        # The constant should indicate this needs to be gitignored
        assert LOCAL_SCOPE_GITIGNORED is True

    def test_local_scope_not_in_user_storage(self):
        """Local scope should not resolve to user storage."""
        user_path = user_scope_dir()
        with tempfile.TemporaryDirectory() as tmpdir:
            local_path = local_scope_dir(tmpdir)
            # Local path should be under project, not user storage
            assert user_path not in local_path
            assert tmpdir in local_path
