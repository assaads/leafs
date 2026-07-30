"""Tests for ``leafs.cover`` -- the constant-size temporal-cover algorithm.

Strict TDD: these invariants were ported from OptMem's ``test.py`` and written
to drive/lock the re-implementation in ``leafs/cover.py``. They prove the five
structural guarantees that make "constant-context regardless of store size"
true, plus the append-work-spike bound and the (C) hybrid fusion contract.

Run: ``python3 -m pytest tests/test_cover.py -q``  (or unittest discovery).
"""

import unittest

from leafs.cover import (
    buildable_blocks,
    cover,
    hybrid_view,
    new_pending_on_append,
    tile,
    view,
)

BUDGET = 96  # the OptMem default reading window (~8k tokens of dense text)
# A spread of T values: dense small range + powers of two + a large prime.
TS = list(range(1, 400)) + [1000, 4096, 10000, 65536, 100003]


class TestCoverBudget(unittest.TestCase):
    """len(cover(T, budget)) <= budget for every T -- the constant-context core."""

    def test_never_exceeds_budget(self):
        for T in TS:
            with self.subTest(T=T):
                c = cover(T, BUDGET)
                self.assertLessEqual(
                    len(c),
                    BUDGET,
                    f"T={T}: {len(c)} lines > budget {BUDGET}",
                )

    def test_small_log_is_verbatim(self):
        # T <= budget -> one block per memory, full fidelity, no summarizing.
        for T in range(0, BUDGET + 1):
            with self.subTest(T=T):
                self.assertEqual(cover(T, BUDGET), [(i, i + 1) for i in range(T)])

    def test_doubling_log_does_not_add_lines(self):
        # Doubling memories must not grow the context: 1000 and 1000000 both
        # fit in the same budget. (This is the whole point of the algorithm.)
        small = len(cover(1000, BUDGET))
        huge = len(cover(1_000_000, BUDGET))
        self.assertLessEqual(small, BUDGET)
        self.assertLessEqual(huge, BUDGET)


class TestCoverCoverage(unittest.TestCase):
    """The blocks tile [0, T) exactly -- no gaps, no overlaps."""

    def test_spans_zero_to_T(self):
        for T in TS:
            with self.subTest(T=T):
                c = cover(T, BUDGET)
                if not c:
                    self.assertEqual(T, 0)
                    continue
                self.assertEqual(c[0][0], 0, f"T={T}: does not start at 0")
                self.assertEqual(c[-1][1], T, f"T={T}: does not end at T")

    def test_no_gaps_or_overlaps(self):
        for T in TS:
            with self.subTest(T=T):
                c = cover(T, BUDGET)
                for a, b in zip(c, c[1:]):
                    self.assertEqual(
                        a[1],
                        b[0],
                        f"T={T}: gap or overlap at {a} {b}",
                    )


class TestCoverAlignment(unittest.TestCase):
    """Every block is an aligned power of two: size == 2**k and lo % size == 0."""

    def test_blocks_are_aligned_powers_of_two(self):
        for T in TS:
            with self.subTest(T=T):
                for lo, hi in cover(T, BUDGET):
                    s = hi - lo
                    self.assertTrue(
                        s > 0 and (s & (s - 1)) == 0 and lo % s == 0,
                        f"T={T}: [{lo},{hi}) is not an aligned power-of-two block",
                    )


class TestCoverMonotonicDecay(unittest.TestCase):
    """Resolution increases toward the present: block sizes are non-increasing
    as the index (and thus recency) increases."""

    def test_detail_increases_toward_present(self):
        for T in TS:
            with self.subTest(T=T):
                c = cover(T, BUDGET)
                for a, b in zip(c, c[1:]):
                    self.assertLessEqual(
                        b[1] - b[0],
                        a[1] - a[0],
                        f"T={T}: detail does not increase toward the present",
                    )

    def test_present_is_always_verbatim(self):
        # The most recent memory is always its own size-1 block (never summarized).
        for T in range(1, 2000):
            with self.subTest(T=T):
                c = cover(T, BUDGET)
                last = c[-1]
                self.assertEqual(last[1] - last[0], 1, f"T={T}: present not verbatim")
                self.assertEqual(last[1], T)


