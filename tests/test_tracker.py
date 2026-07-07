"""Tests for Phase 3 — Tracking System (ApplicationLog + LessonTracker).

unittest API, tempfile isolation, setUp/tearDown. Stdlib-only.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from leafs.core import LessonStore
from leafs.metadata import LessonMetadata, Status
from leafs.tracker import ApplicationLog, LessonTracker


class TestApplicationLog(unittest.TestCase):
    """ApplicationLog: JSONL write + read behavior."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.log_path = Path(self._tmp.name) / "logs"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_init_creates_log_directory(self) -> None:
        # directory does not pre-exist
        self.assertFalse(self.log_path.exists())
        ApplicationLog(str(self.log_path))
        self.assertTrue(self.log_path.is_dir())

    def test_init_does_not_require_log_file_to_exist(self) -> None:
        # log file is created on first write, not on init
        al = ApplicationLog(str(self.log_path))
        self.assertFalse((self.log_path / "applications.jsonl").exists())
        al.log_application("L1", True, 5, "ctx")
        self.assertTrue((self.log_path / "applications.jsonl").exists())

    def test_log_application_writes_jsonl_with_required_keys(self) -> None:
        al = ApplicationLog(str(self.log_path))
        al.log_application("My Lesson", True, 15, "fixing a bug")
        raw = (self.log_path / "applications.jsonl").read_text().strip()
        entry = json.loads(raw)
        self.assertEqual(set(entry.keys()),
                         {"timestamp", "lesson_title", "success",
                          "time_saved_minutes", "context"})
        self.assertEqual(entry["lesson_title"], "My Lesson")
        self.assertIs(entry["success"], True)
        self.assertEqual(entry["time_saved_minutes"], 15)
        self.assertEqual(entry["context"], "fixing a bug")
        self.assertIsInstance(entry["timestamp"], str)

    def test_log_application_appends_one_json_line_per_call(self) -> None:
        al = ApplicationLog(str(self.log_path))
        al.log_application("A", True, 1, "c1")
        al.log_application("B", False, 0, "c2")
        al.log_application("C", True, 3, "c3")
        lines = (self.log_path / "applications.jsonl").read_text().splitlines()
        self.assertEqual(len(lines), 3)
        for ln in lines:
            self.assertIsInstance(json.loads(ln), dict)

    def test_log_application_rejects_negative_time_saved(self) -> None:
        al = ApplicationLog(str(self.log_path))
        with self.assertRaises(ValueError):
            al.log_application("L", True, -1, "ctx")

    def test_get_recent_applications_returns_entries(self) -> None:
        al = ApplicationLog(str(self.log_path))
        for i in range(5):
            al.log_application(f"L{i}", i % 2 == 0, i, f"c{i}")
        recent = al.get_recent_applications()
        self.assertEqual(len(recent), 5)
        # most-recent-first ordering
        self.assertEqual(recent[0]["lesson_title"], "L4")
        self.assertEqual(recent[-1]["lesson_title"], "L0")

    def test_get_recent_applications_limit_respected(self) -> None:
        al = ApplicationLog(str(self.log_path))
        for i in range(10):
            al.log_application(f"L{i}", True, 1, "c")
        recent = al.get_recent_applications(limit=3)
        self.assertEqual(len(recent), 3)
        self.assertEqual(recent[0]["lesson_title"], "L9")

    def test_get_recent_applications_missing_file_returns_empty(self) -> None:
        al = ApplicationLog(str(self.log_path))
        # no write performed yet
        self.assertEqual(al.get_recent_applications(), [])

    def test_get_recent_applications_skips_malformed_lines(self) -> None:
        al = ApplicationLog(str(self.log_path))
        al.log_application("Good1", True, 1, "c1")
        # corrupt the file with a malformed line
        with open(self.log_path / "applications.jsonl", "a") as fh:
            fh.write("this is not valid json\n")
        al.log_application("Good2", False, 0, "c2")
        recent = al.get_recent_applications()
        titles = [e["lesson_title"] for e in recent]
        self.assertIn("Good1", titles)
        self.assertIn("Good2", titles)
        self.assertNotIn("this is not valid json", titles)
        self.assertEqual(len(recent), 2)

    def test_default_limit_is_100(self) -> None:
        al = ApplicationLog(str(self.log_path))
        for i in range(150):
            al.log_application(f"L{i}", True, 1, "c")
        recent = al.get_recent_applications()
        self.assertEqual(len(recent), 100)
        # most recent 100 → L50..L149
        self.assertEqual(recent[0]["lesson_title"], "L149")
        self.assertEqual(recent[-1]["lesson_title"], "L50")

    def test_get_recent_applications_limit_zero_returns_empty(self) -> None:
        # limit=0 previously returned ALL entries (entries[-0:] == entries[0:])
        al = ApplicationLog(str(self.log_path))
        for i in range(5):
            al.log_application(f"L{i}", True, 1, "c")
        self.assertEqual(al.get_recent_applications(limit=0), [])
        # negatives also return []
        self.assertEqual(al.get_recent_applications(limit=-3), [])

    def test_default_max_bytes_is_10mb(self) -> None:
        al = ApplicationLog(str(self.log_path))
        self.assertEqual(al.max_bytes, 10 * 1024 * 1024)

    def test_max_bytes_caps_file_size_and_keeps_most_recent(self) -> None:
        # tiny cap: after many appends the file must stay under max_bytes and
        # the most recent entry must always be present.
        al = ApplicationLog(str(self.log_path), max_bytes=400)
        for i in range(40):
            al.log_application(f"L{i}", True, 1, "ctx")
        size = (self.log_path / "applications.jsonl").stat().st_size
        self.assertLessEqual(size, 400)
        recent = al.get_recent_applications()
        # most recent entry always survives the prune
        self.assertGreater(len(recent), 0)
        self.assertEqual(recent[0]["lesson_title"], "L39")

    def test_unicode_round_trip_through_jsonl(self) -> None:
        al = ApplicationLog(str(self.log_path))
        title = "レッスン"
        context = "café — ✓"
        al.log_application(title, True, 5, context)
        recent = al.get_recent_applications()
        self.assertEqual(len(recent), 1)
        self.assertEqual(recent[0]["lesson_title"], title)
        self.assertEqual(recent[0]["context"], context)

    def test_get_recent_applications_ordering_most_recent_first(self) -> None:
        al = ApplicationLog(str(self.log_path))
        for i in range(4):
            al.log_application(f"L{i}", True, 1, "c")
        recent = al.get_recent_applications()
        titles = [e["lesson_title"] for e in recent]
        self.assertEqual(titles, ["L3", "L2", "L1", "L0"])


