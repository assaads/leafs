"""Tests that consolidate_pending applies governance before placement."""

import os
import json
import tempfile
from scripts.lib.storage import consolidate_pending, save_pending, load_index


def _seed_tier(tmp):
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {}}, f)
    return tmp


def test_consolidate_applies_quality_score(tmp_path):
    tier = str(tmp_path)
    _seed_tier(tier)
    save_pending(tier, [{"rule": "Always validate input before processing",
                         "type": "bugfix", "tags": ["backend"], "scope": "user"}])
    consolidate_pending(tier)
    with open(os.path.join(tier, "backend.yaml")) as f:
        data = json.load(f)
    l = data["learnings"][0]
    assert "quality_score" in l
    assert "total" in l["quality_score"]


def test_consolidate_one_off_demoted_to_local(tmp_path):
    tier = str(tmp_path)
    _seed_tier(tier)
    save_pending(tier, [{"rule": "Pin react to 18.2.0.4-beta exactly here",
                         "type": "bugfix", "tags": ["frontend"], "scope": "user"}])
    consolidate_pending(tier)
    with open(os.path.join(tier, "frontend.yaml")) as f:
        data = json.load(f)
    l = data["learnings"][0]
    assert l.get("one_off") is True
    assert l["scope"] == "local"


def test_consolidate_preference_downgraded_to_project(tmp_path):
    tier = str(tmp_path)
    _seed_tier(tier)
    save_pending(tier, [{"rule": "I prefer tabs over spaces",
                         "type": "preference", "tags": ["patterns"], "scope": "user"}])
    consolidate_pending(tier)
    with open(os.path.join(tier, "patterns.yaml")) as f:
        data = json.load(f)
    l = data["learnings"][0]
    assert l["scope"] == "project"
