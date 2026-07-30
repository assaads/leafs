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

from datetime import datetime, timezone
from typing import Callable, Optional

from leafs.cover import cover
from leafs.journal import MemoryJournal

__all__ = ["TemporalRetriever", "default_score", "leafs_score", "DEFAULT_BUDGET"]

# The summary compressor is injectable via MemoryJournal.build_summary(lo, hi,
# compressor). Tests pass a fake; production passes the agent's nap line. The
# tool owns structure (cover/journal); the model owns semantics (the summary).

DEFAULT_BUDGET = 96


def leafs_score(memory: dict, active_domains: Optional[list] = None) -> float:
    """Relevance score mirroring ``scripts.lib.retrieval.score_learning``'s
    weights, adapted to the journal record shape ``{i, ts, text, tags}``.

    Weights (match score_learning): domain match +2.0 each; confidence default
    0.5 x 0.5; recency bonus from ``ts`` (recent <7d: +0.5, <30d: +0.2).
    Journal records carry no scope/recurrence/type/quality, so those terms
    default to zero -- wiring richer metadata into the journal is a later task.
    """
    score = 0.0
    tags = memory.get("tags", []) or []
    if active_domains:
        for d in active_domains:
            if d in tags:
                score += 2.0
    # confidence factor (journal records have none -> default 0.5)
    score += 0.5 * 0.5
    # recency bonus from ts
    ts = memory.get("ts", "") or ""
    if ts:
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            # Seeded records carry date-only ``ts`` (e.g. "2026-01-01") which
            # fromisoformat parses as a NAIVE datetime. aware-minus-naive raises
            # TypeError (caught below), silently dropping the recency bonus for
            # ALL seeded records. Treat naive as UTC before the subtraction.
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            days_old = (datetime.now(timezone.utc) - dt).days
            if days_old < 7:
                score += 0.5
            elif days_old < 30:
                score += 0.2
        except (ValueError, TypeError):
            pass
    return score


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
        self.score = score or leafs_score

    def context(self, active_domains: Optional[list] = None,
                part: int = 0, T: Optional[int] = None,
                page_size: Optional[int] = None) -> str:
        """Return <= ``page_size`` lines for page ``part``, as-of snapshot ``T``.

        ``T`` freezes the effective log length so a concurrent append cannot
        shift block boundaries between calls with the same ``T``. Without ``T``,
        the live length is used. Each block renders as one line (size-1 = raw
        memory; larger = built summary, else the highest-scoring draft head).
        """
        snapshot_T = T if T is not None else len(self.j)
        if snapshot_T == 0:
            return ""
        # Read once and slice, not per-index: each ``self.j.read(i)`` is O(i)
        # (it walks the log from the top), so the per-block comprehension was
        # O(T**2) over the page. ``read_all()`` skips corrupt lines exactly as
        # ``read(i)`` does, so ``read_all()[i]`` == ``read(i)``.
        memories = self.j.read_all()
        # E2: a caller-supplied ``T`` may overshoot the actual valid-record
        # count (``read_all`` can be shorter than ``T`` once corrupt lines are
        # skipped, or the caller simply passes T > len). ``cover(snapshot_T,
        # ...)`` would then yield trailing blocks whose member slice is empty
        # -> ``max(members, ...)`` raised ValueError. Clamp snapshot_T to the
        # real record count so snapshot/part semantics for the valid range are
        # unchanged and context() never crashes.
        if len(memories) < snapshot_T:
            snapshot_T = len(memories)
        if snapshot_T == 0:
            return ""
        memories = memories[:snapshot_T]
        # E9: ``page_size or self.budget`` treated ``page_size=0`` as falsy and
        # fell through to the full budget. Only ``None`` means "use budget"; a
        # non-positive page size yields an empty context.
        page = self.budget if page_size is None else page_size
        if page <= 0:
            return ""
        blocks = cover(snapshot_T, self.budget)
        start = part * page
        page_blocks = blocks[start:start + page]
        members_by_block = {
            (lo, hi): memories[lo:min(hi, snapshot_T)]
            for lo, hi in page_blocks
        }
        lines: list[str] = []
        for lo, hi in page_blocks:
            members = members_by_block[(lo, hi)]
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
