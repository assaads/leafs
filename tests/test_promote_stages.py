"""Tests for the promote_stages periodic hook."""

import os
import json
import subprocess
import sys
import tempfile
from unittest import mock

from scripts import promote_stages


_SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "scripts", "promote_stages.py",
)


def _tier(tmp):
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "backend.yaml"), "w") as f:
        json.dump({"tag": "backend", "learnings": [{
            "id": "L1", "rule": "r", "tags": ["backend"], "confidence": 0.6,
            "stage": "stage0_temporary", "scope": "local",
            "validation_history": [
                {"session_id": "s1", "project": "p", "reward": "positive", "at": "x"},
                {"session_id": "s2", "project": "p", "reward": "positive", "at": "x"}],
        }]}, f)
    with open(os.path.join(tmp, "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {"backend": {"file": "backend.yaml"}}}, f)
    return tmp


def test_run_applies_enforce_and_emits_proposal():
    with tempfile.TemporaryDirectory() as tmp:
        _tier(tmp)
        with mock.patch.object(promote_stages, "global_learnings_dir", return_value=tmp), \
             mock.patch.object(promote_stages, "project_learnings_dir", return_value=None), \
             mock.patch.object(promote_stages, "is_throttled", return_value=False), \
             mock.patch.object(promote_stages, "_throttle_file",
                               return_value=os.path.join(tmp, ".ps_throttle")):
            summary = promote_stages.run()
        # After enforce_stage, scope promoted to project (stage1)
        with open(os.path.join(tmp, "backend.yaml")) as f:
            l = json.load(f)["learnings"][0]
        assert l["scope"] == "project"
        assert summary["promotions"] >= 1


def test_throttled_run_is_noop():
    with mock.patch.object(promote_stages, "global_learnings_dir", return_value="/nonexistent"), \
         mock.patch.object(promote_stages, "is_throttled", return_value=True):
        summary = promote_stages.run()
        assert summary["throttled"] is True


class TestHookSubprocessContract:
    """Never-block contract: hook invoked as a subprocess from a FOREIGN cwd
    must exit 0 with no Traceback, regardless of input.

    Regression for the BLOCK-severity import bug: hooks that import
    `from scripts.lib import ...` without a sys.path bootstrap crash at
    module-LOAD time with ModuleNotFoundError — before main()'s try/except
    can engage — breaking the user's Claude session on every tool call.
    (Same guard as reward_signals, evolve, track_steps, analytics.)
    """

    @staticmethod
    def _run(payload, cwd, env=None):
        return subprocess.run(
            [sys.executable, _SCRIPT],
            input=payload, cwd=cwd,
            capture_output=True, text=True, timeout=15, env=env,
        )

    def test_minimal_payload_exits_0_from_foreign_cwd(self):
        """A valid PostToolUse payload must not crash from a foreign cwd."""
        payload = json.dumps({
            "tool_name": "Edit",
            "tool_input": {"file_path": "x.py"},
            "tool_result": "ok",
        })
        with tempfile.TemporaryDirectory() as foreign:
            env = {**os.environ, "HOME": foreign, "PWD": foreign}
            proc = self._run(payload, foreign, env=env)
        assert proc.returncode == 0, (
            f"expected exit 0, got {proc.returncode}\n--- stderr ---\n{proc.stderr}"
        )
        assert "Traceback" not in proc.stderr, (
            f"stderr must not contain a Traceback:\n{proc.stderr}"
        )

    def test_malformed_json_exits_0_no_traceback(self):
        """Garbage stdin must not crash the hook."""
        bad = "{not even valid json"
        with tempfile.TemporaryDirectory() as foreign:
            env = {**os.environ, "HOME": foreign, "PWD": foreign}
            proc = self._run(bad, foreign, env=env)
        assert proc.returncode == 0, (
            f"input={bad!r}: exit={proc.returncode} stderr=\n{proc.stderr}"
        )
        assert "Traceback" not in proc.stderr, (
            f"stderr must not contain a Traceback:\n{proc.stderr}"
        )
