"""Tests for MetricsCollector -- stale_lessons naming (deferred-work item 1)."""

import tempfile
import shutil
import unittest

from leafs.core import LessonStore
from leafs.metadata import Status
from leafs.metrics import MetricsCollector


class _MetricsTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-metrics-test-")
        self.store = LessonStore(self.tmpdir)
        self.metrics = MetricsCollector(self.store)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)


class TestStaleLessonsNaming(_MetricsTestBase):
    def test_canonical_key_is_status_stale_lessons(self) -> None:
        self.store.add_lesson("L1", "content", status="STALE")
        m = self.metrics.collect_metrics()
        self.assertIn("status_stale_lessons", m)
        self.assertEqual(m["status_stale_lessons"], 1)

    def test_stale_lessons_alias_preserved_for_compat(self) -> None:
        self.store.add_lesson("L1", "content", status="STALE")
        m = self.metrics.collect_metrics()
        self.assertIn("stale_lessons", m)  # deprecated alias
        self.assertEqual(m["stale_lessons"], m["status_stale_lessons"])

    def test_prometheus_metric_renamed(self) -> None:
        self.store.add_lesson("L1", "content", status="STALE")
        out = f"{self.tmpdir}/metrics/leafs.prom"
        self.metrics.export_prometheus(out)
        text = open(out).read()
        self.assertIn("leafs_status_stale_lessons", text)
        self.assertNotIn("leafs_stale_lessons ", text)  # old name gone


if __name__ == "__main__":
    unittest.main()
