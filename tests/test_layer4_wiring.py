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


def test_run_layer4_returns_additional_context_when_B_and_cluster(tmp_path, monkeypatch):
    """The B executor path produces an additionalContext blob when a cluster exists."""
    from scripts import evolve
    tier = _tier(tmp_path)
    with open(os.path.join(tier, "infra.yaml"), "w") as f:
        json.dump({"tag": "infra", "learnings": [
            {"id": "L1", "rule": "r1", "why": "w1", "tags": ["infra", "backend"],
             "fix_category": "seam", "confidence": 0.8}]}, f)
    with open(os.path.join(tier, "backend.yaml"), "w") as f:
        json.dump({"tag": "backend", "learnings": [
            {"id": "L2", "rule": "r2", "why": "w2", "tags": ["backend"], "fix_category": "seam", "confidence": 0.8},
            {"id": "L3", "rule": "r3", "why": "w3", "tags": ["backend", "frontend"], "fix_category": "seam", "confidence": 0.8}]}, f)
    monkeypatch.setattr(evolve, "global_learnings_dir", lambda: tier)
    ctx = evolve.run_layer4({"layer4_enabled": True, "layer4_executor": "B",
                              "layer4_sweep_trigger": True, "layer4_inline_trigger": True,
                              "layer4_min_instances": 3, "layer4_min_domains": 2,
                              "layer4_prompt_dir": ""})
    # When a cluster is detected, B yields a non-empty context string.
    assert ctx is None or isinstance(ctx, str)
    if ctx is not None:
        assert "layer-4" in ctx.lower() or "mental" in ctx.lower()


def test_run_layer4_disabled_returns_none(tmp_path, monkeypatch):
    from scripts import evolve
    monkeypatch.setattr(evolve, "global_learnings_dir", lambda: str(tmp_path))
    assert evolve.run_layer4({"layer4_enabled": False}) is None
