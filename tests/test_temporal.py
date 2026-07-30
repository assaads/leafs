"""Tests for ``leafs.temporal.TemporalRetriever`` -- the (C) Hybrid fusion.

Strict TDD: written FIRST, drives the implementation.

``cover()`` fixes HOW MUCH detail each age-band gets (a constant-size window
whose resolution decays toward the past). The relevance scorer fixes WHICH
memory heads each block's summary (most relevant first). The result is a
constant-size context regardless of store size.
"""

import shutil
import tempfile
import unittest

from leafs.journal import MemoryJournal
from leafs.temporal import DEFAULT_BUDGET, TemporalRetriever, default_score


class TestHybridContext(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-temporal-")
        self.j = MemoryJournal(self.tmpdir)
        for i in range(200):
            self.j.append(
                f"lesson {i}",
                tags=["backend"] if i % 2 else ["frontend"],
            )

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_context_is_constant_size_regardless_of_store(self):
        r = TemporalRetriever(self.j, budget=96)
        ctx = r.context(active_domains=["backend"])
        # one line per block, <= budget
        self.assertLessEqual(len(ctx.splitlines()), 96)

    def test_relevance_ranks_within_block(self):
        r = TemporalRetriever(self.j, budget=1)  # coarsen to few large blocks
        ctx = r.context(active_domains=["backend"])
        first = ctx.splitlines()[0]
        # the summary head is the highest-scoring (backend) memory; its tag
        # must be visible in the rendered line.
        self.assertIn("backend", first.lower())

    def test_bigger_store_same_budget(self):
        for i in range(2000):
            self.j.append(f"more {i}", tags=["backend"])
        r = TemporalRetriever(self.j, budget=96)
        self.assertLessEqual(
            len(r.context(active_domains=["backend"]).splitlines()), 96
        )

    def test_empty_journal_returns_empty_string(self):
        empty = MemoryJournal(tempfile.mkdtemp(prefix="leafs-temporal-empty-"))
        r = TemporalRetriever(empty, budget=96)
        self.assertEqual(r.context(active_domains=["backend"]), "")

    def test_default_budget_is_96(self):
        self.assertEqual(DEFAULT_BUDGET, 96)

    def test_default_score_boosts_active_domain(self):
        high = default_score({"tags": ["backend"]}, active_domains=["backend"])
        low = default_score({"tags": ["frontend"]}, active_domains=["backend"])
        self.assertGreater(high, low)

    def test_hybrid_blocks_ranks_members_by_relevance(self):
        r = TemporalRetriever(self.j, budget=96)
        blocks = r.hybrid_blocks(active_domains=["backend"])
        self.assertLessEqual(len(blocks), 96)
        # in any multi-member block the first member is highest-scoring
        for (lo, hi), members in blocks:
            if len(members) > 1:
                scores = [default_score(m, ["backend"]) for m in members]
                self.assertEqual(scores, sorted(scores, reverse=True))

    def test_built_summary_renders_range_once_not_twice(self):
        # F7: get_summary used to leak the "#<lo>-<hi-1>" storage header, so a
        # built block rendered "[#0-1] #0-1 text" (range appeared twice). With
        # the header stripped, the range prefix added by the retriever is the
        # ONLY one in the rendered line.
        import shutil
        import tempfile

        tmp = tempfile.mkdtemp(prefix="leafs-temporal-header-")
        try:
            j = MemoryJournal(tmp)
            j.append("alpha", tags=["backend"])
            j.append("beta", tags=["backend"])
            j.build_summary(0, 2, compressor=lambda lo, hi, recs: "THE SUMMARY")
            r = TemporalRetriever(j, budget=1)  # coarsen -> one size-2 block
            ctx = r.context()
            line = next(ln for ln in ctx.splitlines() if "THE SUMMARY" in ln)
            # range token [#0-1] appears exactly once in the rendered line
            self.assertEqual(line.count("[#0-1]"), 1)
            self.assertEqual(line, "[#0-1] THE SUMMARY")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestLeafsScore(unittest.TestCase):
    def test_tag_match_and_recency_both_beat_plain(self):
        from leafs.temporal import leafs_score
        from datetime import datetime, timezone, timedelta
        recent = {"i": 0, "ts": datetime.now(timezone.utc).isoformat(), "text": "x", "tags": ["backend"]}
        old = {"i": 1, "ts": (datetime.now(timezone.utc) - timedelta(days=400)).isoformat(), "text": "y", "tags": ["frontend"]}
        s_recent = leafs_score(recent, active_domains=["backend"])
        s_old = leafs_score(old, active_domains=["backend"])
        self.assertGreater(s_recent, s_old)            # tag match + recency
        self.assertGreater(s_recent, leafs_score(old))  # recent beats old even without active_domains

    def test_date_only_naive_ts_scores_recency(self):
        # E1: seeded records carry date-only ``ts`` (e.g. "2026-01-01").
        # fromisoformat yields a NAIVE datetime; aware-minus-naive raises
        # TypeError, which the try/except swallowed -> the recency bonus was
        # silently dropped for ALL seeded records. A recent date-only-ts record
        # must now score HIGHER than an old date-only-ts record.
        from datetime import date, timedelta
        from leafs.temporal import leafs_score
        today = date.today().isoformat()
        old_day = (date.today() - timedelta(days=400)).isoformat()
        recent = {"i": 0, "ts": today, "text": "x", "tags": []}
        old = {"i": 1, "ts": old_day, "text": "y", "tags": []}
        self.assertGreater(leafs_score(recent), leafs_score(old))


class TestSnapshotT(unittest.TestCase):
    def setUp(self):
        import tempfile, shutil
        from leafs.journal import MemoryJournal
        self.d = tempfile.mkdtemp(prefix="snap-")
        self.j = MemoryJournal(self.d)
        for i in range(40):
            self.j.append(f"lesson {i}", tags=["backend"])
        self._rmtree = lambda: shutil.rmtree(self.d, ignore_errors=True)

    def tearDown(self):
        self._rmtree()

    def test_same_T_freezes_output_across_append(self):
        from leafs.temporal import TemporalRetriever
        r = TemporalRetriever(self.j, budget=16)
        snap_T = len(self.j)
        page_before = r.context(part=0, T=snap_T, page_size=16)
        self.j.append("late arrival")  # concurrent append
        page_after = r.context(part=0, T=snap_T, page_size=16)
        self.assertEqual(page_before, page_after)  # T froze the snapshot
        # without T, the output would change (the append is now visible)
        self.assertNotEqual(page_after, r.context(part=0, page_size=16))

    def test_part_paginates(self):
        from leafs.temporal import TemporalRetriever
        r = TemporalRetriever(self.j, budget=16)
        p0 = r.context(part=0, page_size=16)
        p1 = r.context(part=1, page_size=16)
        self.assertNotEqual(p0, p1)

    def test_page_size_zero_returns_empty_string(self):
        # E9: ``page = page_size or self.budget`` made page_size=0 fall through
        # to the full budget. A zero-size page must yield empty context.
        from leafs.temporal import TemporalRetriever
        r = TemporalRetriever(self.j, budget=16)
        self.assertEqual(r.context(page_size=0), "")


class TestContextTLargerThanRecords(unittest.TestCase):
    """E2: context(T=large) must never crash even with few records."""

    def setUp(self):
        import tempfile, shutil
        from leafs.journal import MemoryJournal
        self.d = tempfile.mkdtemp(prefix="snap-few-")
        self.j = MemoryJournal(self.d)
        for i in range(3):
            self.j.append(f"m{i}")
        self._rmtree = lambda: shutil.rmtree(self.d, ignore_errors=True)

    def tearDown(self):
        self._rmtree()

    def test_three_records_T_ten_no_crash(self):
        from leafs.temporal import TemporalRetriever
        r = TemporalRetriever(self.j, budget=16)
        ctx = r.context(T=10, page_size=16)
        self.assertIsInstance(ctx, str)  # no ValueError on empty member slice


if __name__ == "__main__":
    unittest.main()
