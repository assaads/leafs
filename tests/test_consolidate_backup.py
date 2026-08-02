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


# ---------------------------------------------------------------------------
# CR-D2/D3/D4 — batched transactional drain (one coherent redesign).
# ---------------------------------------------------------------------------


def _seed_tag_json(tier_dir, tag, learnings):
    """Write a tag file directly as JSON (the on-disk format save_tag_file uses).

    Tests pre-seed tag files so they can assert rollback restored the exact
    pre-drain state.
    """
    import json as _json
    data = {"tag": tag, "auto": True, "learnings": learnings}
    (Path(tier_dir) / f"{tag}.yaml").write_text(
        _json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    )


def test_crd2_summary_computed_once_per_tag(tmp_path, monkeypatch):
    """CR-D2 (perf): draining N entries into ONE tag triggers exactly ONE
    _generate_summary call for that tag (batched write), not N calls.

    Current code calls _generate_summary inside the per-learning loop after
    every append -> 5 calls for 5 entries -> this test FAILS on current code.
    """
    # Replace _generate_summary with a pure counter (return value unused by
    # index for these assertions; we only count calls).
    calls = {"n": 0}
    monkeypatch.setattr(storage, "_generate_summary", lambda ls: (
        calls.__setitem__("n", calls["n"] + 1) or "stub"))

    _write_pending(
        tmp_path,
        [{"rule": f"rule-{i}", "tags": ["infra"]} for i in range(5)],
    )
    storage.consolidate_pending(str(tmp_path))

    # One batched write -> exactly one _generate_summary call for the tag.
    assert calls["n"] == 1, (
        f"expected 1 batched _generate_summary call, got {calls['n']}"
    )


def test_crd3_write_loss_detected_and_pending_restored(tmp_path, monkeypatch):
    """CR-D3 (correctness): if save_tag_file silently drops the just-appended
    learning from the persisted file, consolidate_pending MUST detect the
    write-loss (re-read + count check) and raise — and roll back pending.yaml.

    Current code increments placed_count in-memory regardless of what
    save_tag_file wrote, so the placed==removed check passes spuriously and
    NO raise occurs -> this test FAILS on current code.
    """
    real_save_tag_file = storage.save_tag_file

    def truncating_save(tier_dir, tag_data):
        # Drop the LAST appended learning from what gets persisted, but only
        # when there is more than one learning (so the very first append still
        # lands to give us a starting state). This simulates a silent write
        # truncation that does NOT raise.
        if len(tag_data.get("learnings", [])) > 1:
            truncated = dict(tag_data)
            truncated["learnings"] = list(tag_data["learnings"])[:-1]
            return real_save_tag_file(tier_dir, truncated)
        return real_save_tag_file(tier_dir, tag_data)

    monkeypatch.setattr(storage, "save_tag_file", truncating_save)

    _write_pending(
        tmp_path,
        [{"rule": "first-rule", "tags": ["infra"]},
         {"rule": "second-rule", "tags": ["infra"]}],
    )
    original_pending = (tmp_path / "pending.yaml").read_text()

    import pytest
    with pytest.raises(RuntimeError):
        storage.consolidate_pending(str(tmp_path))

    # CR-D4 corollary: pending.yaml must be RESTORED (not emptied) on the
    # write-loss-driven rollback.
    assert (tmp_path / "pending.yaml").read_text() == original_pending


def test_crd4_atomic_tag_rollback_on_forced_mismatch(tmp_path, monkeypatch):
    """CR-D4 (atomicity): on a reconcile mismatch, EVERY touched tag file is
    restored to its pre-drain state — not just pending.yaml.

    Pre-seed a tag with 1 learning; drain a pending entry that APPENDS a 2nd.
    Sabotage reconcile to force-fail. After the raise, the tag file must still
    hold exactly the 1 original learning (the append was rolled back).

    Current code leaves the tag file dirty (2 entries) -> test FAILS on it.
    """
    _seed_tag_json(
        tmp_path, "infra",
        [{"rule": "original-rule", "tags": ["infra"], "reinforced": 0}],
    )
    pre_drain_tag = (tmp_path / "infra.yaml").read_text()

    _write_pending(tmp_path, [{"rule": "new-rule", "tags": ["infra"]}])
    original_pending = (tmp_path / "pending.yaml").read_text()

    # Deterministic forced failure of the reconcile step (triggers rollback).
    monkeypatch.setattr(
        storage, "_reconcile_drain",
        lambda placed, removed: (False, "forced mismatch"))

    import pytest
    with pytest.raises(RuntimeError):
        storage.consolidate_pending(str(tmp_path))

    # Tag file restored to pre-drain bytes (still ONE learning, not two).
    assert (tmp_path / "infra.yaml").read_text() == pre_drain_tag
    import json as _json
    tag_after = _json.loads((tmp_path / "infra.yaml").read_text())
    assert len(tag_after["learnings"]) == 1
    assert tag_after["learnings"][0]["rule"] == "original-rule"
    # pending.yaml restored too.
    assert (tmp_path / "pending.yaml").read_text() == original_pending


def test_crd4_reinforce_rollback_no_double_reinforce(tmp_path, monkeypatch):
    """CR-D4 subtle case: an in-place REINFORCEMENT that gets rolled back must
    NOT leave the reinforced/confidence fields inflated on disk. The next run
    would otherwise re-reinforce and double-count.

    Pre-seed a tag with a learning (reinforced=1); drain a pending entry with
    the SAME rule (reinforcement path) but force reconcile to fail. After the
    raise, the on-disk learning must still show reinforced=1 (NOT 2).

    Current code mutates in place + saves inside the loop, then only restores
    pending.yaml on mismatch -> tag file is left with reinforced=2 ->
    test FAILS on it.
    """
    rule = "Always commit feature branches before merging to main"
    _seed_tag_json(
        tmp_path, "infra",
        [{"rule": rule, "tags": ["infra"], "reinforced": 1,
          "confidence": 0.9, "last_used": "2026-08-01"}],
    )
    pre_drain_tag = (tmp_path / "infra.yaml").read_text()

    _write_pending(tmp_path, [{"rule": rule, "tags": ["infra"]}])
    original_pending = (tmp_path / "pending.yaml").read_text()

    monkeypatch.setattr(
        storage, "_reconcile_drain",
        lambda placed, removed: (False, "forced mismatch"))

    import pytest
    with pytest.raises(RuntimeError):
        storage.consolidate_pending(str(tmp_path))

    # Tag file byte-identical to pre-drain (full restore, not partial).
    assert (tmp_path / "infra.yaml").read_text() == pre_drain_tag
    import json as _json
    tag_after = _json.loads((tmp_path / "infra.yaml").read_text())
    assert tag_after["learnings"][0]["reinforced"] == 1  # NOT 2
    assert tag_after["learnings"][0]["confidence"] == 0.9  # NOT 0.95
    assert (tmp_path / "pending.yaml").read_text() == original_pending
