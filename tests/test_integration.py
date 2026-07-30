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

    def test_collect_metrics_returns_canonical_keys_plus_alias(self):
        metrics = self._collector().collect_metrics()
        expected = {
            "total_lessons",
            "active_lessons",
            "status_stale_lessons",  # canonical (deferred-work #1)
            "stale_lessons",  # deprecated alias, same value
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
            "status_stale_lessons",  # canonical (deferred-work #1)
            "stale_lessons",  # deprecated alias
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
        ("leafs_status_stale_lessons", "Number of lessons whose status is STALE"),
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
        stale_line = next(ln for ln in lines if ln.startswith("leafs_status_stale_lessons "))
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


# ---------------------------------------------------------------------------
# Phase 6 -- Integration Layer (leaFS facade)
# ---------------------------------------------------------------------------


class TestLeaFSFacade(unittest.TestCase):
    """leaFS facade: learn/apply/search/get/review/metrics/export + env vars.

    Tempdir-isolated so the default ``./leafs-data`` / ``./leafs-logs`` are
    never polluted. Lazy ``from leafs.integration import leaFS`` inside the
    helper so collection errors point at the facade, not module import.
    """

    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-facade-test-")
        self.store_path = os.path.join(self.tmpdir, "store")
        self.log_path = os.path.join(self.tmpdir, "logs")
        os.makedirs(self.store_path, exist_ok=True)
        os.makedirs(self.log_path, exist_ok=True)
        # Snapshot any env overrides so we can restore them (defensive).
        self._saved_env = {
            k: os.environ.get(k) for k in ("LEAFS_STORE_PATH", "LEAFS_LOG_PATH")
        }
        os.environ.pop("LEAFS_STORE_PATH", None)
        os.environ.pop("LEAFS_LOG_PATH", None)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _facade(self, store_path=None, log_path=None):
        from leafs.integration import leaFS

        return leaFS(
            store_path if store_path is not None else self.store_path,
            log_path if log_path is not None else self.log_path,
        )

    # =====================================================================
    # import gate -- SUCCESS CRITERION #2 (public API re-export)
    # =====================================================================
    def test_from_leafs_import_leaFS_works(self):
        from leafs import leaFS

        self.assertTrue(callable(leaFS))

    def test_public_re_exports_are_importable_from_leafs(self):
        # The package __init__.py re-exports a public surface beyond leaFS;
        # a broken re-export would otherwise ship silently.
        from leafs import (
            Confidence,
            Lesson,
            LessonMetadata,
            LessonStore,
            LessonType,
            Status,
            __version__,
        )

        for name in (
            Lesson,
            LessonStore,
            LessonMetadata,
            Confidence,
            Status,
            LessonType,
        ):
            self.assertIsNotNone(name)
        self.assertEqual(__version__, "0.1.0")

    # =====================================================================
    # full workflow -- mirrors spec acceptance tests
    # =====================================================================
    def test_learn_returns_lesson_with_title(self):
        fs = self._facade()
        lesson = fs.learn("Test", "Content")
        self.assertEqual(lesson.title, "Test")

    def test_search_finds_learned_lesson(self):
        fs = self._facade()
        fs.learn("Test", "Content")
        results = fs.search("Test")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].title, "Test")

    def test_apply_returns_true_on_success(self):
        fs = self._facade()
        fs.learn("Test", "Content")
        ok = fs.apply("Test", success=True, time_saved=5)
        self.assertTrue(ok)

    def test_review_default_path_creates_file_on_disk(self):
        fs = self._facade()
        fs.learn("Test", "Content")
        path = fs.review()
        self.assertTrue(os.path.isfile(path))

    def test_get_metrics_after_learn_and_apply(self):
        fs = self._facade()
        fs.learn("Test", "Content")
        fs.apply("Test", success=True, time_saved=5)
        m = fs.get_metrics()
        self.assertEqual(m["total_lessons"], 1)
        self.assertEqual(m["total_applications"], 1)

    # =====================================================================
    # persistence across instances (same store path)
    # =====================================================================
    def test_persistence_new_instance_sees_lessons(self):
        fs = self._facade()
        fs.learn("Test", "Content")
        fs2 = self._facade()  # same store/log paths
        self.assertEqual(len(fs2.get_all_lessons()), 1)

    # =====================================================================
    # metadata after apply
    # =====================================================================
    def test_metadata_applied_count_and_success_rate_after_apply(self):
        fs = self._facade()
        fs.learn("Test", "Content")
        fs.apply("Test", success=True, time_saved=5)
        lesson = fs.get_lesson("Test")
        self.assertIsNotNone(lesson)
        self.assertEqual(lesson.metadata.applied_count, 1)
        self.assertEqual(lesson.metadata.success_rate, 100.0)

    # =====================================================================
    # env var override -- LEAFS_STORE_PATH / LEAFS_LOG_PATH
    # =====================================================================
    def test_env_vars_override_default_paths(self):
        env_store = os.path.join(self.tmpdir, "env-store")
        env_log = os.path.join(self.tmpdir, "env-logs")
        from leafs.integration import leaFS

        os.environ["LEAFS_STORE_PATH"] = env_store
        os.environ["LEAFS_LOG_PATH"] = env_log
        fs = leaFS()  # no args -> resolves env paths
        fs.learn("EnvTest", "Content")

        # persisted to the env store path, not the default ./leafs-data
        self.assertTrue(os.path.isdir(env_store))
        # a fresh instance reading the same env store sees the lesson
        fs2 = leaFS()
        titles = [lesson.title for lesson in fs2.get_all_lessons()]
        self.assertIn("EnvTest", titles)

    def test_arg_paths_beat_env_vars(self):
        # Precedence: explicit store_path/log_path args win over
        # LEAFS_STORE_PATH / LEAFS_LOG_PATH (arg > env > default). The
        # implementation uses ``store_path or os.environ.get(...) or default``.
        from pathlib import Path
        from leafs.integration import leaFS

        env_store = os.path.join(self.tmpdir, "env-store")
        env_log = os.path.join(self.tmpdir, "env-logs")
        arg_store = os.path.join(self.tmpdir, "arg-store")
        arg_log = os.path.join(self.tmpdir, "arg-logs")

        os.environ["LEAFS_STORE_PATH"] = env_store
        os.environ["LEAFS_LOG_PATH"] = env_log

        fs = leaFS(arg_store, arg_log)  # args win over env
        fs.learn("ArgWins", "content")

        # persisted under arg_store, NOT under env_store
        self.assertTrue((Path(arg_store) / "LESSONS.md").exists())
        self.assertFalse((Path(env_store) / "LESSONS.md").exists())

        # fresh facade over the arg paths sees the lesson
        fs2 = leaFS(arg_store, arg_log)
        lesson = fs2.get_lesson("ArgWins")
        self.assertIsNotNone(lesson)
        self.assertEqual(lesson.title, "ArgWins")

    # =====================================================================
    # export_metrics -- json / prometheus / unknown
    # =====================================================================
    def test_export_metrics_json_writes_file_and_returns_path(self):
        fs = self._facade()
        fs.learn("Test", "Content")
        path = fs.export_metrics("json")
        self.assertTrue(os.path.isfile(path))
        self.assertTrue(path.endswith(".json"))

    def test_export_metrics_prometheus_writes_file_and_returns_path(self):
        fs = self._facade()
        fs.learn("Test", "Content")
        path = fs.export_metrics("prometheus")
        self.assertTrue(os.path.isfile(path))
        self.assertTrue(path.endswith(".prom"))

    def test_export_metrics_unknown_format_raises_valueerror(self):
        fs = self._facade()
        with self.assertRaises(ValueError):
            fs.export_metrics("xml")

    # =====================================================================
    # apply non-existent lesson -- False, no crash
    # =====================================================================
    def test_apply_nonexistent_lesson_returns_false(self):
        fs = self._facade()
        ok = fs.apply("DoesNotExist", success=True)
        self.assertFalse(ok)

    # =====================================================================
    # review() default path naming -- review-reports/review-YYYYMMDD.md
    # =====================================================================
    def test_review_default_path_uses_review_reports_dir_and_date(self):
        fs = self._facade()
        fs.learn("Test", "Content")
        path = fs.review()
        expected_dir = os.path.join(self.store_path, "review-reports")
        today = datetime.date.today().strftime("%Y%m%d")
        expected_name = f"review-{today}.md"
        self.assertTrue(
            os.path.normpath(path).startswith(os.path.normpath(expected_dir)),
            f"path {path!r} not under {expected_dir!r}",
        )
        self.assertIn(expected_name, path)


