"""Tests for leaFS standalone package — core (metadata + lesson store).

Phase 1: LessonMetadata + enums only.
Phase 2 will ADD lesson/store tests to this same file.
"""

import unittest
from datetime import date, timedelta

from leafs.metadata import (
    Confidence,
    LessonMetadata,
    LessonType,
    Status,
)


def _days_ago(n: int) -> str:
    """Return YYYY-MM-DD string for n days before today."""
    return (date.today() - timedelta(days=n)).isoformat()


class TestLessonMetadataDefaults(unittest.TestCase):
    """Defaults match spec exactly."""

    def test_default_construction_has_all_defaults(self):
        m = LessonMetadata()
        self.assertEqual(m.applied_count, 0)
        self.assertIsNone(m.last_applied)
        self.assertEqual(m.time_saved_minutes, 0)
        self.assertEqual(m.success_rate, 100.0)
        self.assertEqual(m.success_count, 0)
        self.assertEqual(m.total_attempts, 0)
        self.assertEqual(m.confidence, Confidence.MEDIUM)
        self.assertIsNone(m.derived_from)
        self.assertIsNone(m.refined)
        self.assertEqual(m.status, Status.ACTIVE)
        self.assertIsNone(m.grace_until)
        self.assertEqual(m.lesson_type, LessonType.KNOWLEDGE)
        self.assertIsNone(m.rollback_commit)
        self.assertEqual(m.tags, [])
        # created_at auto-set to today when None
        self.assertEqual(m.created_at, date.today().isoformat())

    def test_tags_default_is_independent_per_instance(self):
        a = LessonMetadata()
        b = LessonMetadata()
        a.tags.append("x")
        self.assertEqual(b.tags, [], "default list must not be shared")

    def test_created_at_explicit_value_preserved(self):
        m = LessonMetadata(created_at="2020-01-01")
        self.assertEqual(m.created_at, "2020-01-01")


class TestSerialization(unittest.TestCase):
    """to_dict / from_dict round-trip preserves all fields."""

    def test_round_trip_all_fields_set(self):
        m = LessonMetadata(
            applied_count=7,
            last_applied="2026-01-02",
            time_saved_minutes=42,
            success_rate=85.5,
            success_count=5,
            total_attempts=7,
            confidence=Confidence.HIGH,
            derived_from="src.py",
            refined="v2",
            status=Status.PROVISIONAL,
            grace_until="2026-12-31",
            lesson_type=LessonType.HARNESS,
            rollback_commit="abc123",
            tags=["backend", "auth"],
            created_at="2025-06-01",
        )
        d = m.to_dict()
        restored = LessonMetadata.from_dict(d)
        self.assertEqual(restored.applied_count, 7)
        self.assertEqual(restored.last_applied, "2026-01-02")
        self.assertEqual(restored.time_saved_minutes, 42)
        self.assertEqual(restored.success_rate, 85.5)
        self.assertEqual(restored.success_count, 5)
        self.assertEqual(restored.total_attempts, 7)
        self.assertEqual(restored.confidence, Confidence.HIGH)
        self.assertEqual(restored.derived_from, "src.py")
        self.assertEqual(restored.refined, "v2")
        self.assertEqual(restored.status, Status.PROVISIONAL)
        self.assertEqual(restored.grace_until, "2026-12-31")
        self.assertEqual(restored.lesson_type, LessonType.HARNESS)
        self.assertEqual(restored.rollback_commit, "abc123")
        self.assertEqual(restored.tags, ["backend", "auth"])
        self.assertEqual(restored.created_at, "2025-06-01")

    def test_to_dict_serializes_enums_as_name(self):
        m = LessonMetadata(confidence=Confidence.LOW, status=Status.DEPRECATED,
                           lesson_type=LessonType.WEIGHT)
        d = m.to_dict()
        self.assertEqual(d["confidence"], "LOW")
        self.assertEqual(d["status"], "DEPRECATED")
        self.assertEqual(d["lesson_type"], "WEIGHT")

    def test_from_dict_coerces_enum_strings(self):
        d = {"confidence": "HIGH", "status": "STALE", "lesson_type": "HARNESS"}
        m = LessonMetadata.from_dict(d)
        self.assertEqual(m.confidence, Confidence.HIGH)
        self.assertEqual(m.status, Status.STALE)
        self.assertEqual(m.lesson_type, LessonType.HARNESS)

    def test_from_dict_missing_keys_uses_defaults(self):
        m = LessonMetadata.from_dict({})
        self.assertEqual(m.applied_count, 0)
        self.assertEqual(m.success_rate, 100.0)
        self.assertEqual(m.confidence, Confidence.MEDIUM)
        self.assertEqual(m.status, Status.ACTIVE)
        self.assertEqual(m.lesson_type, LessonType.KNOWLEDGE)
        self.assertEqual(m.tags, [])

    def test_from_dict_coerces_types(self):
        d = {"applied_count": "5", "success_rate": "50", "total_attempts": "5"}
        m = LessonMetadata.from_dict(d)
        self.assertEqual(m.applied_count, 5)
        self.assertEqual(m.success_rate, 50.0)
        self.assertEqual(m.total_attempts, 5)

    def test_from_dict_invalid_status_falls_back_to_default(self):
        m = LessonMetadata.from_dict({"status": "BOGUS"})
        self.assertEqual(m.status, Status.ACTIVE)

    def test_from_dict_none_returns_defaults(self):
        m = LessonMetadata.from_dict(None)
        self.assertEqual(m.applied_count, 0)
        self.assertEqual(m.success_rate, 100.0)
        self.assertEqual(m.confidence, Confidence.MEDIUM)
        self.assertEqual(m.status, Status.ACTIVE)
        self.assertEqual(m.lesson_type, LessonType.KNOWLEDGE)
        self.assertEqual(m.tags, [])

    def test_from_dict_extra_keys_ignored(self):
        m = LessonMetadata.from_dict({"extra_unknown_key": 1, "applied_count": 5})
        self.assertEqual(m.applied_count, 5)


