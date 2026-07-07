"""Tests for leaFS standalone package — core (metadata + lesson store).

Phase 1: LessonMetadata + enums only.
Phase 2 will ADD lesson/store tests to this same file.
"""

import json
import shutil
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from leafs.core import Lesson, LessonStore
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


# ===========================================================================
# Phase 2: Lesson + LessonStore
# ===========================================================================


class TestLessonMarkdown(unittest.TestCase):
    """Lesson.to_markdown / from_markdown round-trip stability."""

    def test_round_trip_basic(self):
        lesson = Lesson(
            title="Basic Lesson",
            content="Do the thing.",
            metadata=LessonMetadata(),
        )
        restored = Lesson.from_markdown(lesson.to_markdown())
        self.assertEqual(restored.title, "Basic Lesson")
        self.assertEqual(restored.content, "Do the thing.")
        self.assertEqual(restored.metadata.applied_count, 0)
        self.assertEqual(restored.metadata.status, Status.ACTIVE)

    def test_round_trip_title_with_special_chars(self):
        title = 'Title with "quotes" & symbols! #1'
        lesson = Lesson(title=title, content="c", metadata=LessonMetadata())
        restored = Lesson.from_markdown(lesson.to_markdown())
        self.assertEqual(restored.title, title)

    def test_round_trip_multiline_content(self):
        content = "Line one.\nLine two.\n\nLine four (after blank)."
        lesson = Lesson(title="Multi", content=content, metadata=LessonMetadata())
        restored = Lesson.from_markdown(lesson.to_markdown())
        self.assertEqual(restored.content, content)

    def test_round_trip_all_metadata_fields(self):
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
            tags=["backend", "auth", "config"],
            created_at="2025-06-01",
        )
        lesson = Lesson(title="Full", content="body", metadata=m)
        restored = Lesson.from_markdown(lesson.to_markdown())
        self.assertEqual(restored.metadata.applied_count, 7)
        self.assertEqual(restored.metadata.last_applied, "2026-01-02")
        self.assertEqual(restored.metadata.time_saved_minutes, 42)
        self.assertEqual(restored.metadata.success_rate, 85.5)
        self.assertEqual(restored.metadata.success_count, 5)
        self.assertEqual(restored.metadata.total_attempts, 7)
        self.assertEqual(restored.metadata.confidence, Confidence.HIGH)
        self.assertEqual(restored.metadata.derived_from, "src.py")
        self.assertEqual(restored.metadata.refined, "v2")
        self.assertEqual(restored.metadata.status, Status.PROVISIONAL)
        self.assertEqual(restored.metadata.grace_until, "2026-12-31")
        self.assertEqual(restored.metadata.lesson_type, LessonType.HARNESS)
        self.assertEqual(restored.metadata.rollback_commit, "abc123")
        self.assertEqual(restored.metadata.tags, ["backend", "auth", "config"])
        self.assertEqual(restored.metadata.created_at, "2025-06-01")

    def test_round_trip_empty_tags(self):
        lesson = Lesson(title="NoTags", content="x", metadata=LessonMetadata(tags=[]))
        restored = Lesson.from_markdown(lesson.to_markdown())
        self.assertEqual(restored.metadata.tags, [])

    def test_round_trip_empty_content(self):
        lesson = Lesson(title="NoContent", content="", metadata=LessonMetadata())
        restored = Lesson.from_markdown(lesson.to_markdown())
        self.assertEqual(restored.title, "NoContent")
        self.assertEqual(restored.content, "")

    def test_to_markdown_has_required_format(self):
        lesson = Lesson(title="Fmt", content="body", metadata=LessonMetadata())
        text = lesson.to_markdown()
        self.assertTrue(text.startswith("## Fmt"))
        self.assertIn("**_leaFS_METADATA_**", text)
        self.assertIn("- **applied_count:**", text)
        self.assertIn("- **status:** ACTIVE", text)

    def test_from_markdown_missing_metadata_block_uses_defaults(self):
        text = "## Orphan\n\nSome content with no metadata block."
        lesson = Lesson.from_markdown(text)
        self.assertEqual(lesson.title, "Orphan")
        self.assertEqual(lesson.content, "Some content with no metadata block.")
        self.assertEqual(lesson.metadata.applied_count, 0)
        self.assertEqual(lesson.metadata.status, Status.ACTIVE)
        self.assertEqual(lesson.metadata.tags, [])

    def test_from_markdown_no_header_raises(self):
        with self.assertRaises(ValueError):
            Lesson.from_markdown("no header here at all")


