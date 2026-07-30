"""Temporal cover -- a constant-size memory context via recency-decaying tiling.

This module ports the *cover* algorithm from OptMem (VictorTaelin/OptMem) into
leaFS' style. It renders an unbounded, append-only memory log into a
**fixed-size** context window whose resolution decays with age: recent
memories appear verbatim (one line each); ancient ones collapse into
progressively coarser summaries.

The contract is purely combinatorial -- no scoring, no embeddings, no LLM call::

    cover(T, budget) -> a tiling of [0, T) by <= `budget` aligned
                        power-of-two blocks, finest near T (the present).

Guarantees (asserted by ``tests/test_cover.py``):

  * ``len(cover(T, B)) <= B``                 for every T >= 0
  * the blocks tile ``[0, T)`` exactly        -- no gaps, no overlaps
  * every block is power-of-two aligned        -- ``size == 2**k`` and ``lo % size == 0``
  * resolution is monotonic toward now         -- newer blocks are never larger
  * appending one memory adds O(log T) work    -- never more than ~16 new merges

Because block sizes are powers of two, doubling the log length does not add a
single line to the context -- it merely doubles the size of the oldest block.
That is the "constant-context" property this spike exists to demonstrate, and
the foundation of the planned **(C) Hybrid** retrieval design: a global
temporal tree for *recency resolution* fused with leaFS' existing
domain/confidence scoring for *relevance*.

Algorithm source: OptMem ``memo`` (github.com/VictorTaelin/OptMem). The
algorithm itself is not copyrightable; this is an independent re-implementation.
"""

from __future__ import annotations

from typing import Callable, Sequence, TypeVar

__all__ = [
    "cover",
    "tile",
    "buildable_blocks",
    "new_pending_on_append",
    "block_size",
    "block_age",
    "view",
    "hybrid_view",
]

M = TypeVar("M")


def tile(T: int, alpha: float) -> list[tuple[int, int]]:
    """Tile ``[0, T)`` with aligned power-of-two blocks.

    Keep a block of size ``S`` whole iff ``S <= alpha * age`` where
    ``age = T - lo`` (how far the block's start sits from the present ``T``).
    A block that overshoots ``T`` is always split. Larger ``alpha`` -> coarser
    tiling -> fewer blocks. Returns blocks sorted ascending by ``lo``.

    This is the parameterized family; :func:`cover` binary-searches ``alpha`` to
    hit a line budget exactly.
    """
    if T <= 0:
        return []
    # Smallest power of two >= T: the root block that spans the whole log.
    root = 1
    while root < T:
        root *= 2
    out: list[tuple[int, int]] = []
    stack: list[tuple[int, int]] = [(0, root)]
    while stack:
        lo, hi = stack.pop()
        if lo >= T:
            continue
        size = hi - lo
        if size > 1 and (hi > T or size > alpha * (T - lo)):
            mid = (lo + hi) // 2
            # Push [lo, mid) last so it is processed first (stack = LIFO);
            # order within a level does not affect the final sorted output.
            stack.append((mid, hi))
            stack.append((lo, mid))
        else:
            out.append((lo, hi))
    out.sort()
    return out


def cover(T: int, budget: int) -> list[tuple[int, int]]:
    """The blocks ``wake`` prints: at most ``budget`` of them, finest near ``T``.

    Finds ``alpha`` by 60-step binary search so ``len(tile(T, alpha)) <= budget``,
    then spends any leftover budget splitting blocks to fill the budget as
    fully as possible. Leftover budget goes to the **rightmost splittable
    block** (nearest the present), where extra detail is worth most -- this
    preserves the monotonic-resolution invariant because every block to its
    right is already size-1 (verbatim).

    Guarantees ``len(result) <= budget`` for every ``T``. If ``T <= budget``
    every memory gets its own size-1 block (full fidelity, no summarizing).
    """
    if T <= 0:
        return []
    if T <= budget:
        # Fewer memories than the budget: one block per memory, verbatim.
        return [(i, i + 1) for i in range(T)]
    lo, hi = 0.0, 1.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if len(tile(T, mid)) > budget:
            lo = mid
        else:
            hi = mid
    out = tile(T, hi)
    # alpha alone can undershoot the budget (block sizes are quantized to
    # powers of two). Spend what is left refining the present.
    while len(out) < budget:
        idx = max(
            (i for i, b in enumerate(out) if (b[1] - b[0]) > 1),
            default=None,
        )
        if idx is None:
            break  # every block is already size 1 -- cannot refine further
        blo, bhi = out[idx]
        mid = (blo + bhi) // 2
        out[idx : idx + 1] = [(blo, mid), (mid, bhi)]
    return out


