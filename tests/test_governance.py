"""Tests for the data-governance layer (lib/governance.py)."""

import pytest
from scripts.lib.governance import (
    detect_one_off, score_quality, classify, enforce_preference_scope,
    is_low_quality, priority_score,
)


class TestOneOffDetection:
    def test_specific_version_number_is_one_off(self):
        l = {"rule": "Pin react to 18.2.0.4-beta", "type": "bugfix"}
        assert detect_one_off(l) is True

    def test_absolute_file_path_is_one_off(self):
        l = {"rule": "Fix /Users/bob/src/app.py line 42", "type": "bugfix"}
        assert detect_one_off(l) is True

    def test_general_rule_is_not_one_off(self):
        l = {"rule": "Always use parameterized SQL queries to prevent injection",
             "type": "bugfix"}
        assert detect_one_off(l) is False

    def test_generalizable_with_version_is_not_one_off(self):
        # Has a version BUT also a generalizable principle
        l = {"rule": "Never commit secrets; rotate any leaked key immediately (saw in 1.2.3)",
             "type": "bugfix"}
        assert detect_one_off(l) is False


class TestQualityScoring:
    def test_returns_dict_with_all_components(self):
        s = score_quality({"rule": "Always validate input before processing it",
                           "type": "bugfix"})
        assert set(s) == {"specificity", "generality", "clarity", "verentiability", "total"}
        assert 0.0 <= s["total"] <= 1.0

    def test_empty_rule_scores_low(self):
        s = score_quality({"rule": "", "type": "bugfix"})
        assert s["total"] < 0.5

    def test_clear_actionable_rule_scores_decent(self):
        s = score_quality({"rule": "Always use parameterized queries to avoid SQL injection",
                           "type": "bugfix"})
        assert s["generality"] > 0.5
        assert s["total"] >= 0.4

    def test_verifiable_rule_gets_verifiability_boost(self):
        s = score_quality({"rule": "If the endpoint returns 401 the token has expired",
                           "type": "bugfix"})
        assert s["verentiability"] > 0.5


class TestClassify:
    def test_classify_adds_quality_score(self):
        l = classify({"rule": "Always validate input", "type": "bugfix"})
        assert "quality_score" in l
        assert "total" in l["quality_score"]

    def test_classify_one_off_sets_session_only_scope(self):
        l = classify({"rule": "Pin react to 18.2.0.4-beta", "type": "bugfix",
                      "scope": "user"})
        assert l["one_off"] is True
        assert l["scope"] == "local"
        assert l.get("original_scope") == "user"

    def test_classify_marks_low_quality(self):
        l = classify({"rule": "x", "type": "bugfix"})
        # near-empty rule → low quality
        assert l.get("low_quality") is True

    def test_classify_does_not_flag_good_entry(self):
        l = classify({"rule": "Always use parameterized SQL queries to prevent injection",
                      "type": "bugfix"})
        assert l.get("low_quality") is not True
        assert l.get("one_off") is not True


class TestPreferenceScope:
    def test_preference_downgraded_from_user_to_project(self):
        l = enforce_preference_scope({"rule": "I prefer tabs", "type": "preference",
                                      "scope": "user"})
        assert l["scope"] == "project"

    def test_preference_at_local_stays_local(self):
        l = enforce_preference_scope({"rule": "I prefer tabs", "type": "preference",
                                      "scope": "local"})
        assert l["scope"] == "local"

    def test_bugfix_not_affected(self):
        l = enforce_preference_scope({"rule": "Fix the bug", "type": "bugfix",
                                      "scope": "user"})
        assert l["scope"] == "user"


class TestPriorityScore:
    def test_priority_is_bounded_0_to_1(self):
        l = {"confidence": 0.8, "last_seen_at": "2026-07-01T00:00:00Z",
             "quality_score": {"total": 0.7}}
        p = priority_score(l, relevance=0.9, now="2026-07-05")
        assert 0.0 <= p <= 1.0

    def test_higher_quality_higher_priority(self):
        base = {"confidence": 0.8, "last_seen_at": "2026-07-04T00:00:00Z"}
        low_q = priority_score({**base, "quality_score": {"total": 0.2}},
                               relevance=0.5, now="2026-07-05")
        high_q = priority_score({**base, "quality_score": {"total": 0.9}},
                                relevance=0.5, now="2026-07-05")
        assert high_q > low_q
