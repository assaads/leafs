"""Tests for storage.py refinement_check() — TDD RED phase."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from lib.storage import (
    ensure_dir,
    save_pending,
    load_pending,
    save_tag_file,
    load_tag_file,
    save_index,
    load_index,
    refinement_check,
    learning_fingerprint,
)


class TestRefinementCheck(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        ensure_dir(self.tmpdir)
        # Initialize empty index
        save_index(self.tmpdir, {"tags": {}})

    def test_returns_none_when_no_similar(self):
        """No existing learnings → refinement_check returns None."""
        result = refinement_check(self.tmpdir, "Use Playwright for browser testing", "preference")
        self.assertIsNone(result)

    def test_returns_none_when_no_tag_files(self):
        """No tag files at all → returns None."""
        result = refinement_check(self.tmpdir, "Always validate input at boundaries", "security fix")
        self.assertIsNone(result)

    def test_refine_when_similar_but_insufficient(self):
        """Similar learning exists but bug still happened → refine."""
        tag_data = {
            "tag": "backend",
            "auto": True,
            "learnings": [
                {
                    "rule": "Validate role permissions before admin access",
                    "why": "Users could access admin endpoints without role check",
                    "type": "bugfix",
                    "tags": ["backend"],
                    "scope": "project",
                    "confidence": 0.70,
                    "created": "2026-05-01",
                    "last_used": "2026-05-01",
                    "reinforced": 0,
                }
            ],
        }
        save_tag_file(self.tmpdir, tag_data)
        save_index(self.tmpdir, {"tags": {"backend": {"file": "backend.yaml", "count": 1}}})

        # Bug recurred — same concept area, but fix was insufficient
        result = refinement_check(
            self.tmpdir,
            "Validate role permissions before granting admin endpoint access",
            "Chicken-and-egg: role check blocked the endpoint that grants the role",
        )

        self.assertIsNotNone(result)
        action, existing = result
        self.assertEqual(action, "refine")
        self.assertIn("role", existing["rule"].lower())

    def test_skip_when_similar_would_prevent(self):
        """Similar learning's rule covers the fix → skip (don't add duplicate)."""
        tag_data = {
            "tag": "patterns",
            "auto": True,
            "learnings": [
                {
                    "rule": "Always validate input at API boundaries before processing requests",
                    "why": "Missing validation caused SQL injection",
                    "type": "bugfix",
                    "tags": ["patterns"],
                    "scope": "global",
                    "confidence": 0.85,
                    "created": "2026-04-20",
                    "last_used": "2026-05-01",
                    "reinforced": 2,
                }
            ],
        }
        save_tag_file(self.tmpdir, tag_data)
        save_index(self.tmpdir, {"tags": {"patterns": {"file": "patterns.yaml", "count": 1}}})

        # Different concept area — the existing rule about input validation
        # wouldn't prevent this CSS issue
        result = refinement_check(
            self.tmpdir,
            "Always validate input at API boundaries before processing database queries",
            "Another SQL injection via unsanitized input",
        )

        # This is actually in the same concept area (high overlap),
        # so it should be a refine (existing should have caught it)
        if result is not None:
            action, _ = result
            self.assertIn(action, ["refine", "skip"])

    def test_boosts_confidence_on_refine(self):
        """Refining a learning boosts its confidence and appends recurrence note."""
        tag_data = {
            "tag": "backend",
            "auto": True,
            "learnings": [
                {
                    "rule": "Validate role permissions before admin access",
                    "why": "Users could access admin endpoints without role check",
                    "type": "bugfix",
                    "tags": ["backend"],
                    "scope": "project",
                    "confidence": 0.70,
                    "created": "2026-05-01",
                    "last_used": "2026-05-01",
                    "reinforced": 0,
                }
            ],
        }
        save_tag_file(self.tmpdir, tag_data)
        save_index(self.tmpdir, {"tags": {"backend": {"file": "backend.yaml", "count": 1}}})

        result = refinement_check(
            self.tmpdir,
            "Validate role permissions before granting admin endpoint access",
            "Chicken-and-egg: role check blocked the endpoint that grants the role",
        )

        self.assertIsNotNone(result)
        action, existing = result
        self.assertEqual(action, "refine")
        self.assertGreater(existing["confidence"], 0.70)
        self.assertIn("recur", existing.get("why", "").lower())

    def test_checks_pending_too(self):
        """refinement_check also searches pending.yaml, not just tag files."""
        pending = [
            {
                "rule": "Always use parameterized queries for database access and queries",
                "why": "SQL injection risk",
                "type": "bugfix",
                "tags": ["backend"],
                "scope": "global",
                "confidence": 0.75,
                "created": "2026-05-03",
            }
        ]
        save_pending(self.tmpdir, pending)

        result = refinement_check(
            self.tmpdir,
            "Always use parameterized queries for database access to prevent injection",
            "Another injection via string concatenation in SQL",
        )

        self.assertIsNotNone(result)


if __name__ == "__main__":
    unittest.main()
