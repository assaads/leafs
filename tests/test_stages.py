"""Tests for the staged-propagation system (lib/stages.py)."""

import pytest
from scripts.lib.stages import (
    STAGE_VALUES, compute_stage, record_validation, enforce_stage,
    distinct_sessions, distinct_projects, _vh,
)


class TestEnums:
    def test_stage_values(self):
        assert STAGE_VALUES == [
            "stage0_temporary", "stage1_validated",
            "stage2_tested", "stage3_permanent",
        ]


def _vh_entry(session, project="proj", reward="positive"):
    return {"session_id": session, "project": project, "reward": reward,
            "at": "2026-07-05"}


class TestComputeStage:
    def test_no_validations_is_stage0(self):
        assert compute_stage({"confidence": 0.3, "validation_history": []}) == \
            "stage0_temporary"

    def test_two_sessions_mid_conf_is_stage1(self):
        l = {"confidence": 0.55,
             "validation_history": [_vh_entry("s1"), _vh_entry("s2")]}
        assert compute_stage(l) == "stage1_validated"

    def test_five_sessions_high_conf_is_stage2(self):
        vh = [_vh_entry(f"s{i}") for i in range(5)]
        assert compute_stage({"confidence": 0.75, "validation_history": vh}) == \
            "stage2_tested"

    def test_ten_sessions_three_projects_very_high_conf_is_stage3(self):
        vh = ([_vh_entry(f"s{i}", project="p1") for i in range(4)] +
              [_vh_entry(f"s{i}", project="p2") for i in range(4, 7)] +
              [_vh_entry(f"s{i}", project="p3") for i in range(7, 10)])
        assert compute_stage({"confidence": 0.92, "validation_history": vh}) == \
            "stage3_permanent"

    def test_low_confidence_caps_stage(self):
        # 10 sessions but low confidence → not stage3
        vh = [_vh_entry(f"s{i}") for i in range(10)]
        assert compute_stage({"confidence": 0.5, "validation_history": vh}) != \
            "stage3_permanent"


class TestRecordValidation:
    def test_appends_validation(self):
        l = {"validation_history": []}
        record_validation(l, "s1", "proj", "positive", now="2026-07-05")
        assert len(l["validation_history"]) == 1

    def test_dedupes_per_session(self):
        l = {"validation_history": []}
        record_validation(l, "s1", "proj", "positive", now="2026-07-05")
        record_validation(l, "s1", "proj", "negative", now="2026-07-05")
        assert len(l["validation_history"]) == 1  # same session, no dup


class TestEnforceStage:
    def test_stage0_forces_local_scope(self):
        l = {"stage": "stage0_temporary", "scope": "user", "confidence": 0.3}
        enforce_stage(l)
        assert l["scope"] == "local"

    def test_stage1_forces_project_scope(self):
        l = {"stage": "stage1_validated", "scope": "local", "confidence": 0.6}
        enforce_stage(l)
        assert l["scope"] == "project"

    def test_stage3_applies_permanent_floor(self):
        l = {"stage": "stage3_permanent", "scope": "user", "confidence": 0.5}
        enforce_stage(l, permanent_floor=0.7)
        assert l["confidence"] == 0.7

    def test_enforce_computes_stage_when_missing(self):
        l = {"confidence": 0.55,
             "validation_history": [_vh_entry("s1"), _vh_entry("s2")]}
        enforce_stage(l)
        assert l["stage"] == "stage1_validated"
        assert l["scope"] == "project"


class TestDistinctCounters:
    def test_distinct_sessions(self):
        vh = [_vh_entry("s1"), _vh_entry("s1"), _vh_entry("s2")]
        assert distinct_sessions(vh) == 2

    def test_distinct_projects(self):
        vh = [_vh_entry("s1", "p1"), _vh_entry("s2", "p2")]
        assert distinct_projects(vh) == 2


class TestPromotionProposals:
    def test_proposes_stage1_for_two_session_entry(self, tmp_path):
        import os, json
        from scripts.lib import stages
        tier = str(tmp_path)
        os.makedirs(tier, exist_ok=True)
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [{
                "id": "L1", "rule": "r", "tags": ["backend"],
                "confidence": 0.6, "stage": "stage0_temporary",
                "validation_history": [_vh_entry("s1"), _vh_entry("s2")],
            }]}, f)
        with open(os.path.join(tier, "index.yaml"), "w") as f:
            json.dump({"version": 4, "tags": {"backend": {"file": "backend.yaml"}}}, f)
        proposals = stages.promotion_proposals(tier, now="2026-07-05")
        assert any(p["to_stage"] == "stage1_validated" and "L1" in p["ids"]
                   for p in proposals)

    def test_no_proposal_when_already_at_earned_stage(self, tmp_path):
        import os, json
        from scripts.lib import stages
        tier = str(tmp_path)
        os.makedirs(tier, exist_ok=True)
        with open(os.path.join(tier, "backend.yaml"), "w") as f:
            json.dump({"tag": "backend", "learnings": [{
                "id": "L1", "rule": "r", "tags": ["backend"],
                "confidence": 0.3, "stage": "stage0_temporary",
                "validation_history": [],
            }]}, f)
        with open(os.path.join(tier, "index.yaml"), "w") as f:
            json.dump({"version": 4, "tags": {"backend": {"file": "backend.yaml"}}}, f)
        assert stages.promotion_proposals(tier) == []
