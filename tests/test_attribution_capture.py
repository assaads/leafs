"""Tests that capture.py attributes failures using the session step log."""

import os
import json
import tempfile
from unittest import mock
from scripts import capture


def _seed_steps(path, steps):
    with open(path, "w") as f:
        json.dump(steps, f)


def _run(text, steps_state):
    tmp = tempfile.mkdtemp()
    with mock.patch.object(capture, "global_learnings_dir", return_value=tmp), \
         mock.patch.object(capture, "project_learnings_dir", return_value=tmp), \
         mock.patch.object(capture, "detect_scope", return_value="global"), \
         mock.patch.object(capture, "detect_scope_detail", return_value=""), \
         mock.patch.object(capture, "detect_tags", return_value=["backend"]), \
         mock.patch.object(capture, "steps_state_file", return_value=steps_state):
        capture._write_learning("correction", 0.7, text, [])
    with open(os.path.join(tmp, "pending.yaml")) as f:
        return json.load(f)["learnings"][-1]


def test_correction_attributes_to_most_recent_step(tmp_path):
    state = str(tmp_path / ".session_steps.json")
    _seed_steps(state, [
        {"tool": "Edit", "summary": "x", "step_index": 0},
        {"tool": "Edit", "summary": "y", "step_index": 1},
    ])
    entry = _run("no, you used the wrong function there", state)
    assert entry["failure_step_index"] == 1  # most recent
    assert entry["failure_step_category"] == "tool_misuse"


def test_no_steps_no_index(tmp_path):
    state = str(tmp_path / ".session_steps.json")
    entry = _run("no, you used the wrong function there", state)
    # category still classified from text; step index None (no steps)
    assert entry["failure_step_category"] == "tool_misuse"
    assert entry.get("failure_step_index") is None
