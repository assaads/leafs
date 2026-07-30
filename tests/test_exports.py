"""Tests for the ``leafs`` package public API surface.

Strict TDD: this file is written FIRST and drives ``leafs/__init__.py``.
``test_cover_symbols_exported`` is satisfied by Task 1 (cover/view/hybrid_view
re-export). ``test_memory_journal_and_temporal_retriever_exported`` is added in
Task 5 once those modules exist; it is intentionally a SEPARATE test so each
task's cycle is independently green rather than carrying expected-failures.
"""

import unittest

import leafs


class TestPackageExports(unittest.TestCase):
    def test_cover_symbols_exported(self):
        """cover/view/hybrid_view must be importable from the package root."""
        for name in ("cover", "view", "hybrid_view"):
            self.assertTrue(
                hasattr(leafs, name),
                f"leafs.{name} not exported",
            )

    def test_memory_journal_and_temporal_retriever_exported(self):
        """MemoryJournal/TemporalRetriever must be importable from the root (T5)."""
        for name in ("MemoryJournal", "TemporalRetriever"):
            self.assertTrue(
                hasattr(leafs, name),
                f"leafs.{name} not exported",
            )


if __name__ == "__main__":
    unittest.main()
