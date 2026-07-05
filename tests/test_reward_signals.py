"""Integration tests for the reward_signals UserPromptSubmit hook."""

import os
import json
import tempfile
from unittest import mock
from scripts import reward_signals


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
