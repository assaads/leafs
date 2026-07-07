"""Tests for the generic duplicate-header reconciliation script."""

import sys
from pathlib import Path

# Make scripts/ importable so we can import the CLI module by path.
_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import reconcile_dup_headers as rec  # noqa: E402
from scripts.lib.safe_pending import check_pending_invariant  # noqa: E402


CORRUPTED = (
    "learnings:\n"
    "  - rule: a\n    tags: [infra]\n"
    "learnings:\n"
    "  - rule: b\n    tags: [backend]\n"
    "learnings:\n"
    "  - rule: a\n    tags: [infra]\n"  # duplicate of block 1 item — dedup
    "  - rule: c\n    tags: [config]\n"
)


def test_reconcile_merges_blocks_and_dedups(tmp_path):
    p = tmp_path / "pending.yaml"
    p.write_text(CORRUPTED)
    rep = rec.reconcile_duplicate_headers(p)
    assert rep["changed"] is True
    assert rep["headers_before"] == 3
    # 4 text items, dedup → 3 unique (a, b, c)
    assert rep["unioned_items"] == 3
    ok, msg = check_pending_invariant(p)
    assert ok, msg
    assert "3 items" in msg


def test_reconcile_idempotent_on_clean_file(tmp_path):
    p = tmp_path / "pending.yaml"
    p.write_text("learnings:\n  - rule: only\n")
    rep = rec.reconcile_duplicate_headers(p)
    assert rep["changed"] is False


def test_reconcile_dry_run_does_not_write(tmp_path):
    p = tmp_path / "pending.yaml"
    original = CORRUPTED
    p.write_text(original)
    rec.reconcile_duplicate_headers(p, dry_run=True)
    assert p.read_text() == original  # untouched


def test_reconcile_makes_backup(tmp_path):
    p = tmp_path / "pending.yaml"
    p.write_text(CORRUPTED)
    rec.reconcile_duplicate_headers(p)
    backups = list(tmp_path.glob("pending.yaml.bak-reconcile-*"))
    assert len(backups) == 1


def test_reconcile_recovers_safe_load_visibility(tmp_path):
    """The whole point: entries invisible to safe_load become visible."""
    import yaml

    p = tmp_path / "pending.yaml"
    p.write_text(CORRUPTED)
    before = len((yaml.safe_load(p.read_text()) or {}).get("learnings") or [])
    assert before == 2  # last block only: {a, c}
    rec.reconcile_duplicate_headers(p)
    after = len((yaml.safe_load(p.read_text()) or {}).get("learnings") or [])
    assert after == 3  # all unique items now visible
