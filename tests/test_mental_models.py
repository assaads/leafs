"""Tests for mental-model artifacts: dataclasses + YAML (JSON) load/save."""

import json
import os
import pytest
from scripts.lib import mental_models as mm


def _tier(tmp_path):
    os.makedirs(str(tmp_path), exist_ok=True)
    return str(tmp_path)


def test_save_then_load_mental_model(tmp_path):
    tier = _tier(tmp_path)
    model = {
        "id": "MM-seam-mismatch",
        "level": "4a",
        "name": "seam-mismatch",
        "relational_skeleton": "producer promises X; consumer assumes Y; X!=Y",
        "defense": "audit the seam",
        "tell_signals": ["quiet symptom", "one-sided fix fails"],
        "instance_ids": ["L1", "L2", "L3"],
        "distinct_domains": ["infra", "config"],
        "validation_status": "validated",
        "reinforced": 0,
        "created": "2026-08-04",
        "last_reinforced": "2026-08-04",
    }
    mm.save_mental_model(tier, model)
    loaded = mm.load_mental_models(tier)
    assert len(loaded) == 1
    assert loaded[0]["id"] == "MM-seam-mismatch"
    assert loaded[0]["level"] == "4a"


def test_load_mental_models_empty_when_missing(tmp_path):
    tier = _tier(tmp_path)
    assert mm.load_mental_models(tier) == []


def test_load_mental_models_ignores_non_list(tmp_path):
    tier = _tier(tmp_path)
    with open(os.path.join(tier, "mental_models.yaml"), "w") as f:
        json.dump({"not": "a list"}, f)
    assert mm.load_mental_models(tier) == []


def test_save_then_load_meta_habit(tmp_path):
    tier = _tier(tmp_path)
    mh = {
        "id": "MH-distrust-channel",
        "level": "5",
        "stance": "assume tools disagree about meaning",
        "when_to_apply": "any integration boundary",
        "derived_from_dispositions": ["MM-seam-mismatch"],
        "prediction": "future integration work surfaces seam traps",
        "validation_status": "provisional",
        "predictive_confirmations": [],
        "created": "2026-08-04",
    }
    mm.save_meta_habit(tier, mh)
    loaded = mm.load_meta_habits(tier)
    assert loaded[0]["id"] == "MH-distrust-channel"