class TestAppendWorkSpike(unittest.TestCase):
    """Appending one memory creates O(log T) -- bounded -- new summary work.
    Never a full rebuild; this is what makes on-the-spot `nap` cheap."""

    def test_single_append_is_bounded(self):
        worst = 0
        for T in range(1, 100000):
            cur = len(new_pending_on_append(T))
            worst = max(worst, cur)
        # Bound is the 2-adic valuation of T+1; for T < 2**17 it is <= 16.
        self.assertLessEqual(worst, 16, f"a single memory created {worst} naps")

    def test_buildable_count_grows_like_T_log_T(self):
        # Sanity: a full tree over T memories has ~ T - popcount(T) summaries,
        # i.e. roughly T (one summary per memory, amortized), not T**2.
        for T in (16, 256, 4096):
            with self.subTest(T=T):
                n = len(buildable_blocks(T))
                self.assertLess(n, T)  # strictly fewer than raw memories
                self.assertGreater(n, T // 2)


class TestTileFamily(unittest.TestCase):
    """tile(T, alpha) is the parameterized family cover binary-searches over."""

    def test_large_alpha_is_coarse(self):
        # Huge alpha -> keep everything whole -> a single block covering [0, T).
        # T must be a power of two so the root block does not overshoot T (an
        # overshooting block is always split, by design, regardless of alpha).
        self.assertEqual(tile(8, 1000.0), [(0, 8)])
        self.assertEqual(tile(16, 1000.0), [(0, 16)])

    def test_small_alpha_is_fine(self):
        # Tiny alpha -> split every block down to size 1 -> one block per memory.
        self.assertEqual(tile(5, 0.0), [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5)])


class TestView(unittest.TestCase):
    """view() partitions every memory into exactly one block, constant-sized."""

    def test_partition_is_complete(self):
        memories = list(range(333))
        v = view(memories, BUDGET)
        # Every memory appears exactly once, in order.
        flat = [m for _, ms in v for m in ms]
        self.assertEqual(flat, memories)

    def test_view_respects_budget(self):
        for T in (1, 50, 96, 500, 5000):
            with self.subTest(T=T):
                v = view(list(range(T)), BUDGET)
                self.assertLessEqual(len(v), BUDGET)


class TestHybridView(unittest.TestCase):
    """(C) Hybrid: cover fixes recency resolution; score_fn ranks relevance
    within each block; constant-context is preserved."""

    def test_constant_context_preserved(self):
        memories = [{"tag": "backend"}, {"tag": "frontend"}] * 1000
        hv = hybrid_view(memories, BUDGET, score_fn=lambda m: 1.0)
        self.assertLessEqual(len(hv), BUDGET)

    def test_relevance_orders_within_block(self):
        # Three memories, budget 3 -> each its own block, but the per-block
        # ranking still orders by score so the summary head is most-relevant.
        memories = [("a", 1.0), ("b", 5.0), ("c", 3.0)]
        hv = hybrid_view(memories, 3, score_fn=lambda m: m[1])
        # Each block has one memory; the single entry is trivially "ranked".
        for _, ranked in hv:
            self.assertEqual(len(ranked), 1)

    def test_block_members_ranked_by_score(self):
        # Force a multi-memory block (budget 1 over 4 memories -> one size-4 block).
        memories = [("a", 1.0), ("b", 5.0), ("c", 3.0), ("d", 2.0)]
        hv = hybrid_view(memories, 1, score_fn=lambda m: m[1])
        self.assertEqual(len(hv), 1)
        (block, ranked) = hv[0]
        self.assertEqual(block, (0, 4))
        self.assertEqual([m for _, m in ranked], [("b", 5.0), ("c", 3.0), ("d", 2.0), ("a", 1.0)])


if __name__ == "__main__":
    unittest.main()
