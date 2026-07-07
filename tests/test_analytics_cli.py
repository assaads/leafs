"""Tests for the analytics CLI."""

import os
import json
import subprocess
import sys
import tempfile
from unittest import mock
from scripts import analytics as cli


_SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "scripts", "analytics.py",
)


def _tier(tmp):
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "backend.yaml"), "w") as f:
        json.dump({"tag": "backend", "learnings": [
            {"id": "L1", "rule": "r", "tags": ["backend"], "confidence": 0.5,
             "failure_type": "wrong_syntax"}]}, f)
    with open(os.path.join(tmp, "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {"backend": {"file": "backend.yaml"}}}, f)
    return tmp


def test_compute_mode_persists_and_prints(capsys):
    with tempfile.TemporaryDirectory() as tmp:
        _tier(tmp)
        with mock.patch.object(cli, "global_learnings_dir", return_value=tmp), \
             mock.patch.object(cli, "project_learnings_dir", return_value=None), \
             mock.patch.object(cli, "_throttle_file", return_value=os.path.join(tmp, ".a_throttle")), \
             mock.patch.object(cli, "is_throttled", return_value=False):
            cli.main(["--compute"])
        assert os.path.exists(os.path.join(tmp, "_analytics.yaml"))


def test_query_mode_prints_answer(capsys):
    with tempfile.TemporaryDirectory() as tmp:
        _tier(tmp)
        with mock.patch.object(cli, "global_learnings_dir", return_value=tmp), \
             mock.patch.object(cli, "project_learnings_dir", return_value=None):
            cli.main(["--query", "top recurring error types"])
        out = capsys.readouterr().out
        assert "wrong_syntax" in out


def test_no_args_defaults_to_query_full(capsys):
    with tempfile.TemporaryDirectory() as tmp:
        _tier(tmp)
        with mock.patch.object(cli, "global_learnings_dir", return_value=tmp), \
             mock.patch.object(cli, "project_learnings_dir", return_value=None):
            cli.main([])
        out = capsys.readouterr().out
        assert "error_frequency" in out


class TestCliSubprocessContract:
    """Direct invocation `python3 scripts/analytics.py --json` must work from a
    foreign cwd. Regression guard for the import-bootstrap bug: the broken
    `from scripts.lib.*` style crashed at module-load with ModuleNotFoundError
    (in-process tests masked it because pytest injects rootdir onto sys.path).
    """

    def test_json_mode_exits_0_no_traceback_from_foreign_cwd(self):
        with tempfile.TemporaryDirectory() as foreign:
            env = {**os.environ, "HOME": foreign, "PWD": foreign}
            proc = subprocess.run(
                [sys.executable, _SCRIPT, "--json"],
                cwd=foreign, capture_output=True, text=True, timeout=15, env=env,
            )
        assert proc.returncode == 0, (
            f"expected exit 0, got {proc.returncode}\n--- stderr ---\n{proc.stderr}"
        )
        assert "Traceback" not in proc.stderr, (
            f"Traceback in stderr:\n{proc.stderr}"
        )
        assert proc.stdout.strip(), (
            f"expected non-empty stdout, got empty. stdout={proc.stdout!r}"
        )


class TestHookSubprocessContract:
    """Never-block contract: analytics.py invoked as a PostToolUse hook
    (`--compute`, PostToolUse JSON on stdin) from a FOREIGN cwd must exit 0
    with no Traceback. The try/except Exception: pass shield in main() plus
    the sys.path bootstrap make this hold regardless of payload/state.
    """

    def test_compute_hook_exits_0_no_traceback_from_foreign_cwd(self):
        payload = json.dumps({
            "tool_name": "Edit",
            "tool_input": {"file_path": "/tmp/x.py"},
            "tool_response": {"success": True},
        })
        with tempfile.TemporaryDirectory() as foreign:
            env = {**os.environ, "HOME": foreign, "PWD": foreign}
            proc = subprocess.run(
                [sys.executable, _SCRIPT, "--compute"],
                input=payload, cwd=foreign,
                capture_output=True, text=True, timeout=15, env=env,
            )
        assert proc.returncode == 0, (
            f"expected exit 0, got {proc.returncode}\n--- stderr ---\n{proc.stderr}"
        )
        assert "Traceback" not in proc.stderr, (
            f"Traceback in stderr:\n{proc.stderr}"
        )

    def test_malformed_stdin_exits_0_no_traceback(self):
        """Malformed/empty stdin must never block the user's session."""
        for bad in ("", "{not json", "garbage"):
            with tempfile.TemporaryDirectory() as foreign:
                env = {**os.environ, "HOME": foreign, "PWD": foreign}
                proc = subprocess.run(
                    [sys.executable, _SCRIPT, "--compute"],
                    input=bad, cwd=foreign,
                    capture_output=True, text=True, timeout=15, env=env,
                )
                assert proc.returncode == 0, (
                    f"input={bad!r}: exit={proc.returncode} stderr=\n{proc.stderr}"
                )
                assert "Traceback" not in proc.stderr, (
                    f"input={bad!r}: Traceback in stderr:\n{proc.stderr}"
                )
