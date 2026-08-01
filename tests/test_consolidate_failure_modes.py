"""Tests for consolidate.py failure observability (Issue 2)."""
import json
import re
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import consolidate  # noqa: E402
from scripts.lib import storage  # noqa: E402


def _make_pending(tier_dir, entries):
    """Write a pending.yaml with the given list-of-dicts under `learnings:`."""
    import yaml
    d = Path(tier_dir)
    d.mkdir(parents=True, exist_ok=True)
    (d / "pending.yaml").write_text(
        yaml.safe_dump({"learnings": entries}, sort_keys=False, allow_unicode=True)
    )


def test_standalone_exits_nonzero_on_failure(tmp_path, monkeypatch):
    """A forced failure in run_consolidation must surface non-zero standalone."""
    # Force the global learnings dir to a temp dir so we control state.
    monkeypatch.setattr(storage, "global_learnings_dir", lambda: str(tmp_path))
    monkeypatch.setattr(storage, "project_learnings_dir", lambda: None)
    monkeypatch.setattr(consolidate, "LAST_RUN_FILE", str(tmp_path / ".last_consolidate"))
    monkeypatch.setattr(consolidate, "RUN_COUNTER_FILE", str(tmp_path / ".counter"))
    monkeypatch.setattr(consolidate, "ERROR_FILE", str(tmp_path / ".last_consolidate_error"))
    # Corrupt pending.yaml so consolidation inside run_consolidation fails.
    _make_pending(tmp_path, [{"rule": "x", "tags": ["infra"]}])

    def boom(_tier_dir):
        raise RuntimeError("injected failure")
    monkeypatch.setattr(storage, "consolidate_pending", boom)

    # Standalone mode (--standalone flag) must NOT swallow.
    rc = consolidate.main(["--standalone"])
    assert rc == 1


def test_hook_mode_writes_sidecar_and_exits_zero(tmp_path, monkeypatch):
    """Hook mode catches the error, writes the sidecar, exits 0 (protects host)."""
    monkeypatch.setattr(storage, "global_learnings_dir", lambda: str(tmp_path))
    monkeypatch.setattr(storage, "project_learnings_dir", lambda: None)
    monkeypatch.setattr(consolidate, "LAST_RUN_FILE", str(tmp_path / ".last_consolidate"))
    monkeypatch.setattr(consolidate, "RUN_COUNTER_FILE", str(tmp_path / ".counter"))
    monkeypatch.setattr(consolidate, "ERROR_FILE", str(tmp_path / ".last_consolidate_error"))
    _make_pending(tmp_path, [{"rule": "x", "tags": ["infra"]}])

    def boom(_tier_dir):
        raise RuntimeError("injected failure")
    monkeypatch.setattr(storage, "consolidate_pending", boom)

    # Hook mode = no --standalone flag, stdin not a tty.
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    rc = consolidate.main([])  # no --standalone -> hook mode
    assert rc == 0
    sidecar = Path(tmp_path / ".last_consolidate_error")
    assert sidecar.exists()
    assert "injected failure" in sidecar.read_text()


def test_successful_run_clears_sidecar(tmp_path, monkeypatch):
    """A successful drain removes any stale error sidecar."""
    monkeypatch.setattr(storage, "global_learnings_dir", lambda: str(tmp_path))
    monkeypatch.setattr(storage, "project_learnings_dir", lambda: None)
    monkeypatch.setattr(consolidate, "LAST_RUN_FILE", str(tmp_path / ".last_consolidate"))
    monkeypatch.setattr(consolidate, "RUN_COUNTER_FILE", str(tmp_path / ".counter"))
    monkeypatch.setattr(consolidate, "ERROR_FILE", str(tmp_path / ".last_consolidate_error"))
    err = Path(tmp_path / ".last_consolidate_error")
    err.write_text("stale error")
    # consolidate_pending default (no monkeypatch) succeeds on real pending.
    _make_pending(tmp_path, [])
    rc = consolidate.main(["--standalone"])
    assert rc == 0
    assert not err.exists()


def test_check_mode_reports_queue_depth_and_last_error(tmp_path, monkeypatch):
    """`--check` reports queue depth, last-success ts, and last error."""
    monkeypatch.setattr(storage, "global_learnings_dir", lambda: str(tmp_path))
    monkeypatch.setattr(consolidate, "ERROR_FILE", str(tmp_path / ".last_consolidate_error"))
    monkeypatch.setattr(consolidate, "LAST_RUN_FILE", str(tmp_path / ".last_consolidate"))
    _make_pending(tmp_path, [{"rule": "a"}, {"rule": "b"}])
    Path(tmp_path / ".last_consolidate_error").write_text("boom")
    report = consolidate.status_report()
    # Tightened: assert BOTH the label AND the depth "2" — proves the patched
    # _storage_module path read the tmp pending (2 entries), not the real
    # ~/.claude/learnings or a stray "2" elsewhere.
    assert "queue depth" in report.lower(), report
    assert re.search(r"queue depth: 2\b", report), report
    assert "boom" in report
