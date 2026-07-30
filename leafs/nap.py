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
    """Write ``summary`` for block [lo, hi) and return True if it is no longer buildable."""
    journal.build_summary(lo, hi, compressor=lambda _lo, _hi, _recs: summary)
    return (lo, hi) not in journal.buildable()