def buildable_blocks(T: int) -> list[tuple[int, int]]:
    """Every aligned power-of-two block of size >= 2 that fits in ``[0, T)``.

    These are the summaries a *full* summary tree over ``T`` memories would
    contain (size-2 blocks at the bottom, size-4 above them, ...). Used to bound
    the work an append creates: going from ``T`` to ``T + 1`` can complete at
    most ~``log2(T)`` new blocks, which is what makes on-the-spot ``nap``-style
    compression cheap rather than a nightly rebuild.
    """
    blocks: list[tuple[int, int]] = []
    size = 2
    while size <= T:
        for k in range(T // size):
            blocks.append((k * size, (k + 1) * size))
        size *= 2
    return blocks


def new_pending_on_append(T: int) -> list[tuple[int, int]]:
    """Blocks that become buildable when memory ``#T`` (0-based) is appended.

    A new memory at position ``T`` (memory count becomes ``n = T + 1``) completes
    exactly the power-of-two blocks *ending* at ``n`` whose size divides ``n``:
    ``[n - 2**k, n)`` for each ``k`` with ``2**k | n``. That set is one block per
    trailing zero bit of ``n`` (its 2-adic valuation), so the count is
    ``<= log2(n)`` -- asserted ``<= 16`` in the test suite for any realistic
    store. Computed directly in ``O(log n)`` (no full-list rebuild), which is why
    the work-spike test can sweep a large range cheaply.
    """
    n = T + 1  # memory count after appending #T; the new blocks all end at n
    out: list[tuple[int, int]] = []
    size = 2
    while size <= n:
        if n % size == 0:  # block [n - size, n) is power-of-two aligned
            out.append((n - size, n))
            size *= 2
        else:
            break  # divisibility by 2**k is consecutive in k: once it fails, it stays failing
    return out


def block_size(block: tuple[int, int]) -> int:
    """Width of a block (its resolution: 1 = verbatim, N = shares one summary)."""
    return block[1] - block[0]


def block_age(block: tuple[int, int], T: int) -> int:
    """How far a block's start sits from the present ``T`` (``T - lo``)."""
    return T - block[0]


def view(memories: Sequence[M], budget: int) -> list[tuple[tuple[int, int], list[M]]]:
    """Render ``memories`` under a ``budget``-line reading window.

    Returns ``[(block, [memories in the block]), ...]`` -- the constant-size
    context. Each memory appears in exactly one block; a block's size encodes
    its *resolution* (size 1 = verbatim, size N = these N memories share one
    summary line in the full design). ``len(result) <= budget`` regardless of
    how many memories exist.
    """
    blocks = cover(len(memories), budget)
    return [((lo, hi), list(memories[lo:hi])) for (lo, hi) in blocks]


def hybrid_view(
    memories: Sequence[M],
    budget: int,
    score_fn: Callable[[M], float],
) -> list[tuple[tuple[int, int], list[tuple[int, M]]]]:
    """(C) Hybrid retrieval spike: temporal cover for *recency*, score_fn for
    *relevance*, fused at retrieval time.

    The cover fixes **how much detail** each age-band gets (the constant-size
    window). ``score_fn`` fixes **which memory heads** each block's summary --
    most relevant first -- which is where leaFS' existing
    domain-match / confidence / recurrence scoring plugs in (see
    ``scripts/lib/retrieval.py:score_learning``).

    In the full plan, each block's single summary line is produced by the agent
    (``nap``-style LLM compression) over the ``score_fn``-ranked memories. This
    spike only returns the cover with per-block relevance ranking to show the
    fusion shape and that the constant-context guarantee is preserved.

    Returns ``[(block, [(index, memory), ...] most-relevant-first]), ...]``.
    """
    blocks = cover(len(memories), budget)
    fused: list[tuple[tuple[int, int], list[tuple[int, M]]]] = []
    for lo, hi in blocks:
        indexed = list(enumerate(memories[lo:hi], start=lo))
        indexed.sort(key=lambda im: score_fn(im[1]), reverse=True)
        fused.append(((lo, hi), indexed))
    return fused
