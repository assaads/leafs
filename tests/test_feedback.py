"""Tests for LeaFS feedback agent (SIA pattern 3).

scan_tier is a pure read that flags stale lessons, duplicates, skill
candidates, and expired-provisional learnings. apply_scan performs the bounded
mutations (status -> stale + lineage notes) and returns a count summary.
Both are null-safe: empty / missing tiers yield empty reports and never raise.
"""

import json
import os

import pytest

from scripts.lib.feedback import (
    STALE_DAYS,
    SKILL_CANDIDATE_MIN,
    DEDUP_THRESHOLD,
    scan_tier,
    apply_scan,
)
from scripts.lib.storage import (
    save_tag_file,
    update_index_tag,
    save_index,
    learning_fingerprint,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _tier(tmp_path, learnings, tag="backend"):
    """Build a tier dir with one tag file holding the given learnings."""
    tier_dir = str(tmp_path)
    for l in learnings:
        l["_fingerprint"] = learning_fingerprint(l.get("rule", ""))
    tag_data = {"tag": tag, "auto": True, "learnings": learnings}
    save_tag_file(tier_dir, tag_data)
    index = {"version": 1, "tags": {}}
    update_index_tag(index, tag, f"{tag}.yaml", len(learnings), "")
    save_index(tier_dir, index)
    return tier_dir


def _metrics(applied, successes=0, failures=0, time_saved=0):
    return {"applied_count": applied, "successes": successes,
            "failures": failures, "time_saved_min": time_saved,
            "last_applied": None}


def _days_ago(today, days):
    """Return a YYYY-MM-DD that is `days` before `today`."""
    from datetime import datetime, timedelta
    d = datetime.strptime(today, "%Y-%m-%d") - timedelta(days=days)
    return d.strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

class TestConstants:
    def test_stale_days_is_30(self):
        assert STALE_DAYS == 30

    def test_skill_candidate_min_is_3(self):
        assert SKILL_CANDIDATE_MIN == 3

    def test_dedup_threshold_is_0_8(self):
        assert DEDUP_THRESHOLD == 0.8


# ---------------------------------------------------------------------------
# scan_tier — pure read, four report keys, null-safe
# ---------------------------------------------------------------------------

class TestScanStale:
    def test_flags_stale_active_unapplied_lesson(self, tmp_path):
        today = "2026-06-15"
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "old unused rule", "status": "active",
             "last_seen_at": _days_ago(today, 40),
             "metrics": _metrics(0), "validated": False},
        ])
        report = scan_tier(tier_dir, now=today)
        assert "L001" in report["stale"]
        assert report["stale"]  # non-empty

    def test_does_not_flag_recent_lesson(self, tmp_path):
        today = "2026-06-15"
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "fresh", "status": "active",
             "last_seen_at": _days_ago(today, 5), "metrics": _metrics(0)},
        ])
        report = scan_tier(tier_dir, now=today)
        assert report["stale"] == []

    def test_does_not_flag_applied_lesson(self, tmp_path):
        # Even if old + active, applied_count > 0 means it's still earning.
        today = "2026-06-15"
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "used", "status": "active",
             "last_seen_at": _days_ago(today, 40),
             "metrics": _metrics(3, 3)},
        ])
        report = scan_tier(tier_dir, now=today)
        assert report["stale"] == []

    def test_unparseable_date_not_flagged(self, tmp_path):
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "bad date", "status": "active",
             "last_seen_at": "not-a-date", "metrics": _metrics(0)},
        ])
        report = scan_tier(tier_dir, now="2026-06-15")
        assert report["stale"] == []


class TestScanDuplicates:
    def test_flags_near_duplicates(self, tmp_path):
        # Two rules differing by exactly one token out of ~10 → Jaccard ~0.82.
        rule_a = ("always use parameterized queries for all sql database "
                  "access to prevent injection in services")
        rule_b = ("always use parameterized queries for all sql database "
                  "access to prevent injection in modules")
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": rule_a, "status": "active",
             "metrics": _metrics(0)},
            {"id": "L002", "rule": rule_b, "status": "active",
             "metrics": _metrics(0)},
        ])
        report = scan_tier(tier_dir)
        assert ["L001", "L002"] in report["duplicates"] or \
               ["L002", "L001"] in report["duplicates"]

    def test_single_lesson_no_duplicates(self, tmp_path):
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "lonely rule", "status": "active",
             "metrics": _metrics(0)},
        ])
        report = scan_tier(tier_dir)
        assert report["duplicates"] == []