class TestRecordApplication(unittest.TestCase):
    """record_application updates counts, rate, time saved, confidence."""

    def test_success_first_application(self):
        m = LessonMetadata()
        m.record_application(success=True, time_saved=5)
        self.assertEqual(m.applied_count, 1)
        self.assertEqual(m.success_count, 1)
        self.assertEqual(m.total_attempts, 1)
        self.assertEqual(m.success_rate, 100.0)
        self.assertEqual(m.time_saved_minutes, 5)
        self.assertEqual(m.confidence, Confidence.MEDIUM)

    def test_failed_application_zero_rate_and_low_confidence(self):
        m = LessonMetadata()
        m.record_application(success=False, time_saved=0)
        self.assertEqual(m.applied_count, 1)
        self.assertEqual(m.success_count, 0)
        self.assertEqual(m.total_attempts, 1)
        self.assertEqual(m.success_rate, 0.0)
        self.assertEqual(m.time_saved_minutes, 0)
        self.assertEqual(m.confidence, Confidence.LOW)

    def test_three_successes_yields_high_confidence(self):
        m = LessonMetadata()
        for _ in range(3):
            m.record_application(success=True, time_saved=2)
        self.assertEqual(m.success_count, 3)
        self.assertEqual(m.applied_count, 3)
        self.assertEqual(m.success_rate, 100.0)
        self.assertEqual(m.time_saved_minutes, 6)
        self.assertEqual(m.confidence, Confidence.HIGH)

    def test_mixed_attempts_recompute_rate(self):
        m = LessonMetadata()
        # 2 success, 1 failure → 66.67%
        m.record_application(success=True, time_saved=10)
        m.record_application(success=True, time_saved=5)
        m.record_application(success=False, time_saved=0)
        self.assertEqual(m.applied_count, 3)
        self.assertEqual(m.success_count, 2)
        self.assertEqual(m.total_attempts, 3)
        self.assertAlmostEqual(m.success_rate, (2 / 3) * 100.0, places=4)
        self.assertEqual(m.time_saved_minutes, 15)
        # 2 successes → MEDIUM
        self.assertEqual(m.confidence, Confidence.MEDIUM)

    def test_record_application_sets_last_applied_to_today(self):
        m = LessonMetadata()
        m.record_application(success=True, time_saved=1)
        self.assertEqual(m.last_applied, date.today().isoformat())

    def test_record_application_negative_time_saved_raises(self):
        m = LessonMetadata()
        with self.assertRaises(ValueError) as ctx:
            m.record_application(success=True, time_saved=-5)
        self.assertIn("time_saved", str(ctx.exception))