class TestLessonStore(unittest.TestCase):
    """LessonStore CRUD + search + tag filter."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = LessonStore(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_add_then_get(self):
        lesson = self.store.add_lesson("Auth", "Always verify tokens.")
        fetched = self.store.get_lesson("Auth")
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.title, "Auth")
        self.assertEqual(fetched.content, "Always verify tokens.")
        self.assertEqual(lesson.title, "Auth")

    def test_get_lesson_missing_returns_none(self):
        self.assertIsNone(self.store.get_lesson("nope"))

    def test_get_all_lessons(self):
        self.store.add_lesson("A", "a")
        self.store.add_lesson("B", "b")
        titles = {l.title for l in self.store.get_all_lessons()}
        self.assertEqual(titles, {"A", "B"})

    def test_get_active_filters_status(self):
        self.store.add_lesson("Act", "x")  # default ACTIVE
        self.store.add_lesson("Dep", "y", status="DEPRECATED")
        active = self.store.get_active_lessons()
        self.assertEqual({l.title for l in active}, {"Act"})

    def test_update_lesson_metadata_success(self):
        self.store.add_lesson("L", "x")
        self.store.update_lesson_metadata("L", applied_count=5, tags=["t1", "t2"])
        fetched = self.store.get_lesson("L")
        self.assertEqual(fetched.metadata.applied_count, 5)
        self.assertEqual(fetched.metadata.tags, ["t1", "t2"])

    def test_update_lesson_metadata_missing_raises(self):
        with self.assertRaises(ValueError):
            self.store.update_lesson_metadata("missing", applied_count=1)

    def test_delete_lesson_present_returns_true(self):
        self.store.add_lesson("Del", "x")
        self.assertTrue(self.store.delete_lesson("Del"))
        self.assertIsNone(self.store.get_lesson("Del"))

    def test_delete_missing_returns_false(self):
        self.assertFalse(self.store.delete_lesson("nope"))

    def test_search_case_insensitive_partial_title(self):
        self.store.add_lesson("Python Tips", "Use type hints everywhere.")
        self.store.add_lesson("Other", "unrelated")
        results = self.store.search_lessons("python")
        self.assertEqual({l.title for l in results}, {"Python Tips"})

    def test_search_matches_content_case_insensitive(self):
        self.store.add_lesson("X", "Remember to FLUSH the cache.")
        results = self.store.search_lessons("flush")
        self.assertEqual({l.title for l in results}, {"X"})

    def test_search_no_match_returns_empty(self):
        self.store.add_lesson("X", "y")
        self.assertEqual(self.store.search_lessons("zzz"), [])

    def test_get_lessons_by_tag(self):
        self.store.add_lesson("A", "x", tags=["backend", "auth"])
        self.store.add_lesson("B", "y", tags=["frontend"])
        self.store.add_lesson("C", "z", tags=["backend"])
        results = self.store.get_lessons_by_tag("backend")
        self.assertEqual({l.title for l in results}, {"A", "C"})

    def test_duplicate_title_raises_value_error(self):
        self.store.add_lesson("Dup", "x")
        with self.assertRaises(ValueError):
            self.store.add_lesson("Dup", "y")

    def test_add_lesson_persists_to_file(self):
        self.store.add_lesson("Persist", "saved content")
        store2 = LessonStore(self.tmp)
        fetched = store2.get_lesson("Persist")
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.content, "saved content")


class TestLessonStorePersistence(unittest.TestCase):
    """File-level persistence across instances."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_new_store_loads_existing_file(self):
        s1 = LessonStore(self.tmp)
        s1.add_lesson("First", "content one", tags=["t1"])
        s1.add_lesson("Second", "content two")
        s2 = LessonStore(self.tmp)
        self.assertEqual(len(s2.get_all_lessons()), 2)
        fetched = s2.get_lesson("First")
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.content, "content one")
        self.assertEqual(fetched.metadata.tags, ["t1"])

    def test_last_updated_header_present(self):
        s = LessonStore(self.tmp)
        s.add_lesson("X", "y")
        text = (Path(self.tmp) / "LESSONS.md").read_text()
        self.assertTrue(text.startswith("_Last updated:"))
        self.assertIn("**_leaFS_METADATA_**", text)

    def test_lessons_separated_by_divider(self):
        s = LessonStore(self.tmp)
        s.add_lesson("A", "a")
        s.add_lesson("B", "b")
        text = (Path(self.tmp) / "LESSONS.md").read_text()
        self.assertIn("\n---\n", text)


