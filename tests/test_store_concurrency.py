"""Tests for atomic writes + flock serialization (deferred-work #3)."""

import os
import tempfile
import shutil
import threading
import unittest

from leafs.core import LessonStore


class TestAtomicWrite(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-conc-test-")
        self.store = LessonStore(self.tmpdir)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_no_tmp_file_left_after_save(self) -> None:
        self.store.add_lesson("L1", "c1")
        self.assertFalse(
            (self.store.store_path / "LESSONS.md.tmp").exists(),
            "atomic write must clean up its .tmp file",
        )

    def test_concurrent_writers_do_not_lose_both_adds(self) -> None:
        # Two stores over the SAME directory, each adding a distinct title
        # concurrently. With flock serialization + atomic replace, the file
        # must remain valid markdown and at least one title survives. (Full
        # no-loss merge is out of scope -- see assumption [t3-lock-semantics];
        # we assert no corruption, i.e. the file parses.)
        store_b = LessonStore(self.tmpdir)
        errors: list[Exception] = []

        def write_a():
            try:
                # reload immediately before write so A sees B's title if B won
                a = LessonStore(self.tmpdir)
                a.add_lesson("FromA", "content-a")
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        def write_b():
            try:
                store_b.add_lesson("FromB", "content-b")
            except Exception as e:  # noqa: BLE001
                errors.append(e)

        t1 = threading.Thread(target=write_a)
        t2 = threading.Thread(target=write_b)
        t1.start(); t2.start(); t1.join(); t2.join()

        self.assertEqual(errors, [], "concurrent writes raised")
        # The file must still parse cleanly (no torn write).
        reopened = LessonStore(self.tmpdir)
        titles = {l.title for l in reopened.get_all_lessons()}
        # Both survive only if A reloaded after B; at minimum no corruption:
        self.assertTrue(titles & {"FromA", "FromB"}, f"both titles lost: {titles}")

    def test_lockfile_not_truncated_on_open(self) -> None:
        # Opening the store / writing must not truncate .leafs.lock (#11).
        # Append mode preserves any diagnostics (PID, timestamp) in the file.
        lockfile = self.store.store_path / ".leafs.lock"
        lockfile.write_text("pid-marker-12345\n")
        reopened = LessonStore(self.tmpdir)  # _read_locked opens the lockfile
        reopened.add_lesson("X", "c")  # _flush_to_disk opens the lockfile
        self.assertIn("pid-marker-12345", lockfile.read_text())


if __name__ == "__main__":
    unittest.main()