class TestScanSkillCandidates:
    def test_flags_repeated_fingerprint(self, tmp_path):
        # Three lessons sharing the SAME rule → same fingerprint → candidate.
        same = "use the same canonical library always"
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": same, "status": "active",
             "metrics": _metrics(0)},
            {"id": "L002", "rule": same, "status": "active",
             "metrics": _metrics(0)},
            {"id": "L003", "rule": same, "status": "active",
             "metrics": _metrics(0)},
        ])
        report = scan_tier(tier_dir)
        assert len(report["skill_candidates"]) >= 1
        cand = report["skill_candidates"][0]
        assert cand["count"] >= 3
        assert set(cand["ids"]) == {"L001", "L002", "L003"}

    def test_below_threshold_not_flagged(self, tmp_path):
        same = "shared rule across two only"
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": same, "status": "active",
             "metrics": _metrics(0)},
            {"id": "L002", "rule": same, "status": "active",
             "metrics": _metrics(0)},
        ])
        report = scan_tier(tier_dir)
        assert report["skill_candidates"] == []


class TestScanExpiredProvisional:
    def test_flags_expired_provisional_unvalidated(self, tmp_path):
        today = "2026-06-15"
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "tentative", "status": "active",
             "provisional": True, "provisional_until": _days_ago(today, 2),
             "validated": False, "metrics": _metrics(0)},
        ])
        report = scan_tier(tier_dir, now=today)
        assert "L001" in report["expired_provisional"]

    def test_does_not_flag_validated_provisional(self, tmp_path):
        today = "2026-06-15"
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "validated", "status": "active",
             "provisional": True, "provisional_until": _days_ago(today, 2),
             "validated": True, "metrics": _metrics(0)},
        ])
        report = scan_tier(tier_dir, now=today)
        assert report["expired_provisional"] == []

    def test_missing_provisional_until_not_flagged(self, tmp_path):
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "no expiry", "status": "active",
             "provisional": True, "validated": False, "metrics": _metrics(0)},
        ])
        report = scan_tier(tier_dir, now="2026-06-15")
        assert report["expired_provisional"] == []


class TestScanEmptyAndMissing:
    def test_missing_dir_returns_empty_report_no_raise(self, tmp_path):
        report = scan_tier(str(tmp_path / "does-not-exist"))
        assert report["stale"] == []
        assert report["duplicates"] == []
        assert report["skill_candidates"] == []
        assert report["expired_provisional"] == []

    def test_empty_dir_returns_empty_report(self, tmp_path):
        report = scan_tier(str(tmp_path))
        assert report == {"stale": [], "duplicates": [],
                          "skill_candidates": [], "expired_provisional": []}

    def test_report_has_exactly_four_keys(self, tmp_path):
        report = scan_tier(str(tmp_path))
        assert set(report.keys()) == {"stale", "duplicates",
                                      "skill_candidates", "expired_provisional"}


# ---------------------------------------------------------------------------
# apply_scan — bounded mutations, only mutates flagged items
# ---------------------------------------------------------------------------

