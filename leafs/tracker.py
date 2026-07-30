"""ApplicationLog + LessonTracker: application tracking for leaFS.

Stdlib-only. ``ApplicationLog`` appends one JSON object per line to
``applications.jsonl`` (oldest-first); ``LessonTracker`` ties logging to
``LessonStore`` metadata updates (``record_application``) and deprecates
PROVISIONAL lessons whose grace period has expired on failure.

Design notes (see spec frontmatter ``assumptions``):
- log_path is a DIRECTORY; the log file is created on first write, not init.
- ``get_recent_applications`` returns most-recent-first (file is append-order).
- Malformed JSONL lines are skipped, never crash the read.
- Deprecation clears ``grace_until`` (the metadata invariant forbids
  ``grace_until`` on non-PROVISIONAL lessons, and the store rebuilds via
  ``from_dict`` which re-runs that validation).
- The log is bounded by ``max_bytes`` (default 10 MB): when exceeded, the
  oldest lines are dropped to fit the tail under the cap; the most recently
  written line is always retained (spec SECURITY mandate).
- ``apply_lesson`` persists metadata to LESSONS.md BEFORE appending to the
  JSONL audit log; LESSONS.md is authoritative, the JSONL is secondary, so a
  persist failure never leaves an over-stated audit entry.
- File I/O errors are re-raised with operation + path + lesson context.
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Optional

from leafs.core import LessonStore
from leafs.metadata import Status

__all__ = ["ApplicationLog", "LessonTracker"]

_LOG_FILENAME = "applications.jsonl"
_DEFAULT_MAX_BYTES = 10 * 1024 * 1024  # 10 MB


class ApplicationLog:
    """Append-only JSONL log of lesson applications."""

    def __init__(self, log_path: str, max_bytes: int = _DEFAULT_MAX_BYTES) -> None:
        self.log_path: Path = Path(log_path)
        self.log_path.mkdir(parents=True, exist_ok=True)
        self.log_file: Path = self.log_path / _LOG_FILENAME
        # Bound the append-only log to prevent disk exhaustion (spec SECURITY).
        # When the file exceeds max_bytes after an append, oldest lines are
        # dropped until the remaining tail fits under the cap.
        self.max_bytes: int = max_bytes
        # NOTE: the file itself is created lazily on first write, not here.

    def log_application(
        self, lesson_title: str, success: bool, time_saved: int, context: str
    ) -> None:
        """Append one JSON entry (newline-terminated) to the log.

        Raises ``ValueError`` if ``time_saved`` is negative. If the log file
        exceeds ``self.max_bytes`` after the append, oldest lines are pruned
        so the tail fits under the cap (the line just written is always kept).
        """
        if time_saved < 0:
            raise ValueError("time_saved must be non-negative")
        entry = {
            "timestamp": datetime.datetime.now().isoformat(),
            "lesson_title": lesson_title,
            "success": success,
            "time_saved_minutes": time_saved,
            "context": context,
        }
        try:
            with open(self.log_file, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")
        except OSError as e:
            raise OSError(
                f"failed to append application log at {self.log_file} "
                f"for lesson {lesson_title!r}"
            ) from e
        self._enforce_max_bytes(lesson_title)

    def _enforce_max_bytes(self, lesson_title: str) -> None:
        """Drop oldest lines until the file fits under ``self.max_bytes``.

        The most recent line (always the last one written) is never dropped.
        Rewrite is atomic (temp file + ``replace``). No-op if under cap or
        if the file cannot be stat'd.
        """
        try:
            size = self.log_file.stat().st_size
        except OSError:
            # Cannot determine size; leave the file as-is rather than risk
            # dropping data blindly.
            return
        if size <= self.max_bytes:
            return
        try:
            with open(self.log_file, "r", encoding="utf-8") as fh:
                lines = fh.readlines()
            if not lines:
                return
            # Keep the tail whose combined byte size fits under max_bytes;
            # always retain at least the most recent line (lines[-1]).
            kept = [lines[-1]]
            cur_bytes = len(kept[0].encode("utf-8"))
            for line in reversed(lines[:-1]):
                line_bytes = len(line.encode("utf-8"))
                if cur_bytes + line_bytes > self.max_bytes:
                    break
                kept.append(line)
                cur_bytes += line_bytes
            kept.reverse()
            tmp_file = self.log_file.with_name(self.log_file.name + ".tmp")
            with open(tmp_file, "w", encoding="utf-8") as fh:
                fh.writelines(kept)
            tmp_file.replace(self.log_file)
        except OSError as e:
            raise OSError(
                f"failed to prune application log at {self.log_file} "
                f"for lesson {lesson_title!r}"
            ) from e

    def get_recent_applications(self, limit: int = 100) -> list[dict]:
        """Return up to ``limit`` entries, most-recent-first.

        Missing log file → ``[]``. ``limit <= 0`` → ``[]``. Malformed lines
        are skipped silently.
        """
        if not self.log_file.exists():
            return []
        if limit <= 0:
            return []
        entries: list[dict] = []
        try:
            with open(self.log_file, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        parsed = json.loads(line)
                    except (json.JSONDecodeError, ValueError):
                        continue
                    if isinstance(parsed, dict):
                        entries.append(parsed)
        except OSError as e:
            raise OSError(
                f"failed to read application log at {self.log_file}"
            ) from e
        # file is oldest-first; caller wants most-recent-first
        return list(reversed(entries[-limit:]))


class LessonTracker:
    """Tracks lesson applications and reflects them in lesson metadata."""

    def __init__(
        self,
        lesson_store: LessonStore,
        log_path: str,
        max_bytes: Optional[int] = None,
    ) -> None:
        self.store: LessonStore = lesson_store
        # None -> ApplicationLog uses its own _DEFAULT_MAX_BYTES (10 MB).
        self.log: ApplicationLog = (
            ApplicationLog(log_path)
            if max_bytes is None
            else ApplicationLog(log_path, max_bytes=max_bytes)
        )

    def apply_lesson(
        self,
        lesson_title: str,
        success: bool,
        time_saved: int,
        context: str,
        _log: bool = True,
    ) -> bool:
        """Apply one lesson: update + persist metadata, then log it.

        Returns ``False`` (writing no log entry, mutating no state) if the
        lesson is not found. On a failed application of a PROVISIONAL lesson
        whose grace period has expired, the lesson is set to ``Status.DEPRECATED``
        and its ``grace_until`` cleared.

        Ordering: LESSONS.md is the authoritative store, the JSONL audit log
        is secondary — so metadata is persisted FIRST, and the audit entry is
        written only after the store is durably updated. A persist failure
        thus never leaves an over-stated audit entry.
        """
        lesson = self.store.get_lesson(lesson_title)
        if lesson is None:
            return False

        # validate before any side effect (record_application also enforces
        # this, but failing fast here keeps the error path identical to the
        # original log-first behavior for negative time_saved).
        if time_saved < 0:
            raise ValueError("time_saved must be non-negative")

        # (1) update metadata in place
        lesson.metadata.record_application(success, time_saved)

        # (2) persist the authoritative store (writes LESSONS.md)
        self.store.update_lesson_metadata(lesson_title, **lesson.metadata.to_dict())

        # (3) grace-check-on-failure: if a PROVISIONAL + grace-expired lesson
        # failed, deprecate it and clear grace_until. If this changes status,
        # persist again so LESSONS.md stays self-consistent.
        if (
            success is False
            and lesson.metadata.status == Status.PROVISIONAL
            and lesson.metadata.is_grace_expired()
        ):
            lesson.metadata.status = Status.DEPRECATED
            # clear grace_until: the metadata invariant forbids it on
            # non-PROVISIONAL lessons, and update_lesson_metadata rebuilds
            # via from_dict which re-runs __post_init__ validation.
            lesson.metadata.grace_until = None
            self.store.update_lesson_metadata(
                lesson_title, **lesson.metadata.to_dict()
            )

        # (4) NOW log the application (secondary audit trail). Written only
        # after the store is durably updated, so the log never over-states.
        # _log=False lets apply_many batch the store write and defer audit
        # entries until after the flush (preserves the invariant in a txn; #3).
        if _log:
            self.log.log_application(lesson_title, success, time_saved, context)
        return True

    def get_lesson_statistics(self, lesson_title: str) -> Optional[dict]:
        """Return a stats dict for the lesson, or ``None`` if not found.

        ``status`` and ``confidence`` are emitted as their enum ``.name``
        strings (consistent with ``LessonMetadata.to_dict``) so the result is
        JSON-serializable.
        """
        lesson = self.store.get_lesson(lesson_title)
        if lesson is None:
            return None
        m = lesson.metadata
        return {
            "applied_count": m.applied_count,
            "success_count": m.success_count,
            "total_attempts": m.total_attempts,
            "success_rate": m.success_rate,
            "time_saved_minutes": m.time_saved_minutes,
            "status": m.status.name,
            "confidence": m.confidence.name,
        }
