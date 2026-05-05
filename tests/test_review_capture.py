"""Tests for review_capture.py — TDD RED phase."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))


class TestReviewDetection(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        os.environ["LEAFS_LEARNINGS_DIR"] = self.tmpdir

    def tearDown(self):
        os.environ.pop("LEAFS_LEARNINGS_DIR", None)

    def _make_input(self, tool_name, tool_result=""):
        return json.dumps({
            "tool_name": tool_name,
            "tool_input": {},
            "tool_result": tool_result,
            "session_id": "test-session",
        })

    def test_detects_deepseek_review(self):
        """deepseek tool_name → capture."""
        import review_capture
        data = json.loads(self._make_input(
            "mcp__deepseek-review__review_diff",
            "Bug: missing null check on line 42. Fix: add guard.",
        ))
        result = review_capture.detect_review(data)
        self.assertIsNotNone(result)
        self.assertEqual(result["source"], "code-review")

    def test_detects_code_review_mcp(self):
        """code-review tool_name → capture."""
        import review_capture
        data = json.loads(self._make_input(
            "mcp__code-review-mcp__submit_review",
            "Issue: SQL injection vulnerability in query builder",
        ))
        result = review_capture.detect_review(data)
        self.assertIsNotNone(result)

    def test_detects_review_in_tool_name(self):
        """Generic review in tool_name → capture."""
        import review_capture
        data = json.loads(self._make_input(
            "some_review_tool",
            "Found a potential bug in the auth flow",
        ))
        result = review_capture.detect_review(data)
        self.assertIsNotNone(result)

    def test_skips_non_review_tool(self):
        """Non-review tool → no capture."""
        import review_capture
        data = json.loads(self._make_input(
            "Edit",
            "Changed some code",
        ))
        result = review_capture.detect_review(data)
        self.assertIsNone(result)

    def test_skips_review_without_issues(self):
        """Review tool but result has no issue keywords → no capture."""
        import review_capture
        data = json.loads(self._make_input(
            "mcp__deepseek-review__review_diff",
            "The code looks clean. No changes needed.",
        ))
        result = review_capture.detect_review(data)
        self.assertIsNone(result)

    def test_classifies_severity(self):
        """Bug/vulnerability → bugfix type, other → pattern type."""
        import review_capture
        data = json.loads(self._make_input(
            "mcp__code-review-mcp__submit_review",
            "Bug: off-by-one error in loop boundary",
        ))
        result = review_capture.detect_review(data)
        self.assertIsNotNone(result)
        self.assertEqual(result["type"], "bugfix")

    def test_classifies_improvement_as_pattern(self):
        """Improvement suggestion → pattern type."""
        import review_capture
        data = json.loads(self._make_input(
            "mcp__deepseek-review__review_diff",
            "Improvement: use list comprehension for cleaner code",
        ))
        result = review_capture.detect_review(data)
        self.assertIsNotNone(result)
        self.assertEqual(result["type"], "pattern")


class TestReviewThrottle(unittest.TestCase):
    def test_throttle_prevents_rapid_fires(self):
        """30s throttle prevents duplicate captures."""
        import review_capture
        review_capture._stamp_throttle()
        self.assertTrue(review_capture._check_throttle())

    def test_no_throttle_when_cold(self):
        """No throttle file → not throttled."""
        import review_capture
        marker = review_capture._throttle_file()
        if os.path.exists(marker):
            os.remove(marker)
        self.assertFalse(review_capture._check_throttle())


if __name__ == "__main__":
    unittest.main()
