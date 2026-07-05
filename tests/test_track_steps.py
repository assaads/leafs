"""Tests for the track_steps PostToolUse hook."""

import os
import json
import subprocess
import sys
import tempfile
from unittest import mock

from scripts import track_steps


_SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "scripts", "track_steps.py",
)


def test_appends_step_to_session_log():
    with tempfile.TemporaryDirectory() as tmp:
        state = os.path.join(tmp, ".session_steps.json")
        payload = {"tool_name": "Edit",
                   "tool_input": {"file_path": "app.py", "old_string": "a"},
                   "tool_result": "ok"}
        with mock.patch.object(track_steps, "_state_file", return_value=state):
            track_steps.run(json.dumps(payload))
        with open(state) as f:
            log = json.load(f)
        assert len(log) == 1
        assert log[0]["tool"] == "Edit"
        assert log[0]["step_index"] == 0


def test_log_capped_to_window():
    with tempfile.TemporaryDirectory() as tmp:
        state = os.path.join(tmp, ".session_steps.json")
        with mock.patch.object(track_steps, "_state_file", return_value=state), \
             mock.patch.object(track_steps, "STEP_WINDOW", 3):
            for i in range(5):
                track_steps.run(json.dumps({"tool_name": "Edit", "tool_input": {},
                                            "tool_result": str(i)}))
        with open(state) as f:
            log = json.load(f)
        assert len(log) == 3  # capped
        # step_index is monotonic across the window
        idxs = [s["step_index"] for s in log]
        assert idxs == sorted(idxs)


def test_main_silent_on_bad_stdin():
    import io
    with mock.patch("sys.stdin", io.StringIO("")):
        track_steps.main()  # no raise


class TestHookSubprocessContract:
    """Never-block contract: hook invoked as a subprocess from a FOREIGN cwd
    must exit 0 with no Traceback, regardless of input.

    Regression for the BLOCK-severity import bug: hooks that import
    `from scripts.lib import ...` without a sys.path bootstrap crash at
    module-LOAD time with ModuleNotFoundError — before main()'s try/except
    can engage — breaking the user's Claude session on every tool call.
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
