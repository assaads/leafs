"""Tests for consolidation progress logging (Issue 8)."""
import re
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(_SCRIPTS))

import yaml  # noqa: E402
import consolidate  # noqa: E402
from scripts.lib import storage  # noqa: E402


def test_progress_logs_when_queue_drains(tmp_path, capsys, monkeypatch):
    """A non-empty drain emits one stderr line with the count moved."""
    monkeypatch.setattr(storage, "global_learnings_dir", lambda: str(tmp_path))
    monkeypatch.setattr(storage, "project_learnings_dir", lambda: None)
    monkeypatch.setattr(consolidate, "LAST_RUN_FILE", str(tmp_path / ".last"))
    monkeypatch.setattr(consolidate, "RUN_COUNTER_FILE", str(tmp_path / ".ctr"))
    monkeypatch.setattr(consolidate, "ERROR_FILE", str(tmp_path / ".err"))
    (tmp_path / "pending.yaml").write_text(
        yaml.safe_dump({"learnings": [{"rule": f"r{i}", "tags": ["infra"]}
                                      for i in range(3)]},
                       sort_keys=False, allow_unicode=True)
    )
    consolidate.run_consolidation()
    err = capsys.readouterr().err
    # Tightened: assert the well-formed progress line, not just a stray "3".
    assert re.search(r"\[leafs\] consolidated 3 pending learning\(s\)", err), err


def test_progress_silent_on_empty_queue(tmp_path, capsys, monkeypatch):
    """An empty queue produces no progress noise."""
    monkeypatch.setattr(storage, "global_learnings_dir", lambda: str(tmp_path))
    monkeypatch.setattr(storage, "project_learnings_dir", lambda: None)
    monkeypatch.setattr(consolidate, "LAST_RUN_FILE", str(tmp_path / ".last"))
    monkeypatch.setattr(consolidate, "RUN_COUNTER_FILE", str(tmp_path / ".ctr"))
    (tmp_path / "pending.yaml").write_text("learnings: []\n")
    consolidate.run_consolidation()
    err = capsys.readouterr().err
    # Tightened (P13): _log_progress returns early on moved==0, so
    # 'consolidated 0' can NEVER appear — assert exact empty (the dead
    # OR-clause masked a regression where progress noise leaked).
    assert err.strip() == ""
