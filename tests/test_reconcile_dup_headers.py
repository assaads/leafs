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
        assert "x" in f.read_text()  # item survived the first repair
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
        assert rep["safe_load_before"] == -1  # I/O-matrix row: pre-state unparseable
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
        """Updated 2026-08-21: per-item salvage — a bad chunk among good ones
        is now SKIPPED (good items recovered, exit 0), not a hard failure.
        All-bad salvage still refuses (see TestMixedIndentSalvage)."""
        import yaml

        f = tmp_path / "pending.yaml"
        f.write_text(
            "learnings: []\n"
            '  - rule: ok\n'
            '  - broken: [unclosed\n'
        )
        rc = rec.main([str(f)])  # must not raise
        assert rc == 0
        items = (yaml.safe_load(f.read_text()) or {}).get("learnings") or []
        assert [it["rule"] for it in items] == ["ok"]  # bad chunk skipped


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


class TestPatcherRound2:
    """Round-2 adversarial-review findings (G1/G2/G5/G7/G9)."""

    def test_bom_prefixed_dup_header_file_is_repaired(self, tmp_path):
        """G1: a UTF-8 BOM before the first `learnings:` must not make the
        header invisible to the matcher (repair no-op + storage refusal loop)."""
        f = tmp_path / "pending.yaml"
        f.write_bytes(
            b"\xef\xbb\xbf"
            b"learnings:\n"
            b"  - rule: bom-a\n"
            b"learnings:\n"
            b"  - rule: bom-b\n"
        )
        rep = rec.reconcile_duplicate_headers(f)
        assert rep["changed"] is True
        assert rep["headers_before"] == 2
        text = f.read_text(encoding="utf-8")
        assert text.count("learnings:") == 1
        assert "bom-a" in text and "bom-b" in text

    def test_non_list_inline_header_value_repairs_without_traceback(self, tmp_path):
        """G2: `learnings: 5` in a dup block must be treated as an empty
        block, not crash with TypeError."""
        f = tmp_path / "pending.yaml"
        f.write_text(
            "learnings:\n"
            "  - rule: keep-me\n"
            "learnings: 5\n"
        )
        rep = rec.reconcile_duplicate_headers(f)  # must not raise TypeError
        assert rep["changed"] is True
        assert "keep-me" in f.read_text()

    def test_main_returns_2_on_lock_open_oserror(self, tmp_path, capsys, monkeypatch):
        """G5: an OSError acquiring the reconcile lock must exit 2 with a
        clean message, not a traceback."""
        import builtins

        f = tmp_path / "pending.yaml"
        f.write_text("learnings:\n  - rule: r\n")

        real_open = builtins.open

        def _no_lock(src, *a, **k):
            if str(src).endswith(".lock"):
                raise OSError("read-only file system")
            return real_open(src, *a, **k)

        monkeypatch.setattr(builtins, "open", _no_lock)
        rc = rec.main([str(f)])  # must not raise
        monkeypatch.undo()
        assert rc == 2
        err = capsys.readouterr().err
        assert "error:" in err
        assert "Traceback" not in err

    def test_salvage_from_unverifiable_prestate_warns_and_exits_zero(
        self, tmp_path, capsys
    ):
        """G7: form-B salvage (pre-state unparseable) exits 0 but MUST print
        a warning that the recovered count is unverifiable."""
        f = tmp_path / "pending.yaml"
        f.write_text(
            "learnings: []\n"
            '  - rule: "salvaged"\n'
            '    why: "w"\n'
        )
        rep = rec.reconcile_duplicate_headers(f)
        assert rep["safe_load_before"] == -1  # pins the unverifiable row
        # re-corrupt: main() must itself see the unverifiable pre-state
        f.write_text(
            "learnings: []\n"
            '  - rule: "salvaged-2"\n'
            '    why: "w"\n'
        )
        capsys.readouterr()
        rc = rec.main([str(f)])
        assert rc == 0
        err = capsys.readouterr().err
        assert "WARNING" in err
        assert "unverifiable" in err.lower()

    def test_reconcile_blocks_on_storage_pending_lock_held(self, tmp_path):
        """G9 interlock: reconcile on pending.yaml takes the SAME
        pending.yaml.lock as storage.pending_lock."""
        import subprocess
        import sys as _sys
        import textwrap
        import time

        from scripts.lib import storage

        f = tmp_path / "pending.yaml"
        f.write_text("learnings: []\nlearnings:\n  - rule: x\n")

        code = textwrap.dedent(f"""
            import sys
            sys.path.insert(0, "{Path(__file__).resolve().parents[1]}")
            sys.path.insert(0, "{Path(__file__).resolve().parents[1] / 'scripts'}")
            import reconcile_dup_headers as rec
            rec.main(["{f}"])
        """)
        with storage.pending_lock(str(tmp_path)):
            p = subprocess.Popen([_sys.executable, "-c", code])
            try:
                p.wait(timeout=2)
                raise AssertionError(
                    "reconcile finished while storage.pending_lock was held "
                    "— lock-convention broken (reconcile not on pending.yaml.lock)"
                )
            except subprocess.TimeoutExpired:
                pass
            finally:
                if p.poll() is None:
                    p.kill()
                    p.wait()
        # lock released → reconcile completes and repairs
        rc = subprocess.run(
            [_sys.executable, "-c", code], timeout=30, capture_output=True
        ).returncode
        assert rc == 0
        assert f.read_text().count("learnings:") == 1


