"""Tests for backup + reconciliation before draining pending.yaml (Issue 3)."""
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import yaml  # noqa: E402
from scripts.lib import storage  # noqa: E402


def _write_pending(tier_dir, entries):
    d = Path(tier_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "pending.yaml").write_text(
        yaml.safe_dump({"learnings": entries}, sort_keys=False, allow_unicode=True)
    )


def test_backup_created_before_drain(tmp_path):
    """A successful drain leaves a timestamped .bak-* backup."""
    _write_pending(tmp_path, [{"rule": "r1", "tags": ["infra"]}])
    storage.consolidate_pending(str(tmp_path))
    backups = list(Path(tmp_path).glob("pending.yaml.bak-*"))
    assert len(backups) >= 1


def test_pending_cleared_after_successful_drain(tmp_path):
    _write_pending(tmp_path, [{"rule": "r1", "tags": ["infra"]}])
    storage.consolidate_pending(str(tmp_path))
    remaining = storage.load_pending(str(tmp_path))
    assert remaining == []


def test_count_mismatch_aborts_and_restores(tmp_path, monkeypatch):
    """If the entries actually written to tag files != removed from pending,
    pending is restored verbatim and an error propagates.

    Sabotage: save_tag_file drops half the learnings list before writing, so
    fewer entries land on disk than were removed from pending. The
    reconciliation re-reads the touched tag files and detects the gap.
    """
    _write_pending(tmp_path, [{"rule": "r1", "tags": ["infra"]},
                              {"rule": "r2", "tags": ["infra"]}])
    original = (tmp_path / "pending.yaml").read_text()

    # Sabotage save_tag_file to lose entries on write -> written < removed.
    real_save_tag = storage.save_tag_file

    def losing_save_tag(tier_dir, tag_data):
        tag_data = dict(tag_data)
        if isinstance(tag_data.get("learnings"), list) and len(tag_data["learnings"]) > 1:
            # Drop the most-recently-appended entry (simulate a write that loses it).
            tag_data["learnings"] = tag_data["learnings"][:-1]
        return real_save_tag(tier_dir, tag_data)
    monkeypatch.setattr(storage, "save_tag_file", losing_save_tag)

    import pytest
    with pytest.raises(Exception):
        storage.consolidate_pending(str(tmp_path))
    # pending.yaml must be RESTORED to its pre-drain content (not emptied).
    assert (tmp_path / "pending.yaml").read_text() == original


def test_backup_rotation_keeps_last_five(tmp_path):
    """Running 7 drains leaves at most 5 .bak-* files."""
    for i in range(7):
        _write_pending(tmp_path, [{"rule": f"r{i}", "tags": ["infra"]}])
        storage.consolidate_pending(str(tmp_path))
    backups = list(Path(tmp_path).glob("pending.yaml.bak-*"))
    assert len(backups) <= 5
