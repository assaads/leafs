"""Tests for the analytics CLI."""

import os
import json
import tempfile
from unittest import mock
from scripts import analytics as cli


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
