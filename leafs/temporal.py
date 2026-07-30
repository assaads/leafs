"""TemporalRetriever -- (C) Hybrid retrieval: cover (recency) x score (relevance).

``cover()`` fixes HOW MUCH detail each age-band gets (a constant-size window
whose resolution decays toward the past). A relevance scorer fixes WHICH
memory heads each block's summary (most relevant first) -- this is where
leafs' domain-match / confidence scoring plugs in. The result is a
constant-size context regardless of store size, with the most-relevant recent
context on top.

Stdlib-only. ``score`` is injectable so the plugin can pass its real
``scripts/lib/retrieval.py:score_learning``; the package ships a default.
"""

from __future__ import annotations

from typing import Callable, Optional

from leafs.cover import cover
from leafs.journal import MemoryJournal

__all__ = ["TemporalRetriever", "default_score", "DEFAULT_BUDGET"]

DEFAULT_BUDGET = 96


def default_score(memory: dict, active_domains: Optional[list] = None) -> float:
    """A leafs-flavored relevance score (mirrors score_learning's weights).

    Domain/tag match is the dominant signal; raw memories carry a ``tags``
    list (not ``domains``), so we match against ``tags``.
    """
    score = 0.0
    tags = memory.get("tags") or []
    if active_domains:
        for domain in active_domains:
            if domain in tags:
                score += 2.0
    return score


class TemporalRetriever:
    """Fuse the temporal cover with relevance scoring into a constant-size view."""

    def __init__(
        self,
        journal: MemoryJournal,
        budget: int = DEFAULT_BUDGET,
        score: Optional[Callable[[dict, Optional[list]], float]] = None,
    ) -> None:
        self.j = journal
        self.budget = budget
        self.score = score or default_score

    def context(self, active_domains: Optional[list] = None) -> str:
        """Return <= ``budget`` lines: the hybrid constant-size context.

        Each block renders as one line. Size-1 blocks render the raw memory;
        larger blocks render their built summary if present, else the
        highest-scoring member (the would-be summary head) marked as a draft.
        """
        t = len(self.j)
        if t == 0:
            return ""
        memories = self.j.read_all()  # O(T) single pass
        lines: list[str] = []
        for lo, hi in cover(t, self.budget):
            members = memories[lo:min(hi, t)]
            if len(members) == 1:
                lines.append(_render(members[0], lo))
            else:
                summary = self.j.get_summary(lo, hi)
                if summary:
                    lines.append(f"[#{lo}-{hi - 1}] {summary}")
                else:
                    head = max(members, key=lambda m: self.score(m, active_domains))
                    lines.append(_render(head, lo, draft=True, group=(lo, hi)))
        return "\n".join(lines)

    def hybrid_blocks(
        self, active_domains: Optional[list] = None
    ) -> list[tuple[tuple[int, int], list[dict]]]:
        """Return ``[(block, members ranked most-relevant-first)]`` for inspection/zoom."""
        t = len(self.j)
        if t == 0:
            return []
        memories = self.j.read_all()
        out: list[tuple[tuple[int, int], list[dict]]] = []
        for lo, hi in cover(t, self.budget):
            members = memories[lo:min(hi, t)]
            members.sort(key=lambda m: self.score(m, active_domains), reverse=True)
            out.append(((lo, hi), members))
        return out


def _render(memory: dict, i: int, draft: bool = False, group=None) -> str:
    """Render one memory as a single context line, surfacing its tags."""
    tags = memory.get("tags") or []
    tag_str = (" ".join(f"[{t}]" for t in tags) + " ") if tags else ""
    suffix = " (draft summary head)" if draft else ""
    if group:
        prefix = f"[#{group[0]}-{group[1] - 1}] "
    else:
        prefix = f"[#{i}] "
    return f"{prefix}{tag_str}{memory.get('text', '')}{suffix}"
