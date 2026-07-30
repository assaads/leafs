"""Tests for LessonStore.transaction() deferred-write batching (deferred-work #2)."""

import tempfile
import shutil
import unittest
from unittest.mock import patch

from leafs.core import LessonStore


class TestTransactionBatching(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-batch-test-")
        self.store = LessonStore(self.tmpdir)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_transaction_defers_save_until_exit(self) -> None:
        with patch.object(self.store, "_flush_to_disk", wraps=self.store._flush_to_disk) as flush:
            with self.store.transaction():
                self.store.add_lesson("L1", "c1")
                self.store.add_lesson("L2", "c2")
                self.store.add_lesson("L3", "c3")
                self.assertEqual(flush.call_count, 0)  # no write inside txn
            self.assertEqual(flush.call_count, 1)  # exactly one write on exit

    def test_transaction_persists_all_changes(self) -> None:
        with self.store.transaction():
            self.store.add_lesson("L1", "c1")
            self.store.add_lesson("L2", "c2")
        # Re-open a fresh store from disk to prove persistence.
        reopened = LessonStore(self.tmpdir)
        self.assertEqual(len(reopened.get_all_lessons()), 2)

    def test_nested_transaction_only_flushes_outermost(self) -> None:
        with patch.object(self.store, "_flush_to_disk", wraps=self.store._flush_to_disk) as flush:
            with self.store.transaction():
                self.store.add_lesson("L1", "c1")
                with self.store.transaction():
                    self.store.add_lesson("L2", "c2")
                self.assertEqual(flush.call_count, 0)  # inner exit did not flush
            self.assertEqual(flush.call_count, 1)

    def test_no_transaction_writes_per_op_as_before(self) -> None:
        with patch.object(self.store, "_flush_to_disk", wraps=self.store._flush_to_disk) as flush:
            self.store.add_lesson("L1", "c1")
            self.store.add_lesson("L2", "c2")
        self.assertEqual(flush.call_count, 2)  # backward-compat: eager outside txn

    def test_transaction_rolls_back_on_exception(self) -> None:
        # A mid-transaction exception must NOT flush partial state, and the
        # in-memory dict rolls back to the pre-transaction snapshot (#8).
        self.store.add_lesson("Keep", "c1")

        class _Boom(Exception):
            pass

        with self.assertRaises(_Boom):
            with self.store.transaction():
                self.store.add_lesson("Transient", "c2")
                raise _Boom("mid-batch failure")
        # In-memory rolled back: Transient gone.
        self.assertEqual(
            {l.title for l in self.store.get_all_lessons()}, {"Keep"}
        )
        # Disk unchanged (no partial flush): a fresh store sees only Keep.
        reopened = LessonStore(self.tmpdir)
        self.assertEqual(
            {l.title for l in reopened.get_all_lessons()}, {"Keep"}
        )

    def test_transaction_rolls_back_in_place_mutation(self) -> None:
        # Mutating an existing lesson inside a failed txn must also roll back
        # (deep snapshot, not just the dict keys). #8.
        self.store.add_lesson("L", "c", applied_count=0)

        class _Boom(Exception):
            pass

        with self.assertRaises(_Boom):
            with self.store.transaction():
                lesson = self.store.get_lesson("L")
                lesson.metadata.applied_count = 99
                raise _Boom()
        rolled = self.store.get_lesson("L")
        self.assertEqual(rolled.metadata.applied_count, 0)


class TestApplyMany(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-applymany-test-")
        self.store = LessonStore(self.tmpdir)
        self.store.add_lesson("L1", "c1")
        self.store.add_lesson("L2", "c2")

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_apply_many_does_one_store_flush(self) -> None:
        from leafs.integration import leaFS
        import os
        log_path = f"{self.tmpdir}/logs"
        fs = leaFS.__new__(leaFS)
        fs.store = self.store
        fs.log_path = log_path
        from leafs.tracker import LessonTracker
        fs.tracker = LessonTracker(self.store, log_path)
        with patch.object(self.store, "_flush_to_disk", wraps=self.store._flush_to_disk) as flush:
            fs.apply_many([("L1", True, 5, ""), ("L2", False, 0, "x")])
        self.assertEqual(flush.call_count, 1)


if __name__ == "__main__":
    unittest.main()