class TestLessonTracker(unittest.TestCase):
    """LessonTracker: apply_lesson + get_lesson_statistics."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store_path = Path(self._tmp.name) / "store"
        self.log_path = Path(self._tmp.name) / "logs"
        self.store = LessonStore(str(self.store_path))
        self.store.add_lesson("Alpha", "content alpha")
        self.tracker = LessonTracker(self.store, str(self.log_path))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_apply_nonexistent_lesson_returns_false_no_log(self) -> None:
        result = self.tracker.apply_lesson("Ghost", True, 5, "ctx")
        self.assertFalse(result)
        # no log entry written for missing lesson
        log_file = self.log_path / "applications.jsonl"
        if log_file.exists():
            self.assertEqual(log_file.read_text(), "")

    def test_apply_success_updates_metadata_and_returns_true(self) -> None:
        result = self.tracker.apply_lesson("Alpha", True, 10, "ctx")
        self.assertTrue(result)
        lesson = self.store.get_lesson("Alpha")
        self.assertEqual(lesson.metadata.applied_count, 1)
        self.assertEqual(lesson.metadata.success_count, 1)
        self.assertEqual(lesson.metadata.time_saved_minutes, 10)
        self.assertEqual(lesson.metadata.success_rate, 100.0)
        self.assertIsNotNone(lesson.metadata.last_applied)

    def test_apply_failure_increments_count_drops_rate(self) -> None:
        # one success first
        self.tracker.apply_lesson("Alpha", True, 5, "ok")
        self.tracker.apply_lesson("Alpha", False, 0, "nope")
        lesson = self.store.get_lesson("Alpha")
        self.assertEqual(lesson.metadata.applied_count, 2)
        self.assertEqual(lesson.metadata.success_count, 1)
        self.assertEqual(lesson.metadata.success_rate, 50.0)
        # failed application adds no time saved
        self.assertEqual(lesson.metadata.time_saved_minutes, 5)

    def test_apply_writes_log_entry(self) -> None:
        self.tracker.apply_lesson("Alpha", True, 7, "doing a thing")
        entries = self.tracker.log.get_recent_applications()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["lesson_title"], "Alpha")
        self.assertIs(entries[0]["success"], True)
        self.assertEqual(entries[0]["time_saved_minutes"], 7)

    def test_apply_negative_time_saved_raises(self) -> None:
        with self.assertRaises(ValueError):
            self.tracker.apply_lesson("Alpha", True, -5, "ctx")

    def test_grace_expired_failure_deprecates_provisional_lesson(self) -> None:
        # set Alpha to PROVISIONAL with a past grace_until
        self.store.update_lesson_metadata(
            "Alpha", status=Status.PROVISIONAL.name, grace_until="2020-01-01"
        )
        self.assertTrue(self.store.get_lesson("Alpha").metadata.is_grace_expired())
        self.tracker.apply_lesson("Alpha", False, 0, "failed again")
        self.assertEqual(self.store.get_lesson("Alpha").metadata.status,
                         Status.DEPRECATED)

    def test_grace_not_expired_failure_keeps_provisional(self) -> None:
        future = "2999-12-31"
        self.store.update_lesson_metadata(
            "Alpha", status=Status.PROVISIONAL.name, grace_until=future
        )
        self.assertFalse(self.store.get_lesson("Alpha").metadata.is_grace_expired())
        self.tracker.apply_lesson("Alpha", False, 0, "failed")
        self.assertEqual(self.store.get_lesson("Alpha").metadata.status,
                         Status.PROVISIONAL)

    def test_non_provisional_failure_does_not_change_status(self) -> None:
        # Alpha defaults to ACTIVE
        self.assertEqual(self.store.get_lesson("Alpha").metadata.status,
                         Status.ACTIVE)
        self.tracker.apply_lesson("Alpha", False, 0, "failed")
        self.assertEqual(self.store.get_lesson("Alpha").metadata.status,
                         Status.ACTIVE)

    def test_provisional_success_does_not_deprecate_even_if_grace_expired(self) -> None:
        self.store.update_lesson_metadata(
            "Alpha", status=Status.PROVISIONAL.name, grace_until="2020-01-01"
        )
        # success should not trigger deprecation (only failure does)
        self.tracker.apply_lesson("Alpha", True, 5, "good")
        self.assertEqual(self.store.get_lesson("Alpha").metadata.status,
                         Status.PROVISIONAL)

    def test_apply_persists_across_store_reload(self) -> None:
        self.tracker.apply_lesson("Alpha", True, 12, "ctx")
        # fresh store pointing at same path sees updated metadata
        reloaded = LessonStore(str(self.store_path))
        lesson = reloaded.get_lesson("Alpha")
        self.assertEqual(lesson.metadata.applied_count, 1)
        self.assertEqual(lesson.metadata.success_count, 1)
        self.assertEqual(lesson.metadata.time_saved_minutes, 12)

    def test_get_lesson_statistics_found(self) -> None:
        self.tracker.apply_lesson("Alpha", True, 10, "ctx")
        self.tracker.apply_lesson("Alpha", False, 0, "ctx")
        stats = self.tracker.get_lesson_statistics("Alpha")
        self.assertIsNotNone(stats)
        for key in ("applied_count", "success_count", "total_attempts",
                    "success_rate", "time_saved_minutes", "status",
                    "confidence"):
            self.assertIn(key, stats)
        self.assertEqual(stats["applied_count"], 2)
        self.assertEqual(stats["success_count"], 1)
        self.assertEqual(stats["total_attempts"], 2)
        self.assertEqual(stats["success_rate"], 50.0)
        self.assertEqual(stats["time_saved_minutes"], 10)

    def test_get_lesson_statistics_not_found_returns_none(self) -> None:
        self.assertIsNone(self.tracker.get_lesson_statistics("Ghost"))

    def test_get_lesson_statistics_is_json_serializable(self) -> None:
        # status/confidence must be .name strings, not raw enum members, so
        # json.dumps(stats) succeeds (consistent with LessonMetadata.to_dict).
        self.tracker.apply_lesson("Alpha", True, 5, "ctx")
        stats = self.tracker.get_lesson_statistics("Alpha")
        serialized = json.dumps(stats)  # must not raise TypeError
        restored = json.loads(serialized)
        self.assertIsInstance(restored["status"], str)
        self.assertIsInstance(restored["confidence"], str)
        # Alpha stays ACTIVE after a success; 1 success → MEDIUM confidence
        self.assertEqual(restored["status"], "ACTIVE")
        self.assertEqual(restored["confidence"], "MEDIUM")

    def test_apply_success_accumulates_time_saved(self) -> None:
        self.tracker.apply_lesson("Alpha", True, 10, "c1")
        self.tracker.apply_lesson("Alpha", True, 5, "c2")
        self.tracker.apply_lesson("Alpha", True, 20, "c3")
        lesson = self.store.get_lesson("Alpha")
        self.assertEqual(lesson.metadata.time_saved_minutes, 35)
        self.assertEqual(lesson.metadata.success_count, 3)
        self.assertEqual(lesson.metadata.applied_count, 3)

    def test_get_lesson_statistics_never_applied_returns_defaults(self) -> None:
        stats = self.tracker.get_lesson_statistics("Alpha")
        self.assertEqual(stats["applied_count"], 0)
        self.assertEqual(stats["success_count"], 0)
        self.assertEqual(stats["total_attempts"], 0)
        self.assertEqual(stats["success_rate"], 100.0)
        self.assertEqual(stats["time_saved_minutes"], 0)

    def test_apply_persist_failure_writes_no_log_entry(self) -> None:
        # LESSONS.md is authoritative; JSONL is secondary audit. When the
        # persist raises, no audit entry may be written (no over-stating).
        store_file = self.store_path / "LESSONS.md"
        before = store_file.read_text() if store_file.exists() else ""
        log_file = self.log_path / "applications.jsonl"
        with patch.object(
            self.store, "update_lesson_metadata",
            side_effect=RuntimeError("persist failed"),
        ):
            with self.assertRaises(RuntimeError):
                self.tracker.apply_lesson("Alpha", True, 5, "ctx")
        # no log entry written (file absent or empty)
        if log_file.exists():
            self.assertEqual(log_file.read_text(), "")
        # authoritative store file unchanged on the failure
        self.assertEqual(store_file.read_text() if store_file.exists() else "", before)


if __name__ == "__main__":
    unittest.main()
