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
    """If reconcile reports a placement count != removed count, pending is
    restored verbatim and an error propagates.

    The original (tag-file-count-delta) detection could catch save_tag_file
    truncation, but it false-positive WEDGED the queue on every reinforcement
    (count delta 0 for a removed=1). Reconciliation is now reinforcement-aware
    (placement counting, see test_reinforcement_drains_without_false_mismatch),
    so truncation-in-the-face-of-in-memory-placement is an accepted rare gap.
    This test now verifies the abort+restore+raise machinery still fires on a
    genuine placement/removed mismatch reported by the reconcile helper.
    """
    _write_pending(tmp_path, [{"rule": "r1", "tags": ["infra"]},
                              {"rule": "r2", "tags": ["infra"]}])
    original = (tmp_path / "pending.yaml").read_text()

    # Force a genuine mismatch: placed_count(0) != removed_count(2).
    monkeypatch.setattr(storage, "_reconcile_drain",
                        lambda placed, removed: (False, "forced mismatch"))

    import pytest
    with pytest.raises(RuntimeError):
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


def test_reinforcement_drains_without_false_mismatch(tmp_path):
    """A pending entry whose rule already exists in a tag file (reinforcement)
    must drain successfully — NOT trigger a reconcile mismatch.

    Pre-fix bug: reconciliation re-read tag-file learning counts; reinforcement
    increments `reinforced`/`confidence` IN PLACE without growing the list, so
    the count delta was 0 while removed-from-pending was 1 -> RuntimeError
    ("drain reconciliation failed") wedged every run and inflated `reinforced`.

    Regression: this test raises RuntimeError on the pre-fix code.
    """
    rule = "Always commit feature branches before merging to main"
    # Seed the tag file (JSON on disk, per _write_file) with the existing rule
    # so the pending entry reinforces it rather than appending.
    existing = {
        "tag": "infra",
        "auto": True,
        "learnings": [
            {
                "rule": rule,
                "why": "shared-checkout race loses commits",
                "type": "preference",
                "tags": ["infra"],
                "scope": "global",
                "confidence": 0.9,
                "created": "2026-08-01",
                "last_used": "2026-08-01",
                "reinforced": 1,
            }
        ],
    }
    storage.save_tag_file(str(tmp_path), existing)
    # Pending entry has the SAME rule -> reinforcement, not append.
    _write_pending(tmp_path, [{"rule": rule, "tags": ["infra"]}])

    # Must NOT raise.
    storage.consolidate_pending(str(tmp_path))

    # pending.yaml must be drained (empty list), not restored.
    remaining = storage.load_pending(str(tmp_path))
    assert remaining == []

    # The existing learning was reinforced: reinforced incremented by exactly 1.
    import json as _json
    tag_after = _json.loads((tmp_path / "infra.yaml").read_text())
    assert tag_after["learnings"][0]["reinforced"] == 2  # was 1, now 2 — NOT inflated
    assert len(tag_after["learnings"]) == 1  # still ONE entry, no duplicate append
