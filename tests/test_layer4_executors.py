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
