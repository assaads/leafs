"""Tests for the automated evolution control plane (lib/evolution.py)."""

import os
import json
import tempfile
import pytest
from scripts.lib import evolution as ev


def _tier(tmp):
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {}}, f)
    return tmp


class TestPersistence:
    def test_load_proposals_empty(self, tmp_path):
        tier = _tier(str(tmp_path))
        assert ev.load_proposals(tier) == []

    def test_save_then_load_proposals(self, tmp_path):
        tier = _tier(str(tmp_path))
        ev.save_proposals(tier, [{"type": "promotion", "ids": ["L1"]}])
        assert ev.load_proposals(tier)[0]["ids"] == ["L1"]

    def test_append_decision_log_writes_and_appends(self, tmp_path):
        tier = _tier(str(tmp_path))
        ev.append_decision_log(tier, {"type": "archive", "ids": ["L1"], "reason": "stale"})
        ev.append_decision_log(tier, {"type": "archive", "ids": ["L2"], "reason": "stale"})
        log = ev.load_decisions(tier)
        assert len(log) == 2
        assert log[0]["ids"] == ["L1"]
        assert log[1]["ids"] == ["L2"]


class TestArchiveStale:
    def _entry(self, lid, conf, days_old, applied=0):
        from datetime import datetime, timedelta
        created = (datetime.utcnow() - timedelta(days=days_old)).strftime("%Y-%m-%d")
        return {"id": lid, "rule": f"rule {lid}", "confidence": conf,
                "created": created, "tags": ["backend"], "metrics": {
                    "applied_count": applied, "successes": 0, "failures": 0},
                "last_seen_at": created}

    def test_stale_entry_archived_recoverably(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                self._entry("L1", conf=0.2, days_old=45)]}, f)
        archived = ev.archive_stale(tier, max_age_days=30, min_confidence=0.3)
        assert "L1" in archived
        # Removed from active tag file
        with open(os.path.join(tier, "backend.yaml")) as f:
            assert json.load(f)["learnings"] == []
        # Present in _archive.yaml with archived=True (recoverable)
        with open(os.path.join(tier, "_archive.yaml")) as f:
            arc = json.load(f)
        assert any(l["id"] == "L1" and l.get("archived") is True
                   for l in arc.get("learnings", []))

    def test_fresh_entry_not_archived(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                self._entry("L1", conf=0.9, days_old=2)]}, f)
        assert ev.archive_stale(tier) == []

    def test_high_confidence_old_entry_not_archived(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                self._entry("L1", conf=0.8, days_old=60)]}, f)
        assert ev.archive_stale(tier, min_confidence=0.3) == []


class TestProposePromotions:
    def _entry(self, lid, conf, validated, applied):
        return {"id": lid, "rule": f"r{lid}", "confidence": conf,
                "validated": validated, "tags": ["backend"],
                "metrics": {"applied_count": applied, "successes": 0, "failures": 0}}

    def test_proposes_validated_high_confidence(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                self._entry("L1", conf=0.92, validated=True, applied=6)]}, f)
        proposals = ev.propose_promotions(tier, min_confidence=0.9, min_sessions=5)
        assert len(proposals) == 1
        assert proposals[0]["type"] == "promotion"
        assert "L1" in proposals[0]["ids"]

    def test_skips_unvalidated(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                self._entry("L1", conf=0.95, validated=False, applied=10)]}, f)
        assert ev.propose_promotions(tier) == []

    def test_skips_low_applied_count(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                self._entry("L1", conf=0.95, validated=True, applied=2)]}, f)
        assert ev.propose_promotions(tier, min_sessions=5) == []


class TestProposeMerges:
    def test_proposes_merge_for_near_duplicates(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "always use parameterized queries for sql",
                 "tags": ["backend"], "confidence": 0.7},
                {"id": "L2", "rule": "always use parameterized queries for sql injection",
                 "tags": ["backend"], "confidence": 0.7},
            ]}, f)
        proposals = ev.propose_merges(tier, threshold=0.8)
        assert any(p["type"] == "merge" and set(p["ids"]) == {"L1", "L2"} for p in proposals)

    def test_no_merge_for_unrelated(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "use parameterized sql queries", "tags": ["backend"]},
                {"id": "L2", "rule": "restart docker container on env change", "tags": ["backend"]},
            ]}, f)
        assert ev.propose_merges(tier) == []


