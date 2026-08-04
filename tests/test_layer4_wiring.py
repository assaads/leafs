"""Tests that evolution protects mental_models/meta_habits files from
 _iter_tag_files and survives their presence in run_evolution."""

import json
import os
import pytest
from scripts.lib import evolution as ev


def _tier(tmp_path):
    os.makedirs(str(tmp_path), exist_ok=True)
    with open(os.path.join(str(tmp_path), "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {}}, f)
    return str(tmp_path)


def test_mental_models_file_not_iterated_as_tag_file(tmp_path):
    tier = _tier(tmp_path)
    with open(os.path.join(tier, "mental_models.yaml"), "w") as f:
        json.dump([{"id": "MM1", "level": "4a"}], f)
    with open(os.path.join(tier, "meta_habits.yaml"), "w") as f:
        json.dump([{"id": "MH1", "level": "5"}], f)
    files = list(ev._iter_tag_files(tier))
    assert "mental_models.yaml" not in files
    assert "meta_habits.yaml" not in files


def test_run_evolution_does_not_crash_with_mental_models_present(tmp_path):
    tier = _tier(tmp_path)
    with open(os.path.join(tier, "mental_models.yaml"), "w") as f:
        json.dump([{"id": "MM1", "level": "4a", "name": "x",
                    "validation_status": "validated", "instance_ids": ["L1"]}], f)
    result = ev.run_evolution(tier, config={})
    assert "proposals" in result  # did not crash
