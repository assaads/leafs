"""Tests for leaFS standalone package -- integration surface.

This file is shared across phases 5-8. Each phase adds its own test class
(distinct concern, tempdir-isolated, own setUp/tearDown) so the file extends
cleanly. The current module covers:

  * Phase 5 -- Metrics System  (``TestMetricsCollector``)

Phase 6 (leaFS facade), Phase 7 (config), and Phase 8 (CLI) will append
additional test classes below. Strict TDD: tests written FIRST, driving the
implementation in ``leafs/metrics.py`` (and later ``leafs/integration.py``,
``leafs/utils.py``, ``leafs/cli.py``).
"""

import datetime
import json
import os
import shutil
import tempfile
import unittest
from datetime import date, timedelta

from leafs.core import LessonStore
from leafs.metadata import Status


def _days_ago(n: int) -> str:
    """Return a YYYY-MM-DD string for ``n`` days before today."""
    return (date.today() - timedelta(days=n)).isoformat()


# ---------------------------------------------------------------------------
# Phase 5 -- Metrics System
# ---------------------------------------------------------------------------


class _MetricsTestBase(unittest.TestCase):
    """Shared harness: tempdir-backed LessonStore per test."""

    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-metrics-test-")
        self.store = LessonStore(self.tmpdir)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)


