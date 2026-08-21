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


class TestMatcherFix:
    """2026-08-16 incident: validator counts `learnings: []` as a header,
    reconcile didn't — repair no-oped on the exact corruption it exists for."""

    def test_repairs_flow_empty_header_above_real_block(self, tmp_path):
        f = tmp_path / "pending.yaml"
        f.write_text(
            "learnings: []\n"
            "learnings:\n"
            '  - rule: "kept lesson"\n'
            '    why: "w"\n'
            '    type: "bugfix"\n'
        )
        rep = rec.reconcile_duplicate_headers(f)
        assert rep["changed"] is True
        assert rep["headers_before"] == 2
        assert rep["unioned_items"] == 1
        text = f.read_text()
        assert text.count("learnings:") == 1
        assert "kept lesson" in text

    def test_repairs_flow_empty_header_with_indented_items_no_second_header(self, tmp_path):
        """Corrupt form B: `learnings: []` + indented items = unparseable whole-file.
        Salvage must recover the items, not crash."""
        f = tmp_path / "pending.yaml"
        f.write_text(
            "learnings: []\n"
            '  - rule: "salvaged lesson"\n'
            '    why: "w"\n'
            '    type: "bugfix"\n'
        )
        rep = rec.reconcile_duplicate_headers(f)
        assert rep["changed"] is True
        assert rep["unioned_items"] == 1
        assert "salvaged lesson" in f.read_text()

    def test_reconcile_is_idempotent_after_repair(self, tmp_path):
        f = tmp_path / "pending.yaml"
        f.write_text("learnings: []\nlearnings:\n  - rule: \"x\"\n")
        rec.reconcile_duplicate_headers(f)
        rep2 = rec.reconcile_duplicate_headers(f)
        assert rep2["changed"] is False


class TestZeroHeaderAndRefusal:
    """P1: hidx == 0 + unparseable must salvage the whole text or refuse."""

    def test_zero_header_salvageable_recovers_items(self, tmp_path):
        # 0 `learnings:` headers, whole-file YAMLError (tab indentation),
        # but the body re-parses after dedent — items must be recovered.
        f = tmp_path / "pending.yaml"
        f.write_text(
            "\t- rule: \"tab-indented one\"\n"
            "\t  tags: [infra]\n"
            "\t- rule: \"tab-indented two\"\n"
        )
        rep = rec.reconcile_duplicate_headers(f)
        assert rep["changed"] is True
        assert rep["unioned_items"] == 2
        text = f.read_text()
        assert "tab-indented one" in text
        assert "tab-indented two" in text

    def test_zero_header_unsalvageable_refuses_and_leaves_file_untouched(self, tmp_path):
        f = tmp_path / "pending.yaml"
        garbage = "@@@ ??? :::\n(((\n"
        f.write_text(garbage)
        import pytest

        with pytest.raises(ValueError):
            rec.reconcile_duplicate_headers(f)
        assert f.read_text() == garbage  # untouched on disk


class TestSalvageErrorHandling:
    """P3: unparseable salvage body → clean exit 2, no traceback."""

    def test_main_returns_2_on_unparseable_salvage(self, tmp_path, capsys):
        f = tmp_path / "pending.yaml"
        f.write_text(
            "learnings: []\n"
            '  - rule: ok\n'
            '  - broken: [unclosed\n'
        )
        rc = rec.main([str(f)])  # must not raise
        assert rc == 2


class TestExitCodes:
    """P4: successful form-A repair must exit 0 (last-key-wins made before==after)."""

    def test_form_a_successful_repair_exits_zero(self, tmp_path, capsys):
        f = tmp_path / "pending.yaml"
        f.write_text(
            "learnings: []\n"
            "learnings:\n"
            '  - rule: "kept lesson"\n'
        )
        assert rec.main([str(f)]) == 0


class TestAtomicWrite:
    """P2: no .tmp-reconcile debris after a repair."""

    def test_no_tmp_reconcile_debris_after_repair(self, tmp_path):
        f = tmp_path / "pending.yaml"
        f.write_text(CORRUPTED)
        rec.reconcile_duplicate_headers(f)
        assert list(tmp_path.glob("pending.yaml.tmp*")) == []
