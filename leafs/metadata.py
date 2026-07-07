"""LessonMetadata dataclass + enums for the leaFS standalone package.

The foundational schema all other components (store, tracker, reviewer,
metrics, integration) depend on. Stdlib-only.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import date
from typing import Any, ClassVar


class Confidence(enum.Enum):
    """Confidence level auto-derived from success history."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class Status(enum.Enum):
    """Lifecycle status of a lesson."""

    ACTIVE = "ACTIVE"
    STALE = "STALE"
    DEPRECATED = "DEPRECATED"
    PROVISIONAL = "PROVISIONAL"


class LessonType(enum.Enum):
    """Kind of lesson record."""

    HARNESS = "HARNESS"
    WEIGHT = "WEIGHT"
    KNOWLEDGE = "KNOWLEDGE"


def _today_iso() -> str:
    """Return today's date as a YYYY-MM-DD string."""
    return date.today().isoformat()


def _parse_iso_date(value: str) -> date | None:
    """Parse a YYYY-MM-DD string; return None on failure."""
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        return None


@dataclass
class LessonMetadata:
    """Metadata tracked for every lesson.

    Fields mirror the leaFS standalone spec (section 1. METADATA ENGINE).
    Validation runs in ``__post_init__``: ``success_rate`` must be 0-100 and
    ``success_count`` must not exceed ``applied_count`` (the
    ``applied_count == success_count + failure_count`` invariant, where
    ``failure_count = applied_count - success_count`` is derived).
    """

    applied_count: int = 0
    last_applied: str | None = None
    time_saved_minutes: int = 0
    success_rate: float = 100.0
    success_count: int = 0
    total_attempts: int = 0
    confidence: Confidence = Confidence.MEDIUM
    derived_from: str | None = None
    refined: str | None = None
    status: Status = Status.ACTIVE
    grace_until: str | None = None
    lesson_type: LessonType = LessonType.KNOWLEDGE
    rollback_commit: str | None = None
    tags: list[str] = field(default_factory=list)
    created_at: str | None = None

    # ---- post-init validation & defaults -------------------------------
    def __post_init__(self) -> None:
        if self.created_at is None:
            self.created_at = _today_iso()
        if not (0 <= self.success_rate <= 100):
            raise ValueError(
                f"success_rate must be between 0 and 100, got {self.success_rate}"
            )
        if self.success_count > self.applied_count:
            raise ValueError(
                f"applied_count invariant violated: success_count "
                f"({self.success_count}) cannot exceed applied_count "
                f"({self.applied_count})"
            )
        if self.grace_until is not None and self.status != Status.PROVISIONAL:
            raise ValueError(
                f"grace_until may only be set on PROVISIONAL lessons "
                f"(got status={self.status.name})"
            )

    # ---- serialization -------------------------------------------------
    def to_dict(self) -> dict:
        """Serialize to a plain dict (enums → their name)."""
        return {
            "applied_count": self.applied_count,
            "last_applied": self.last_applied,
            "time_saved_minutes": self.time_saved_minutes,
            "success_rate": self.success_rate,
            "success_count": self.success_count,
            "total_attempts": self.total_attempts,
            "confidence": self.confidence.name,
            "derived_from": self.derived_from,
            "refined": self.refined,
            "status": self.status.name,
            "grace_until": self.grace_until,
            "lesson_type": self.lesson_type.name,
            "rollback_commit": self.rollback_commit,
            "tags": list(self.tags),
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, d: dict | None) -> "LessonMetadata":
        """Deserialize from a dict.

        Missing keys use defaults; enums coerced from their name string;
        numeric fields coerced to int/float. Invalid enum names and
        unparseable numbers fall back to defaults rather than raising.
        """
        d = dict(d) if d else {}

        confidence = _coerce_enum(d.get("confidence"), Confidence, Confidence.MEDIUM)
        status = _coerce_enum(d.get("status"), Status, Status.ACTIVE)
        lesson_type = _coerce_enum(
            d.get("lesson_type"), LessonType, LessonType.KNOWLEDGE
        )

        tags = d.get("tags")
        if not isinstance(tags, list):
            tags = []

        return cls(
            applied_count=_coerce_int(d.get("applied_count"), 0),
            last_applied=d.get("last_applied"),
            time_saved_minutes=_coerce_int(d.get("time_saved_minutes"), 0),
            success_rate=_coerce_float(d.get("success_rate"), 100.0),
            success_count=_coerce_int(d.get("success_count"), 0),
            total_attempts=_coerce_int(d.get("total_attempts"), 0),
            confidence=confidence,
            derived_from=d.get("derived_from"),
            refined=d.get("refined"),
            status=status,
            grace_until=d.get("grace_until"),
            lesson_type=lesson_type,
            rollback_commit=d.get("rollback_commit"),
            tags=list(tags),
            created_at=d.get("created_at"),
        )

    # ---- mutation ------------------------------------------------------
    def record_application(self, success: bool, time_saved: int) -> None:
        """Record one application of this lesson.

        Increments ``applied_count``/``total_attempts``; on success bumps
        ``success_count`` and accumulates ``time_saved_minutes``. Recomputes
        ``success_rate`` and auto-adjusts ``confidence`` (>=3 successes →
        HIGH, >=1 → MEDIUM, 0 → LOW). Updates ``last_applied`` to today.
        """
        if time_saved < 0:
            raise ValueError("time_saved must be non-negative")
        self.applied_count += 1
        self.total_attempts += 1
        if success:
            self.success_count += 1
            self.time_saved_minutes += time_saved
        if self.total_attempts > 0:
            self.success_rate = 100.0 * self.success_count / self.total_attempts
        else:
            self.success_rate = 100.0
        if self.success_count >= 3:
            self.confidence = Confidence.HIGH
        elif self.success_count >= 1:
            self.confidence = Confidence.MEDIUM
        else:
            self.confidence = Confidence.LOW
        self.last_applied = _today_iso()

    # ---- derived queries ----------------------------------------------
    @property
    def failure_count(self) -> int:
        """Derived failure count (``applied_count - success_count``)."""
        return self.applied_count - self.success_count

    def is_stale(self, days_threshold: int = 30) -> bool:
        """True iff ACTIVE and (never applied OR last applied >= threshold days ago)."""
        if self.status != Status.ACTIVE:
            return False
        if self.last_applied is None:
            return True
        last = _parse_iso_date(self.last_applied)
        if last is None:
            return True
        return (date.today() - last).days >= days_threshold

    def is_grace_expired(self) -> bool:
        """True iff ``grace_until`` is set and today is strictly past it."""
        grace = _parse_iso_date(self.grace_until) if self.grace_until else None
        if grace is None:
            return False
        return date.today() > grace


# ---- module-private coercion helpers --------------------------------------
def _coerce_enum(value: Any, enum_cls: type[enum.Enum], default: enum.Enum) -> enum.Enum:
    if isinstance(value, enum_cls):
        return value
    if isinstance(value, str):
        try:
            return enum_cls[value]
        except KeyError:
            return default
    return default


def _coerce_int(value: Any, default: int) -> int:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _coerce_float(value: Any, default: float) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
