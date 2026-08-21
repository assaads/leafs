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
from pathlib import Path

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


class TestPendingLock:
    """2026-08-16 incident: concurrent sessions' load→append→save races lost
    lessons and corrupted pending.yaml. append_pending must serialize."""

    def test_append_pending_adds_item_and_single_header(self, tmp_path):
        storage.append_pending(str(tmp_path), {"rule": "r1", "type": "bugfix"})
        storage.append_pending(str(tmp_path), {"rule": "r2", "type": "bugfix"})
        pend = storage.load_pending(str(tmp_path))
        assert [p["rule"] for p in pend] == ["r1", "r2"]
        text = (tmp_path / "pending.yaml").read_text()
        assert text.count("learnings:") == 1

    def test_concurrent_appends_lose_nothing(self, tmp_path):
        """20 subprocesses x 5 appends each -> all 100 present, header count 1.
        P11: bounded wait — a deadlock fails loudly instead of hanging."""
        import subprocess
        import sys

        code = textwrap.dedent(f"""
            import sys
            sys.path.insert(0, "{Path(__file__).resolve().parents[1]}")
            sys.path.insert(0, "{Path(__file__).resolve().parents[1] / 'scripts'}")
            from lib import storage
            for i in range(5):
                storage.append_pending("{tmp_path}", {{"rule": f"p{{sys.argv[1]}}-{{i}}", "type": "bugfix"}})
        """)
        procs = [subprocess.Popen([sys.executable, "-c", code, str(n)]) for n in range(20)]
        try:
            assert all(p.wait(timeout=60) == 0 for p in procs)
        except subprocess.TimeoutExpired:
            for pr in procs:
                pr.kill()
            raise AssertionError("concurrent append_pending deadlocked (>60s) — lock regression")
        pend = storage.load_pending(str(tmp_path))
        assert len(pend) == 100
        assert (tmp_path / "pending.yaml").read_text().count("learnings:") == 1


class TestAtomicSavePending:
    def test_save_pending_leaves_no_tmp_and_is_atomic_replace(self, tmp_path):
        storage.save_pending(str(tmp_path), [{"rule": "x", "type": "bugfix"}])
        assert list(tmp_path.glob("pending.yaml.tmp*")) == []
        assert storage.load_pending(str(tmp_path))[0]["rule"] == "x"

    def test_save_pending_cleans_tmp_on_failed_replace_and_never_raises(self, tmp_path, monkeypatch):
        """P6: a failing os.replace must not raise and must not orphan the tmp file."""
        import os as _os

        def _boom(src, dst):
            raise OSError("replace failed")

        monkeypatch.setattr(storage.os, "replace", _boom)
        storage.save_pending(str(tmp_path), [{"rule": "y", "type": "bugfix"}])
        assert list(tmp_path.glob("pending.yaml.tmp*")) == []
        monkeypatch.undo()
        # normal save still round-trips after the failure path
        storage.save_pending(str(tmp_path), [{"rule": "z", "type": "bugfix"}])
        assert storage.load_pending(str(tmp_path))[0]["rule"] == "z"
        assert list(tmp_path.glob("pending.yaml.tmp*")) == []


class TestLockRegressionPins:
    """P11: pins for already-implemented lock behavior — if any of these
    FAILS, that is a real bug (lock leaked or not respected)."""

    def test_lock_released_on_exception(self, tmp_path):
        import pytest

        _write(tmp_path / "pending.yaml", "learnings:\nlearnings:\n  - rule: dup\n")
        with pytest.raises(storage.PendingCorruptError):
            storage.append_pending(str(tmp_path), {"rule": "r", "type": "bugfix"})
        # rewrite clean, then prove the crashed holder's flock was released
        _write(tmp_path / "pending.yaml", "learnings:\n  - rule: base\n")
        storage.append_pending(str(tmp_path), {"rule": "after", "type": "bugfix"})
        rules = [p["rule"] for p in storage.load_pending(str(tmp_path))]
        assert "after" in rules

    def test_append_pending_blocks_on_externally_held_lock(self, tmp_path):
        import fcntl
        import pytest
        import subprocess
        import sys

        lock_fh = open(tmp_path / "pending.yaml.lock", "a+")
        try:
            fcntl.flock(lock_fh, fcntl.LOCK_EX)
            code = textwrap.dedent(f"""
                import sys
                sys.path.insert(0, "{Path(__file__).resolve().parents[1]}")
                from scripts.lib import storage
                storage.append_pending("{tmp_path}", {{"rule": "blocked", "type": "bugfix"}})
            """)
            p = subprocess.Popen([sys.executable, "-c", code])
            with pytest.raises(subprocess.TimeoutExpired):
                p.wait(timeout=5)  # blocked == respects the lock
            p.kill()
            p.wait()
        finally:
            fcntl.flock(lock_fh, fcntl.LOCK_UN)
            lock_fh.close()
        # lock released → a follow-up in-process append works
        storage.append_pending(str(tmp_path), {"rule": "after", "type": "bugfix"})
        assert "after" in [x["rule"] for x in storage.load_pending(str(tmp_path))]


class TestPatcherRound2:
    """Round-2 adversarial-review findings (G4/G6)."""

    def test_pending_lock_open_oserror_degrades_to_unlocked(self, tmp_path, monkeypatch):
        """G4: if the .lock file cannot be opened (e.g. read-only tier dir),
        pending_lock must yield WITHOUT the lock instead of raising — matching
        the pre-lock failure envelope (save silently fails on read-only dirs)."""
        import builtins

        real_open = builtins.open

        def _no_lock(src, *a, **k):
            if str(src).endswith(".lock"):
                raise OSError("permission denied")
            return real_open(src, *a, **k)

        monkeypatch.setattr(builtins, "open", _no_lock)
        n = storage.append_pending(str(tmp_path), {"rule": "unlocked", "type": "bugfix"})
        monkeypatch.undo()
        assert n == 1
        assert "unlocked" in [x["rule"] for x in storage.load_pending(str(tmp_path))]

    def test_safe_append_pending_honors_custom_path_and_key(self, tmp_path):
        """G6: a non-pending.yaml path / non-learnings key must NOT be
        redirected to <parent>/pending.yaml under 'learnings'."""
        import yaml

        from scripts.lib.safe_pending import safe_append_pending

        f = tmp_path / "other.yaml"
        f.write_text("rules:\n  - rule: existing\n")
        n = safe_append_pending(f, {"rule": "generic-entry"}, key="rules")
        assert n == 2
        data = yaml.safe_load(f.read_text(encoding="utf-8"))
        assert [r["rule"] for r in data["rules"]] == ["existing", "generic-entry"]
        assert not (tmp_path / "pending.yaml").exists()
