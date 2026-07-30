"""recall -- on-demand full-log search over the MemoryJournal.

leafs' scoring is richer than OptMem's regex, so ``recall`` scores + ranks
rather than regex-scanning. Returns memories whose text/tags match the query,
ranked by relevance (highest first), capped.
"""
from __future__ import annotations

from typing import Optional

from leafs.temporal import leafs_score

__all__ = ["recall"]


def recall(journal, query: str, active_domains: Optional[list] = None,
           cap: int = 96) -> list[dict]:
    """Return memories matching ``query`` (substring on text+tags), ranked by
    ``leafs_score`` and capped at ``cap``. An empty/blank query returns all
    memories ranked (no filter)."""
    # E8: a negative cap must not become end-relative slicing (hits[:-1]
    # returned all-but-one). Clamp to >= 0 before slicing.
    cap = max(0, int(cap))
    terms = [w for w in (query or "").lower().split() if w]
    hits: list[dict] = []
    for m in journal.read_all():
        hay = (str(m.get("text", "")) + " " + " ".join(m.get("tags", []) or [])).lower()
        if not terms or any(t in hay for t in terms):
            hits.append(m)
    hits.sort(key=lambda m: leafs_score(m, active_domains), reverse=True)
    return hits[:cap]
