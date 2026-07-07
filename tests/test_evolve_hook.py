"""Tests for the evolve PostToolUse hook (throttled, silent, never raises)."""

import os
import json
import sys
import subprocess
import tempfile
from unittest import mock
from scripts import evolve


_SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "scripts", "evolve.py",
)


def test_run_processes_tier_and_returns_summary():
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "index.yaml"), "w") as f:
            json.dump({"version": 4, "tags": {}}, f)
        with mock.patch.object(evolve, "global_learnings_dir", return_value=tmp), \
             mock.patch.object(evolve, "project_learnings_dir", return_value=None), \
             mock.patch.object(evolve, "_throttle_file", return_value=os.path.join(tmp, ".evolve_throttle")), \
             mock.patch.object(evolve, "is_throttled", return_value=False):
            summary = evolve.run()
        assert "proposals" in summary
        assert "archived" in summary


def test_throttled_run_is_noop():
    with mock.patch.object(evolve, "global_learnings_dir", return_value="/nonexistent"), \
         mock.patch.object(evolve, "is_throttled", return_value=True):
        summary = evolve.run()
        assert summary == {"proposals": [], "archived": [], "decisions_added": 0,
                           "throttled": True}


def test_main_never_raises_on_bad_stdin():
    from scripts import evolve as e
    import io
    with mock.patch("sys.stdin", io.StringIO("not json")):
        e.main()  # should not raise


# ---------------------------------------------------------------------------
# Never-block subprocess contract — regression guard for the import-bootstrap
# bug (see scripts/capture.py, scripts/reward_signals.py). Invoking evolve.py
# as a subprocess from a FOREIGN cwd must exit 0 with no Traceback, regardless
# of payload, because a module-LOAD ModuleNotFoundError fires before main()'s
# try/except can engage and would block the user's Claude session.
# ---------------------------------------------------------------------------

class TestHookSubprocessContract:
    def test_minimal_payload_exits_0_from_foreign_cwd(self):
        """A valid PostToolUse payload must not crash from a foreign cwd."""
        payload = json.dumps({
            "tool_name": "Edit",
            "tool_input": {"file_path": "/tmp/x.py"},
            "tool_response": {"success": True},
        })
        with tempfile.TemporaryDirectory() as foreign:
            env = {**os.environ, "HOME": foreign, "PWD": foreign}
            proc = subprocess.run(
                [sys.executable, _SCRIPT],
                input=payload, cwd=foreign,
                capture_output=True, text=True, timeout=15, env=env,
            )
        assert proc.returncode == 0, (
            f"expected exit 0, got {proc.returncode}\n--- stderr ---\n{proc.stderr}"
        )
        assert "Traceback" not in proc.stderr, (
            f"Traceback in stderr:\n{proc.stderr}"
        )

    def test_malformed_json_exits_0_no_traceback(self):
        """Malformed/empty stdin must never block the user's session."""
        for bad in ("", "{not json", "garbage"):
            with tempfile.TemporaryDirectory() as foreign:
                env = {**os.environ, "HOME": foreign, "PWD": foreign}
                proc = subprocess.run(
                    [sys.executable, _SCRIPT],
                    input=bad, cwd=foreign,
                    capture_output=True, text=True, timeout=15, env=env,
                )
                assert proc.returncode == 0, (
                    f"input={bad!r}: exit={proc.returncode} stderr=\n{proc.stderr}"
                )
                assert "Traceback" not in proc.stderr, (
                    f"input={bad!r}: Traceback in stderr:\n{proc.stderr}"
                )
