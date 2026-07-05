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
