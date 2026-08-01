"""Tests for the pre-task risk gate (lib/pre_task_gate.py)."""

from scripts.lib.pre_task_gate import score_risk, format_warning


def _learning(rule, confidence=0.5, failure_type=None, fix_category=None,
              applied=0, validated=False):
    return {
        "id": "x",
        "rule": rule,
        "tags": ["backend"],
        "confidence": confidence,
        "failure_type": failure_type,
        "fix_category": fix_category,
        "metrics": {"applied_count": applied},
        "validated": validated,
        "last_seen_at": "2026-07-30",
    }


class TestScoreRisk:
    def test_empty_learnings_returns_empty(self):
        assert score_risk([]) == []

    def test_failure_type_learnings_rank_high(self):
        failures = [_learning("guard against null", confidence=0.8,
                              failure_type="null-check", applied=4)]
        neutral = [_learning("prefer dataclasses", confidence=0.9)]
        ranked = score_risk(failures + neutral)
        # The null-check failure must rank above the neutral preference
        assert ranked[0]["rule"] == "guard against null"
        assert ranked[0]["score"] > ranked[1]["score"]

    def test_recurrence_applied_count_boosts_score(self):
        once = _learning("r1", failure_type="race", applied=1, confidence=0.7)
        many = _learning("r2", failure_type="race", applied=5, confidence=0.7)
        ranked = score_risk([once, many])
        assert ranked[0]["rule"] == "r2"

    def test_low_confidence_learning_without_failure_excluded(self):
        # A vague, low-confidence preference with no failure signal is not a risk
        low = _learning("maybe use tabs", confidence=0.2)
        assert score_risk([low]) == []

    def test_score_clamped_to_unit_interval(self):
        hot = _learning("r", confidence=0.99, failure_type="x", applied=99)
        for item in score_risk([hot]):
            assert 0.0 <= item["score"] <= 1.0


class TestFormatWarning:
    def test_no_risk_returns_empty_string(self):
        assert format_warning("do anything", []) == ""

    def test_includes_rule_and_count(self):
        items = score_risk([_learning("guard null", failure_type="null",
                                      applied=3, confidence=0.8)])
        out = format_warning("add a user endpoint", items)
        assert "guard null" in out
        assert "PAST-FAILURE" in out or "RISK" in out

    def test_respects_max_items(self):
        learnings = [_learning(f"r{i}", failure_type="t", applied=3,
                               confidence=0.8) for i in range(10)]
        items = score_risk(learnings)
        out = format_warning("p", items, max_items=3)
        # Header line + at most 3 risk lines
        risk_lines = [ln for ln in out.splitlines() if "r0" in ln or "r1" in ln
                      or "r2" in ln or "r3" in ln or "r4" in ln]
        assert len(risk_lines) <= 3
