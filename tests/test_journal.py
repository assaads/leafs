"""Tests for ``leafs.journal.MemoryJournal`` -- append-only log + summary tree.

Strict TDD: written FIRST, drives the implementation.

Design under test (see spec ``docs/specs/spec-cover-hybrid-memory-tier1.md``):
  * ``LOG.jsonl`` is append-only (line number == memory identity == O(1) append).
  * ``TREE/<size>`` holds a dense prefix of built summaries (no gaps).
  * ``pending()`` lists unbuilt blocks whose two halves already exist -- raw
    memories for size-2 blocks, built child summaries for larger blocks -- so
    with nothing built yet only size-2 blocks appear (the leaf backlog).
"""

import shutil
import tempfile
import unittest
from pathlib import Path

from leafs.core import LessonStore
from leafs.journal import MemoryJournal


class _JournalTestBase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-journal-")
        self.j = MemoryJournal(self.tmpdir)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)


class TestAppendAndRead(_JournalTestBase):
    def test_append_returns_increasing_index_and_is_positional(self):
        a = self.j.append("first", tags=["backend"])
        b = self.j.append("second", tags=["frontend"])
        self.assertEqual(a, 0)
        self.assertEqual(b, 1)
        self.assertEqual(self.j.read(0)["text"], "first")
        self.assertEqual(self.j.read(1)["text"], "second")

    def test_log_is_append_only_never_rewritten(self):
        self.j.append("x")
        size_before = Path(self.j.log_path).stat().st_size
        self.j.append("y")
        self.assertGreater(Path(self.j.log_path).stat().st_size, size_before)
        # appending never shrinks/truncates
        self.j.append("z")
        self.assertGreater(Path(self.j.log_path).stat().st_size, size_before)

    def test_read_all_returns_records_in_order(self):
        self.j.append("alpha", tags=["backend"])
        self.j.append("beta", tags=["frontend"])
        records = self.j.read_all()
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["text"], "alpha")
        self.assertEqual(records[1]["text"], "beta")
        self.assertEqual(records[0]["tags"], ["backend"])

    def test_len_tracks_append_count(self):
        self.assertEqual(len(self.j), 0)
        self.j.append("a")
        self.j.append("b")
        self.assertEqual(len(self.j), 2)


class TestSummaryTree(_JournalTestBase):
    def test_pending_count_by_file_length_no_scan(self):
        for i in range(10):
            self.j.append(f"mem {i}")
        # 10 memories, nothing built -> 5 leaf (size-2) blocks whose raw
        # children both exist: [0,2),[2,4),[4,6),[6,8),[8,10).
        pending = self.j.pending()
        sizes = {b[1] - b[0] for b in pending}
        self.assertTrue(all(s == 2 for s in sizes))
        self.assertEqual(len(pending), 5)

    def test_dense_prefix_invariant_after_build(self):
        for i in range(8):
            self.j.append(f"mem {i}")
        # build the first size-2 summary [0,2)
        self.j.build_summary(0, 2, compressor=lambda lo, hi, recs: "SUM")
        # level file TREE/2 now has exactly 1 record (dense prefix 0..0)
        self.assertEqual(self.j.level_count(2), 1)
        # pending no longer includes [0,2)
        self.assertNotIn((0, 2), self.j.pending())
        self.assertIn((2, 4), self.j.pending())

    def test_build_summary_rejects_out_of_order_block(self):
        for i in range(8):
            self.j.append(f"mem {i}")
        # [2,4) cannot be built before [0,2) (dense-prefix order)
        with self.assertRaises(ValueError):
            self.j.build_summary(2, 4, compressor=lambda lo, hi, recs: "SUM")

    # NOTE: the "per-append work spike is bounded (~log2 T)" property is OWNED
    # and tested by leafs.cover (tests/test_cover.py::TestAppendWorkSpike::
    # test_single_append_is_bounded sweeps T up to 100000 and asserts the
    # newly-buildable count per append is <= 16). The earlier
    # ``test_work_spike_one_append_is_bounded`` here measured a ``pending()``
    # delta, which is near-vacuous -- appending one memory adds exactly one
    # new leaf block to the pending backlog regardless of the log2 bound, so
    # the assertion held for the wrong reason. Removed to avoid implying the
    # journal tests cover a guarantee that actually lives in cover.py.


