"""Tests for the reward false-positive guard (Loop 8 caveat)."""

from scripts.lib.rewards import classify_signal, is_conversational_question


class TestIsConversationalQuestion:
    def test_question_mark_is_conversational(self):
        assert is_conversational_question("actually, no — can you also handle X?") is True

    def test_continuation_phrase_is_conversational(self):
        assert is_conversational_question("no wait, that's fine, but what about the edge case?") is True

    def test_plain_correction_is_not_conversational(self):
        # A direct correction with no question structure should NOT be guarded.
        assert is_conversational_question("no, that's wrong, use the other method") is False

    def test_empty_is_not_conversational(self):
        assert is_conversational_question("") is False


class TestClassifySignalGuarded:
    def test_negative_in_question_returns_none(self):
        # "no" inside a question is NOT a correction reward.
        assert classify_signal("actually no, can you also add a test?") is None

    def test_direct_negative_still_negative(self):
        assert classify_signal("no that's wrong")[0] == "negative"

    def test_correction_with_question_indicator_still_negative(self):
        # A real correction that happens to contain a question indicator
        # (question mark, "can you", "why") MUST still classify negative —
        # the _CORRECTION_CUES override the conversational guard.
        assert classify_signal("no, this won't work for case X?")[0] == "negative"
        assert classify_signal(
            "actually no, you broke the build. can you check?")[0] == "negative"

    def test_positive_in_question_still_positive(self):
        # The guard only suppresses NEGATIVE signals; positives pass through.
        sig = classify_signal("thanks! but can you also handle X?")
        assert sig is not None and sig[0] == "positive"
