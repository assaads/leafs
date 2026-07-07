"""Integration tests for the reward_signals UserPromptSubmit hook."""

import os
import json
import subprocess
import sys
import tempfile
from unittest import mock
from scripts import reward_signals

_SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "scripts", "reward_signals.py",
)


def _seed_tier(tmp, tag="backend", lid="L1", conf=0.5):
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "backend.yaml"), "w") as f:
        json.dump({"tag": tag, "learnings": [
            {"id": lid, "rule": "r", "confidence": conf, "tags": [tag],
             "metrics": {"successes": 0, "failures": 0, "applied_count": 0},
             "reward_window": []}]}, f)
    with open(os.path.join(tmp, "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {tag: {"file": "backend.yaml"}}}, f)
    return tmp


class TestHookMain:
    def test_negative_signal_lowers_confidence_of_tag_matched_entry(self, capsys):
        with tempfile.TemporaryDirectory() as tmp:
            _seed_tier(tmp)
            state = os.path.join(tmp, ".session_questions.json")
            payload = {"prompt": "no that's wrong, fix it"}
            with mock.patch.object(reward_signals, "global_learnings_dir", return_value=tmp), \
                 mock.patch.object(reward_signals, "project_learnings_dir", return_value=None), \
                 mock.patch.object(reward_signals, "_state_file", return_value=state), \
                 mock.patch.object(reward_signals, "detect_tags", return_value=["backend"]):
                reward_signals.run(json.dumps(payload))
            with open(os.path.join(tmp, "backend.yaml")) as f:
                data = json.load(f)
            assert data["learnings"][0]["confidence"] < 0.5
            assert data["learnings"][0]["metrics"]["failures"] == 1

    def test_positive_signal_raises_confidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            _seed_tier(tmp)
            state = os.path.join(tmp, ".session_questions.json")
            with mock.patch.object(reward_signals, "global_learnings_dir", return_value=tmp), \
                 mock.patch.object(reward_signals, "project_learnings_dir", return_value=None), \
                 mock.patch.object(reward_signals, "_state_file", return_value=state), \
                 mock.patch.object(reward_signals, "detect_tags", return_value=["backend"]):
                reward_signals.run(json.dumps({"prompt": "perfect, thanks"}))
            with open(os.path.join(tmp, "backend.yaml")) as f:
                data = json.load(f)
            assert data["learnings"][0]["confidence"] > 0.5

    def test_neutral_message_does_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            _seed_tier(tmp)
            state = os.path.join(tmp, ".session_questions.json")
            with mock.patch.object(reward_signals, "global_learnings_dir", return_value=tmp), \
                 mock.patch.object(reward_signals, "project_learnings_dir", return_value=None), \
                 mock.patch.object(reward_signals, "_state_file", return_value=state), \
                 mock.patch.object(reward_signals, "detect_tags", return_value=[]):
                reward_signals.run(json.dumps({"prompt": "what time is it"}))
            with open(os.path.join(tmp, "backend.yaml")) as f:
                data = json.load(f)
            assert data["learnings"][0]["confidence"] == 0.5  # unchanged

    def test_duplicate_question_fires_negative(self):
        with tempfile.TemporaryDirectory() as tmp:
            _seed_tier(tmp)
            state = os.path.join(tmp, ".session_questions.json")
            with open(state, "w") as f:
                json.dump(["how do i fix the login bug"], f)
            with mock.patch.object(reward_signals, "global_learnings_dir", return_value=tmp), \
                 mock.patch.object(reward_signals, "project_learnings_dir", return_value=None), \
                 mock.patch.object(reward_signals, "_state_file", return_value=state), \
                 mock.patch.object(reward_signals, "detect_tags", return_value=["backend"]):
                reward_signals.run(json.dumps({"prompt": "how do i fix the login bug?"}))
            with open(os.path.join(tmp, "backend.yaml")) as f:
                data = json.load(f)
            # duplicate → negative reward applied
            assert data["learnings"][0]["metrics"]["failures"] == 1


class TestHookSubprocessContract:
    """Never-block contract: hook invoked as a subprocess from a FOREIGN cwd
    must exit 0 with no Traceback, regardless of input.

    Regression for the BLOCK-severity import bug: when the hook was loaded via
    `from scripts.lib import ...` without a sys.path bootstrap, running it from
    a cwd that is not the worktree root crashed at module-LOAD time with
    ModuleNotFoundError — before main()'s try/except could engage — breaking
    the user's Claude session on every prompt.
    """

    @staticmethod
    def _run(payload, cwd):
        return subprocess.run(
            [sys.executable, _SCRIPT],
            input=payload, cwd=cwd,
            capture_output=True, text=True, timeout=15,
        )

    def test_minimal_payload_exits_0_from_foreign_cwd(self):
        """RED baseline: a valid UserPromptSubmit payload must not crash."""
        payload = json.dumps({"prompt": "perfect, thanks"})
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

    def test_rewards_disabled_exits_0_and_writes_nothing(self):
        """Never-block rail (a): rewards_enabled=False short-circuits silently,
        writing no state files. Guards that the disabled path also exits 0."""
        with tempfile.TemporaryDirectory() as foreign:
            cfg_dir = os.path.join(foreign, ".claude", "learnings")
            os.makedirs(cfg_dir, exist_ok=True)
            # Config file is JSON-encoded despite the .yaml name (see lib/config.py).
            with open(os.path.join(cfg_dir, "leafs-config.yaml"), "w") as f:
                json.dump({"rewards_enabled": False}, f)
            payload = json.dumps({"prompt": "perfect, thanks"})
            env = {**os.environ, "HOME": foreign, "PWD": foreign}
            proc = subprocess.run(
                [sys.executable, _SCRIPT],
                input=payload, cwd=foreign,
                capture_output=True, text=True, timeout=15, env=env,
            )
            state_file = os.path.join(cfg_dir, ".session_questions.json")
            assert proc.returncode == 0, f"exit={proc.returncode} stderr=\n{proc.stderr}"
            assert "Traceback" not in proc.stderr
            assert not os.path.exists(state_file), "disabled hook must not write state"

    def test_malformed_json_exits_0_no_traceback(self):
        """Never-block rail (b): malformed/empty stdin must not crash the hook.
        The user's session must never be blocked by a bad payload."""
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


def test_reward_signal_records_validation_history():
    import os, json, tempfile
    from unittest import mock
    from scripts import reward_signals
    with tempfile.TemporaryDirectory() as tmp:
        _seed_tier(tmp)
        state = os.path.join(tmp, ".session_questions.json")
        with mock.patch.object(reward_signals, "global_learnings_dir", return_value=tmp), \
             mock.patch.object(reward_signals, "project_learnings_dir", return_value=None), \
             mock.patch.object(reward_signals, "_state_file", return_value=state), \
             mock.patch.object(reward_signals, "detect_tags", return_value=["backend"]), \
             mock.patch.dict("os.environ", {"LEAFS_SESSION_ID": "sess-42"}):
            reward_signals.run(json.dumps({"prompt": "perfect, thanks"}))
        with open(os.path.join(tmp, "backend.yaml")) as f:
            l = json.load(f)["learnings"][0]
        assert any(v.get("session_id") == "sess-42"
                   for v in l.get("validation_history", []))