# ---------------------------------------------------------------------------
# Phase 7 -- Configuration System
# ---------------------------------------------------------------------------

class TestConfig(unittest.TestCase):
    """Phase 7 -- hand-rolled YAML reader + load_config + sanitize_path.

    tempfile-isolated; each test snapshots/restores cwd, HOME, and LEAFS_*
    env vars so config resolution is deterministic.
    """

    def setUp(self) -> None:
        self._cwd = os.getcwd()
        self._home = os.environ.get("HOME")
        self._saved_env = {}
        for k in ("LEAFS_STORE_PATH", "LEAFS_LOG_PATH", "LEAFS_CONFIG_PATH"):
            self._saved_env[k] = os.environ.pop(k, None)
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-config-test-")
        os.environ["HOME"] = self.tmpdir  # isolate ~/.leafs
        os.chdir(self.tmpdir)             # isolate cwd-relative config/

    def tearDown(self) -> None:
        os.chdir(self._cwd)
        if self._home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = self._home
        for k, v in self._saved_env.items():
            if v is not None:
                os.environ[k] = v
            else:
                os.environ.pop(k, None)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    # =====================================================================
    # parse_yaml -- full schema round-trip
    # =====================================================================
    def test_parse_yaml_round_trips_full_schema(self):
        from leafs.utils import parse_yaml

        example_path = os.path.normpath(
            os.path.join(
                os.path.dirname(os.path.abspath(__file__)),
                "..",
                "config",
                "example_config.yaml",
            )
        )
        with open(example_path, "r", encoding="utf-8") as f:
            text = f.read()
        cfg = parse_yaml(text)
        # top-level scalars
        self.assertEqual(cfg.get("store_path"), "./leafs-data")
        self.assertEqual(cfg.get("log_path"), "./leafs-logs")
        # nested review table
        self.assertIn("review", cfg)
        self.assertEqual(cfg["review"]["stale_threshold_days"], 30)
        self.assertEqual(cfg["review"]["duplicate_similarity_threshold"], 0.7)
        self.assertEqual(cfg["review"]["pattern_min_occurrences"], 3)
        # nested metrics table + list value
        self.assertIn("metrics", cfg)
        self.assertEqual(cfg["metrics"]["export_formats"], ["json", "prometheus"])
        self.assertEqual(
            cfg["metrics"]["prometheus_path"], "./leafs-data/metrics/leafs.prom"
        )
        self.assertEqual(cfg["metrics"]["json_path"], "./leafs-data/metrics/leafs.json")
        # nested integration table -- bool + null
        self.assertIn("integration", cfg)
        self.assertIs(cfg["integration"]["auto_commit"], False)
        self.assertIsNone(cfg["integration"]["git_repo"])
        # nested cli table
        self.assertIn("cli", cfg)
        self.assertEqual(cfg["cli"]["default_lesson_type"], "KNOWLEDGE")
        self.assertEqual(cfg["cli"]["default_confidence"], "MEDIUM")
        self.assertEqual(cfg["cli"]["max_search_results"], 20)

    # =====================================================================
    # parse_yaml -- scalar coercion
    # =====================================================================
    def test_parse_yaml_scalar_coercion(self):
        from leafs.utils import parse_yaml

        text = (
            "null_val: null\n"
            "tilde_val: ~\n"
            "empty_val:\n"
            "true_val: true\n"
            "false_val: false\n"
            "int_val: 30\n"
            "float_val: 0.7\n"
            'dq_val: "double"\n'
            "sq_val: 'single'\n"
            "str_val: hello\n"
            "# full line comment\n"
            "inline: value  # inline comment\n"
        )
        cfg = parse_yaml(text)
        self.assertIsNone(cfg["null_val"])
        self.assertIsNone(cfg["tilde_val"])
        self.assertIsNone(cfg["empty_val"])
        self.assertIs(cfg["true_val"], True)
        self.assertIs(cfg["false_val"], False)
        self.assertEqual(cfg["int_val"], 30)
        self.assertIsInstance(cfg["int_val"], int)
        self.assertEqual(cfg["float_val"], 0.7)
        self.assertIsInstance(cfg["float_val"], float)
        self.assertEqual(cfg["dq_val"], "double")
        self.assertEqual(cfg["sq_val"], "single")
        self.assertEqual(cfg["str_val"], "hello")
        self.assertEqual(cfg["inline"], "value")

    # =====================================================================
    # parse_yaml -- malformed input never raises, returns {}
    # =====================================================================
    def test_parse_yaml_malformed_returns_empty_dict(self):
        from leafs.utils import parse_yaml

        garbage_inputs = [
            "this is garbage",
            "random text\nno colons here\n  floating indent",
            "  dangling list item\n- not under any key",
            "\x00\x01binary\xff junk",
            "key without value or colon",
        ]
        for garbage in garbage_inputs:
            with self.subTest(garbage=garbage):
                result = parse_yaml(garbage)
                self.assertEqual(
                    result, {}, f"expected {{}} for {garbage!r}, got {result!r}"
                )

    # =====================================================================
    # load_config -- explicit path
    # =====================================================================
    def test_load_config_explicit_path(self):
        from leafs.utils import load_config

        cfg_file = os.path.join(self.tmpdir, "my.yaml")
        with open(cfg_file, "w", encoding="utf-8") as f:
            f.write("store_path: ./custom\nlog_path: ./custom-logs\n")
        cfg = load_config(cfg_file)
        self.assertEqual(cfg["store_path"], "./custom")
        self.assertEqual(cfg["log_path"], "./custom-logs")

    # =====================================================================
    # load_config -- LEAFS_CONFIG_PATH env var
    # =====================================================================
    def test_load_config_env_var_path(self):
        from leafs.utils import load_config

        cfg_file = os.path.join(self.tmpdir, "env.yaml")
        with open(cfg_file, "w", encoding="utf-8") as f:
            f.write("store_path: ./from-env-file\n")
        os.environ["LEAFS_CONFIG_PATH"] = cfg_file
        cfg = load_config()
        self.assertEqual(cfg["store_path"], "./from-env-file")

    # =====================================================================
    # load_config -- cwd config/leafs_config.yaml repo default
    # =====================================================================
    def test_load_config_cwd_repo_default(self):
        from leafs.utils import load_config

        cfg_dir = os.path.join(self.tmpdir, "config")
        os.makedirs(cfg_dir)
        cfg_file = os.path.join(cfg_dir, "leafs_config.yaml")
        with open(cfg_file, "w", encoding="utf-8") as f:
            f.write("store_path: ./from-repo-default\n")
        cfg = load_config()
        self.assertEqual(cfg["store_path"], "./from-repo-default")

    # =====================================================================
    # load_config -- no file anywhere -> DEFAULT_CONFIG
    # =====================================================================
    def test_load_config_no_file_returns_default(self):
        from leafs.utils import DEFAULT_CONFIG, load_config

        cfg = load_config()
        self.assertEqual(cfg, DEFAULT_CONFIG)
        # ensure it's a copy, not the shared module dict
        cfg["store_path"] = "./mutated"
        from leafs.utils import DEFAULT_CONFIG as DEFAULT_AGAIN

        self.assertEqual(DEFAULT_AGAIN["store_path"], "./leafs-data")

    # =====================================================================
    # load_config -- malformed file -> DEFAULT_CONFIG (graceful)
    # =====================================================================
    def test_load_config_malformed_file_returns_default(self):
        from leafs.utils import DEFAULT_CONFIG, load_config

        cfg_file = os.path.join(self.tmpdir, "bad.yaml")
        with open(cfg_file, "w", encoding="utf-8") as f:
            f.write("this is total garbage\nno colons at all\n  floating text")
        cfg = load_config(cfg_file)
        self.assertEqual(cfg, DEFAULT_CONFIG)

    # =====================================================================
    # load_config -- non-UTF-8 file -> DEFAULT_CONFIG (graceful)
    # =====================================================================
    def test_load_config_non_utf8_file_returns_default(self):
        from leafs.utils import DEFAULT_CONFIG, load_config

        cfg_file = os.path.join(self.tmpdir, "binary.yaml")
        with open(cfg_file, "wb") as f:
            f.write(b"\xff\xfe garbage not yaml")
        cfg = load_config(cfg_file)
        self.assertEqual(cfg, DEFAULT_CONFIG)

    # =====================================================================
    # load_config -- home ~/.leafs/config.yaml beats repo config/leafs_config.yaml
    # =====================================================================
    def test_load_config_home_beats_repo_precedence(self):
        from leafs.utils import load_config

        # HOME is tmpdir -> ~/.leafs/config.yaml == {tmpdir}/.leafs/config.yaml
        home_dir = os.path.join(self.tmpdir, ".leafs")
        os.makedirs(home_dir)
        with open(
            os.path.join(home_dir, "config.yaml"), "w", encoding="utf-8"
        ) as f:
            f.write("store_path: ./from-home\n")
        # repo-level cwd default
        cfg_dir = os.path.join(self.tmpdir, "config")
        os.makedirs(cfg_dir)
        with open(
            os.path.join(cfg_dir, "leafs_config.yaml"), "w", encoding="utf-8"
        ) as f:
            f.write("store_path: ./from-repo\n")
        cfg = load_config()
        self.assertEqual(cfg["store_path"], "./from-home")

    # =====================================================================
    # load_config -- LEAFS_STORE_PATH / LEAFS_LOG_PATH env overrides
    # =====================================================================
    def test_load_config_env_overrides_on_top_of_file(self):
        from leafs.utils import load_config

        cfg_file = os.path.join(self.tmpdir, "my.yaml")
        with open(cfg_file, "w", encoding="utf-8") as f:
            f.write("store_path: ./from-file\nlog_path: ./logs-from-file\n")
        os.environ["LEAFS_STORE_PATH"] = "./from-env-override"
        cfg = load_config(cfg_file)
        self.assertEqual(cfg["store_path"], "./from-env-override")
        # log_path not overridden -> file value preserved
        self.assertEqual(cfg["log_path"], "./logs-from-file")

    # =====================================================================
    # sanitize_path -- normal under base, traversal escape, no-base
    # =====================================================================
    def test_sanitize_path_normal_under_base(self):
        from leafs.utils import sanitize_path

        resolved = sanitize_path("sub/file.txt", base="/tmp/base")
        self.assertEqual(resolved, os.path.abspath("/tmp/base/sub/file.txt"))
        base_abs = os.path.abspath("/tmp/base")
        self.assertTrue(resolved.startswith(base_abs + os.sep) or resolved == base_abs)

    def test_sanitize_path_traversal_escape_raises(self):
        from leafs.utils import sanitize_path

        with self.assertRaises(ValueError):
            sanitize_path("../../etc/passwd", base="/tmp/base/deep")

    def test_sanitize_path_no_base_returns_absolute(self):
        from leafs.utils import sanitize_path

        resolved = sanitize_path("./foo/bar")
        self.assertEqual(resolved, os.path.abspath("./foo/bar"))

    # =====================================================================
    # leaFS facade -- config-driven path resolution
    # =====================================================================
    def test_facade_no_config_falls_to_builtin_default(self):
        from leafs import leaFS

        # cwd=tmpdir (no config/), HOME=tmpdir (no ~/.leafs), no env vars
        fs = leaFS()
        self.assertEqual(fs.store_path, "./leafs-data")
        self.assertEqual(fs.log_path, "./leafs-logs")
        # config was loaded and exposed
        self.assertIsNotNone(getattr(fs, "config", None))

    def test_facade_uses_config_file_store_path_when_no_arg_env(self):
        from leafs import leaFS

        cfg_dir = os.path.join(self.tmpdir, "config")
        os.makedirs(cfg_dir)
        with open(
            os.path.join(cfg_dir, "leafs_config.yaml"), "w", encoding="utf-8"
        ) as f:
            f.write(
                "store_path: ./from-config\nlog_path: ./from-config-logs\n"
            )
        fs = leaFS()
        self.assertEqual(fs.store_path, "./from-config")
        self.assertEqual(fs.log_path, "./from-config-logs")


