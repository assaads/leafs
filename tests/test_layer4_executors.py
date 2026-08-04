"""Tests for layer4 executors + prompt loading."""

import os
import json
import tempfile
import pytest
from scripts.lib import layer4_prompts as lp


def test_load_prompt_falls_back_to_bundled_default_when_file_missing():
    cfg = {"layer4_prompt_dir": "/nonexistent/dir", "layer4_prompt_file": "synthesize.md"}
    prompt = lp.load_synthesize_prompt(cfg)
    assert "relational_skeleton" in prompt
    assert "tell_signals" in prompt


def test_load_prompt_reads_user_file_when_present(tmp_path):
    d = tmp_path / "prompts"
    d.mkdir()
    (d / "synthesize.md").write_text("MY CUSTOM PROMPT {cluster_summaries}")
    cfg = {"layer4_prompt_dir": str(d), "layer4_prompt_file": "synthesize.md"}
    assert lp.load_synthesize_prompt(cfg) == "MY CUSTOM PROMPT {cluster_summaries}"


import json
import os
from scripts.lib import layer4_executors as ex
from scripts.lib.layer4_detect import CandidateCluster


def _cluster():
    return CandidateCluster(
        instance_ids=["L1", "L2", "L3"], shared_tags=["infra"], distinct_domains=2,
        trigger="sweep", fingerprint="fp", domains=["infra", "config"],
    )


def _texts():
    return {"L1": {"rule": "r1", "why": "w1"}, "L2": {"rule": "r2", "why": "w2"},
            "L3": {"rule": "r3", "why": "w3"}}


class TestExecutorB:
    def test_emits_additional_context_blob(self, capsys):
        prompt = "PROMPT {cluster_summaries}"
        out = ex.synthesize_inline_B(_cluster(), prompt, _texts())
        # B returns a dict describing the additionalContext to emit (does not
        # call an LLM — the hook emits this; Claude-in-session does the work)
        assert out["executor"] == "B"
        assert "additionalContext" in out
        # the placeholder must be filled with actual summaries
        assert "r1" in out["additionalContext"]

    def test_b_never_raises_on_empty_cluster(self):
        empty = CandidateCluster([], [], 0, "sweep", "fp")
        out = ex.synthesize_inline_B(empty, "P {cluster_summaries}", {})
        assert out["executor"] == "B"


class TestExecutorA:
    def test_returns_proposal_dict(self, tmp_path):
        out = ex.synthesize_proposal_A(_cluster(), "PROMPT", _texts(), now="2026-08-04")
        assert out["type"] == "mental-model"
        assert out["severity"] == "info"
        assert set(out["ids"]) == {"L1", "L2", "L3"}
        assert out["proposal"]["action"] == "synthesize_mental_model"
        assert "PROMPT" in out["proposal"]["prefilled_prompt"]


class TestExecutorC:
    def test_parses_json_from_subprocess(self, monkeypatch):
        def fake_run(cmd, **kwargs):
            class R:
                returncode = 0
                stdout = json.dumps({"name": "seam", "relational_skeleton": "s",
                                     "defense": "d", "tell_signals": ["t"]})
                stderr = ""
            return R()
        monkeypatch.setattr("subprocess.run", fake_run)
        out = ex.synthesize_api_C(_cluster(), _texts(),
                                   api_command="claude -p", api_timeout=60)
        assert out["executor"] == "C"
        assert out["model"]["name"] == "seam"

    def test_c_swallows_subprocess_failure(self, monkeypatch):
        def fake_run(cmd, **kwargs):
            raise RuntimeError("boom")
        monkeypatch.setattr("subprocess.run", fake_run)
        out = ex.synthesize_api_C(_cluster(), _texts(), api_command="claude -p", api_timeout=60)
        assert out["executor"] == "C"
        assert out.get("model") is None
        assert "error" in out