class TestProposeContradictions:
    def test_flags_negation_vs_affirmation_same_tag(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "use fetch for http requests", "tags": ["backend"]},
                {"id": "L2", "rule": "never use fetch for http requests", "tags": ["backend"]},
            ]}, f)
        proposals = ev.propose_contradictions(tier)
        assert any(p["type"] == "contradiction" and set(p["ids"]) == {"L1", "L2"} for p in proposals)

    def test_no_contradiction_for_unrelated(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "use fetch for http", "tags": ["backend"]},
                {"id": "L2", "rule": "restart docker on env change", "tags": ["backend"]},
            ]}, f)
        assert ev.propose_contradictions(tier) == []


class TestProposeRefinements:
    def test_flags_low_accuracy_after_use(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "outdated rule about old api",
                 "tags": ["backend"], "confidence": 0.4,
                 "metrics": {"applied_count": 4, "successes": 1, "failures": 3},
                 "reward_window": [
                     {"signal": "negative"}, {"signal": "negative"},
                     {"signal": "positive"}]},
                 ]}, f)
        proposals = ev.propose_refinements(tier)
        assert any(p["type"] == "refinement" and "L1" in p["ids"] for p in proposals)

    def test_skips_healthy_entry(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "good rule", "tags": ["backend"], "confidence": 0.9,
                 "metrics": {"applied_count": 5, "successes": 5, "failures": 0},
                 "reward_window": [{"signal": "positive"}]}]}, f)
        assert ev.propose_refinements(tier) == []


class TestProposePatterns:
    def test_flags_recurring_failure_type(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "r1", "tags": ["backend"], "failure_type": "wrong_api_or_tool"},
                {"id": "L2", "rule": "r2", "tags": ["backend"], "failure_type": "wrong_api_or_tool"},
                {"id": "L3", "rule": "r3", "tags": ["backend"], "failure_type": "wrong_api_or_tool"},
            ]}, f)
        proposals = ev.propose_patterns(tier, min_count=3)
        assert any(p["type"] == "pattern" and "wrong_api_or_tool" in p["reason"] for p in proposals)

    def test_no_pattern_below_threshold(self, tmp_path):
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "r1", "tags": ["backend"], "failure_type": "wrong_syntax"},
                {"id": "L2", "rule": "r2", "tags": ["backend"], "failure_type": "wrong_syntax"},
            ]}, f)
        assert ev.propose_patterns(tier, min_count=3) == []


