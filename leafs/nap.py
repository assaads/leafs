"""nap -- agent-driven summary compression (CLI-instructed, synchronous).

The agent compresses a block into one <= SUMMARY_CHARS line before its next
action. Nothing runs in the background (OptMem's proven contract). The tool
owns structure (cover/journal/buildable); the model owns semantics (the best
summary line).
"""
from __future__ import annotations

from leafs.journal import SUMMARY_CHARS

__all__ = ["nap_prompt", "apply_nap"]


def nap_prompt(lo: int, hi: int, remaining: int) -> str:
    """Instruction the agent follows to compress block [lo, hi)."""
    return (
        f"Compress lessons #{lo}-{hi - 1} into one line of at most {SUMMARY_CHARS} "
        "characters. Keep what has lasting effect, drop what does not. Invent nothing.\n\n"
        f"{remaining} compression(s) remain after this one.\n"
        f"Run: leafs nap {lo}-{hi - 1} \"<your line>\""
    )


def apply_nap(journal, lo: int, hi: int, summary: str) -> bool:
    """Write ``summary`` for block [lo, hi) and return True if it is no longer
    buildable; return False if the block is rejected or the build fails.

    Children-ready guard: a parent block (size > 2) requires both child
    summaries to already be built; ``build_summary`` would otherwise feed the
    compressor EMPTY child summaries and create a parent without children
    (violating the dense-prefix invariant). Size-2 blocks have size-1
    raw-memory children that always exist, so they remain always-compressible
    (bottom-up ``nap-next`` still works).

    A ``build_summary`` exception (out-of-order, misaligned, compressor error)
    is swallowed and reported as ``False`` rather than propagating -- the CLI's
    ``rejected`` branch depends on a boolean.

    An empty/whitespace summary is rejected up front: otherwise
    ``build_summary`` writes a header-only record whose ``get_summary`` returns
    the storage header as the summary text, and the block can never be rebuilt
    (``level_count`` already counts it built) -- permanently bricked.
    """
    if not summary or not str(summary).strip():
        return False
    if hi - lo > 2:
        mid = (lo + hi) // 2
        if journal.get_summary(lo, mid) is None or journal.get_summary(mid, hi) is None:
            return False
    try:
        journal.build_summary(lo, hi, compressor=lambda _lo, _hi, _recs: summary)
    except Exception:
        return False
    return (lo, hi) not in journal.buildable()