class TestSeedFromLessons(_JournalTestBase):
    def test_seed_appends_lessons_oldest_first(self):
        store = LessonStore(tempfile.mkdtemp(prefix="leafs-seed-"))
        store.add_lesson("New", "body", created_at="2026-06-01", tags=["backend"])
        store.add_lesson("Old", "body", created_at="2026-01-01", tags=["frontend"])
        n = self.j.seed_from_lessons(store.get_all_lessons())
        self.assertEqual(n, 2)
        # oldest first -> high index == most recent (what cover treats as now)
        self.assertEqual(self.j.read(0)["text"], "Old")
        self.assertEqual(self.j.read(1)["text"], "New")
        # tags survive the migration
        self.assertEqual(self.j.read(0)["tags"], ["frontend"])

    def test_seed_empty_store_is_no_op(self):
        store = LessonStore(tempfile.mkdtemp(prefix="leafs-seed-empty-"))
        n = self.j.seed_from_lessons(store.get_all_lessons())
        self.assertEqual(n, 0)
        self.assertEqual(len(self.j), 0)


class TestFixedWidthRecords(_JournalTestBase):
    """F1/F2: summary records are a fixed number of BYTES so level_count and
    get_summary stay byte-correct past 312 records and for multibyte UTF-8."""

    def test_level_count_exact_after_many_summaries(self):
        # 800 memories -> 400 size-2 blocks. With the old char-width math each
        # on-disk record was 1 byte wider than _SUMMARY_REC assumed, so
        # level_count drifted (floor(400*313/312) == 401, not 400) and seeks
        # misaligned. >=312 records at one level catches the drift.
        for i in range(800):
            self.j.append(f"mem {i}")
        for k in range(400):
            lo = k * 2
            self.j.build_summary(lo, lo + 2, compressor=lambda l, h, r: f"SUM{l}")
        self.assertEqual(self.j.level_count(2), 400)
        # the last block round-trips (misaligned seeks returned garbled text)
        self.assertEqual(self.j.get_summary(798, 800), "SUM798")

    def test_non_ascii_summary_round_trips_and_record_is_fixed_bytes(self):
        # Multibyte UTF-8 (char count != byte count) must round-trip exactly
        # and occupy exactly _SUMMARY_REC bytes on disk.
        from leafs.journal import _SUMMARY_REC

        self.j.append("a")
        self.j.append("b")
        self.j.build_summary(
            0, 2, compressor=lambda lo, hi, recs: "cafe ☕ rule"
        )
        self.assertEqual(self.j.get_summary(0, 2), "cafe ☕ rule")
        size_path = self.j._tree_path(2)
        # a single record is exactly the fixed byte budget (no newline slack)
        self.assertEqual(size_path.stat().st_size, _SUMMARY_REC)


class TestGetSummaryStripsHeader(_JournalTestBase):
    """F7: get_summary returns ONLY the summary text, not the storage header."""

    def test_get_summary_returns_text_without_header(self):
        self.j.append("a")
        self.j.append("b")
        self.j.build_summary(
            0, 2, compressor=lambda lo, hi, recs: "ACTUAL SUMMARY TEXT"
        )
        # No "#0-1 " storage header leaked into the returned text.
        self.assertEqual(self.j.get_summary(0, 2), "ACTUAL SUMMARY TEXT")

    def test_get_summary_does_not_crash_on_truncated_multibyte(self):
        # E3: _encode_fixed_record truncates a record whose UTF-8 byte length
        # crosses the fixed-record boundary. It strips trailing CONTINUATION
        # bytes (0x80-0xBF) but can leave a dangling LEADING byte -- the first
        # byte of a cut multibyte sequence -- so the on-disk record is invalid
        # UTF-8 and ``chunk.decode("utf-8")`` raised UnicodeDecodeError. The
        # never-crash invariant requires ``errors="replace"``.
        self.j.append("a")
        self.j.append("b")
        # "é" is 2 UTF-8 bytes (0xC3 0xA9). 280 of them = 560 summary bytes;
        # with the 5-byte "#0-1 " header the 312-byte truncation lands on a
        # leading byte, leaving it dangling at the record tail.
        two_byte = "é"
        self.j.build_summary(0, 2, compressor=lambda lo, hi, recs: two_byte * 280)
        # must return a str without raising (replacement chars are acceptable)
        result = self.j.get_summary(0, 2)
        self.assertIsInstance(result, str)


class TestReadEmptyJournal(unittest.TestCase):
    """F5: read() on an empty journal raises IndexError (not UnboundLocalError)."""

    def test_read_out_of_range_on_empty_raises_indexerror(self):
        tmpdir = tempfile.mkdtemp(prefix="leafs-journal-empty-")
        try:
            j = MemoryJournal(tmpdir)
            with self.assertRaises(IndexError):
                j.read(0)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