class TestLessonStoreEdgeCases(unittest.TestCase):
    """Spec edge cases 1-4, 7, 9, 10."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_missing_store_path_created_on_init(self):
        nested = str(Path(self.tmp) / "nested" / "deep")
        s = LessonStore(nested)
        self.assertTrue(Path(nested).is_dir())
        self.assertEqual(s.get_all_lessons(), [])

    def test_empty_lessons_file_header_only_zero_lessons(self):
        f = Path(self.tmp) / "LESSONS.md"
        f.write_text("_Last updated: 2026-01-01T00:00:00_\n")
        s = LessonStore(self.tmp)
        self.assertEqual(s.get_all_lessons(), [])

    def test_missing_lessons_file_zero_lessons(self):
        s = LessonStore(self.tmp)
        self.assertEqual(s.get_all_lessons(), [])

    def test_lesson_missing_metadata_block_loaded_with_defaults(self):
        f = Path(self.tmp) / "LESSONS.md"
        f.write_text(
            "_Last updated: 2026-01-01T00:00:00_\n\n"
            "## Defaulty\n\nNo metadata here.\n"
        )
        s = LessonStore(self.tmp)
        lessons = s.get_all_lessons()
        self.assertEqual(len(lessons), 1)
        self.assertEqual(lessons[0].title, "Defaulty")
        self.assertEqual(lessons[0].metadata.applied_count, 0)
        self.assertEqual(lessons[0].metadata.status, Status.ACTIVE)
        self.assertEqual(lessons[0].metadata.tags, [])

    def test_malformed_entry_skipped_gracefully(self):
        f = Path(self.tmp) / "LESSONS.md"
        f.write_text(
            "_Last updated: 2026-01-01T00:00:00_\n\n"
            "this is not valid markdown at all\n\n"
            "---\n\n"
            "## Good\n\nreal content\n\n"
            "- **applied_count:** 3\n"
            "**_leaFS_METADATA_**\n"
        )
        s = LessonStore(self.tmp)
        titles = {l.title for l in s.get_all_lessons()}
        self.assertIn("Good", titles)
        self.assertNotIn("", titles)
        good = s.get_lesson("Good")
        self.assertEqual(good.metadata.applied_count, 3)

    def test_duplicate_title_in_file_does_not_crash(self):
        f = Path(self.tmp) / "LESSONS.md"
        f.write_text(
            "_Last updated: 2026-01-01T00:00:00_\n\n"
            "## Dup\n\nc1\n\n**_leaFS_METADATA_**\n\n"
            "---\n\n"
            "## Dup\n\nc2\n\n**_leaFS_METADATA_**\n"
        )
        s = LessonStore(self.tmp)
        lessons = s.get_all_lessons()
        # dict dedupes by title; no crash either way
        self.assertEqual(len(lessons), 1)


# ===========================================================================
# Phase-2 review: lossless round-trip + title validation
# ===========================================================================


class TestLosslessRoundTrip(unittest.TestCase):
    """Markdown round-trip must be lossless for arbitrary content.

    The original implementation silently corrupted content whose lines
    spoofed structural delimiters (``---`` rule, ``**_leaFS_METADATA_**``
    sentinel, ``##`` header, ``- **X:**`` metadata bullet). These adversarial
    cases prove the structural-token escaping makes a full LessonStore
    save->reload provably lossless.
    """

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.store = LessonStore(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _round_trip_through_store(self, title, content, **meta):
        """Add via one store instance, reload via a fresh one (full file round-trip)."""
        self.store.add_lesson(title, content, **meta)
        reloaded = LessonStore(self.tmp)
        lesson = reloaded.get_lesson(title)
        self.assertIsNotNone(lesson)
        return lesson

    def test_content_with_horizontal_rule(self):
        content = "Intro paragraph.\n\n---\n\nSecond section."
        lesson = self._round_trip_through_store("HR", content, applied_count=3)
        self.assertEqual(lesson.content, content)
        self.assertEqual(lesson.metadata.applied_count, 3)

    def test_content_with_standalone_sentinel_line(self):
        content = "Before.\n\n**_leaFS_METADATA_**\n\nAfter."
        lesson = self._round_trip_through_store("Sentinel", content)
        self.assertEqual(lesson.content, content)

    def test_content_with_metadata_bullet_like_line(self):
        content = "Note section.\n\n- **Note:** this looks like metadata"
        lesson = self._round_trip_through_store("Bullet", content)
        self.assertEqual(lesson.content, content)

    def test_content_with_subheading(self):
        content = "Intro.\n\n## A subheading\n\nBody."
        lesson = self._round_trip_through_store("Sub", content)
        self.assertEqual(lesson.content, content)

    def test_content_with_backslashes(self):
        content = "path\\to\\file and C:\\Users\\x"
        lesson = self._round_trip_through_store("BS", content)
        self.assertEqual(lesson.content, content)

    def test_content_combining_all_structural_patterns(self):
        content = (
            "Intro.\n\n"
            "---\n\n"
            "## A subheading\n\n"
            "- **Note:** looks like metadata\n\n"
            "**_leaFS_METADATA_**\n\n"
            "path\\to\\file end."
        )
        lesson = self._round_trip_through_store(
            "Combo", content, applied_count=7, tags=["x", "y"]
        )
        self.assertEqual(lesson.content, content)
        self.assertEqual(lesson.metadata.applied_count, 7)
        self.assertEqual(lesson.metadata.tags, ["x", "y"])

    def test_plain_markdown_bullets_not_escaped(self):
        """Plain ``- item`` bullets are NOT structural; must round-trip untouched.

        Guards against over-escaping: only ``- **X:**`` bullets are structural.
        """
        content = "- item one\n- item two\n- item three"
        lesson = self._round_trip_through_store("Plain", content)
        self.assertEqual(lesson.content, content)

    def test_from_markdown_direct_lossless(self):
        """Direct from_markdown (no store) also lossless for structural content."""
        content = "Intro.\n\n---\n\n## Sub\n\n- **X:** y"
        original = Lesson(title="Direct", content=content, metadata=LessonMetadata())
        restored = Lesson.from_markdown(original.to_markdown())
        self.assertEqual(restored.content, content)

    def test_multiple_lessons_no_false_separator_split(self):
        """A ``---`` line inside one lesson's content must not split lessons."""
        self.store.add_lesson("A", "first")
        self.store.add_lesson("B", "has\n\n---\n\nhr inside")
        self.store.add_lesson("C", "third")
        reloaded = LessonStore(self.tmp)
        self.assertEqual(len(reloaded.get_all_lessons()), 3)
        self.assertEqual(reloaded.get_lesson("B").content, "has\n\n---\n\nhr inside")
        self.assertEqual(reloaded.get_lesson("C").content, "third")


class TestTitleValidation(unittest.TestCase):
    """Title must be single-line (header line must be unambiguous)."""

    def test_title_with_newline_raises_value_error(self):
        with self.assertRaises(ValueError) as ctx:
            Lesson(title="multi\nline", content="x", metadata=LessonMetadata())
        self.assertIn("single-line", str(ctx.exception))

    def test_add_lesson_with_newline_title_raises(self):
        tmp = tempfile.mkdtemp()
        try:
            store = LessonStore(tmp)
            with self.assertRaises(ValueError):
                store.add_lesson("bad\ntitle", "x")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_single_line_title_still_accepted(self):
        lesson = Lesson(title="fine title", content="x", metadata=LessonMetadata())
        self.assertEqual(lesson.title, "fine title")


if __name__ == "__main__":
    unittest.main()
