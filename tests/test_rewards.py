"""Tests for implicit reward-signal logic (lib/rewards.py)."""

import pytest
from scripts.lib.rewards import (
    classify_signal,
    apply_reward_to_learning,
    dynamic_accuracy,
    detect_duplicate_question,
    normalize_question,
    NEGATIVE_SIGNAL_PATTERNS,
    POSITIVE_SIGNAL_PATTERNS,
)


class TestClassifySignal:
    def test_negative_no_wrong(self):
        assert classify_signal("no that's wrong")[0] == "negative"

    def test_negative_actually(self):
        assert classify_signal("actually use the other one")[0] == "negative"

    def test_negative_try_again(self):
        assert classify_signal("try again")[0] == "negative"

    def test_positive_thanks(self):
        assert classify_signal("thanks that works")[0] == "positive"

    def test_positive_perfect(self):
        assert classify_signal("perfect")[0] == "positive"

    def test_positive_that_works(self):
        assert classify_signal("that works great")[0] == "positive"

    def test_neutral_returns_none(self):
        assert classify_signal("what time is it") is None

    def test_negative_outranks_positive_when_both(self):
        # "no" present → negative wins even if a positive word appears
        sig, _ = classify_signal("no, perfect is wrong here")
        assert sig == "negative"


class TestApplyReward:
    def _learning(self, conf=0.5):
        return {"id": "L1", "rule": "r", "confidence": conf,
                "metrics": {"successes": 0, "failures": 0, "applied_count": 0},
                "reward_window": []}

    def test_positive_increases_confidence(self):
        l = self._learning(0.5)
        apply_reward_to_learning(l, "positive", delta=0.05)
        assert l["confidence"] == pytest.approx(0.55)

    def test_negative_decreases_confidence(self):
        l = self._learning(0.5)
        apply_reward_to_learning(l, "negative", delta=0.05)
        assert l["confidence"] == pytest.approx(0.45)

    def test_confidence_clamped_at_1(self):
        l = self._learning(0.98)
        apply_reward_to_learning(l, "positive", delta=0.05)
        assert l["confidence"] == 1.0

    def test_confidence_clamped_at_0(self):
        l = self._learning(0.02)
        apply_reward_to_learning(l, "negative", delta=0.05)
        assert l["confidence"] == 0.0

    def test_appends_to_reward_window(self):
        l = self._learning()
        apply_reward_to_learning(l, "positive")
        assert len(l["reward_window"]) == 1
        assert l["reward_window"][0]["signal"] == "positive"

    def test_window_capped(self):
        l = self._learning()
        for _ in range(15):
            apply_reward_to_learning(l, "positive", window_size=10)
        assert len(l["reward_window"]) == 10

    def test_positive_bumps_successes_metric(self):
        l = self._learning()
        apply_reward_to_learning(l, "positive")
        assert l["metrics"]["successes"] == 1

    def test_negative_bumps_failures_metric(self):
        l = self._learning()
        apply_reward_to_learning(l, "negative")
        assert l["metrics"]["failures"] == 1


class TestDynamicAccuracy:
    def test_empty_window_returns_none(self):
        assert dynamic_accuracy({"reward_window": []}) is None

    def test_all_positive_is_1(self):
        l = {"reward_window": [{"signal": "positive"}, {"signal": "positive"}]}
        assert dynamic_accuracy(l) == 1.0

    def test_all_negative_is_0(self):
        l = {"reward_window": [{"signal": "negative"}]}
        assert dynamic_accuracy(l) == 0.0

    def test_mixed(self):
        l = {"reward_window": [
            {"signal": "positive"}, {"signal": "positive"},
            {"signal": "negative"}]}
        assert dynamic_accuracy(l) == pytest.approx(2 / 3)


class TestDuplicateQuestion:
    def test_first_question_not_duplicate(self):
        assert detect_duplicate_question([], "how do i fix the bug") is False

    def test_near_identical_is_duplicate(self):
        prev = ["how do i fix the login bug"]
        assert detect_duplicate_question(prev, "how do i fix the login bug?", threshold=0.7) is True

    def test_unrelated_not_duplicate(self):
        prev = ["how do i fix the login bug"]
        assert detect_duplicate_question(prev, "what is the weather", threshold=0.7) is False

    def test_normalize_lowercases_and_strips_punct(self):
        assert normalize_question("  Fix The BUG?? ") == "fix the bug"