class TestAppendConcurrency(_JournalTestBase):
    """F6: concurrent appends assign unique sequential indices (count+write atomic)."""

    def test_concurrent_appends_assign_unique_indices(self):
        import threading

        N_THREADS = 8
        M_PER_THREAD = 50
        results: list[int] = []
        results_lock = threading.Lock()

        def worker():
            local: list[int] = []
            for _ in range(M_PER_THREAD):
                local.append(self.j.append("x"))
            with results_lock:
                results.extend(local)

        threads = [threading.Thread(target=worker) for _ in range(N_THREADS)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        total = N_THREADS * M_PER_THREAD
        self.assertEqual(len(self.j), total)
        # "line number IS identity": the set of assigned indices read back via
        # read_all() is exactly {0..total-1} -- no duplicates, no gaps.
        read_back = {rec["i"] for rec in self.j.read_all()}
        self.assertEqual(read_back, set(range(total)))


class TestCorruptLineTolerance(_JournalTestBase):
    def test_read_all_skips_corrupt_last_line(self):
        self.j.append("good one", tags=["backend"])
        # Append a truncated/garbage line directly (simulates a process killed mid-write).
        with open(self.j.log_path, "a", encoding="utf-8") as f:
            f.write('{"i": 99, "text": "broken\n')  # no closing, invalid JSON
        records = self.j.read_all()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["text"], "good one")
        self.assertEqual(self.j.skipped_lines, 1)
        # __len__ must also skip the corrupt line (the core of the F11 patch):
        # without this, len(journal) > len(read_all()) and cover(len(journal))
        # would slice into empty member lists.
        self.assertEqual(len(self.j), 1)

    def test_context_does_not_crash_on_corrupt_line(self):
        from leafs.temporal import TemporalRetriever
        self.j.append("a"); self.j.append("b")
        with open(self.j.log_path, "a", encoding="utf-8") as f:
            f.write('{"i": 99, "text": "broken\n')
        ctx = TemporalRetriever(self.j, budget=96).context()
        self.assertIsInstance(ctx, str)  # no exception
        # the good memories actually render (cover(2,96) -> size-1 blocks)
        self.assertIn("a", ctx)
        self.assertIn("b", ctx)


class TestBuildable(_JournalTestBase):
    def test_buildable_includes_higher_levels_pending_does_not(self):
        for i in range(8):
            self.j.append(f"m{i}")
        # Nothing built yet.
        sizes_buildable = {hi - lo for lo, hi in self.j.buildable()}
        self.assertIn(2, sizes_buildable)
        self.assertIn(4, sizes_buildable)   # buildable sees size-4 roll-ups
        self.assertIn(8, sizes_buildable)
        sizes_pending = {hi - lo for lo, hi in self.j.pending()}
        self.assertNotIn(4, sizes_pending)  # pending is children-ready (size-2 only) before any build

    def test_buildable_shrinks_as_blocks_are_built(self):
        for i in range(4):
            self.j.append(f"m{i}")
        before = set(self.j.buildable())
        self.j.build_summary(0, 2, compressor=lambda lo, hi, recs: "AB")
        after = set(self.j.buildable())
        self.assertNotIn((0, 2), after)
        self.assertIn((0, 2), before)


class TestZoom(_JournalTestBase):
    def test_zoom_returns_two_children(self):
        for i in range(4):
            self.j.append(f"m{i}")
        self.j.build_summary(0, 2, compressor=lambda lo, hi, recs: "AB")
        out = self.j.zoom(0, 4)
        self.assertEqual(len(out), 2)
        # left half [0,2) has a built summary; right half [2,4) does not
        self.assertEqual(out[0], {"block": (0, 2), "summary": "AB"})
        self.assertEqual(out[1], {"block": (2, 4), "summary": None})

    def test_zoom_leaf_returns_raw_memories(self):
        self.j.append("a"); self.j.append("b")
        out = self.j.zoom(0, 2)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["text"], "a")
        self.assertEqual(out[1]["text"], "b")

    def test_zoom_size_1_block_returns_single_raw_memory(self):
        # P4: zoom(0,1) on a size-1 block must return the single raw memory,
        # not a degenerate {"block":(0,0),"summary":None} from mid==lo.
        self.j.append("only")
        out = self.j.zoom(0, 1)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["text"], "only")

    def test_zoom_non_power_of_two_range_raises(self):
        # E4: zoom(0,3) (size 3, not a power of two) silently produced a wrong
        # result. It must raise ValueError instead. A size-1 block (2**0) and
        # an aligned power-of-two block stay valid.
        for i in range(4):
            self.j.append(f"m{i}")
        with self.assertRaises(ValueError):
            self.j.zoom(0, 3)            # size 3 -> not a power of two
        with self.assertRaises(ValueError):
            self.j.zoom(1, 3)            # size 2 but misaligned (1 % 2 != 0)
        # valid aligned power-of-two still works
        out = self.j.zoom(0, 4)
        self.assertEqual(len(out), 2)


if __name__ == "__main__":
    unittest.main()