# ---------------------------------------------------------------------------
# Phase 8 -- CLI Tool
# ---------------------------------------------------------------------------


class TestCLI(unittest.TestCase):
    """leafs.cli.main: argparse subcommands, --store/--log globals, errors."""

    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-cli-test-")
        self.store = os.path.join(self.tmpdir, "store")
        self.log = os.path.join(self.tmpdir, "log")
        os.makedirs(self.store, exist_ok=True)
        os.makedirs(self.log, exist_ok=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _run(self, argv):
        """Invoke CLI main; capture stdout+stderr; return (rc, out, err)."""
        import contextlib
        import io

        from leafs.cli import main

        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = main(argv)
        return rc, out.getvalue(), err.getvalue()

    def _learn_basic(self):
        return self._run(
            ["learn", "Title", "Content", "--store", self.store, "--log", self.log]
        )

    # ---- learn --------------------------------------------------------
    def test_learn_returns_zero_and_prints_confirmation(self):
        rc, out, _ = self._learn_basic()
        self.assertEqual(rc, 0)
        self.assertIn("Title", out)

    def test_learn_persists_lesson_to_store(self):
        self._learn_basic()
        from leafs import leaFS

        lesson = leaFS(self.store, self.log).get_lesson("Title")
        self.assertIsNotNone(lesson)
        self.assertEqual(lesson.content, "Content")

    def test_learn_with_type_confidence_tags_reflects_in_metadata(self):
        rc, out, _ = self._run(
            [
                "learn", "T", "C",
                "--type", "HARNESS",
                "--confidence", "HIGH",
                "--tags", "a", "b",
                "--store", self.store, "--log", self.log,
            ]
        )
        self.assertEqual(rc, 0)
        from leafs import leaFS
        from leafs.metadata import Confidence, LessonType

        lesson = leaFS(self.store, self.log).get_lesson("T")
        self.assertIsNotNone(lesson)
        self.assertEqual(lesson.metadata.lesson_type, LessonType.HARNESS)
        self.assertEqual(lesson.metadata.confidence, Confidence.HIGH)
        self.assertEqual(lesson.metadata.tags, ["a", "b"])

    # ---- list ---------------------------------------------------------
    def test_list_prints_learned_title(self):
        self._learn_basic()
        rc, out, _ = self._run(["list", "--store", self.store, "--log", self.log])
        self.assertEqual(rc, 0)
        self.assertIn("Title", out)

    # ---- search -------------------------------------------------------
    def test_search_finds_matching_title(self):
        self._learn_basic()
        rc, out, _ = self._run(
            ["search", "Tit", "--store", self.store, "--log", self.log]
        )
        self.assertEqual(rc, 0)
        self.assertIn("Title", out)

    def test_search_no_match_returns_zero_and_prints_no_title(self):
        self._learn_basic()
        rc, out, _ = self._run(
            ["search", "zzzznope", "--store", self.store, "--log", self.log]
        )
        self.assertEqual(rc, 0)
        self.assertNotIn("Title", out)

    # ---- apply --------------------------------------------------------
    def test_apply_success_returns_zero(self):
        self._learn_basic()
        rc, out, _ = self._run(
            ["apply", "Title", "--store", self.store, "--log", self.log]
        )
        self.assertEqual(rc, 0)

    def test_apply_failed_flag_routes_to_unsuccessful_path(self):
        self._learn_basic()
        rc, out, _ = self._run(
            ["apply", "Title", "--failed", "--store", self.store, "--log", self.log]
        )
        self.assertEqual(rc, 0)
        from leafs import leaFS

        lesson = leaFS(self.store, self.log).get_lesson("Title")
        self.assertEqual(lesson.metadata.applied_count, 1)
        self.assertEqual(lesson.metadata.success_count, 0)

    def test_apply_missing_lesson_returns_nonzero(self):
        rc, out, err = self._run(
            ["apply", "Nonexistent", "--store", self.store, "--log", self.log]
        )
        self.assertNotEqual(rc, 0)
        combined = out + err
        self.assertTrue(len(combined.strip()) > 0)

    # ---- review -------------------------------------------------------
    def test_review_writes_report_file_and_prints_path(self):
        self._learn_basic()
        rc, out, _ = self._run(
            ["review", "--store", self.store, "--log", self.log]
        )
        self.assertEqual(rc, 0)
        self.assertIn("Review report:", out)
        path = out.split("Review report:", 1)[1].strip().splitlines()[0]
        self.assertTrue(os.path.exists(path))

    # ---- metrics ------------------------------------------------------
    def test_metrics_json_writes_file_and_prints_path(self):
        self._learn_basic()
        rc, out, _ = self._run(
            ["metrics", "--format", "json", "--store", self.store, "--log", self.log]
        )
        self.assertEqual(rc, 0)
        self.assertIn("Metrics exported:", out)
        path = out.split("Metrics exported:", 1)[1].strip().splitlines()[0]
        self.assertTrue(os.path.exists(path))
        with open(path) as f:
            data = json.load(f)
        self.assertIsInstance(data, dict)

    def test_metrics_prometheus_writes_file_and_prints_path(self):
        self._learn_basic()
        rc, out, _ = self._run(
            [
                "metrics", "--format", "prometheus",
                "--store", self.store, "--log", self.log,
            ]
        )
        self.assertEqual(rc, 0)
        path = out.split("Metrics exported:", 1)[1].strip().splitlines()[0]
        self.assertTrue(os.path.exists(path))

    def test_metrics_unknown_format_returns_nonzero(self):
        self._learn_basic()
        rc, out, err = self._run(
            ["metrics", "--format", "bogus", "--store", self.store, "--log", self.log]
        )
        self.assertNotEqual(rc, 0)
        combined = out + err
        self.assertTrue(len(combined.strip()) > 0)

    # ---- apply --log routing ------------------------------------------
    def test_apply_writes_application_log_under_log_dir(self):
        # --log is a global: apply() must record to the tracker's log_path
        # (applications.jsonl under the --log directory).
        self._learn_basic()
        rc, _, _ = self._run(
            ["apply", "Title", "--store", self.store, "--log", self.log]
        )
        self.assertEqual(rc, 0)
        self.assertTrue(
            os.path.exists(os.path.join(self.log, "applications.jsonl")),
            "apply() should record the application under the --log dir",
        )

    # ---- learn duplicate title ----------------------------------------
    def test_duplicate_title_learn_returns_nonzero(self):
        # add_lesson raises ValueError on duplicate title; the CLI's generic
        # except must catch it and return non-zero without propagating.
        rc1, _, _ = self._run(
            ["learn", "Dup", "content", "--store", self.store, "--log", self.log]
        )
        self.assertEqual(rc1, 0)
        rc2, _, _ = self._run(
            ["learn", "Dup", "content", "--store", self.store, "--log", self.log]
        )
        self.assertNotEqual(rc2, 0)

    # ---- zoom inclusive range (B5) ------------------------------------
    def test_zoom_cli_parses_inclusive_range(self):
        # B5: zoom displays inclusive labels (#2-3) but parsed half-open, so
        # "zoom 0-3" mapped to zoom(0,3) -- a non-power-of-two that the E4
        # validation now rejects -- instead of block [0,4). The dispatch must
        # convert inclusive->half-open like the nap command so a displayed
        # label round-trips.
        from leafs import leaFS

        fs = leaFS(self.store, self.log)
        for i in range(4):
            fs.learn(f"z{i}", "body")
        fs.temporal_context()         # seed 4 records
        fs.nap(0, 2, "AB merged")     # build summary for block (0,2)
        rc, out, err = self._run(
            ["zoom", "0-3", "--store", self.store, "--log", self.log]
        )
        self.assertEqual(rc, 0)
        # block (0,4): left half (0,2) carries the built summary; the right
        # half (2,4) is unbuilt. "0-3" inclusive -> [0,4) half-open.
        self.assertIn("AB merged", out)
        self.assertIn("#2-3", out)


# ---------------------------------------------------------------------------
# Cross-cutting review fix -- config wiring (review / metrics / cli)
# ---------------------------------------------------------------------------


class TestConfigWiring(unittest.TestCase):
    """Prove the loaded config actually takes effect for review/metrics/cli.

    The defect: ``leaFS.__init__`` loaded ``self.config`` but only read
    ``store_path``/``log_path``. The review thresholds, metrics paths, and
    CLI defaults were loaded then discarded (the README documents them as
    functional). These tests prove the wiring is live end-to-end.
    """

    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-config-wiring-")
        self.store_path = os.path.join(self.tmpdir, "store")
        self.log_path = os.path.join(self.tmpdir, "logs")
        os.makedirs(self.store_path, exist_ok=True)
        os.makedirs(self.log_path, exist_ok=True)
        # Snapshot cwd + env so config resolution is deterministic.
        self._cwd = os.getcwd()
        self._saved_env = {}
        for k in ("LEAFS_STORE_PATH", "LEAFS_LOG_PATH", "LEAFS_CONFIG_PATH"):
            self._saved_env[k] = os.environ.pop(k, None)

    def tearDown(self) -> None:
        os.chdir(self._cwd)
        for k, v in self._saved_env.items():
            if v is not None:
                os.environ[k] = v
            else:
                os.environ.pop(k, None)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _facade(self):
        from leafs.integration import leaFS

        return leaFS(self.store_path, self.log_path)

    # =====================================================================
    # review: config['review']['stale_threshold_days'] honored end-to-end
    # =====================================================================
    def test_review_stale_threshold_days_from_config_is_honored(self):
        fs = self._facade()
        # Seed an ACTIVE lesson last applied 40 days ago.
        fs.learn(
            "FortyDays", "content", status="ACTIVE", last_applied=_days_ago(40)
        )
        # 40 >= 30 -> stale under the default threshold of 30.
        fs.config["review"]["stale_threshold_days"] = 30
        report_30 = fs.review(
            output_path=os.path.join(self.tmpdir, "r30.md")
        )
        self.assertIn("FortyDays", open(report_30).read())
        # 40 < 90 -> NOT stale once the config threshold is raised to 90.
        fs.config["review"]["stale_threshold_days"] = 90
        report_90 = fs.review(
            output_path=os.path.join(self.tmpdir, "r90.md")
        )
        self.assertNotIn("FortyDays", open(report_90).read())

    def test_review_duplicate_threshold_and_pattern_min_from_config(self):
        # Smoke-test the other two review knobs flow through too.
        fs = self._facade()
        fs.learn(
            "A", "Always commit before deploying. Always commit before deploying."
        )
        fs.learn(
            "B", "Always commit before deploying. Always commit before deploying."
        )
        # Same title+content -> duplicate ratio 1.0; pattern repeats 4x.
        fs.config["review"]["duplicate_similarity_threshold"] = 0.95
        fs.config["review"]["pattern_min_occurrences"] = 4
        report = fs.review(output_path=os.path.join(self.tmpdir, "r.md"))
        text = open(report).read()
        # With threshold 0.95 the identical pair still qualifies (ratio 100.0).
        self.assertIn("Potential Duplicates", text)
        # With min_occurrences 4, the phrase (4 occurrences) is surfaced.
        self.assertIn("Recurring Patterns", text)

    # =====================================================================
    # export_metrics: config json_path / prometheus_path honored
    # =====================================================================
    def test_export_metrics_json_uses_config_json_path_when_no_output(self):
        fs = self._facade()
        fs.learn("T", "C")
        custom = os.path.join(self.tmpdir, "custom", "metrics.json")
        fs.config["metrics"]["json_path"] = custom
        returned = fs.export_metrics("json")
        self.assertEqual(returned, custom)
        self.assertTrue(os.path.isfile(custom))

    def test_export_metrics_prometheus_uses_config_prometheus_path_when_no_output(self):
        fs = self._facade()
        fs.learn("T", "C")
        custom = os.path.join(self.tmpdir, "custom", "leafs.prom")
        fs.config["metrics"]["prometheus_path"] = custom
        returned = fs.export_metrics("prometheus")
        self.assertEqual(returned, custom)
        self.assertTrue(os.path.isfile(custom))

    # =====================================================================
    # cli: config cli.max_search_results caps printed search results
    # =====================================================================
    def test_cli_search_caps_results_to_config_max(self):
        import contextlib
        import io

        from leafs.cli import main

        # Seed 3 lessons whose titles all match "foo".
        fs = self._facade()
        fs.learn("foo-1", "content")
        fs.learn("foo-2", "content")
        fs.learn("foo-3", "content")

        # Write a config file capping max_search_results to 1 and point the
        # CLI's load_config at it via LEAFS_CONFIG_PATH.
        cfg_file = os.path.join(self.tmpdir, "leafs_config.yaml")
        with open(cfg_file, "w", encoding="utf-8") as f:
            f.write(
                "cli:\n"
                "  default_lesson_type: KNOWLEDGE\n"
                "  default_confidence: MEDIUM\n"
                "  max_search_results: 1\n"
            )
        os.environ["LEAFS_CONFIG_PATH"] = cfg_file

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = main(
                [
                    "search", "foo",
                    "--store", self.store_path, "--log", self.log_path,
                ]
            )
        self.assertEqual(rc, 0)
        titles = [ln for ln in out.getvalue().splitlines() if ln.strip()]
        self.assertEqual(
            len(titles), 1, f"expected 1 capped result, got {titles!r}"
        )
        self.assertIn("foo", titles[0])

    def test_cli_learn_default_type_and_confidence_come_from_config(self):
        # When --type/--confidence are omitted, the argparse defaults come
        # from config['cli'] (proves the parser is config-driven, not
        # hardcoded).
        import contextlib
        import io

        from leafs.cli import main

        cfg_file = os.path.join(self.tmpdir, "leafs_config.yaml")
        with open(cfg_file, "w", encoding="utf-8") as f:
            f.write(
                "cli:\n"
                "  default_lesson_type: HARNESS\n"
                "  default_confidence: HIGH\n"
                "  max_search_results: 20\n"
            )
        os.environ["LEAFS_CONFIG_PATH"] = cfg_file

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = main(
                [
                    "learn", "CfgDefault", "content",
                    "--store", self.store_path, "--log", self.log_path,
                ]
            )
        self.assertEqual(rc, 0)
        from leafs import leaFS
        from leafs.metadata import Confidence, LessonType

        lesson = leaFS(self.store_path, self.log_path).get_lesson("CfgDefault")
        self.assertIsNotNone(lesson)
        self.assertEqual(lesson.metadata.lesson_type, LessonType.HARNESS)
        self.assertEqual(lesson.metadata.confidence, Confidence.HIGH)


class TestMaxBytesWiring(unittest.TestCase):
    """deferred-work Phase-7: leaFS forwards config log.max_bytes to tracker."""

    def test_facade_forwards_configured_max_bytes(self) -> None:
        import tempfile
        import shutil
        from unittest.mock import patch
        from leafs.integration import leaFS

        tmp = tempfile.mkdtemp(prefix="leafs-maxbytes-")
        # Non-default value proves config is forwarded (ApplicationLog's own
        # default is 10 MB, so asserting 5 MB fails until the wiring exists).
        custom = {"log": {"max_bytes": 5 * 1024 * 1024}}
        try:
            with patch("leafs.integration.load_config", return_value=custom):
                fs = leaFS(f"{tmp}/store", f"{tmp}/logs")
            self.assertEqual(fs.tracker.log.max_bytes, 5 * 1024 * 1024)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------------------
# Phase 9 -- Temporal hybrid context on the leaFS facade
# ---------------------------------------------------------------------------


class TestTemporalFacade(unittest.TestCase):
    """leaFS.temporal_context(): constant-size hybrid context via the facade.

    Store path is isolated to a tempdir (NOT ./leafs-data) so CWD is never
    polluted -- mirrors the file's existing isolation pattern.
    """

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="leafs-temporal-facade-")
        self.store_dir = f"{self.tmp}/store"
        self.log_dir = f"{self.tmp}/logs"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _fs(self):
        from leafs.integration import leaFS

        return leaFS(self.store_dir, self.log_dir)

    def test_temporal_context_constant_size(self):
        fs = self._fs()
        for i in range(50):
            fs.learn(f"lesson {i}", "body", tags=["backend"])
        ctx = fs.temporal_context(budget=96, active_domains=["backend"])
        self.assertIsInstance(ctx, str)
        self.assertLessEqual(len(ctx.splitlines()), 96)

    def test_temporal_context_empty_store_returns_empty_string(self):
        fs = self._fs()
        self.assertEqual(fs.temporal_context(budget=96), "")

    def test_temporal_context_reseed_picks_up_new_lessons(self):
        fs = self._fs()
        self.assertEqual(fs.temporal_context(budget=96), "")  # empty seed
        fs.learn("new lesson", "body", tags=["backend"])
        # journal was already (empty-)seeded on first call; reseed forces sync
        ctx = fs.temporal_context(budget=96, reseed=True)
        self.assertIn("new lesson", ctx)

    def test_two_instances_over_same_store_do_not_duplicate_journal(self):
        # F3: each leaFS() instance lazily builds its own in-memory journal
        # object, but they share one on-disk journal dir. The normal path must
        # seed ONLY when the on-disk journal is empty -- a second instance must
        # not re-append every lesson (which would duplicate the whole journal
        # and render each lesson multiple times).
        fs1 = self._fs()
        fs1.learn("alpha lesson", "body", tags=["backend"])
        fs1.learn("beta lesson", "body", tags=["frontend"])
        ctx1 = fs1.temporal_context(budget=96)
        self.assertEqual(len(fs1.get_all_lessons()), 2)

        # A second facade over the SAME persistent store/log paths.
        fs2 = self._fs()
        ctx2 = fs2.temporal_context(budget=96)
        # the journal must not have grown (no duplication across instances)
        journal_log = f"{self.store_dir}/journal/LOG.jsonl"
        with open(journal_log) as fh:
            line_count = sum(1 for _ in fh)
        self.assertEqual(line_count, 2)  # one line per distinct lesson
        # each lesson appears exactly once in the rendered context
        self.assertEqual(ctx2.count("alpha lesson"), 1)
        self.assertEqual(ctx2.count("beta lesson"), 1)
        # same set of lessons surfaced by both instances
        self.assertIn("alpha lesson", ctx2)
        self.assertIn("beta lesson", ctx2)

    def test_reseed_after_new_learn_no_duplication(self):
        # F3: reseed=True is an explicit re-sync -- it must WIPE the journal
        # and rebuild from the store, so a newly-learned lesson appears and the
        # old lessons are NOT duplicated (reseed must not append onto stale
        # records).
        fs = self._fs()
        fs.learn("old lesson", "body", tags=["backend"])
        fs.temporal_context(budget=96)  # seeds the journal once
        fs.learn("new lesson", "body", tags=["backend"])
        ctx = fs.temporal_context(budget=96, reseed=True)
        journal_log = f"{self.store_dir}/journal/LOG.jsonl"
        with open(journal_log) as fh:
            line_count = sum(1 for _ in fh)
        # exactly the two distinct lessons, no duplication from the reseed
        self.assertEqual(line_count, 2)
        self.assertIn("new lesson", ctx)
        self.assertEqual(ctx.count("old lesson"), 1)
        self.assertEqual(ctx.count("new lesson"), 1)