class TestAtomicWrite:
    """P2: no .tmp-reconcile debris after a repair."""

    def test_no_tmp_reconcile_debris_after_repair(self, tmp_path):
        f = tmp_path / "pending.yaml"
        f.write_text(CORRUPTED)
        rec.reconcile_duplicate_headers(f)
        assert list(tmp_path.glob("pending.yaml.tmp*")) == []


class TestHotfixBareSequence:
    """2026-08-21 live incident: pending.yaml was a bare YAML sequence (no
    `learnings:` header at all) — parses via safe_load as a list, so the
    early no-op guard treated it as healthy while storage.load_pending
    rejected it (0 headers → PendingCorruptError)."""

    def test_bare_item_list_falls_through_to_salvage(self, tmp_path):
        f = tmp_path / "pending.yaml"
        f.write_text('- rule: "a"\n  type: "bugfix"\n- rule: "b"\n')
        rep = rec.reconcile_duplicate_headers(f)
        assert rep["changed"] is True
        assert rep["headers_before"] == 0
        assert rep["unioned_items"] == 2
        text = f.read_text()
        assert text.count("learnings:") == 1
        import yaml

        items = (yaml.safe_load(text) or {}).get("learnings") or []
        assert [it["rule"] for it in items] == ["a", "b"]
        ok, msg = check_pending_invariant(f)
        assert ok, msg

    def test_dict_without_key_parseable_refuses_untouched(self, tmp_path):
        """A parseable mapping that lacks `key` is NOT healthy — must fall
        through, find nothing recoverable, and refuse with the file untouched
        (no silent rewrite of unrelated content)."""
        import pytest

        f = tmp_path / "pending.yaml"
        content = "other: 1\n"
        f.write_text(content)
        with pytest.raises(ValueError):
            rec.reconcile_duplicate_headers(f)
        assert f.read_text() == content  # untouched


class TestMixedIndentSalvage:
    """2026-08-21 live incident: corrupt pending.yaml had MIXED indentation —
    7 bare col-0 `- rule:` items followed by a trailing `learnings:` header
    with one indented (col-2) item. The old uniform-dedent salvage recovered
    only the indented item and OVERWROTE the file (7 lessons lost)."""

    def _mixed_content(self):
        parts = []
        for i in range(1, 8):
            parts.append(f'- rule: "bare item {i}"\n  type: "bugfix"')
        parts.append("learnings:")
        parts.append('  - rule: "indented item 8"\n    type: "pattern"')
        return "\n".join(parts) + "\n"

    def test_mixed_indent_recovers_all_items(self, tmp_path):
        import yaml

        f = tmp_path / "pending.yaml"
        f.write_text(self._mixed_content())
        rep = rec.reconcile_duplicate_headers(f)
        assert rep["changed"] is True
        text = f.read_text()
        assert text.count("learnings:") == 1
        items = (yaml.safe_load(text) or {}).get("learnings") or []
        rules = [it["rule"] for it in items]
        assert len(rules) == 8
        for i in range(1, 8):
            assert f"bare item {i}" in rules
        assert "indented item 8" in rules
        ok, msg = check_pending_invariant(f)
        assert ok, msg

    def test_all_unrecoverable_refuses_untouched(self, tmp_path):
        import pytest

        f = tmp_path / "pending.yaml"
        content = "- rule: [unclosed\nnot yaml: {{{\nlearnings:\n  - rule: [also bad\n"
        f.write_text(content)
        with pytest.raises(ValueError):
            rec.reconcile_duplicate_headers(f)
        assert f.read_text() == content  # untouched

    def test_one_bad_chunk_skipped_good_recovered(self, tmp_path):
        import yaml

        f = tmp_path / "pending.yaml"
        f.write_text(
            '- rule: "good one"\n  type: "bugfix"\n'
            "- rule: [broken chunk\n"
            '- rule: "good two"\n  type: "pattern"\n'
        )
        rep = rec.reconcile_duplicate_headers(f)
        assert rep["changed"] is True
        text = f.read_text()
        rules = [it["rule"] for it in (yaml.safe_load(text) or {}).get("learnings") or []]
        assert rules == ["good one", "good two"]
        ok, msg = check_pending_invariant(f)
        assert ok, msg
