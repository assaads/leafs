"""Tests for LeaFS stats collector / dashboard (SIA pattern 8).

collect_stats is a pure read over a tier dir. format_stats_json emits valid
JSON; format_stats_text emits a non-empty human summary. Everything is
null-safe: empty / missing tiers yield zero stats and never raise.
"""

import json
import os

import pytest

from scripts.lib.storage import (
    save_tag_file,
    update_index_tag,
    save_index,
    learning_fingerprint,
)
from scripts.stats import collect_stats, format_stats_json, format_stats_text


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _metrics(applied, successes=0, failures=0, time_saved=0):
    return {"applied_count": applied, "successes": successes,
            "failures": failures, "time_saved_min": time_saved,
            "last_applied": None}


def _tier(tmp_path, learnings, tag="backend"):
    tier_dir = str(tmp_path)
    for l in learnings:
        l["_fingerprint"] = learning_fingerprint(l.get("rule", ""))
    tag_data = {"tag": tag, "auto": True, "learnings": learnings}
    save_tag_file(tier_dir, tag_data)
    index = {"version": 1, "tags": {}}
    update_index_tag(index, tag, f"{tag}.yaml", len(learnings), "")
    save_index(tier_dir, index)
    return tier_dir


# ---------------------------------------------------------------------------
# collect_stats — counts
# ---------------------------------------------------------------------------

class TestCollectStatsCounts:
    def test_total_and_by_status(self, tmp_path):
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "a", "status": "active",
             "metrics": _metrics(0), "validated": False,
             "provisional": False, "lesson_class": "process"},
            {"id": "L002", "rule": "b", "status": "stale",
             "metrics": _metrics(0), "validated": False,
             "provisional": False, "lesson_class": "process"},
        ])
        stats = collect_stats(tier_dir)
        assert stats["total"] == 2
        assert stats["by_status"]["active"] == 1
        assert stats["by_status"]["stale"] == 1

    def test_by_class(self, tmp_path):
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "set timeout_seconds", "status": "active",
             "metrics": _metrics(0), "lesson_class": "weight"},
            {"id": "L002", "rule": "use the cli", "status": "active",
             "metrics": _metrics(0), "lesson_class": "harness"},
        ])
        stats = collect_stats(tier_dir)
        assert stats["by_class"]["weight"] == 1
        assert stats["by_class"]["harness"] == 1

    def test_provisional_and_validated_counts(self, tmp_path):
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "tentative", "status": "active",
             "metrics": _metrics(0), "provisional": True, "validated": False},
            {"id": "L002", "rule": "graduated", "status": "active",
             "metrics": _metrics(1, 1), "provisional": False, "validated": True},
        ])
        stats = collect_stats(tier_dir)
        assert stats["provisional_count"] == 1
        assert stats["validated_count"] == 1

    def test_time_saved_and_applied_totals(self, tmp_path):
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "a", "status": "active",
             "metrics": _metrics(3, 3, time_saved=15)},
            {"id": "L002", "rule": "b", "status": "active",
             "metrics": _metrics(2, 1, failures=1, time_saved=25)},
        ])
        stats = collect_stats(tier_dir)
        assert stats["total_time_saved_min"] == 40
        assert stats["total_applied"] == 5

    def test_top_applied_list(self, tmp_path):
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "most used", "status": "active",
             "metrics": _metrics(5, 5)},
            {"id": "L002", "rule": "less used", "status": "active",
             "metrics": _metrics(2, 2)},
            {"id": "L003", "rule": "unused", "status": "active",
             "metrics": _metrics(0)},
        ])
        stats = collect_stats(tier_dir)
        assert len(stats["top_applied"]) >= 2
        # Sorted descending by applied_count.
        assert stats["top_applied"][0]["id"] == "L001"
        assert stats["top_applied"][0]["applied_count"] == 5