class TestRunEvolution:
    def test_runs_all_scanners_and_writes_outputs(self, tmp_path):
        tier = _tier(str(tmp_path))
        # one stale + one promotion candidate
        from datetime import datetime, timedelta
        old = (datetime.utcnow() - timedelta(days=60)).strftime("%Y-%m-%d")
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [
                {"id": "L1", "rule": "stale", "tags": ["backend"], "confidence": 0.1,
                 "created": old, "metrics": {"applied_count": 0, "successes": 0, "failures": 0}},
                {"id": "L2", "rule": "promote me", "tags": ["backend"], "confidence": 0.95,
                 "validated": True,
                 "metrics": {"applied_count": 6, "successes": 6, "failures": 0}},
            ]}, f)
        result = ev.run_evolution(tier)
        assert "L1" in result["archived"]
        assert any("L2" in p["ids"] for p in result["proposals"] if p["type"] == "promotion")
        # Outputs persisted
        assert isinstance(ev.load_proposals(tier), list)
        assert any(d["type"] == "archive" for d in ev.load_decisions(tier))

    def test_evolve_merge_threshold_config_reaches_propose_merges(self, tmp_path, monkeypatch):
        """Config override of evolve_merge_threshold must flow to propose_merges.

        Regression guard: run_evolution previously read the wrong key name
        ('evolution_merge_threshold'), so user overrides were silently ignored
        and the threshold always fell back to 0.8.
        """
        tier = _tier(str(tmp_path))
        captured = {}

        def spy(tier_dir, threshold=0.8, now=None):
            captured["threshold"] = threshold
            return []

        monkeypatch.setattr(ev, "propose_merges", spy)
        ev.run_evolution(tier, config={"evolve_merge_threshold": 0.55})
        assert captured.get("threshold") == 0.55

    def test_evolve_promotion_confidence_config_reaches_propose_promotions(self, tmp_path, monkeypatch):
        """Config override of evolve_promotion_confidence must flow to propose_promotions.

        Regression guard: run_evolution previously read the wrong key name
        ('evolution_promotion_confidence'), so user overrides were silently ignored
        and the threshold always fell back to 0.9.
        """
        tier = _tier(str(tmp_path))
        captured = {}

        def spy(tier_dir, min_confidence=0.9, min_sessions=5, now=None):
            captured["min_confidence"] = min_confidence
            return []

        monkeypatch.setattr(ev, "propose_promotions", spy)
        ev.run_evolution(tier, config={"evolve_promotion_confidence": 0.77})
        assert captured.get("min_confidence") == 0.77

    def test_evolve_promotion_sessions_config_reaches_propose_promotions(self, tmp_path, monkeypatch):
        """Config override of evolve_promotion_sessions must flow to propose_promotions.

        Regression guard: run_evolution previously read the wrong key name
        ('evolution_promotion_sessions'), so user overrides were silently ignored
        and the value always fell back to 5.
        """
        tier = _tier(str(tmp_path))
        captured = {}

        def spy(tier_dir, min_confidence=0.9, min_sessions=5, now=None):
            captured["min_sessions"] = min_sessions
            return []

        monkeypatch.setattr(ev, "propose_promotions", spy)
        ev.run_evolution(tier, config={"evolve_promotion_sessions": 11})
        assert captured.get("min_sessions") == 11

    def test_evolve_pattern_min_config_reaches_propose_patterns(self, tmp_path, monkeypatch):
        """Config override of evolve_pattern_min must flow to propose_patterns.

        Regression guard: run_evolution previously read the wrong key name
        ('evolution_pattern_min'), so user overrides were silently ignored
        and the value always fell back to 3.
        """
        tier = _tier(str(tmp_path))
        captured = {}

        def spy(tier_dir, min_count=3, now=None):
            captured["min_count"] = min_count
            return []

        monkeypatch.setattr(ev, "propose_patterns", spy)
        ev.run_evolution(tier, config={"evolve_pattern_min": 7})
        assert captured.get("min_count") == 7


class TestExternalizedMerge:
    def test_model_fn_actually_merges_a_flagged_pair(self, tmp_path):
        from scripts.lib.evolution import propose_merges
        tier = _tier(str(tmp_path))
        # Two near-duplicate learnings (overlapping rule text + shared tag) that
        # the flagger pairs via find_similar at threshold 0.5.
        with open(os.path.join(tier, "docker.yaml"), "w") as f:
            json.dump({"tag": "docker", "learnings": [
                {"id": "L1", "rule": "Always pin the image tag", "tags": ["docker"]},
                {"id": "L2", "rule": "Always pin the container image tag", "tags": ["docker"]},
            ]}, f)

        def fake_model(rule_a, rule_b):
            return "Always pin the image tag for containers"

        result = propose_merges(tier, threshold=0.5, model_fn=fake_model)
        merged = [r for r in result if r.get("merged_rule")]
        assert merged, "model_fn should produce an actual merged rule"
        assert "image tag" in merged[0]["merged_rule"]

    def test_model_fn_none_preserves_flag_only_behavior(self, tmp_path):
        from scripts.lib.evolution import propose_merges
        tier = _tier(str(tmp_path))
        with open(os.path.join(tier, "docker.yaml"), "w") as f:
            json.dump({"tag": "docker", "learnings": [
                {"id": "L1", "rule": "Always pin the image tag", "tags": ["docker"]},
                {"id": "L2", "rule": "Always pin the container image tag", "tags": ["docker"]},
            ]}, f)
        # No model_fn -> today's flag-only behavior (no merged_rule key at all).
        result = propose_merges(tier, threshold=0.5)
        assert result, "flag-only path still flags the pair"
        assert all("merged_rule" not in r for r in result)
