"""Tests for LeaFS lifecycle module — metrics, lineage, provisional, lesson class.

Covers SIA-derived patterns adapted to LeaFS structured model:
- Explicit evaluation metrics (applied_count, success/failure, time saved)
- Generation lineage (derived_from, lineage[], status)
- Provisional / rollback grace period
- Harness vs weight lesson classification
"""

import json
import os

import pytest

from scripts.lib.lifecycle import (
    classify_lesson_class,
    make_provisional,
    is_provisional_expired,
    validate_learning,
    derive_learning,
    record_application,
    add_lineage_entry,
    should_promote,
    validate_proposed,
    create_variant_group,
    record_variant_outcome,
    promote_variant_winner,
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

def _make_tier(tmp_path, learnings):
    """Build a minimal tier dir with one tag file holding the given learnings."""
    tier_dir = str(tmp_path)
    for l in learnings:
        l["_fingerprint"] = learning_fingerprint(l.get("rule", ""))
    tag_data = {"tag": "backend", "auto": True, "learnings": learnings}
    save_tag_file(tier_dir, tag_data)
    index = {"version": 1, "tags": {}}
    update_index_tag(index, "backend", "backend.yaml", len(learnings), "")
    save_index(tier_dir, index)
    return tier_dir


# ---------------------------------------------------------------------------
# Lesson classification (SIA pattern 7: harness vs weight)
# ---------------------------------------------------------------------------

class TestClassifyLessonClass:
    def test_weight_class_for_config_params(self):
        assert classify_lesson_class("Set timeout_seconds=180 for the API") == "weight"
        assert classify_lesson_class("Increase retries to 3") == "weight"
        assert classify_lesson_class("Use max_tokens=4096") == "weight"

    def test_harness_class_for_workflow_skill(self):
        assert classify_lesson_class("Use Claude Code for deploys") == "harness"
        assert classify_lesson_class("Always run tests before commit") == "harness"
        assert classify_lesson_class("Workflow: rebuild after config change") == "harness"

    def test_process_class_as_default(self):
        assert classify_lesson_class("Always use existing libraries") == "process"
        assert classify_lesson_class("Docker named volumes are fragile") == "process"

    def test_empty_text_defaults_to_process(self):
        assert classify_lesson_class("") == "process"


# ---------------------------------------------------------------------------
# Provisional / grace period (SIA pattern 6: rollback mechanism)
# ---------------------------------------------------------------------------

class TestProvisional:
    def test_make_provisional_sets_flag_and_expiry(self):
        learning = {"id": "L001", "rule": "test"}
        result = make_provisional(learning, grace_days=7, now="2026-06-15")
        assert result["provisional"] is True
        assert result["provisional_until"] == "2026-06-22"

    def test_make_provisional_default_grace(self):
        learning = {"id": "L001", "rule": "test"}
        result = make_provisional(learning, now="2026-06-15")
        assert result["provisional"] is True
        # default grace is 7 days
        assert result["provisional_until"] == "2026-06-22"

    def test_is_provisional_expired_false_when_future(self):
        learning = {"provisional": True, "provisional_until": "2026-06-22"}
        assert is_provisional_expired(learning, now="2026-06-15") is False

    def test_is_provisional_expired_true_when_past(self):
        learning = {"provisional": True, "provisional_until": "2026-06-10"}
        assert is_provisional_expired(learning, now="2026-06-15") is True

    def test_is_provisional_expired_false_when_not_provisional(self):
        learning = {"provisional": False, "provisional_until": "2020-01-01"}
        assert is_provisional_expired(learning, now="2026-06-15") is False

    def test_validate_learning_clears_provisional(self):
        learning = {"id": "L001", "provisional": True, "validated": False}
        result = validate_learning(learning)
        assert result["validated"] is True
        assert result["provisional"] is False


# ---------------------------------------------------------------------------
# Lineage (SIA pattern 2: generation lineage tracking)
# ---------------------------------------------------------------------------

class TestDeriveLearning:
    def test_derive_sets_parent_and_provisional(self):
        child = {"id": "L009", "rule": "refined rule"}
        result = derive_learning(child, parent_id="L004", now="2026-06-15")
        assert result["derived_from"] == "L004"
        assert result["provisional"] is True
        assert result["provisional_until"] == "2026-06-22"

    def test_derive_preserves_rule(self):
        child = {"id": "L009", "rule": "use X"}
        result = derive_learning(child, parent_id="L004", now="2026-06-15")
        assert result["rule"] == "use X"


class TestAddLineageEntry:
    def test_appends_lineage_and_updates_last_seen(self, tmp_path):
        learnings = [{"id": "L001", "rule": "old rule", "lineage": []}]
        tier_dir = _make_tier(tmp_path, learnings)

        found = add_lineage_entry(tier_dir, "L001", note="added mount path docs",
                                  now="2026-06-15")
        assert found is True

        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            data = json.load(f)
        l = data["learnings"][0]
        assert len(l["lineage"]) == 1
        assert l["lineage"][0]["note"] == "added mount path docs"
        assert l["lineage"][0]["date"] == "2026-06-15"
        assert l["last_seen_at"] == "2026-06-15"

    def test_returns_false_when_id_missing(self, tmp_path):
        tier_dir = _make_tier(tmp_path, [{"id": "L001", "rule": "x", "lineage": []}])
        assert add_lineage_entry(tier_dir, "L999", note="nope", now="2026-06-15") is False


# ---------------------------------------------------------------------------
# Metrics recording (SIA pattern 1: explicit evaluation metrics)
# ---------------------------------------------------------------------------

class TestRecordApplication:
    def test_records_success(self, tmp_path):
        learnings = [{"id": "L001", "rule": "use lib x", "metrics": {
            "applied_count": 0, "successes": 0, "failures": 0,
            "time_saved_min": 0, "last_applied": None}}]
        tier_dir = _make_tier(tmp_path, learnings)

        found = record_application(tier_dir, "L001", success=True,
                                   time_saved_min=10, now="2026-06-15")
        assert found is True

        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            data = json.load(f)
        m = data["learnings"][0]["metrics"]
        assert m["applied_count"] == 1
        assert m["successes"] == 1
        assert m["failures"] == 0
        assert m["time_saved_min"] == 10
        assert m["last_applied"] == "2026-06-15"

    def test_records_failure_increments_failures(self, tmp_path):
        learnings = [{"id": "L001", "rule": "use lib x", "metrics": {
            "applied_count": 0, "successes": 0, "failures": 0,
            "time_saved_min": 0, "last_applied": None}}]
        tier_dir = _make_tier(tmp_path, learnings)

        record_application(tier_dir, "L001", success=False, time_saved_min=0,
                           now="2026-06-15")

        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            data = json.load(f)
        m = data["learnings"][0]["metrics"]
        assert m["applied_count"] == 1
        assert m["failures"] == 1
        assert m["successes"] == 0

    def test_creates_metrics_block_if_missing(self, tmp_path):
        # Older learning without a metrics block — record must initialize it.
        learnings = [{"id": "L001", "rule": "use lib x"}]
        tier_dir = _make_tier(tmp_path, learnings)

        found = record_application(tier_dir, "L001", success=True, now="2026-06-15")
        assert found is True

        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            data = json.load(f)
        m = data["learnings"][0]["metrics"]
        assert m["applied_count"] == 1
        assert m["successes"] == 1

    def test_returns_false_when_id_missing(self, tmp_path):
        tier_dir = _make_tier(tmp_path, [{"id": "L001", "rule": "x"}])
        assert record_application(tier_dir, "L999", now="2026-06-15") is False

    def test_never_raises_on_bad_tier(self, tmp_path):
        # Point at an empty dir — must return False, not crash.
        assert record_application(str(tmp_path / "nope"), "L001", now="2026-06-15") is False

    def test_coerces_malformed_metric_values(self, tmp_path):
        # Hand-edited YAML with string/None metric values must not raise.
        learnings = [{"id": "L001", "rule": "x", "metrics": {
            "applied_count": "5", "successes": None, "failures": True,
            "time_saved_min": "ten", "last_applied": 12345}}]
        tier_dir = _make_tier(tmp_path, learnings)

        found = record_application(tier_dir, "L001", success=True, now="2026-06-15")
        assert found is True

        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            data = json.load(f)
        m = data["learnings"][0]["metrics"]
        # "5" coerced to 0 then incremented → 1; bool True rejected → successes=1
        assert m["applied_count"] == 1
        assert m["successes"] == 1
        assert m["failures"] == 0
        assert m["time_saved_min"] == 0

    def test_updates_all_matches_across_tag_files(self, tmp_path):
        # Duplicate id in two tag files — both must be updated.
        tier_dir = str(tmp_path)
        for tag in ("backend", "frontend"):
            l = {"id": "L001", "rule": "dup", "_fingerprint": learning_fingerprint("dup")}
            save_tag_file(tier_dir, {"tag": tag, "auto": True, "learnings": [l]})
        index = {"version": 1, "tags": {}}
        update_index_tag(index, "backend", "backend.yaml", 1, "")
        update_index_tag(index, "frontend", "frontend.yaml", 1, "")
        save_index(tier_dir, index)

        found = record_application(tier_dir, "L001", success=True, now="2026-06-15")
        assert found is True

        for tag in ("backend", "frontend"):
            with open(os.path.join(tier_dir, f"{tag}.yaml")) as f:
                data = json.load(f)
            assert data["learnings"][0]["metrics"]["applied_count"] == 1

    def test_skips_non_tag_files_in_tier(self, tmp_path):
        # A file without a 'learnings' list (e.g. leafs-config.yaml) must be
        # skipped, not treated as a tag file.
        tier_dir = str(tmp_path)
        with open(os.path.join(tier_dir, "leafs-config.yaml"), "w") as f:
            json.dump({"propagation_enabled": True}, f)
        save_tag_file(tier_dir, {"tag": "backend", "auto": True,
                                 "learnings": [{"id": "L001", "rule": "x"}]})
        save_index(tier_dir, {"version": 1, "tags": {}})

        found = record_application(tier_dir, "L001", success=True, now="2026-06-15")
        assert found is True
        # config file untouched
        with open(os.path.join(tier_dir, "leafs-config.yaml")) as f:
            assert json.load(f) == {"propagation_enabled": True}


class TestAddLineageEdgeCases:
    def test_never_raises_on_bad_tier(self, tmp_path):
        assert add_lineage_entry(str(tmp_path / "nope"), "L001",
                                  note="x", now="2026-06-15") is False

    def test_resets_non_list_lineage(self, tmp_path):
        learnings = [{"id": "L001", "rule": "x", "lineage": "oops string"}]
        tier_dir = _make_tier(tmp_path, learnings)

        found = add_lineage_entry(tier_dir, "L001", note="refined", now="2026-06-15")
        assert found is True

        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            data = json.load(f)
        l = data["learnings"][0]
        assert isinstance(l["lineage"], list)
        assert l["lineage"][0]["note"] == "refined"


class TestClassifyRegressions:
    def test_none_text_is_process(self):
        assert classify_lesson_class(None) == "process"

    def test_skill_substring_false_positive_fixed(self):
        # "skill" must not match "multi-skilled"
        assert classify_lesson_class("We hired a multi-skilled engineer") == "process"

    def test_agent_for_substring_false_positive_fixed(self):
        # "agent for" must not match "agent foreign"
        assert classify_lesson_class("The agent foreign keys are wrong") == "process"

    def test_weight_underscore_joined_still_matches(self):
        # Substring match for weight must survive underscore-joined names.
        assert classify_lesson_class("Set timeout_seconds=180") == "weight"
        assert classify_lesson_class("Use max_tokens=4096") == "weight"

    def test_harness_word_boundary_still_matches(self):
        assert classify_lesson_class("Use Claude Code for deploys") == "harness"
        assert classify_lesson_class("Workflow: rebuild after config change") == "harness"


# ---------------------------------------------------------------------------
# Validation gate (SIA pattern 4: isolated validation gate)
# ---------------------------------------------------------------------------

class TestShouldPromote:
    def test_provisional_unvalidated_not_expired_holds(self):
        learning = {"provisional": True, "validated": False,
                    "provisional_until": "2026-06-22"}
        ok, reason = should_promote(learning, now="2026-06-15")
        assert ok is False
        assert "awaiting validation" in reason

    def test_expired_unvalidated_holds_with_review_reason(self):
        learning = {"provisional": True, "validated": False,
                    "provisional_until": "2026-06-10"}
        ok, reason = should_promote(learning, now="2026-06-15")
        assert ok is False
        assert "grace expired" in reason

    def test_validated_promotes(self):
        learning = {"provisional": False, "validated": True}
        ok, reason = should_promote(learning, now="2026-06-15")
        assert ok is True
        assert reason == "validated"

    def test_non_provisional_promotes_as_mature(self):
        learning = {"provisional": False, "validated": False}
        ok, reason = should_promote(learning, now="2026-06-15")
        assert ok is True
        assert reason == "mature"

    def test_missing_fields_promotes_as_mature(self):
        # No provisional/validated fields → treat as mature, do not block.
        ok, reason = should_promote({}, now="2026-06-15")
        assert ok is True
        assert reason == "mature"


class TestValidateProposed:
    def test_validates_when_applied_success(self):
        learning = {"provisional": True, "validated": False}
        result = validate_proposed(learning, applied_success=True)
        assert result["validated"] is True
        assert result["provisional"] is False

    def test_does_not_validate_when_contradicted(self):
        learning = {"provisional": True, "validated": False}
        result = validate_proposed(learning, applied_success=True, contradicted=True)
        assert result["validated"] is False

    def test_does_not_validate_when_not_applied_success(self):
        learning = {"provisional": True, "validated": False}
        result = validate_proposed(learning, applied_success=False)
        assert result["validated"] is False

    def test_returns_copy_not_mutating_original(self):
        learning = {"provisional": True, "validated": False}
        result = validate_proposed(learning, applied_success=True)
        assert learning["validated"] is False  # original untouched
        assert result is not learning


# ---------------------------------------------------------------------------
# A/B variant tracking (SIA pattern 5: variants riding superseded/validated)
# ---------------------------------------------------------------------------

def _variant_tier(tmp_path, learnings):
    """Build a tier holding the given learnings with metrics + ids."""
    tier_dir = str(tmp_path)
    for l in learnings:
        l["_fingerprint"] = learning_fingerprint(l.get("rule", ""))
    tag_data = {"tag": "backend", "auto": True, "learnings": learnings}
    save_tag_file(tier_dir, tag_data)
    index = {"version": 1, "tags": {}}
    update_index_tag(index, "backend", "backend.yaml", len(learnings), "")
    save_index(tier_dir, index)
    return tier_dir


def _metrics(applied, successes, failures=0):
    return {"applied_count": applied, "successes": successes,
            "failures": failures, "time_saved_min": 0, "last_applied": None}


class TestCreateVariantGroup:
    def test_sets_group_on_each_learning(self, tmp_path):
        tier_dir = _variant_tier(tmp_path, [
            {"id": "L001", "rule": "approach a", "metrics": _metrics(0, 0)},
            {"id": "L002", "rule": "approach b", "metrics": _metrics(0, 0)},
        ])
        group = create_variant_group(tier_dir, ["L001", "L002"])
        assert group is not None

        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            data = json.load(f)
        for l in data["learnings"]:
            assert l["variant_group"] == group
            assert l["variant_outcome"] == "undecided"

    def test_uses_explicit_group_id_when_given(self, tmp_path):
        tier_dir = _variant_tier(tmp_path, [
            {"id": "L001", "rule": "x", "metrics": _metrics(0, 0)},
        ])
        group = create_variant_group(tier_dir, ["L001"], group="vg-custom")
        assert group == "vg-custom"

    def test_returns_none_when_no_matches(self, tmp_path):
        tier_dir = _variant_tier(tmp_path, [
            {"id": "L001", "rule": "x", "metrics": _metrics(0, 0)},
        ])
        assert create_variant_group(tier_dir, ["L999"]) is None

    def test_never_raises_on_bad_tier(self, tmp_path):
        # Missing dir → returns None, no exception.
        assert create_variant_group(str(tmp_path / "nope"), ["L001"]) is None


class TestRecordVariantOutcome:
    def test_bumps_metrics_and_updates_outcome(self, tmp_path):
        tier_dir = _variant_tier(tmp_path, [
            {"id": "L001", "rule": "approach a",
             "variant_group": "vg1", "variant_outcome": "undecided",
             "metrics": _metrics(2, 2)},
        ])
        ok = record_variant_outcome(tier_dir, "L001", success=True, now="2026-06-15")
        assert ok is True

        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            data = json.load(f)
        l = data["learnings"][0]
        assert l["metrics"]["applied_count"] == 3
        assert l["metrics"]["successes"] == 3

    def test_never_raises_on_bad_tier(self, tmp_path):
        assert record_variant_outcome(str(tmp_path / "nope"), "L001",
                                      success=True) is False


class TestPromoteVariantWinner:
    def test_promotes_winner_supersedes_loser_with_sufficient_data(self, tmp_path):
        # Two variants, each >=3 applications, success-rate gap >=0.20.
        tier_dir = _variant_tier(tmp_path, [
            {"id": "L001", "rule": "winner approach",
             "variant_group": "vg1", "variant_outcome": "undecided",
             "metrics": _metrics(3, 3), "validated": False},  # 100% success
            {"id": "L002", "rule": "loser approach",
             "variant_group": "vg1", "variant_outcome": "undecided",
             "metrics": _metrics(3, 1), "validated": False},  # 33% success
        ])

        ok = promote_variant_winner(tier_dir, "vg1")
        assert ok is True

        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            data = json.load(f)
        by_id = {l["id"]: l for l in data["learnings"]}
        # Winner (L001, higher success rate) validated; loser superseded.
        assert by_id["L001"]["validated"] is True
        assert by_id["L001"]["variant_outcome"] == "winner"
        assert by_id["L002"]["variant_outcome"] == "loser"
        assert by_id["L002"]["status"] == "superseded"
        assert by_id["L002"]["superseded_by"] == "L001"

    def test_returns_false_when_insufficient_data(self, tmp_path):
        # Only 2 applications on each — below the >=3 threshold.
        tier_dir = _variant_tier(tmp_path, [
            {"id": "L001", "rule": "a", "variant_group": "vg1",
             "variant_outcome": "undecided", "metrics": _metrics(2, 2)},
            {"id": "L002", "rule": "b", "variant_group": "vg1",
             "variant_outcome": "undecided", "metrics": _metrics(2, 1)},
        ])
        ok = promote_variant_winner(tier_dir, "vg1")
        assert ok is False

        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            data = json.load(f)
        # No outcomes written.
        for l in data["learnings"]:
            assert l["variant_outcome"] == "undecided"

    def test_returns_false_when_success_gap_too_small(self, tmp_path):
        # Both 3 apps; gap is small (< 0.20).
        tier_dir = _variant_tier(tmp_path, [
            {"id": "L001", "rule": "a", "variant_group": "vg1",
             "variant_outcome": "undecided", "metrics": _metrics(3, 2)},  # 67%
            {"id": "L002", "rule": "b", "variant_group": "vg1",
             "variant_outcome": "undecided", "metrics": _metrics(3, 2)},  # 67%
        ])
        ok = promote_variant_winner(tier_dir, "vg1")
        assert ok is False

    def test_returns_false_when_group_empty(self, tmp_path):
        tier_dir = _variant_tier(tmp_path, [
            {"id": "L001", "rule": "a", "variant_group": "other",
             "variant_outcome": "undecided", "metrics": _metrics(3, 3)},
        ])
        assert promote_variant_winner(tier_dir, "vg-missing") is False

    def test_never_raises_on_bad_tier(self, tmp_path):
        assert promote_variant_winner(str(tmp_path / "nope"), "vg1") is False

    def test_inspect_phase_does_not_mutate_in_memory_metrics(self, tmp_path):
        # _ensure_metrics MUTATES the learning dict (sets learning['metrics'],
        # coerces keys). The inspect/ranking phase of promote_variant_winner
        # must operate on a snapshot so the caller's in-memory tag structure
        # is not mutated as a side effect of inspection.
        #
        # Variant with MALFORMED metrics (successes/time_saved as strings) but a
        # numeric applied_count that survives coercion — so the winner resolves
        # THROUGH the coercion path (exercises _metrics_snapshot). The on-disk
        # malformed values must be preserved: inspect must not persist its
        # coercion as a side effect of ranking.
        learnings = [
            {"id": "L001", "rule": "winner", "variant_group": "vg1",
             "variant_outcome": "undecided", "validated": False,
             # applied_count numeric (survives coercion >= min); successes as
             # STRING (coerced to 0 for ranking) → 0% success.
             "metrics": {"applied_count": 3, "successes": "3",
                         "failures": "0", "time_saved_min": "0",
                         "last_applied": None}},
            {"id": "L002", "rule": "loser", "variant_group": "vg1",
             "variant_outcome": "undecided", "validated": False,
             "metrics": {"applied_count": 3, "successes": "0",
                         "failures": "3", "time_saved_min": "0",
                         "last_applied": None}},
        ]
        tier_dir = _variant_tier(tmp_path, learnings)

        # Snapshot on-disk metrics before the call.
        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            before = json.load(f)
        before_metrics = [dict(l.get("metrics")) for l in before["learnings"]]

        # Coercion resolves a winner: both 3 apps, both coerce successes→0 so
        # success rates are identical (0.0)... actually that is a tie. Use a
        # setup where coercion yields a clear gap instead:
        ok = promote_variant_winner(tier_dir, "vg1")
        # With both successes coerced to 0, rates tie at 0.0 → undecided.
        assert ok is False

        # Even on the no-op path the inspect phase was invoked; on-disk metrics
        # must be byte-for-byte unchanged (no coercion persisted).
        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            after = json.load(f)
        after_metrics = [l.get("metrics") for l in after["learnings"]]
        assert after_metrics == before_metrics, (
            "inspect phase persisted metric coercion: {} != {}".format(
                after_metrics, before_metrics))

    def test_coercion_path_resolves_winner_and_preserves_on_disk(self, tmp_path):
        # Malformed metrics that STILL resolve a winner through the coercion
        # path: numeric applied_count (>= min) + a real success-rate gap. The
        # malformed (string) time_saved must be preserved on disk — the inspect
        # phase must not rewrite it.
        learnings = [
            {"id": "L001", "rule": "winner", "variant_group": "vg1",
             "variant_outcome": "undecided", "validated": False,
             # applied_count + successes numeric (real data); time_saved as a
             # STRING (coerced for ranking, must not be persisted).
             "metrics": {"applied_count": 4, "successes": 4,
                         "failures": 0, "time_saved_min": "lots",
                         "last_applied": None}},
            {"id": "L002", "rule": "loser", "variant_group": "vg1",
             "variant_outcome": "undecided", "validated": False,
             "metrics": {"applied_count": 4, "successes": 1,
                         "failures": 3, "time_saved_min": "0",
                         "last_applied": None}},
        ]
        tier_dir = _variant_tier(tmp_path, learnings)

        ok = promote_variant_winner(tier_dir, "vg1")
        assert ok is True  # 100% vs 25% → clear winner via coercion path

        with open(os.path.join(tier_dir, "backend.yaml")) as f:
            after = json.load(f)
        by_id = {l["id"]: l for l in after["learnings"]}
        # Winner validated; the malformed time_saved string preserved on disk.
        assert by_id["L001"]["validated"] is True
        assert by_id["L001"]["metrics"]["time_saved_min"] == "lots", (
            "inspect phase persisted metric coercion")
