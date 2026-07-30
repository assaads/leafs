"""MetricsCollector for the leaFS standalone package (Phase 5).

Aggregates lesson-store state into a single metrics dict and exports it in two
formats:

  * JSON            -- full 9-key snapshot (``export_json``).
  * Prometheus      -- classic Node Exporter textfile format with 7 metric
                       families, all TYPE gauge (``export_prometheus``).

Stdlib-only. Prometheus output follows the standard textfile collector
contract: each metric family emits ``# HELP`` then ``# TYPE`` then a bare
``name value`` line, families separated by a blank line.
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any

from leafs.core import LessonStore
from leafs.metadata import Status

__all__ = ["MetricsCollector"]


# Prometheus metric family descriptors: (metric_name, help_text). The 7
# families required by the spec -- deprecated / provisional /
# created_last_7_days / total_time_saved are JSON-only by design.
_PROMETHEUS_METRICS: tuple[tuple[str, str], ...] = (
    ("leafs_total_lessons", "Total number of lessons in the store"),
    ("leafs_active_lessons", "Number of active lessons"),
    ("leafs_status_stale_lessons", "Number of lessons whose status is STALE"),
    ("leafs_total_applications", "Total lesson applications recorded"),
    ("leafs_time_saved_minutes", "Total time saved in minutes"),
    ("leafs_avg_success_rate", "Average success rate across lessons"),
    ("leafs_last_updated", "Last metrics update (unix timestamp)"),
)

# Window for ``lessons_created_last_7_days`` (inclusive, in days).
_RECENT_WINDOW_DAYS = 7


class MetricsCollector:
    """Aggregate lesson-store state into metrics + exporters.

    ``status_stale_lessons`` (JSON; prometheus ``leafs_status_stale_lessons``)
    counts lessons whose ``status == Status.STALE`` -- a status-distribution
    view, parallel to ``active``/``deprecated``. It is NOT the time-based
    ``is_stale()`` detection (that is the review engine's job). The JSON key
    ``stale_lessons`` is a deprecated alias.
    """

    def __init__(self, lesson_store: LessonStore) -> None:
        self.store = lesson_store

    # ------------------------------------------------------------------ #
    # aggregation
    # ------------------------------------------------------------------ #
    def collect_metrics(self) -> dict[str, Any]:
        """Return a 10-key metrics snapshot (9 canonical keys + deprecated alias).

        Keys: ``total_lessons``, ``active_lessons``, ``status_stale_lessons``
        (alias ``stale_lessons``),
        ``deprecated_lessons``, ``total_applications``,
        ``total_time_saved_minutes``, ``average_success_rate``,
        ``lessons_created_last_7_days``, ``last_updated`` (ISO 8601 string).
        """
        lessons = self.store.get_all_lessons()

        total_applications = sum(l.metadata.applied_count for l in lessons)
        total_time_saved = sum(l.metadata.time_saved_minutes for l in lessons)
        avg_success_rate = (
            sum(l.metadata.success_rate for l in lessons) / len(lessons)
            if lessons
            else 0.0
        )
        created_recent = sum(
            1 for l in lessons if _within_last_n_days(l.metadata.created_at, _RECENT_WINDOW_DAYS)
        )

        return {
            "total_lessons": len(lessons),
            "active_lessons": _count_status(lessons, Status.ACTIVE),
            "status_stale_lessons": _count_status(lessons, Status.STALE),
            # Deprecated alias kept for one release so JSON consumers don't
            # break; same value as status_stale_lessons. See deferred-work #1.
            "stale_lessons": _count_status(lessons, Status.STALE),
            "deprecated_lessons": _count_status(lessons, Status.DEPRECATED),
            "total_applications": total_applications,
            "total_time_saved_minutes": total_time_saved,
            "average_success_rate": avg_success_rate,
            "lessons_created_last_7_days": created_recent,
            "last_updated": datetime.datetime.now().isoformat(),
        }

    # ------------------------------------------------------------------ #
    # exporters
    # ------------------------------------------------------------------ #
    def export_json(self, output_path: str) -> str:
        """Write ``collect_metrics()`` as JSON to ``output_path``.

        Parent directories are created (``exist_ok=True``). Returns
        ``output_path``.
        """
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = self.collect_metrics()
        try:
            path.write_text(json.dumps(payload, indent=2))
        except OSError as e:
            raise OSError(f"Failed to write metrics to {output_path}") from e
        return output_path

    def export_prometheus(self, output_path: str) -> str:
        """Write a Prometheus textfile-format snapshot to ``output_path``.

        Emits the 7 spec metric families, each as ``# HELP`` then ``# TYPE``
        then a bare ``name value`` line, families separated by a blank line.
        ``leafs_last_updated`` is a UNIX timestamp (int seconds). Parent
        directories are created. Returns ``output_path``.
        """
        metrics = self.collect_metrics()
        # Map metric keys to their prometheus value form. last_updated is
        # converted from the ISO 8601 string to a unix-seconds integer; all
        # others are emitted as-is (ints/floats).
        value_by_metric = {
            "leafs_total_lessons": metrics["total_lessons"],
            "leafs_active_lessons": metrics["active_lessons"],
            "leafs_status_stale_lessons": metrics["status_stale_lessons"],
            "leafs_total_applications": metrics["total_applications"],
            "leafs_time_saved_minutes": metrics["total_time_saved_minutes"],
            "leafs_avg_success_rate": metrics["average_success_rate"],
            "leafs_last_updated": int(
                datetime.datetime.fromisoformat(metrics["last_updated"]).timestamp()
            ),
        }

        blocks: list[str] = []
        for name, help_text in _PROMETHEUS_METRICS:
            blocks.append(
                f"# HELP {name} {help_text}\n"
                f"# TYPE {name} gauge\n"
                f"{name} {value_by_metric[name]}"
            )
        text = "\n\n".join(blocks) + "\n"

        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.write_text(text)
        except OSError as e:
            raise OSError(f"Failed to write metrics to {output_path}") from e
        return output_path


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _count_status(lessons: list, status: Status) -> int:
    """Count lessons whose ``metadata.status`` equals ``status``."""
    return sum(1 for l in lessons if l.metadata.status == status)


def _within_last_n_days(created_at: str | None, days: int) -> bool:
    """True iff ``created_at`` parses as YYYY-MM-DD and is within the last ``days``.

    ``None`` / unparseable ``created_at`` → False (not counted). The window is
    inclusive of the boundary (a lesson created exactly ``days`` ago counts).
    """
    if not created_at:
        return False
    try:
        created = datetime.date.fromisoformat(created_at)
    except (ValueError, TypeError):
        return False
    age_days = (datetime.date.today() - created).days
    return 0 <= age_days <= days
