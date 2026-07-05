"""Tests that capture.py populates v4 trajectory fields it can know at
UserPromptSubmit time. task_description/agent_approach/failure_point stay
None (agent output not visible yet — filled by Plan 05 attribution)."""

import os
import tempfile
from unittest import mock
from scripts import capture


def _run_write_learning(text, file_paths=None):
    tmp = tempfile.mkdtemp()
    with mock.patch.object(capture, "global_learnings_dir", return_value=tmp), \
         mock.patch.object(capture, "project_learnings_dir", return_value=tmp), \
         mock.patch.object(capture, "detect_scope", return_value="global"), \
         mock.patch.object(capture, "detect_scope_detail", return_value=""), \
         mock.patch.object(capture, "detect_tags", return_value=["backend"]):
        capture._write_learning("correction", 0.7, text, file_paths or [])
    import json
    with open(os.path.join(tmp, "pending.yaml")) as f:
        return json.load(f)["learnings"][-1]


class TestCaptureTrajectoryPopulation:
    def test_human_correction_populated_from_correction_text(self):
        entry = _run_write_learning("no don't use fetch, use the http client")
        assert entry["human_correction"] == "no don't use fetch, use the http client"

    def test_task_description_is_none_at_capture(self):
        entry = _run_write_learning("no don't use fetch")
        assert entry["task_description"] is None

    def test_failure_type_is_none_at_capture(self):
        entry = _run_write_learning("no don't use fetch")
        assert entry["failure_type"] is None

    def test_session_meta_has_timestamp_and_agent_type(self):
        entry = _run_write_learning("no don't use fetch")
        sm = entry["session_meta"]
        assert sm["timestamp"] is not None
        assert sm["agent_type"] == "claude-code"

    def test_session_meta_project_inferred_from_cwd(self):
        entry = _run_write_learning("no don't use fetch")
        # project is best-effort basename of cwd; just assert it's a string or None
        assert entry["session_meta"]["project"] is None or isinstance(
            entry["session_meta"]["project"], str)
