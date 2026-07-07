"""Review engine for the leaFS standalone package (Phase 4).

Provides :class:`LessonReviewer` -- knowledge-maintenance analysis over a
:class:`~leafs.core.LessonStore`: stale-lesson detection, near-duplicate
discovery, recurring imperative-pattern extraction, and a consolidated
markdown review report.

Stdlib-only. See spec assumptions (phase-4) for the autonomous decisions
made around ``days_inactive`` for unknown dates, case-insensitive duplicate
comparison, and exact-match pattern counting.
"""

from __future__ import annotations

import datetime
import difflib
import os
import re
from typing import Optional

from leafs.core import Lesson, LessonStore

__all__ = ["LessonReviewer"]

# Imperative phrases: "Always ... .", "Never ... !", etc.  Verbatim from the
# spec -- a single capturing group around the imperative lead word.  We use
# finditer (not findall) so we can read the FULL match text rather than just
# the captured group.
_IMPERATIVE_RE = re.compile(
    r"\b(Always|Never|Use|Avoid|Check|Ensure|Remember) [^.!?]*[.!?]"
)


def _days_since(date_str: Optional[str]) -> Optional[int]:
    """Whole days between ``date_str`` (YYYY-MM-DD) and today.

    Returns ``None`` when ``date_str`` is ``None`` or unparseable -- mirrors
    :meth:`LessonMetadata.is_stale`, which treats both as "date unknown".
    """
    if not date_str:
        return None
    try:
        last = datetime.date.fromisoformat(date_str)
    except (TypeError, ValueError):
        return None
    return (datetime.date.today() - last).days


