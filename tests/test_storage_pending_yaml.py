"""Tests for pending.yaml read/write — guards the YAML-vs-JSON format bug.

Regression coverage for the "Bug B" root cause documented in
~/leafs-corruption-postmortem.md: ``load_pending`` previously read
``pending.yaml`` through ``_read_file`` -> ``json.load``, which raises
``JSONDecodeError`` on the YAML file that humans/AI actually write, so
``load_pending`` silently returned ``[]`` and consolidation promoted nothing.

These tests pin the invariant that ``pending.yaml`` is YAML on both the
read and the write path.
"""

import textwrap

from scripts.lib import storage


def _write(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


YAML_PENDING = textwrap.dedent(
    """\
    learnings:
      - rule: "first rule"
        why: "why one"
        type: "bugfix"
        tags: ["infra"]
        created: "2026-06-08"
        last_used: "2026-06-08"
      - rule: "second rule"
        why: "why two"
        type: "pattern"
        tags: ["backend"]
        created: "2026-06-09"
        last_used: "2026-06-09"
    """
)


def test_load_pending_reads_yaml(tmp_path):
    """load_pending MUST read YAML pending.yaml (the format humans write).

    This is the Bug B regression: json.load returned [] for the YAML file.
    """
    _write(tmp_path / "pending.yaml", YAML_PENDING)
    pending = storage.load_pending(str(tmp_path))
    assert len(pending) == 2, f"expected 2 entries, got {len(pending)} (Bug B if 0)"
    assert pending[0]["rule"] == "first rule"
    assert pending[1]["tags"] == ["backend"]


def test_load_pending_still_reads_json_backcompat(tmp_path):
    """yaml.safe_load parses JSON too — legacy JSON pending.yaml still reads."""
    import json

    _write(
        tmp_path / "pending.yaml",
        json.dumps({"learnings": [{"rule": "j", "tags": ["infra"]}]}),
    )
    pending = storage.load_pending(str(tmp_path))
    assert len(pending) == 1 and pending[0]["rule"] == "j"


def test_load_pending_missing_file_returns_empty(tmp_path):
    assert storage.load_pending(str(tmp_path)) == []


def test_save_pending_writes_yaml_roundtrip(tmp_path):
    """save_pending must round-trip through load_pending and emit valid YAML
    with exactly one top-level ``learnings:`` header (never a duplicate)."""
    entries = [
        {"rule": "roundtrip one", "tags": ["infra"]},
        {"rule": "roundtrip two", "tags": ["backend", "config"]},
    ]
    storage.save_pending(str(tmp_path), entries)

    # round-trip
    assert len(storage.load_pending(str(tmp_path))) == 2

    # written file is YAML with a single header
    text = (tmp_path / "pending.yaml").read_text(encoding="utf-8")
    assert sum(1 for ln in text.splitlines() if ln.rstrip() == "learnings:") == 1, (
        "save_pending must emit exactly one top-level `learnings:` header"
    )


def test_save_then_load_preserves_types(tmp_path):
    """Nested structures (lists, unicode) survive the YAML round-trip."""
    entry = {
        "rule": "üñïçödé rule — keep me intact",
        "tags": ["infra", "config"],
        "nested": {"a": [1, 2, 3]},
    }
    storage.save_pending(str(tmp_path), [entry])
    out = storage.load_pending(str(tmp_path))[0]
    assert out["rule"] == entry["rule"]
    assert out["tags"] == entry["tags"]
    assert out["nested"] == {"a": [1, 2, 3]}
