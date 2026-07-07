"""Tests that new entries enter stage0 and consolidate enforces stage scope."""

import os
import json
import tempfile
from unittest import mock
from scripts import capture
from scripts.lib.storage import consolidate_pending, save_pending


def test_new_capture_enters_stage0(tmp_path):
    tmp = str(tmp_path)
    with mock.patch.object(capture, "global_learnings_dir", return_value=tmp), \
         mock.patch.object(capture, "project_learnings_dir", return_value=tmp), \
         mock.patch.object(capture, "detect_scope", return_value="global"), \
         mock.patch.object(capture, "detect_scope_detail", return_value=""), \
         mock.patch.object(capture, "detect_tags", return_value=["backend"]):
        capture._write_learning("correction", 0.7, "no don't use fetch", [])
    with open(os.path.join(tmp, "pending.yaml")) as f:
        entry = json.load(f)["learnings"][-1]
    assert entry["stage"] == "stage0_temporary"
    assert entry["validation_history"] == []


def test_consolidate_enforces_stage_scope(tmp_path):
    tier = str(tmp_path)
    os.makedirs(tier, exist_ok=True)
    with open(os.path.join(tier, "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {}}, f)
    # A stage0 entry scoped "user" should be demoted to "local" on consolidate
    save_pending(tier, [{"rule": "Always validate input before processing",
                         "type": "bugfix", "tags": ["backend"], "scope": "user",
                         "stage": "stage0_temporary", "validation_history": [],
                         "confidence": 0.3}])
    consolidate_pending(tier)
    with open(os.path.join(tier, "backend.yaml")) as f:
        l = json.load(f)["learnings"][0]
    assert l["scope"] == "local"  # stage0 → local
    assert l["stage"] == "stage0_temporary"