class LessonReviewer:
    """Knowledge-maintenance analyzer over a :class:`LessonStore`.

    The reviewer is a read-only view: it never mutates the store.  All four
    methods are deterministic given the store contents and their parameters.
    """

    def __init__(self, lesson_store: LessonStore) -> None:
        """Initialize with a LessonStore reference (not a copy)."""
        self.store: LessonStore = lesson_store

    # ---- analyses -----------------------------------------------------

    def find_stale_lessons(self, days_threshold: int = 30) -> list[dict]:
        """Return ACTIVE lessons not applied within ``days_threshold`` days.

        Each entry is ``{title, last_applied, days_inactive}``.  Staleness is
        delegated to :meth:`LessonMetadata.is_stale` (so non-ACTIVE lessons
        are never stale).  ``days_inactive`` is ``None`` when ``last_applied``
        is missing or unparseable.
        """
        results: list[dict] = []
        for lesson in self.store.get_all_lessons():
            if not lesson.metadata.is_stale(days_threshold):
                continue
            last = lesson.metadata.last_applied
            results.append(
                {
                    "title": lesson.title,
                    "last_applied": last,
                    "days_inactive": _days_since(last),
                }
            )
        return results

    def find_duplicates(self, similarity_threshold: float = 0.7) -> list[dict]:
        """Return lesson pairs whose average (title+content) ratio meets threshold.

        Comparison is case-insensitive (both sides lowered).  ``similarity``
        is returned as a percentage in ``[0, 100]`` rounded to 1 decimal;
        ``similarity_threshold`` is a fraction in ``[0, 1]``.  Compares all
        ``n`` choose 2 pairs.  ``lesson1``/``lesson2`` are the lesson titles.

        Performance: a cheap length-bound pre-filter skips any pair whose
        *proven upper bound* on the averaged ratio is below ``similarity_threshold``,
        avoiding the expensive ``SequenceMatcher.ratio()`` call for pairs that
        cannot possibly qualify (spec perf line 566: <5s for 1000 lessons).
        The bound is a mathematical maximum, so this never drops a true
        duplicate -- pairs that survive the filter are scored identically to
        before (byte-for-byte results unchanged).
        """
        lessons = self.store.get_all_lessons()
        # Pre-compute lowercased title/content once -- used by the cheap
        # length-bound pre-filter (the actual ratio is still computed by
        # _pair_similarity on the same lowercased strings).
        lowered_titles = [lk.title.lower() for lk in lessons]
        lowered_contents = [lk.content.lower() for lk in lessons]
        results: list[dict] = []
        for i in range(len(lessons)):
            for j in range(i + 1, len(lessons)):
                a, b = lessons[i], lessons[j]
                # Cheap pre-filter: the mean ratio cannot exceed the mean of
                # the per-component upper bounds.  Skip pairs that provably
                # can't reach the threshold.  Never drops a true duplicate.
                title_ub = self._ratio_upper_bound(
                    lowered_titles[i], lowered_titles[j]
                )
                content_ub = self._ratio_upper_bound(
                    lowered_contents[i], lowered_contents[j]
                )
                if (title_ub + content_ub) / 2 < similarity_threshold:
                    continue
                ratio = self._pair_similarity(a, b)
                if ratio >= similarity_threshold:
                    results.append(
                        {
                            "lesson1": a.title,
                            "lesson2": b.title,
                            "similarity": round(ratio * 100, 1),
                        }
                    )
        return results

    @staticmethod
    def _ratio_upper_bound(s1: str, s2: str) -> float:
        """Proven upper bound on ``difflib.SequenceMatcher(None, s1, s2).ratio()``.

        ``ratio() == 2*M / (len(s1) + len(s2))`` where ``M`` is the total
        matched-character count and ``M <= min(len(s1), len(s2))``.  Hence for
        non-empty unequal-length strings ``ratio() <= 2*min/(sum)``.  Both
        empty -> ratio 1.0; exactly one empty -> ratio 0.0.  This is a true
        upper limit, so comparing it against a threshold is a safe filter.
        """
        la, lb = len(s1), len(s2)
        if la == 0 and lb == 0:
            return 1.0
        if la == 0 or lb == 0:
            return 0.0
        return (2.0 * min(la, lb)) / (la + lb)

    @staticmethod
    def _pair_similarity(a: Lesson, b: Lesson) -> float:
        """Mean of title and content SequenceMatcher ratios (case-insensitive)."""
        title_ratio = difflib.SequenceMatcher(
            None, a.title.lower(), b.title.lower()
        ).ratio()
        content_ratio = difflib.SequenceMatcher(
            None, a.content.lower(), b.content.lower()
        ).ratio()
        return (title_ratio + content_ratio) / 2

    def extract_patterns(self, min_occurrences: int = 3) -> list[dict]:
        """Return imperative phrases occurring >= ``min_occurrences`` times.

        Scans the combined content of every lesson for phrases matching the
        spec regex (``Always|Never|Use|Avoid|Check|Ensure|Remember ...``).
        Phrases are counted by exact case-sensitive match (matches are
        stripped before keying).  Sorted by ``occurrences`` descending.
        """
        counts: dict[str, int] = {}
        for lesson in self.store.get_all_lessons():
            for m in _IMPERATIVE_RE.finditer(lesson.content):
                phrase = m.group().strip()
                counts[phrase] = counts.get(phrase, 0) + 1
        results = [
            {"pattern": phrase, "occurrences": n}
            for phrase, n in counts.items()
            if n >= min_occurrences
        ]
        results.sort(key=lambda d: d["occurrences"], reverse=True)
        return results

    # ---- report -------------------------------------------------------

    def generate_review_report(
        self,
        output_path: str,
        stale_days: int = 30,
        dup_threshold: float = 0.7,
        pat_min: int = 3,
    ) -> str:
        """Run all three analyses and write a markdown report.

        Uses sensible defaults (stale 30d, duplicates 0.7, patterns 3) that
        callers may override -- the leaFS facade forwards the matching
        ``config['review']`` keys here so config edits actually take effect.
        Returns ``output_path``.  The report has sections: Summary, Stale
        Lessons, Potential Duplicates, Recurring Patterns, Recommendations
        (recommendations are derived from the analysis counts, not hardcoded).
        """
        stale = self.find_stale_lessons(stale_days)
        duplicates = self.find_duplicates(dup_threshold)
        patterns = self.extract_patterns(pat_min)
        total = len(self.store.get_all_lessons())

        lines: list[str] = [
            "# leaFS Review Report",
            "",
            f"**Generated:** {datetime.datetime.now().isoformat()}",
            "",
            "## Summary",
            f"- Total lessons: {total}",
            f"- Stale lessons: {len(stale)}",
            f"- Potential duplicate pairs: {len(duplicates)}",
            f"- Recurring patterns: {len(patterns)}",
            "",
            "## Stale Lessons",
        ]
        if stale:
            for s in stale:
                lines.append(
                    f"- {s['title']} (last applied: {s['last_applied']}, "
                    f"days inactive: {s['days_inactive']})"
                )
        else:
            lines.append("- _none_")

        lines.append("")
        lines.append("## Potential Duplicates")
        if duplicates:
            for d in duplicates:
                lines.append(
                    f"- {d['lesson1']} <-> {d['lesson2']} "
                    f"(similarity: {d['similarity']}%)"
                )
        else:
            lines.append("- _none_")

        lines.append("")
        lines.append("## Recurring Patterns")
        if patterns:
            for p in patterns:
                lines.append(f"- {p['pattern']} ({p['occurrences']} occurrences)")
        else:
            lines.append("- _none_")

        lines.append("")
        lines.append("## Recommendations")
        recs = self._recommendations(
            stale_count=len(stale),
            duplicate_count=len(duplicates),
            pattern_count=len(patterns),
        )
        lines.extend(recs)

        text = "\n".join(lines) + "\n"
        # Ensure parent dir exists (spec error-handling line 578) -- a missing
        # parent would otherwise raise an unhelpful bare FileNotFoundError.
        parent = os.path.dirname(output_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        try:
            with open(output_path, "w") as f:
                f.write(text)
        except OSError as e:
            raise OSError(
                f"Failed to write review report to {output_path}: {e}"
            ) from e
        return output_path

    @staticmethod
    def _recommendations(
        *, stale_count: int, duplicate_count: int, pattern_count: int
    ) -> list[str]:
        """Build actionable recommendation bullets derived from the counts."""
        recs: list[str] = []
        if stale_count > 0:
            recs.append(
                f"- Review {stale_count} stale lesson(s) for deletion or refresh."
            )
        if duplicate_count > 0:
            recs.append(f"- Merge {duplicate_count} duplicate pair(s).")
        if pattern_count > 0:
            recs.append(
                f"- Promote {pattern_count} recurring pattern(s) to rules."
            )
        if not recs:
            recs.append("- Knowledge base is healthy -- no action needed.")
        return recs
