"""leaFS facade -- single entry point wiring the core subsystems together.

Phase 6 of the standalone package. ``leaFS`` composes a :class:`LessonStore`,
:class:`LessonTracker`, :class:`LessonReviewer`, and :class:`MetricsCollector`
and exposes a small, ergonomic API so callers can learn / apply / search /
review / measure lessons through one object instead of four. ``from leafs
import leaFS`` is the supported public entry point.

Design notes (see spec frontmatter ``assumptions``):
- Default store/log paths are ``./leafs-data`` and ``./leafs-logs``; env vars
  ``LEAFS_STORE_PATH`` / ``LEAFS_LOG_PATH`` override them; an explicit
  argument wins over both. As of Phase 7, ``leafs.utils.load_config`` adds a
  config-file layer between env and the built-in default (precedence:
  arg > env > config-file value > built-in default).
- ``learn`` injects a ``created_at = today`` default and a ``derived_from =
  None`` default when the caller omits them, so the common case
  ``learn(title, content)`` produces a well-formed lesson.
- ``apply`` gives ``time_saved`` / ``context`` sensible defaults so the
  acceptance-test call ``apply("Test", success=True)`` works.
- ``review`` and ``export_metrics`` compute default output paths under the
  store path (config-driven default paths resolved in Phase 7 via
  ``leafs.utils.load_config``) and delegate
  to the subsystem that owns the write -- dir creation is the subsystem's
  responsibility.
"""

from __future__ import annotations

import datetime
import os
from typing import Optional

from leafs.core import Lesson, LessonStore
from leafs.journal import MemoryJournal
from leafs.metrics import MetricsCollector
from leafs.reviewer import LessonReviewer
from leafs.temporal import DEFAULT_BUDGET, TemporalRetriever
from leafs.tracker import LessonTracker
from leafs.utils import DEFAULT_CONFIG, load_config

__all__ = ["leaFS"]

_DEFAULT_STORE_PATH = "./leafs-data"
_DEFAULT_LOG_PATH = "./leafs-logs"


