"""Tests for bug_capture.py — TDD RED phase."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))


class TestBugDetection(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        os.environ["LEAFS_LEARNINGS_DIR"] = self.tmpdir

    def tearDown(self):
        os.environ.pop("LEAFS_LEARNINGS_DIR", None)

    def _make_input(self, tool_name="Edit", tool_input=None, tool_result="success"):
        return json.dumps({
            "tool_name": tool_name,
            "tool_input": tool_input or {},
            "tool_result": tool_result,
            "session_id": "test-session",
        })

    def test_detects_bug_keywords_in_edit(self):
        """Edit with fix/bug keywords → capture type=bugfix, conf=0.85."""
        import bug_capture
        data = json.loads(self._make_input("Edit", {
            "file_path": "backend/auth.py",
            "old_string": "if role != ADMIN: raise 403",
            "new_string": "# fix: auto-promote role before checking\nif role != ADMIN: promote(role, ADMIN)",
        }))
        result = bug_capture.detect_bug(data)
        self.assertIsNotNone(result)
        self.assertEqual(result["type"], "bugfix")
        self.assertGreaterEqual(result["confidence"], 0.80)

    def test_detects_null_check_fix(self):
        """Edit adding null check → capture."""
        import bug_capture
        data = json.loads(self._make_input("Edit", {
            "file_path": "src/api.py",
            "old_string": "return data.items",
            "new_string": "# null check fix\nif data is None: return []\nreturn data.items",
        }))
        result = bug_capture.detect_bug(data)
        self.assertIsNotNone(result)
        self.assertEqual(result["type"], "bugfix")

    def test_detects_guard_too_strict(self):
        """Guard pattern replaced with graceful handling → conf=0.70."""
        import bug_capture
        data = json.loads(self._make_input("Edit", {
            "file_path": "server/routes.py",
            "old_string": "if role != 'admin': return 403",
            "new_string": "if role != 'admin': role = promote_to_admin(user)",
        }))
        result = bug_capture.detect_bug(data)
        self.assertIsNotNone(result)
        self.assertGreaterEqual(result["confidence"], 0.70)

    def test_skips_non_bug_edit(self):
        """Regular Edit without bug signals → no capture."""
        import bug_capture
        data = json.loads(self._make_input("Edit", {
            "file_path": "frontend/page.tsx",
            "old_string": "const x = 1",
            "new_string": "const x = 2",
        }))
        result = bug_capture.detect_bug(data)
        self.assertIsNone(result)

    def test_skips_non_edit_tool(self):
        """Bash tool → no capture."""
        import bug_capture
        data = json.loads(self._make_input("Bash", {
            "command": "ls -la",
        }))
        result = bug_capture.detect_bug(data)
        self.assertIsNone(result)

    def test_skips_write_without_bug_context(self):
        """Write tool without bug signals → no capture."""
        import bug_capture
        data = json.loads(self._make_input("Write", {
            "file_path": "new_feature.py",
            "content": "def hello():\n    print('hello')",
        }))
        result = bug_capture.detect_bug(data)
        self.assertIsNone(result)

    def test_write_with_bug_fix_in_result(self):
        """Write tool with fix in result → capture."""
        import bug_capture
        data = json.loads(self._make_input("Write", {
            "file_path": "backend/auth.py",
            "content": "def check_role(user):\n    if user.role is None:\n        user.role = 'viewer'  # fix null role bug",
        }))
        result = bug_capture.detect_bug(data)
        self.assertIsNotNone(result)


class TestBugCaptureThrottle(unittest.TestCase):
    def test_throttle_prevents_rapid_fires(self):
        """30s throttle prevents duplicate captures."""
        import bug_capture
        # Set last run to now
        bug_capture._stamp_throttle()
        # Should be throttled
        self.assertTrue(bug_capture._check_throttle())

    def test_no_throttle_when_cold(self):
        """No throttle file → not throttled."""
        import bug_capture
        # Remove throttle marker
        marker = bug_capture._throttle_file()
        if os.path.exists(marker):
            os.remove(marker)
        self.assertFalse(bug_capture._check_throttle())


if __name__ == "__main__":
    unittest.main()
