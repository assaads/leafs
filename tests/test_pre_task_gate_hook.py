"""Tests for the pre_task_gate hook entrypoint (scripts/pre_task_gate.py).

The hook's main() is never-crash + stdin-driven, so we test the pure ``run``
helper that takes parsed stdin + a tier_dir override and returns the JSON
string to print (or "" to print nothing).
"""

import json
import os

from scripts import pre_task_gate as hook


def _write_learning(tier_dir, tag, rule, failure_type="null-check", applied=3,
                    confidence=0.8, fix_category=None):
    """Append a learning dict to <tier_dir>/<tag>.yaml.

    LeaFS tag files are JSON on disk (despite the .yaml extension) —
    storage.load_tag_file -> _read_file uses json.load, NOT yaml.safe_load
    (the JSON helper silently returns {} for YAML; see load_pending's "Bug B"
    note). So fixtures MUST be written as JSON to match real on-disk format.
    """
    path = os.path.join(tier_dir, f"{tag}.yaml")
    data = {"tag": tag, "learnings": []}
    if os.path.exists(path):
        with open(path) as f:
            try:
                existing = json.load(f)
                if isinstance(existing, dict):
                    data = existing
                    data.setdefault("learnings", [])
            except (json.JSONDecodeError, ValueError):
                pass
    entry = {
        "id": rule[:8], "rule": rule, "tags": [tag], "confidence": confidence,
        "failure_type": failure_type, "metrics": {"applied_count": applied},
    }
    if fix_category is not None:
        entry["fix_category"] = fix_category
    data["learnings"].append(entry)
    os.makedirs(tier_dir, exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f)


def test_run_no_prompt_returns_empty(tmp_path):
    out = hook.run(json.dumps({}), tier_dir=str(tmp_path))
    assert out == ""


def test_run_emits_warning_when_relevant_failure_exists(tmp_path):
    # detect_tags resolves "docker"/"deploy" prose -> ["infra"], so an infra
    # risk learning is genuinely relevant and must surface.
    _write_learning(str(tmp_path), "infra", "guard against null deploy config",
                    failure_type="null-check", applied=4)
    stdin = json.dumps({"prompt": "update the docker deploy for the api"})
    out = hook.run(stdin, tier_dir=str(tmp_path))
    assert out != ""
    parsed = json.loads(out)
    assert parsed["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert "guard against null deploy config" in parsed["hookSpecificOutput"]["additionalContext"]


def test_run_silent_when_no_relevant_failure(tmp_path):
    # An infra-tagged failure must NOT surface for an auth-only prompt whose
    # detect_tags resolves to ["auth"] (no infra relevance).
    _write_learning(str(tmp_path), "infra", "guard against null deploy config",
                    failure_type="null-check", applied=4)
    stdin = json.dumps({"prompt": "rotate the auth session token"})
    out = hook.run(stdin, tier_dir=str(tmp_path))
    assert out == ""


def test_run_silent_when_only_patterns_fallback_detected(tmp_path):
    # detect_tags resolves a generic "hello world" prompt to ["patterns"]
    # (the fallback). scan_all would otherwise surface ANY tag-file failure as
    # noise; the gate must print nothing when no specific tag is detected.
    _write_learning(str(tmp_path), "infra", "guard against null deploy config",
                    failure_type="null-check", applied=4)
    stdin = json.dumps({"prompt": "hello world"})
    out = hook.run(stdin, tier_dir=str(tmp_path))
    assert out == ""


def test_run_never_crashes_on_garbage_stdin(tmp_path):
    assert hook.run("not json{", tier_dir=str(tmp_path)) == ""


def test_run_emits_warning_for_fix_category_only_learning(tmp_path):
    # AC1 (end-to-end at the hook layer): a learning stamped with fix_category
    # (NOT failure_type) must still surface as a warning. The gate admits on
    # either failure_type OR fix_category; prove the fix_category path works.
    _write_learning(str(tmp_path), "infra", "guard against null docker config",
                    failure_type=None, applied=2, fix_category="null-guard")
    stdin = json.dumps({"prompt": "update the docker deploy for the api"})
    out = hook.run(stdin, tier_dir=str(tmp_path))
    assert out != ""
    parsed = json.loads(out)
    assert "guard against null docker config" in parsed["hookSpecificOutput"]["additionalContext"]