class TestApplyScan:
    def test_marks_stale_with_lineage_note(self, tmp_path):
        today = "2026-06-15"
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "old", "status": "active",
             "last_seen_at": _days_ago(today, 40), "metrics": _metrics(0),
             "validated": False, "lineage": []},
        ])
        scan = scan_tier(tier_dir, now=today)
        counts = apply_scan(tier_dir, scan, now=today)

        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            data = json.load(f)
        l = data["learnings"][0]
        assert l["status"] == "stale"
        assert any("stale" in e.get("note", "") for e in l["lineage"])
        assert counts["stale"] >= 1

    def test_marks_expired_provisional_stale_with_grace_note(self, tmp_path):
        today = "2026-06-15"
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "tentative", "status": "active",
             "provisional": True,
             "provisional_until": _days_ago(today, 2),
             "validated": False, "metrics": _metrics(0), "lineage": []},
        ])
        scan = scan_tier(tier_dir, now=today)
        counts = apply_scan(tier_dir, scan, now=today)

        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            data = json.load(f)
        l = data["learnings"][0]
        assert l["status"] == "stale"
        assert any("grace" in e.get("note", "") for e in l["lineage"])
        assert counts["expired_provisional"] >= 1

    def test_does_not_mutate_on_empty_scan(self, tmp_path):
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "healthy", "status": "active",
             "last_seen_at": "2026-06-14", "metrics": _metrics(1, 1)},
        ])
        scan = {"stale": [], "duplicates": [], "skill_candidates": [],
                "expired_provisional": []}
        before_path = os.path.join(tier_dir, "backend.yaml")
        with open(before_path) as f:
            before = json.load(f)

        counts = apply_scan(tier_dir, scan, now="2026-06-15")
        with open(before_path) as f:
            after = json.load(f)
        assert before == after
        assert counts["stale"] == 0

    def test_never_raises_on_bad_tier(self, tmp_path):
        scan = {"stale": ["L001"], "duplicates": [], "skill_candidates": [],
                "expired_provisional": []}
        counts = apply_scan(str(tmp_path / "nope"), scan, now="2026-06-15")
        # Must return zeroed counts, not crash.
        assert counts["stale"] == 0

    def test_id_in_both_stale_and_expired_counts_both_categories(self, tmp_path):
        # A learning can legitimately be flagged in BOTH stale and
        # expired_provisional (an expired-provisional learning is also old +
        # unapplied). apply_scan must: mutate it ONCE (status=stale), record
        # BOTH lineage notes, and count it in BOTH categories — no silent drop.
        today = "2026-06-15"
        tier_dir = _tier(tmp_path, [
            {"id": "L001", "rule": "old provisional", "status": "active",
             "last_seen_at": _days_ago(today, 40),
             "provisional": True, "provisional_until": _days_ago(today, 2),
             "validated": False, "metrics": _metrics(0), "lineage": []},
        ])
        scan = {"stale": ["L001"], "duplicates": [], "skill_candidates": [],
                "expired_provisional": ["L001"]}
        counts = apply_scan(tier_dir, scan, now=today)

        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            data = json.load(f)
        l = data["learnings"][0]
        # Mutated once.
        assert l["status"] == "stale"
        # BOTH lineage notes present.
        notes = [e.get("note", "") for e in l["lineage"]]
        assert any("stale" in n for n in notes), notes
        assert any("grace" in n for n in notes), notes
        # Counted in BOTH categories — no silent drop.
        assert counts["stale"] == 1, counts
        assert counts["expired_provisional"] == 1, counts


# ---------------------------------------------------------------------------
# Runner (scripts/feedback.py) — entrypoint contract
# ---------------------------------------------------------------------------

class TestRunner:
    def test_runner_json_prints_report_and_exits_zero(self, tmp_path,
                                                      capsys, monkeypatch):
        # Point the runner at an empty tier dir via the LEARNINGS_DIR env so
        # global_learnings_dir() resolves to our tmp dir.
        import importlib
        monkeypatch.setenv("LEAFS_LEARNINGS_DIR", str(tmp_path))
        import scripts.feedback as runner
        importlib.reload(runner)

        rc = runner.main(["--json", "--tier", "global"])
        out = capsys.readouterr().out

        assert rc == 0
        report = json.loads(out)
        assert set(report.keys()) >= {"stale", "duplicates",
                                      "skill_candidates", "expired_provisional"}

    def test_runner_never_crashes_on_missing_dir(self, tmp_path, capsys,
                                                 monkeypatch):
        monkeypatch.setenv("LEAFS_LEARNINGS_DIR",
                           str(tmp_path / "does-not-exist"))
        import importlib
        import scripts.feedback as runner
        importlib.reload(runner)

        rc = runner.main(["--json", "--tier", "global"])
        assert rc == 0  # exits 0 even when the tier is missing
        out = capsys.readouterr().out
        report = json.loads(out)
        assert report["stale"] == []