class leaFS:
    """Facade composing store + tracker + reviewer + metrics.

    Construct with explicit paths::

        fs = leaFS("/path/to/store", "/path/to/logs")

    or rely on the defaults / env overrides::

        fs = leaFS()  # LEAFS_STORE_PATH / LEAFS_LOG_PATH, else ./leafs-data
    """

    def __init__(
        self,
        store_path: Optional[str] = None,
        log_path: Optional[str] = None,
    ) -> None:
        # Config loaded once (file/env/defaults resolved in leafs.utils).
        # Precedence for each path: explicit arg > env var > config file
        # value > built-in default. Phase 6 arg>env>default behavior is
        # preserved -- config is inserted between env and the built-in
        # default.
        self.config: dict = load_config()
        self.store_path: str = (
            store_path
            or os.environ.get("LEAFS_STORE_PATH")
            or self.config.get("store_path")
            or _DEFAULT_STORE_PATH
        )
        self.log_path: str = (
            log_path
            or os.environ.get("LEAFS_LOG_PATH")
            or self.config.get("log_path")
            or _DEFAULT_LOG_PATH
        )

        self.store: LessonStore = LessonStore(self.store_path)
        log_cfg = self.config.get("log", {})
        configured_max_bytes = log_cfg.get("max_bytes")
        self.tracker: LessonTracker = LessonTracker(
            self.store,
            self.log_path,
            max_bytes=configured_max_bytes,
        )
        self.reviewer: LessonReviewer = LessonReviewer(self.store)
        self.metrics: MetricsCollector = MetricsCollector(self.store)
        # Temporal hybrid backbone -- lazily built on first temporal_context()
        # use so constructing a leaFS never creates journal dirs as a side
        # effect. ``reseed`` re-syncs the journal from the store.
        self.journal: Optional[MemoryJournal] = None

    # ------------------------------------------------------------------
    # learn / apply / search / get
    # ------------------------------------------------------------------
    def learn(self, title: str, content: str, **metadata) -> Lesson:
        """Create, persist, and return a new lesson.

        ``created_at`` defaults to today (``YYYY-MM-DD``) and ``derived_from``
        defaults to ``None`` when not supplied by the caller. All other
        ``metadata`` kwargs are forwarded to ``LessonStore.add_lesson``.
        """
        if "created_at" not in metadata:
            metadata["created_at"] = datetime.date.today().isoformat()
        if "derived_from" not in metadata:
            metadata["derived_from"] = None
        return self.store.add_lesson(title, content, **metadata)

    def apply(
        self,
        lesson_title: str,
        success: bool,
        time_saved: int = 0,
        context: str = "",
    ) -> bool:
        """Record one application of a lesson. Returns False if not found."""
        return self.tracker.apply_lesson(lesson_title, success, time_saved, context)

    def apply_many(
        self, applications: list[tuple[str, bool, int, str]]
    ) -> list[bool]:
        """Apply many lessons in one store transaction (one LESSONS.md write).

        Each item is ``(lesson_title, success, time_saved, context)``. Returns
        the per-item success list (False where the title was not found). The
        authoritative store write is batched into one flush; the JSONL audit
        entries are deferred until AFTER that flush succeeds, so a failed flush
        leaves no over-stated audit trail (metadata-first, audit-after; #3).
        See deferred-work #2.
        """
        results: list[bool] = []
        pending_audit: list[tuple[str, bool, int, str]] = []
        with self.store.transaction():
            for lesson_title, success, time_saved, context in applications:
                applied = self.tracker.apply_lesson(
                    lesson_title, success, time_saved, context, _log=False
                )
                results.append(applied)
                if applied:
                    pending_audit.append(
                        (lesson_title, success, time_saved, context)
                    )
        # The transaction above flushed LESSONS.md durably; only NOW write the
        # audit entries. If the flush raised, this loop is never reached.
        for lesson_title, success, time_saved, context in pending_audit:
            self.tracker.log.log_application(
                lesson_title, success, time_saved, context
            )
        return results

    def search(self, query: str) -> list[Lesson]:
        """Return lessons whose title/content match ``query``."""
        return self.store.search_lessons(query)

    def get_lesson(self, title: str) -> Optional[Lesson]:
        """Return the lesson with ``title``, or ``None`` if absent."""
        return self.store.get_lesson(title)

    def get_all_lessons(self) -> list[Lesson]:
        """Return every lesson in the store."""
        return self.store.get_all_lessons()

    # ------------------------------------------------------------------
    # temporal hybrid context
    # ------------------------------------------------------------------
    def temporal_context(
        self,
        budget: int = DEFAULT_BUDGET,
        active_domains: Optional[list] = None,
        reseed: bool = False,
    ) -> str:
        """Return the (C) Hybrid constant-size temporal context (<= ``budget`` lines).

        Seeds the append-only journal from the lesson store on first use (or
        whenever ``reseed`` is set), then renders it through the temporal
        retriever: ``cover`` fixes the recency-decaying window, the relevance
        scorer heads each block. Incremental store->journal sync is a Tier 3
        concern; callers re-sync explicitly via ``reseed``.

        Seeding discipline (F3): the journal is append-only, so the normal path
        seeds ONLY when the on-disk journal is empty (first-ever use). A second
        ``leaFS()`` instance over the same persistent store must NOT re-append
        every lesson (it would duplicate the whole journal). ``reseed=True`` is
        an explicit re-sync: it wipes the journal and rebuilds from the store
        so new lessons appear and nothing is duplicated.
        """
        if self.journal is None:
            journal_dir = os.path.join(self.store_path, "journal")
            self.journal = MemoryJournal(journal_dir)
        if reseed:
            # Explicit re-sync: clear stale records, then seed fresh. Appending
            # onto the existing journal would duplicate every lesson.
            self.journal.reset()
            self.journal.seed_from_lessons(self.store.get_all_lessons())
        elif len(self.journal) == 0:
            # Normal path: seed only on first-ever use (empty on-disk journal).
            # Never re-append -- a second instance over the same store reads the
            # existing journal as-is.
            self.journal.seed_from_lessons(self.store.get_all_lessons())
        retriever = TemporalRetriever(self.journal, budget=budget)
        return retriever.context(active_domains=active_domains)

    def sync_from_learnings(self) -> int:
        """Incrementally append new lessons (created after the journal's last
        record) without duplicating. Fixes the Tier-1 caveat where each
        ``temporal_context`` call would either miss new lessons (no reseed) or
        duplicate (naive reseed)."""
        if self.journal is None:
            self.journal = MemoryJournal(os.path.join(self.store_path, "journal"))
        since = self.journal.last_created_at()
        return self.journal.seed_from_lessons(self.store.get_all_lessons(), since=since)

    def recall(self, query: str, cap: int = 96,
               active_domains: Optional[list] = None) -> list[dict]:
        """On-demand search over the temporal journal (always-fresh).

        Mirrors ``temporal_context``: sync new lessons from the store before
        searching so lessons learned since the last seed are visible. The sync
        is idempotent (membership-deduped), so it is safe to run every call.
        """
        from leafs.recall import recall as _recall
        if self.journal is None:
            self.journal = MemoryJournal(os.path.join(self.store_path, "journal"))
        # B7: sync before every search so new lessons are visible. Previously
        # recall seeded only when the journal was empty, so anything learned
        # after the first seed was invisible to recall (unlike temporal_context).
        self.sync_from_learnings()
        return _recall(self.journal, query, active_domains=active_domains, cap=cap)

    def zoom(self, lo: int, hi: int) -> list:
        if self.journal is None:
            self.journal = MemoryJournal(os.path.join(self.store_path, "journal"))
        return self.journal.zoom(lo, hi)

    def nap(self, lo: int, hi: int, summary: str) -> bool:
        from leafs.nap import apply_nap
        if self.journal is None:
            self.journal = MemoryJournal(os.path.join(self.store_path, "journal"))
        return apply_nap(self.journal, lo, hi, summary)

    def nap_queue(self, limit: int = 8) -> list[tuple[int, int]]:
        """The next ``limit`` blocks the agent should compress (children-ready, smallest first).

        Returns ``pending()`` -- the children-ready subset of buildable blocks
        -- so every queued block is one ``apply_nap`` can actually compress.
        ``buildable()`` would include higher-level roll-ups whose children
        aren't built yet; ``apply_nap`` rejects those (children-ready guard),
        so it is the wrong input for nap-next. ``buildable()`` stays available
        separately for total-remaining-work visibility.
        """
        if self.journal is None:
            self.journal = MemoryJournal(os.path.join(self.store_path, "journal"))
        return self.journal.pending()[:limit]

    # ------------------------------------------------------------------
    # review / metrics
    # ------------------------------------------------------------------
    def review(self, output_path: Optional[str] = None) -> str:
        """Generate a markdown review report and return its path.

        Defaults to ``{store_path}/review-reports/review-YYYYMMDD.md``.
        Review thresholds (stale days, duplicate similarity, pattern min)
        are forwarded from ``self.config['review']`` so config edits take
        effect (defaults preserved via ``.get``).
        """
        if output_path is None:
            today = datetime.date.today().strftime("%Y%m%d")
            output_path = f"{self.store_path}/review-reports/review-{today}.md"
        review_cfg = self.config.get("review", {})
        return self.reviewer.generate_review_report(
            output_path,
            stale_days=review_cfg.get("stale_threshold_days", 30),
            dup_threshold=review_cfg.get("duplicate_similarity_threshold", 0.7),
            pat_min=review_cfg.get("pattern_min_occurrences", 3),
        )

    def get_metrics(self) -> dict:
        """Return the full metrics snapshot dict."""
        return self.metrics.collect_metrics()

    def export_metrics(
        self, format: str, output_path: Optional[str] = None
    ) -> str:
        """Export metrics in ``format`` (``json`` or ``prometheus``).

        When ``output_path`` is ``None`` the default follows the README: a
        user-customized ``self.config['metrics']['json_path']`` /
        ``['prometheus_path']`` is used verbatim; when the config path is
        still the built-in default, metrics land under
        ``{store_path}/metrics/leafs.{json|prom}`` so they track the
        configured store directory (backward compat -- a store_path
        override alone should not strand metrics in cwd). Raises
        ``ValueError`` on an unknown format. Returns the path written.
        """
        if format == "json":
            ext = "json"
        elif format == "prometheus":
            ext = "prom"
        else:
            raise ValueError(
                f"Unknown metrics format {format!r}; expected 'json' or 'prometheus'"
            )
        if output_path is None:
            metrics_cfg = self.config.get("metrics", {})
            cfg_path = (
                metrics_cfg.get("json_path")
                if format == "json"
                else metrics_cfg.get("prometheus_path")
            )
            default_path = (
                DEFAULT_CONFIG["metrics"]["json_path"]
                if format == "json"
                else DEFAULT_CONFIG["metrics"]["prometheus_path"]
            )
            # Customized path wins verbatim; default path falls through to
            # the store-relative location so metrics follow the store.
            output_path = (
                cfg_path if cfg_path and cfg_path != default_path
                else f"{self.store_path}/metrics/leafs.{ext}"
            )
        if format == "json":
            return self.metrics.export_json(output_path)
        return self.metrics.export_prometheus(output_path)