class TestIncrementalSync(unittest.TestCase):
    def test_second_seed_only_appends_new_lessons(self):
        import tempfile
        from leafs.integration import leaFS
        from leafs.journal import MemoryJournal
        store = tempfile.mkdtemp(prefix="sync-"); log = tempfile.mkdtemp(prefix="synclog-")
        fs = leaFS(store, log)
        fs.learn("first", "body", created_at="2026-01-01")
        fs.temporal_context()                       # first seed -> 1 line
        n1 = len(MemoryJournal(store + "/journal"))
        fs.learn("second", "body", created_at="2026-06-01")
        fs.sync_from_learnings()                    # incremental: only "second"
        n2 = len(MemoryJournal(store + "/journal"))
        self.assertEqual(n2, 2)                     # not a re-seed (would stay 1 without sync)
        ctx = fs.temporal_context()
        self.assertIn("second", ctx)
        self.assertIn("first", ctx)                 # both present, no duplication
        self.assertEqual(ctx.count("first"), 1)

    def test_same_created_at_both_lessons_present_no_duplication(self):
        # P1: membership dedup, not timestamp. A second lesson learned AFTER the
        # first seed but sharing the SAME created_at as the high-water must still
        # appear -- the old ``created <= since`` skip dropped it silently.
        import tempfile, shutil
        from leafs.integration import leaFS
        store = tempfile.mkdtemp(prefix="sync-sameday-")
        log = tempfile.mkdtemp(prefix="synclog-sameday-")
        try:
            fs = leaFS(store, log)
            fs.learn("alpha", "body", created_at="2026-07-15")
            fs.temporal_context()                   # seeds "alpha" (ts=2026-07-15)
            fs.learn("beta", "body", created_at="2026-07-15")  # SAME day, after seed
            fs.sync_from_learnings()                # must append "beta"
            ctx = fs.temporal_context()
            self.assertIn("alpha", ctx)
            self.assertIn("beta", ctx)
            self.assertEqual(ctx.count("alpha"), 1)
            self.assertEqual(ctx.count("beta"), 1)
        finally:
            shutil.rmtree(store, ignore_errors=True)
            shutil.rmtree(log, ignore_errors=True)

    def test_backdated_new_lesson_is_present_after_sync(self):
        # P1: a new lesson whose created_at is EARLIER than an already-synced
        # lesson must still appear -- the old ``created <= since`` skip treated
        # it as already-seen (since == the recent lesson's high-water).
        import tempfile, shutil
        from leafs.integration import leaFS
        store = tempfile.mkdtemp(prefix="sync-backdated-")
        log = tempfile.mkdtemp(prefix="synclog-backdated-")
        try:
            fs = leaFS(store, log)
            fs.learn("recent", "body", created_at="2026-06-01")
            fs.temporal_context()                   # seeds "recent" (high-water)
            fs.learn("old", "body", created_at="2026-01-01")  # backdated, new
            fs.sync_from_learnings()
            ctx = fs.temporal_context()
            self.assertIn("recent", ctx)
            self.assertIn("old", ctx)
            self.assertEqual(ctx.count("old"), 1)
        finally:
            shutil.rmtree(store, ignore_errors=True)
            shutil.rmtree(log, ignore_errors=True)

    def test_sync_from_learnings_is_idempotent(self):
        # P1: calling sync_from_learnings() twice must not duplicate any lesson
        # (membership dedup is authoritative, not the high-water timestamp).
        import tempfile, shutil
        from leafs.integration import leaFS
        store = tempfile.mkdtemp(prefix="sync-idem-")
        log = tempfile.mkdtemp(prefix="synclog-idem-")
        try:
            fs = leaFS(store, log)
            fs.learn("one", "body", created_at="2026-01-01")
            fs.learn("two", "body", created_at="2026-01-01")  # same day
            fs.temporal_context()
            fs.sync_from_learnings()
            fs.sync_from_learnings()                # idempotent second call
            ctx = fs.temporal_context()
            self.assertEqual(ctx.count("one"), 1)
            self.assertEqual(ctx.count("two"), 1)
        finally:
            shutil.rmtree(store, ignore_errors=True)
            shutil.rmtree(log, ignore_errors=True)

    def test_long_and_irregular_whitespace_title_not_duplicated(self):
        # B2: dedup must key on the NORMALIZED title -- the same normalization
        # ``append`` applies (" ".join(split())[:SUMMARY_CHARS]) -- not the raw
        # title. A >SUMMARY_CHARS title or one with irregular whitespace has
        # stored != raw, so the raw-key dedup re-appended it on every sync.
        import tempfile, shutil
        from leafs.integration import leaFS
        from leafs.journal import SUMMARY_CHARS
        store = tempfile.mkdtemp(prefix="sync-norm-")
        log = tempfile.mkdtemp(prefix="synclog-norm-")
        try:
            fs = leaFS(store, log)
            long_title = "x" * 300            # > SUMMARY_CHARS (280)
            ws_title = "hello   world"        # collapses to "hello world"
            fs.learn(long_title, "body", created_at="2026-01-01")
            fs.learn(ws_title, "body", created_at="2026-01-01")
            fs.temporal_context()             # first seed normalizes on append
            # second sync must add 0 (membership dedup on normalized text)
            self.assertEqual(fs.sync_from_learnings(), 0)
            ctx = fs.temporal_context()
            # each normalized form appears exactly once, never duplicated
            self.assertEqual(ctx.count("x" * SUMMARY_CHARS), 1)
            self.assertEqual(ctx.count("hello world"), 1)
        finally:
            shutil.rmtree(store, ignore_errors=True)
            shutil.rmtree(log, ignore_errors=True)


class TestRecallSync(unittest.TestCase):
    """B7: leaFS.recall syncs new lessons before searching (always-fresh)."""

    def setUp(self) -> None:
        self.tmp = tempfile.mkdtemp(prefix="leafs-recall-sync-")
        self.store_dir = f"{self.tmp}/store"
        self.log_dir = f"{self.tmp}/logs"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _fs(self):
        from leafs.integration import leaFS
        return leaFS(self.store_dir, self.log_dir)

    def test_recall_finds_lesson_learned_after_first_seed(self):
        # B7: recall seeded only when the journal was empty; after the first
        # seed it never synced, so lessons learned later were invisible to
        # recall (unlike temporal_context, which always syncs). recall must
        # sync_from_learnings() before searching.
        fs = self._fs()
        fs.learn("alpha seeded", "body", tags=["backend"])
        fs.temporal_context()   # first seed -> journal holds "alpha seeded"
        fs.learn("beta fresh", "body", tags=["backend"])  # added after seed
        hits = fs.recall("beta fresh")
        self.assertTrue(
            any("beta fresh" in h.get("text", "") for h in hits),
            "recall did not surface a lesson learned after the first seed",
        )


if __name__ == "__main__":
    unittest.main()
