"""Tests for secret redaction functionality."""

import pytest
from scripts.lib.storage import (
    redact_secrets,
    SECRET_PATTERNS,
)


class TestSecretPatterns:
    """Test secret pattern constants."""

    def test_secret_patterns_defined(self):
        """Secret patterns should be defined as list of regex patterns."""
        assert isinstance(SECRET_PATTERNS, list)
        assert len(SECRET_PATTERNS) > 0


class TestSecretRedaction:
    """Test secret redaction from text."""

    def test_redact_api_key(self):
        """Redact API key patterns."""
        text = "Use api_key=sk-1234567890abcdef1234567890abcdef for auth"
        result = redact_secrets(text)
        assert "sk-1234567890abcdef" not in result
        assert "[REDACTED]" in result or "xxx" in result.lower()

    def test_redact_bearer_token(self):
        """Redact bearer token patterns."""
        text = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"
        result = redact_secrets(text)
        assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in result
        assert "[REDACTED]" in result or "xxx" in result.lower()

    def test_redact_password(self):
        """Redact password patterns."""
        text = "db_password=SuperSecret123! for database"
        result = redact_secrets(text)
        assert "SuperSecret123!" not in result
        assert "[REDACTED]" in result or "xxx" in result.lower()

    def test_preserve_non_secret_text(self):
        """Preserve text that doesn't match secret patterns."""
        text = "Use parameterized queries for safety"
        result = redact_secrets(text)
        assert "parameterized queries" in result

    def test_redact_multiple_secrets(self):
        """Redact multiple secrets in same text."""
        text = "api_key=secret12345 and password=pass123456"
        result = redact_secrets(text)
        assert "secret12345" not in result
        assert "pass123456" not in result

    def test_redact_returns_modified_flag(self):
        """Redaction should return whether text was modified."""
        text = "Use api_key=secret123"
        modified, result = redact_secrets(text, return_modified=True)
        assert modified is True

    def test_no_secret_returns_unmodified(self):
        """No secret should return unmodified flag."""
        text = "Use parameterized queries"
        modified, result = redact_secrets(text, return_modified=True)
        assert modified is False

    def test_empty_text_handled(self):
        """Empty text should be handled gracefully."""
        result = redact_secrets("")
        assert result == ""

    def test_mark_learning_as_redacted(self):
        """Learning with redacted secrets should be marked."""
        learning = {
            "id": "L001",
            "rule": "api_key=secret123 for auth",
            "secret_redacted": False,
        }
        result = redact_secrets(learning, is_learning=True)
        assert result.get("secret_redacted") is True


class TestTrajectoryFieldRedaction:
    def test_human_correction_redacted(self):
        from scripts.lib.storage import redact_secrets
        l = {"rule": "ok", "human_correction": "set api_key=sk-" + "a" * 48}
        out = redact_secrets(l, is_learning=True)
        assert out["secret_redacted"] is True
        assert "sk-" + "a" * 48 not in out["human_correction"]

    def test_resolution_redacted(self):
        from scripts.lib.storage import redact_secrets
        l = {"rule": "ok", "resolution": "token=xoxb-" + "1" * 13}
        out = redact_secrets(l, is_learning=True)
        assert out["secret_redacted"] is True

    def test_task_description_redacted(self):
        from scripts.lib.storage import redact_secrets
        l = {"rule": "ok", "task_description": "use password=abc1234567890"}
        out = redact_secrets(l, is_learning=True)
        assert out["secret_redacted"] is True