class TestIsStale(unittest.TestCase):
    """is_stale: only ACTIVE lessons; threshold comparison; None → stale."""

    def test_active_old_application_is_stale(self):
        m = LessonMetadata(status=Status.ACTIVE, last_applied=_days_ago(40))
        self.assertTrue(m.is_stale(days_threshold=30))

    def test_active_recent_application_not_stale(self):
        m = LessonMetadata(status=Status.ACTIVE, last_applied=_days_ago(5))
        self.assertFalse(m.is_stale(days_threshold=30))

    def test_active_never_applied_is_stale(self):
        m = LessonMetadata(status=Status.ACTIVE, last_applied=None)
        self.assertTrue(m.is_stale(days_threshold=30))

    def test_non_active_never_stale(self):
        m = LessonMetadata(status=Status.STALE, last_applied=_days_ago(40))
        self.assertFalse(m.is_stale(days_threshold=30))

    def test_non_active_deprecated_never_stale(self):
        m = LessonMetadata(status=Status.DEPRECATED, last_applied=_days_ago(100))
        self.assertFalse(m.is_stale(days_threshold=30))

    def test_threshold_boundary_inclusive(self):
        m = LessonMetadata(status=Status.ACTIVE, last_applied=_days_ago(30))
        self.assertTrue(m.is_stale(days_threshold=30))

    def test_active_unparseable_last_applied_is_stale(self):
        m = LessonMetadata(status=Status.ACTIVE, last_applied="not-a-date")
        self.assertTrue(m.is_stale(days_threshold=30))


class TestIsGraceExpired(unittest.TestCase):
    """is_grace_expired: past date → True; future → False; None → False."""

    def test_past_grace_expired(self):
        m = LessonMetadata(status=Status.PROVISIONAL, grace_until=_days_ago(1))
        self.assertTrue(m.is_grace_expired())

    def test_future_grace_not_expired(self):
        future = (date.today() + timedelta(days=10)).isoformat()
        m = LessonMetadata(status=Status.PROVISIONAL, grace_until=future)
        self.assertFalse(m.is_grace_expired())

    def test_none_grace_not_expired(self):
        m = LessonMetadata(grace_until=None)
        self.assertFalse(m.is_grace_expired())

    def test_grace_until_today_not_expired(self):
        m = LessonMetadata(status=Status.PROVISIONAL, grace_until=date.today().isoformat())
        self.assertFalse(m.is_grace_expired())


class TestValidation(unittest.TestCase):
    """Validation rules raise ValueError with field name."""

    def test_success_rate_too_high_raises(self):
        with self.assertRaises(ValueError) as ctx:
            LessonMetadata(success_rate=150.0)
        self.assertIn("success_rate", str(ctx.exception))

    def test_success_rate_negative_raises(self):
        with self.assertRaises(ValueError) as ctx:
            LessonMetadata(success_rate=-1.0)
        self.assertIn("success_rate", str(ctx.exception))

    def test_success_rate_boundary_zero_ok(self):
        m = LessonMetadata(success_rate=0.0)
        self.assertEqual(m.success_rate, 0.0)

    def test_success_rate_boundary_hundred_ok(self):
        m = LessonMetadata(success_rate=100.0)
        self.assertEqual(m.success_rate, 100.0)

    def test_success_count_exceeds_applied_count_raises(self):
        with self.assertRaises(ValueError) as ctx:
            LessonMetadata(applied_count=2, success_count=5)
        self.assertIn("applied_count", str(ctx.exception))

    def test_grace_until_on_non_provisional_raises(self):
        with self.assertRaises(ValueError) as ctx:
            LessonMetadata(status=Status.ACTIVE, grace_until="2026-12-31")
        self.assertIn("grace_until", str(ctx.exception))

    def test_grace_until_on_provisional_ok(self):
        m = LessonMetadata(status=Status.PROVISIONAL, grace_until="2026-12-31")
        self.assertEqual(m.grace_until, "2026-12-31")


class TestEnums(unittest.TestCase):
    """Enums have the required members."""

    def test_confidence_members(self):
        self.assertEqual(
            {m.name for m in Confidence},
            {"HIGH", "MEDIUM", "LOW"},
        )

    def test_status_members(self):
        self.assertEqual(
            {m.name for m in Status},
            {"ACTIVE", "STALE", "DEPRECATED", "PROVISIONAL"},
        )

    def test_lesson_type_members(self):
        self.assertEqual(
            {m.name for m in LessonType},
            {"HARNESS", "WEIGHT", "KNOWLEDGE"},
        )


if __name__ == "__main__":
    unittest.main()
