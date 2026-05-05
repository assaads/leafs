"""Tests for enhanced capture.py patterns — TDD RED phase."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from capture import detect, CORRECTION_PATTERNS, POSITIVE_PATTERNS


class TestNewCorrectionPatterns(unittest.TestCase):
    def test_i_want_to(self):
        result = detect("I want you to use TypeScript strict mode")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "correction")
        self.assertGreaterEqual(result[1], 0.70)

    def test_can_you_please_use(self):
        result = detect("actually can you please use axios instead of fetch")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "correction")

    def test_make_it_instead(self):
        result = detect("make it blue instead of red")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "correction")
        self.assertGreaterEqual(result[1], 0.75)

    def test_id_rather(self):
        result = detect("I'd rather use Playwright for browser testing")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "correction")
        self.assertGreaterEqual(result[1], 0.80)

    def test_thats_not_right(self):
        result = detect("that's not right, the endpoint should return 200")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "correction")
        self.assertGreaterEqual(result[1], 0.80)


class TestNewPositivePatterns(unittest.TestCase):
    def test_exactly_right(self):
        result = detect("that's exactly what I need")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "positive")
        self.assertGreaterEqual(result[1], 0.85)

    def test_exactly_what_i_wanted(self):
        result = detect("this is exactly what I wanted")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "positive")

    def test_looks_good(self):
        result = detect("looks good to me")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "positive")
        self.assertGreaterEqual(result[1], 0.65)

    def test_shipped(self):
        result = detect("shipped it")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "positive")
        self.assertGreaterEqual(result[1], 0.75)


class TestExistingPatternsStillWork(unittest.TestCase):
    def test_no_dont(self):
        result = detect("no don't use fetch, use axios instead")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "correction")

    def test_yes_exactly(self):
        result = detect("yes exactly")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "positive")

    def test_remember(self):
        result = detect("remember: always use typed responses")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "explicit")
        self.assertGreaterEqual(result[1], 0.90)


if __name__ == "__main__":
    unittest.main()
