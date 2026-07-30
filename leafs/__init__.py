"""leaFS standalone package.

Public API surface: the :class:`leaFS` facade is the single entry point and
composes the core subsystems (store, tracker, reviewer, metrics). The data
classes and enums are re-exported here so callers can do
``from leafs import leaFS, Lesson, LessonMetadata`` without descending into
submodules.
"""

from leafs.core import Lesson, LessonStore
from leafs.cover import cover, hybrid_view, view
from leafs.integration import leaFS
from leafs.journal import MemoryJournal
from leafs.metadata import Confidence, LessonMetadata, LessonType, Status
from leafs.temporal import TemporalRetriever

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "leaFS",
    "Lesson",
    "LessonStore",
    "LessonMetadata",
    "Confidence",
    "Status",
    "LessonType",
    # Temporal-cover public API (Tier 1).
    "cover",
    "view",
    "hybrid_view",
    "MemoryJournal",
    "TemporalRetriever",
]
