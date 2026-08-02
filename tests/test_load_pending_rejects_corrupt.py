"""Tests that load_pending rejects corrupt pending.yaml loudly (Issue 5)."""
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import yaml  # noqa: E402
from scripts.lib import storage  # noqa: E402
from scripts.lib.storage import PendingCorruptError  # noqa: E402


DUP_HEADER = (
    "learnings:\n"
    "  - rule: a\n    tags: [infra]\n"
    "learnings:\n"
    "  - rule: b\n    tags: [backend]\n"
)


def test_load_pending_rejects_duplicate_header(tmp_path):
    """Two learnings: blocks must NOT be last-key-wins-ed silently."""
    (tmp_path / "pending.yaml").write_text(DUP_HEADER)
    try:
        storage.load_pending(str(tmp_path))
        assert False, "expected PendingCorruptError"
    except PendingCorruptError as e:
        assert "1 top-level" in str(e) or "header" in str(e).lower()


def test_load_pending_rejects_parse_drift(tmp_path):
    """safe_load sees fewer items than text -rule: lines => reject."""
    # A hand-mangled file: text has 2 rule items but a stray indent makes
    # safe_load see 1. check_pending_invariant catches parser!=text.
    drift = "learnings:\n- rule: one\n  - rule: two\n"  # nested under first item
    (tmp_path / "pending.yaml").write_text(drift)
    try:
        storage.load_pending(str(tmp_path))
        assert False, "expected PendingCorruptError"
    except PendingCorruptError as e:
        # Tightened (P11): assert the invariant failure names a concrete
        # corruption signal (header / drift / item / parse), not an
        # unrelated PendingCorruptError. The inline guard surfaces drift as
        # either a header/item count mismatch OR a yaml parse error (the
        # malformed nesting is invalid YAML) — both are valid rejection
        # signals. Keeps this a real regression guard.
        msg = str(e).lower()
        assert ("header" in msg or "drift" in msg or "item" in msg
                or "parse" in msg), msg


def test_load_pending_empty_file_returns_empty_list(tmp_path):
    """T1: An empty pending.yaml must return [] (not raise).

    A truly empty file is a crash-truncation, not corruption; the documented
    contract is "Returns [] on missing/empty/unparseable."
    """
    (tmp_path / "pending.yaml").write_text("")
    assert storage.load_pending(str(tmp_path)) == []


def test_load_pending_whitespace_only_file_returns_empty_list(tmp_path):
    """T2: A whitespace-only pending.yaml must return [] (not raise)."""
    (tmp_path / "pending.yaml").write_text("   \n\n\t\n  ")
    assert storage.load_pending(str(tmp_path)) == []


def test_load_pending_bom_prefixed_yaml_loads(tmp_path):
    """T3: A UTF-8 BOM before `learnings:` must not trip the header guard."""
    bom = "﻿"
    (tmp_path / "pending.yaml").write_text(
        bom + yaml.safe_dump({"learnings": [{"rule": "x", "tags": ["infra"]}]},
                             sort_keys=False, allow_unicode=True)
    )
    items = storage.load_pending(str(tmp_path))
    assert len(items) == 1
    assert items[0]["rule"] == "x"


def test_load_pending_accepts_clean_file(tmp_path):
    """A well-formed file loads normally (no false positives)."""
    (tmp_path / "pending.yaml").write_text(
        yaml.safe_dump({"learnings": [{"rule": "ok", "tags": ["config"]}]},
                       sort_keys=False, allow_unicode=True)
    )
    items = storage.load_pending(str(tmp_path))
    assert len(items) == 1
    assert items[0]["rule"] == "ok"


def test_load_pending_missing_file_returns_empty(tmp_path):
    """No file at all => [] (not an error)."""
    assert storage.load_pending(str(tmp_path)) == []


def test_consolidate_does_not_silently_drop_first_block(tmp_path, monkeypatch):
    """The regression: a dup-header pending must NOT be drained to only the
    last block's entries. consolidate_pending must surface the corruption."""
    (tmp_path / "pending.yaml").write_text(DUP_HEADER)
    # Redirect global/project dirs to tmp so consolidate touches only tmp.
    monkeypatch.setattr(storage, "global_learnings_dir", lambda: str(tmp_path))
    monkeypatch.setattr(storage, "project_learnings_dir", lambda: None)
    try:
        storage.consolidate_pending(str(tmp_path))
        assert False, "expected PendingCorruptError from the read path"
    except PendingCorruptError:
        pass
    # And pending.yaml must be UNTOUCHED (not half-drained).
    text = (tmp_path / "pending.yaml").read_text()
    assert text.count("learnings:") >= 2, "pending must not be mutated on corrupt read"


def test_load_pending_rejects_json_duplicate_learnings_keys(tmp_path):
    """CR-D1: a JSON-format pending with duplicate top-level `learnings` keys
    must NOT be last-key-wins-ed silently. json/yaml.safe_load keep only the
    last block — the same data-loss class the YAML guard prevents.

    Fixture is hand-written JSON text (NOT json.dumps of a dict): a Python dict
    literal collapses duplicate keys at construction time, so the only way to
    simulate an on-disk file that already has dup keys is to write the raw text.
    """
    # Two learnings keys in raw JSON text; safe_load keeps only the second.
    dup_json = (
        '{"learnings": [{"rule": "a", "tags": ["infra"]}], '
        '"learnings": [{"rule": "b", "tags": ["backend"]}]}'
    )
    (tmp_path / "pending.yaml").write_text(dup_json)
    try:
        storage.load_pending(str(tmp_path))
        assert False, "expected PendingCorruptError for JSON dup-key"
    except PendingCorruptError:
        pass  # any invariant failure is acceptable


def test_load_pending_accepts_clean_json_pending(tmp_path):
    """CR-D1 non-regression: a valid single-key JSON pending still loads."""
    import json
    clean = json.dumps({"learnings": [{"rule": "ok", "tags": ["config"]}]})
    (tmp_path / "pending.yaml").write_text(clean)
    items = storage.load_pending(str(tmp_path))
    assert len(items) == 1
    assert items[0]["rule"] == "ok"