class TestCollectStatsEmptyAndMissing:
    def test_empty_dir_returns_zeros(self, tmp_path):
        stats = collect_stats(str(tmp_path))
        assert stats["total"] == 0
        assert stats["by_status"] == {}
        assert stats["total_applied"] == 0
        assert stats["total_time_saved_min"] == 0
        assert stats["top_applied"] == []
        assert stats["provisional_count"] == 0
        assert stats["validated_count"] == 0

    def test_missing_dir_returns_zeros_no_raise(self, tmp_path):
        stats = collect_stats(str(tmp_path / "does-not-exist"))
        assert stats["total"] == 0

    def test_stats_shape(self, tmp_path):
        stats = collect_stats(str(tmp_path))
        expected_keys = {"total", "by_status", "by_class", "provisional_count",
                         "validated_count", "total_time_saved_min",
                         "total_applied", "top_applied"}
        assert set(stats.keys()) == expected_keys


# ---------------------------------------------------------------------------
# format_stats_json / format_stats_text
# ---------------------------------------------------------------------------

class TestFormatters:
    def test_format_stats_json_is_valid_json(self, tmp_path):
        stats = collect_stats(_tier(tmp_path, [
            {"id": "L001", "rule": "a", "status": "active",
             "metrics": _metrics(1, 1)}]))
        text = format_stats_json(stats)
        parsed = json.loads(text)
        assert parsed["total"] == 1

    def test_format_stats_text_non_empty(self, tmp_path):
        stats = collect_stats(_tier(tmp_path, [
            {"id": "L001", "rule": "a", "status": "active",
             "metrics": _metrics(1, 1)}]))
        text = format_stats_text(stats)
        assert text
        assert "total" in text.lower() or "L001" in text

    def test_format_stats_text_on_empty_stats(self, tmp_path):
        stats = collect_stats(str(tmp_path))
        text = format_stats_text(stats)
        assert text  # non-empty even with zero learnings

    def test_id_less_learning_handled(self, tmp_path):
        # A learning missing its `id` must still be counted in total and must
        # not produce a raw "[None]" leaderboard row. top_applied should carry
        # it (with a coerced placeholder id), and formatters must never emit
        # the literal string "[None]".
        tier_dir = _tier(tmp_path, [
            {"id": None, "rule": "no id here", "status": "active",
             "metrics": _metrics(5, 5), "lesson_class": "process"},
        ])
        stats = collect_stats(tier_dir)
        # Counted in total.
        assert stats["total"] == 1
        # top_applied handles the None id without error.
        assert len(stats["top_applied"]) == 1
        assert stats["top_applied"][0]["applied_count"] == 5
        # Formatters don't emit raw [None].
        text = format_stats_text(stats)
        assert "[None]" not in text
        jsontext = format_stats_json(stats)
        parsed = json.loads(jsontext)
        for row in parsed["top_applied"]:
            assert row["id"] is not None


# ---------------------------------------------------------------------------
# Runner (scripts/stats.py) — entrypoint contract
# ---------------------------------------------------------------------------

class TestRunner:
    def test_runner_json_exits_zero_and_valid_json(self, tmp_path, capsys,
                                                   monkeypatch):
        monkeypatch.setenv("LEAFS_LEARNINGS_DIR", str(tmp_path))
        import importlib
        import scripts.stats as runner
        importlib.reload(runner)

        rc = runner.main(["--json", "--tier", "global"])
        out = capsys.readouterr().out
        assert rc == 0
        parsed = json.loads(out)
        assert "total" in parsed
        assert parsed["total"] >= 0

    def test_runner_text_exits_zero(self, tmp_path, capsys, monkeypatch):
        monkeypatch.setenv("LEAFS_LEARNINGS_DIR", str(tmp_path))
        import importlib
        import scripts.stats as runner
        importlib.reload(runner)

        rc = runner.main(["--tier", "global"])
        out = capsys.readouterr().out
        assert rc == 0
        assert out.strip()  # non-empty text output