class TestMetricsCollector(_MetricsTestBase):
    """MetricsCollector: collect_metrics + JSON + Prometheus exporters."""

    # ---- lazy import so collection errors point at the test, not import ----
    def _collector(self):
        from leafs.metrics import MetricsCollector

        return MetricsCollector(self.store)

    # =====================================================================
    # collect_metrics -- shape + empty store
    # =====================================================================
    def test_empty_store_returns_all_zero_metrics(self):
        metrics = self._collector().collect_metrics()
        self.assertEqual(metrics["total_lessons"], 0)
        self.assertEqual(metrics["active_lessons"], 0)
        self.assertEqual(metrics["stale_lessons"], 0)
        self.assertEqual(metrics["deprecated_lessons"], 0)
        self.assertEqual(metrics["total_applications"], 0)
        self.assertEqual(metrics["total_time_saved_minutes"], 0)
        self.assertEqual(metrics["average_success_rate"], 0.0)
        self.assertEqual(metrics["lessons_created_last_7_days"], 0)

    def test_collect_metrics_returns_exactly_nine_keys(self):
        metrics = self._collector().collect_metrics()
        expected = {
            "total_lessons",
            "active_lessons",
            "stale_lessons",
            "deprecated_lessons",
            "total_applications",
            "total_time_saved_minutes",
            "average_success_rate",
            "lessons_created_last_7_days",
            "last_updated",
        }
        self.assertEqual(set(metrics.keys()), expected)

    def test_last_updated_is_iso8601_string(self):
        last_updated = self._collector().collect_metrics()["last_updated"]
        self.assertIsInstance(last_updated, str)
        # Must round-trip through datetime.fromisoformat (ISO 8601).
        parsed = datetime.datetime.fromisoformat(last_updated)
        self.assertIsInstance(parsed, datetime.datetime)

    # =====================================================================
    # collect_metrics -- status breakdown
    # =====================================================================
    def test_status_breakdown_counts_active_stale_deprecated(self):
        self.store.add_lesson("a1", "body", status="ACTIVE")
        self.store.add_lesson("a2", "body", status="ACTIVE")
        self.store.add_lesson("s1", "body", status="STALE")
        self.store.add_lesson("d1", "body", status="DEPRECATED")
        self.store.add_lesson("p1", "body", status="PROVISIONAL")

        metrics = self._collector().collect_metrics()
        self.assertEqual(metrics["total_lessons"], 5)
        self.assertEqual(metrics["active_lessons"], 2)
        self.assertEqual(metrics["stale_lessons"], 1)
        self.assertEqual(metrics["deprecated_lessons"], 1)

    def test_stale_status_and_applied_count_are_independent_axes(self):
        # A STALE lesson with applied_count>0 counts in BOTH stale_lessons
        # (status axis) AND total_applications (usage axis) — the two axes
        # are independent; STALE does not suppress usage aggregation.
        self.store.add_lesson(
            "stale-applied", "body", status="STALE",
            applied_count=5, success_count=2, time_saved_minutes=10,
        )
        metrics = self._collector().collect_metrics()
        self.assertEqual(metrics["stale_lessons"], 1)
        self.assertEqual(metrics["total_applications"], 5)
        self.assertEqual(metrics["total_time_saved_minutes"], 10)

    # =====================================================================
    # collect_metrics -- numeric aggregation
    # =====================================================================
    def test_total_applications_is_sum_of_applied_count(self):
        self.store.add_lesson("a", "body", applied_count=3, success_count=2)
        self.store.add_lesson("b", "body", applied_count=0)
        self.store.add_lesson("c", "body", applied_count=5, success_count=1)
        metrics = self._collector().collect_metrics()
        self.assertEqual(metrics["total_applications"], 8)

    def test_total_time_saved_is_sum(self):
        self.store.add_lesson(
            "a", "body", time_saved_minutes=15, applied_count=1, success_count=1
        )
        self.store.add_lesson("b", "body", time_saved_minutes=45)
        metrics = self._collector().collect_metrics()
        self.assertEqual(metrics["total_time_saved_minutes"], 60)

    def test_average_success_rate_is_mean(self):
        self.store.add_lesson("a", "body", success_rate=80.0)
        self.store.add_lesson("b", "body", success_rate=60.0)
        self.store.add_lesson("c", "body", success_rate=100.0)
        metrics = self._collector().collect_metrics()
        self.assertAlmostEqual(metrics["average_success_rate"], 80.0)

    def test_average_success_rate_single_lesson(self):
        self.store.add_lesson("only", "body", success_rate=50.0)
        metrics = self._collector().collect_metrics()
        self.assertAlmostEqual(metrics["average_success_rate"], 50.0)

    # =====================================================================
    # collect_metrics -- created_at recency window
    # =====================================================================
    def test_lessons_created_last_7_days_counts_only_recent(self):
        self.store.add_lesson("today", "body", created_at=_days_ago(0))
        self.store.add_lesson("three", "body", created_at=_days_ago(3))
        self.store.add_lesson("ten", "body", created_at=_days_ago(10))
        metrics = self._collector().collect_metrics()
        self.assertEqual(metrics["lessons_created_last_7_days"], 2)

    def test_lessons_created_last_7_days_ignores_unparseable_created_at(self):
        self.store.add_lesson("today", "body", created_at=_days_ago(0))
        # None created_at: add_lesson routes through from_dict; passing None
        # is auto-filled to today by __post_init__, so to truly test the
        # unparseable branch we inject garbage directly via metadata.
        from leafs.core import Lesson
        from leafs.metadata import LessonMetadata

        bad = Lesson("bad", "body", LessonMetadata(created_at="not-a-date"))
        self.store._lessons["bad"] = bad
        metrics = self._collector().collect_metrics()
        # today counts; garbage does not.
        self.assertEqual(metrics["lessons_created_last_7_days"], 1)

    def test_lessons_created_last_7_days_boundary_seven_days_ago_counts(self):
        # Exactly 7 days ago is the inclusive boundary (within last 7 days).
        self.store.add_lesson("boundary", "body", created_at=_days_ago(7))
        metrics = self._collector().collect_metrics()
        self.assertEqual(metrics["lessons_created_last_7_days"], 1)

    # =====================================================================
    # export_json
    # =====================================================================
    def test_export_json_writes_parseable_json_with_all_keys(self):
        self.store.add_lesson(
            "a",
            "body",
            status="ACTIVE",
            applied_count=2,
            success_count=1,
            time_saved_minutes=30,
            success_rate=70.0,
            created_at=_days_ago(1),
        )
        out = os.path.join(self.tmpdir, "out", "metrics.json")
        returned = self._collector().export_json(out)
        self.assertEqual(returned, out)
        self.assertTrue(os.path.isfile(out))

        with open(out) as fh:
            data = json.load(fh)
        self.assertEqual(set(data.keys()), {
            "total_lessons",
            "active_lessons",
            "stale_lessons",
            "deprecated_lessons",
            "total_applications",
            "total_time_saved_minutes",
            "average_success_rate",
            "lessons_created_last_7_days",
            "last_updated",
        })
        self.assertEqual(data["total_lessons"], 1)
        self.assertEqual(data["active_lessons"], 1)
        self.assertEqual(data["total_applications"], 2)

    def test_export_json_creates_missing_parent_directories(self):
        out = os.path.join(self.tmpdir, "deep", "nested", "dir", "m.json")
        returned = self._collector().export_json(out)
        self.assertEqual(returned, out)
        self.assertTrue(os.path.isfile(out))

    def test_export_json_works_for_empty_store(self):
        out = os.path.join(self.tmpdir, "empty.json")
        self._collector().export_json(out)
        with open(out) as fh:
            data = json.load(fh)
        self.assertEqual(data["total_lessons"], 0)
        self.assertEqual(data["average_success_rate"], 0.0)

    def test_export_json_raises_oserror_with_path_context_on_write_failure(self):
        # Spec line 578: File I/O errors re-raised with context (output_path).
        from unittest.mock import patch
        out = os.path.join(self.tmpdir, "out", "metrics.json")
        with patch("pathlib.Path.write_text", side_effect=OSError("disk full")):
            with self.assertRaises(OSError) as ctx:
                self._collector().export_json(out)
        self.assertIn(out, str(ctx.exception))

    # =====================================================================
    # export_prometheus
    # =====================================================================
    _PROM_METRICS = [
        ("leafs_total_lessons", "Total number of lessons in the store"),
        ("leafs_active_lessons", "Number of active lessons"),
        ("leafs_stale_lessons", "Number of stale lessons"),
        ("leafs_total_applications", "Total lesson applications recorded"),
        ("leafs_time_saved_minutes", "Total time saved in minutes"),
        ("leafs_avg_success_rate", "Average success rate across lessons"),
        ("leafs_last_updated", "Last metrics update (unix timestamp)"),
    ]

    def test_export_prometheus_emits_help_type_and_value_lines(self):
        self.store.add_lesson(
            "a", "body", status="ACTIVE", applied_count=4, success_count=3,
            time_saved_minutes=20, success_rate=90.0, created_at=_days_ago(2),
        )
        out = os.path.join(self.tmpdir, "prom", "leafs.prom")
        returned = self._collector().export_prometheus(out)
        self.assertEqual(returned, out)
        self.assertTrue(os.path.isfile(out))

        text = open(out).read()
        lines = text.split("\n")

        for name, desc in self._PROM_METRICS:
            self.assertIn(f"# HELP {name} {desc}", text, f"missing HELP for {name}")
            self.assertIn(f"# TYPE {name} gauge", text, f"missing TYPE for {name}")
            # The bare metric line: ``name <value>``
            value_lines = [ln for ln in lines if ln.startswith(name + " ")]
            self.assertEqual(len(value_lines), 1, f"missing value line for {name}")

    def test_export_prometheus_help_before_type_before_value(self):
        out = os.path.join(self.tmpdir, "leafs.prom")
        self._collector().export_prometheus(out)
        text = open(out).read()
        for name, _ in self._PROM_METRICS:
            help_idx = text.index(f"# HELP {name}")
            type_idx = text.index(f"# TYPE {name}")
            value_idx = text.index(f"\n{name} ")
            self.assertLess(help_idx, type_idx, f"HELP after TYPE for {name}")
            self.assertLess(type_idx, value_idx, f"TYPE after value for {name}")

    def test_export_prometheus_all_seven_metrics_all_gauge(self):
        out = os.path.join(self.tmpdir, "leafs.prom")
        self._collector().export_prometheus(out)
        lines = open(out).read().split("\n")
        type_lines = [ln for ln in lines if ln.startswith("# TYPE ")]
        # Exactly 7 metric families, every one of them TYPE gauge.
        self.assertEqual(len(type_lines), 7)
        for ln in type_lines:
            self.assertTrue(
                ln.endswith(" gauge"),
                f"non-gauge TYPE line: {ln!r}",
            )
        # No counter/summary/histogram/untyped leaked in.
        for forbidden in ("counter", "summary", "histogram", "untyped"):
            self.assertNotIn(f" {forbidden}", " ".join(type_lines))

    def test_export_prometheus_last_updated_is_unix_timestamp_integer(self):
        out = os.path.join(self.tmpdir, "leafs.prom")
        self._collector().export_prometheus(out)
        lines = open(out).read().split("\n")
        value_line = next(ln for ln in lines if ln.startswith("leafs_last_updated "))
        _, raw_value = value_line.split(" ", 1)
        # Must parse as int (unix seconds) and be plausively "now".
        ts = int(raw_value.strip())
        now_ts = int(datetime.datetime.now().timestamp())
        # Within a 5-second slack of the current time.
        self.assertLessEqual(abs(now_ts - ts), 5)

    def test_export_prometheus_value_line_carries_real_metric_value(self):
        self.store.add_lesson("a", "body", status="ACTIVE")
        self.store.add_lesson("b", "body", status="STALE")
        out = os.path.join(self.tmpdir, "leafs.prom")
        self._collector().export_prometheus(out)
        text = open(out).read()
        lines = text.split("\n")
        active_line = next(ln for ln in lines if ln.startswith("leafs_active_lessons "))
        self.assertEqual(active_line.split()[1], "1")
        stale_line = next(ln for ln in lines if ln.startswith("leafs_stale_lessons "))
        self.assertEqual(stale_line.split()[1], "1")

    def test_export_prometheus_creates_missing_parent_directories(self):
        out = os.path.join(self.tmpdir, "x", "y", "z", "leafs.prom")
        returned = self._collector().export_prometheus(out)
        self.assertEqual(returned, out)
        self.assertTrue(os.path.isfile(out))

    def test_export_prometheus_value_lines_numeric(self):
        # Every metric value (other than last_updated which is int) must be a
        # bare number with no labels/braces.
        out = os.path.join(self.tmpdir, "leafs.prom")
        self._collector().export_prometheus(out)
        lines = open(out).read().split("\n")
        value_lines = [
            ln for ln in lines
            if ln and not ln.startswith("#") and ln.startswith("leafs_")
        ]
        self.assertEqual(len(value_lines), 7)
        for ln in value_lines:
            parts = ln.split()
            self.assertEqual(len(parts), 2, f"value line not 'name value': {ln!r}")
            # value parses as a number (int or float).
            try:
                float(parts[1])
            except ValueError:
                self.fail(f"value {parts[1]!r} on line {ln!r} is not numeric")

    def test_export_prometheus_raises_oserror_with_path_context_on_write_failure(self):
        # Spec line 578: File I/O errors re-raised with context (output_path).
        from unittest.mock import patch
        out = os.path.join(self.tmpdir, "out", "leafs.prom")
        with patch("pathlib.Path.write_text", side_effect=OSError("disk full")):
            with self.assertRaises(OSError) as ctx:
                self._collector().export_prometheus(out)
        self.assertIn(out, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
