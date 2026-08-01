"""Tests for the diff-category taxonomy + classifier (lib/diff_categories.py)."""

from scripts.lib.diff_categories import classify_fix, FIX_CATEGORIES


class TestClassifyFix:
    def test_null_guard_addition(self):
        # old has bare dereference, new adds a null check
        cat, conf = classify_fix(
            old_string="return user.name",
            new_string="if user is None:\n    return None\nreturn user.name",
        )
        assert cat == "null-guard"
        assert 0.0 < conf <= 1.0

    def test_error_handling_wraps_raise(self):
        cat, _ = classify_fix(
            old_string="raise Exception('x')",
            new_string="try:\n    ...\nexcept Exception:\n    logger.exception('x')",
        )
        assert cat == "error-handling"

    def test_race_concurrency_lock(self):
        cat, _ = classify_fix(
            old_string="self.counter += 1",
            new_string="with self._lock:\n    self.counter += 1",
        )
        assert cat == "race-concurrency"

    def test_off_by_one(self):
        cat, _ = classify_fix(
            old_string="for i in range(0, len(xs))",
            new_string="for i in range(0, len(xs) - 1)",
            signal_text="off-by-one fix",
        )
        assert cat == "off-by-one"

    def test_missing_import(self):
        cat, _ = classify_fix(
            old_string="",
            new_string="import json",
            signal_text="added missing import",
        )
        assert cat == "missing-import"

    def test_no_match_returns_none(self):
        # A trivial swap with no fix-signal keyword MUST classify as None —
        # weak evidence should not over-classify. The catch-all other-fix only
        # fires when signal_text carries a fix keyword, which this lacks.
        assert classify_fix("a = 1", "a = 2") is None

    def test_signal_text_boosts_match(self):
        # Without signal text, ambiguous; with "race condition" signal, classify.
        cat, _ = classify_fix("x()", "y()", signal_text="fixed a race condition")
        assert cat == "race-concurrency"

    def test_confidence_clamped_to_unit(self):
        for old, new, sig in [("a", "b", "race"), (None, None, "off by one bug fix")]:
            res = classify_fix(old or "", new or "", signal_text=sig)
            if res is not None:
                assert 0.0 <= res[1] <= 1.0
