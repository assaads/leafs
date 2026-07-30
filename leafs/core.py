"""Lesson + LessonStore: the markdown-backed persistence layer for leaFS.

Stdlib-only. Round-trips lessons through a human-readable markdown file
(LESSONS.md) whose format is:

    _Last updated: {iso8601}_

    ## {Title}

    {free-form content}

    - **applied_count:** 0
    - **last_applied:** None
    ... (one bullet per metadata field)
    - **created_at:** 2026-07-07
    **_leaFS_METADATA_**

    ---

    ## {Next Title}
    ...

The literal ``**_leaFS_METADATA_**`` line terminates each lesson's metadata
block. Serialization decisions (see spec frontmatter ``assumptions``):
enums → ``.name`` strings; ``tags`` → a single-line JSON array string;
``_Last updated`` → ``datetime.datetime.now().isoformat()``.
"""

from __future__ import annotations

import copy
import datetime
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

try:  # POSIX-only; non-POSIX (Windows) degrades to lock-free atomic replace.
    import fcntl
except ImportError:
    fcntl = None

from leafs.metadata import LessonMetadata, Status

__all__ = ["Lesson", "LessonStore"]


# Fixed field order so to_markdown output is deterministic. Mirrors
# LessonMetadata.to_dict() keys exactly.
_METADATA_FIELDS: tuple[str, ...] = (
    "applied_count",
    "last_applied",
    "time_saved_minutes",
    "success_rate",
    "success_count",
    "total_attempts",
    "confidence",
    "derived_from",
    "refined",
    "status",
    "grace_until",
    "lesson_type",
    "rollback_commit",
    "tags",
    "created_at",
)

# A metadata bullet line:  - **field_name:** value
_BULLET_RE = re.compile(r"^-\s+\*\*(\w+):\*\*\s*(.*)$")
# A lesson separator: a line that is exactly ``---`` (optional trailing space).
_SEPARATOR_RE = re.compile(r"(?m)^---\s*$")
_METADATA_SENTINEL = "**_leaFS_METADATA_**"
_LAST_UPDATED_PREFIX = "_Last updated:"
_LESSONS_FILENAME = "LESSONS.md"

# Structural line patterns that lesson content must not spoof. On write, any
# content line matching one of these is prefixed with a single ``\`` so it
# cannot collide with the lesson header / separator / sentinel / metadata
# bullets during parse. Reversed on read. See spec assumptions (phase-2-review).
_HEADER_LINE_RE = re.compile(r"^##\s")
_HRULE_LINE_RE = re.compile(r"^---\s*$")
_SENTINEL_LINE_RE = re.compile(r"^\*\*_leaFS_METADATA_\*\*\s*$")
_META_BULLET_LINE_RE = re.compile(r"^-\s+\*\*[^:]+:\*\*")
_STRUCTURAL_LINE_RES = (
    _HEADER_LINE_RE,
    _HRULE_LINE_RE,
    _SENTINEL_LINE_RE,
    _META_BULLET_LINE_RE,
)


def _escape_content(text: str) -> str:
    r"""Escape content so no line can spoof a structural delimiter.

    Order matters (the inverse is :func:`_unescape_content`):
      (a) double every ``\`` first (so the escape char survives step b), then
      (b) prefix any line matching a structural pattern with one ``\``.
    """
    text = text.replace("\\", "\\\\")
    return "\n".join(
        ("\\" + line) if any(p.match(line) for p in _STRUCTURAL_LINE_RES) else line
        for line in text.split("\n")
    )


def _unescape_content(text: str) -> str:
    r"""Reverse :func:`_escape_content` (exact inverse, order matters).

      (a) drop one leading ``\`` from every line that starts with one, then
      (b) halve every ``\\`` back to ``\``.
    """
    text = "\n".join(
        line[1:] if line.startswith("\\") else line
        for line in text.split("\n")
    )
    return text.replace("\\\\", "\\")


class Lesson:
    """A single lesson: title + free-form content + structured metadata.

    Attributes:
        title: human-readable heading (single line).
        content: free-form markdown body (may be multi-line, may be empty).
        metadata: a :class:`LessonMetadata` instance.
        file_path: optional Path this lesson was loaded from / saved to.
    """

    __slots__ = ("title", "content", "metadata", "file_path")

    def __init__(
        self,
        title: str,
        content: str,
        metadata: LessonMetadata,
        file_path: Optional[Path] = None,
    ) -> None:
        if "\n" in title:
            raise ValueError("title must be single-line")
        self.title = title
        self.content = content
        self.metadata = metadata
        self.file_path = file_path

    # ---- serialization -------------------------------------------------

    def to_markdown(self) -> str:
        """Render this lesson as markdown (no trailing newline).

        Format: ``## {Title}`` header, blank line, content, blank line, one
        ``- **Field:** value`` bullet per metadata field, then the literal
        ``**_leaFS_METADATA_**`` sentinel terminating the block.
        """
        lines: list[str] = [f"## {self.title}"]
        if self.content:
            lines.append("")
            lines.append(_escape_content(self.content))
        lines.append("")
        data = self.metadata.to_dict()
        for field in _METADATA_FIELDS:
            value = data.get(field)
            if field == "tags":
                lines.append(f"- **{field}:** {json.dumps(value)}")
            elif value is None:
                lines.append(f"- **{field}:** None")
            else:
                lines.append(f"- **{field}:** {value}")
        lines.append(_METADATA_SENTINEL)
        return "\n".join(lines)

    @classmethod
    def from_markdown(cls, text: str) -> "Lesson":
        """Parse a single lesson from its markdown text.

        Requires a ``## Title`` header (raises ValueError otherwise). A missing
        metadata block (no ``**_leaFS_METADATA_**`` sentinel) yields a lesson
        whose metadata is all-defaults — graceful degradation rather than a
        failure. Individual bullets with unknown field names are ignored;
        ``LessonMetadata.from_dict`` applies defaults for any missing field.
        """
        lines = text.split("\n")

        # --- locate title header ----------------------------------------
        title: Optional[str] = None
        title_idx = -1
        for i, line in enumerate(lines):
            if line.startswith("## "):
                title = line[3:].strip()
                title_idx = i
                break
        if title is None:
            raise ValueError(
                "Lesson markdown must contain a '## {Title}' header line"
            )

        # --- locate metadata sentinel -----------------------------------
        sentinel_idx: Optional[int] = None
        for i in range(title_idx + 1, len(lines)):
            if lines[i].strip() == _METADATA_SENTINEL:
                sentinel_idx = i
                break

        scan_end = sentinel_idx if sentinel_idx is not None else len(lines)

        # --- collect metadata bullets (first index marks content end) ---
        meta_raw: dict[str, str] = {}
        content_end = scan_end
        for i in range(title_idx + 1, scan_end):
            m = _BULLET_RE.match(lines[i])
            if m:
                if content_end == scan_end:
                    content_end = i  # first bullet line starts the meta block
                meta_raw[m.group(1)] = m.group(2).strip()

        # --- content = everything between header and meta block ----------
        content = _unescape_content("\n".join(lines[title_idx + 1 : content_end]).strip())

        # --- coerce parsed strings into types from_dict expects ----------
        processed: dict[str, object] = {}
        for key, raw in meta_raw.items():
            if raw == "None":
                processed[key] = None
            elif key == "tags":
                try:
                    parsed = json.loads(raw)
                except (json.JSONDecodeError, ValueError):
                    parsed = []
                processed[key] = parsed if isinstance(parsed, list) else []
            else:
                processed[key] = raw

        metadata = LessonMetadata.from_dict(processed)  # type: ignore[arg-type]
        return cls(title=title, content=content, metadata=metadata)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Lesson(title={self.title!r})"


class LessonStore:
    """A markdown-backed store of lessons.

    Lessons live in ``{store_path}/LESSONS.md`` keyed by exact title. The
    directory is created on init if missing (parents=True, exist_ok=True).
    """

    def __init__(self, store_path: str) -> None:
        self.store_path: Path = Path(store_path)
        self.lessons_file: Path = self.store_path / _LESSONS_FILENAME
        self.store_path.mkdir(parents=True, exist_ok=True)
        self._lessons: dict[str, Lesson] = {}
        # >0 means we are inside one or more transaction() blocks; _save_lessons
        # is deferred until the outermost exits. See deferred-work #2.
        self._batch_depth: int = 0
        # Advisory lock for serializing concurrent writers (deferred-work #3).
        # Set before _load_lessons so the shared read-lock path can use it.
        self._lockfile: Path = self.store_path / ".leafs.lock"
        self._load_lessons()

    # ---- persistence ---------------------------------------------------

    def _load_lessons(self) -> None:
        """Parse LESSONS.md into the in-memory dict.

        Missing file → empty store. Each chunk between ``---`` separators is
        parsed via :meth:`Lesson.from_markdown`. Entries with no header (or
        that otherwise fail to parse) are skipped gracefully — partial loads
        beat total failure.
        """
        if not self.lessons_file.exists():
            return
        text = self._read_locked()
        lines = text.split("\n")
        # Drop the leading ``_Last updated:`` header line if present.
        start = 1 if (lines and lines[0].startswith(_LAST_UPDATED_PREFIX)) else 0
        body = "\n".join(lines[start:])

        for chunk in _SEPARATOR_RE.split(body):
            chunk = chunk.strip()
            if not chunk:
                continue
            try:
                lesson = Lesson.from_markdown(chunk)
            except (ValueError, KeyError, IndexError, TypeError):
                continue
            # dict assignment dedupes: last definition of a title wins.
            self._lessons[lesson.title] = lesson

    def _read_locked(self) -> str:
        """Read LESSONS.md under a shared lock (POSIX) or plain read."""
        if fcntl is None:
            return self.lessons_file.read_text()
        with open(self._lockfile, "a") as lockfh:
            fcntl.flock(lockfh, fcntl.LOCK_SH)
            try:
                return self.lessons_file.read_text()
            finally:
                fcntl.flock(lockfh, fcntl.LOCK_UN)

    def _save_lessons(self) -> None:
        """Persist lessons, unless a transaction() is deferring writes."""
        if self._batch_depth > 0:
            return
        self._flush_to_disk()

    def _flush_to_disk(self) -> None:
        """Write all lessons atomically under an exclusive advisory lock.

        ``fcntl.flock`` (LOCK_EX) on ``.leafs.lock`` serializes overlapping
        writers so two CLIs cannot interleave a half-replaced file. The write
        itself is temp-file + ``os.replace`` (atomic even without the lock).
        On non-POSIX platforms ``fcntl`` is unavailable and we degrade to the
        atomic-replace-only path (no serialization). See deferred-work #3 and
        assumption [t3-lock-semantics].
        """
        timestamp = datetime.datetime.now().isoformat()
        header = f"_Last updated: {timestamp}_"
        parts = [lesson.to_markdown() for lesson in self._lessons.values()]
        if parts:
            text = header + "\n\n" + "\n\n---\n\n".join(parts) + "\n"
        else:
            text = header + "\n"
        tmp = self.lessons_file.with_name(self.lessons_file.name + ".tmp")
        if fcntl is not None:
            with open(self._lockfile, "a") as lockfh:
                fcntl.flock(lockfh, fcntl.LOCK_EX)
                try:
                    # Write the temp file INSIDE the lock: two concurrent
                    # flushes share the .tmp path, so the second writer must
                    # recreate it after the first's os.replace consumed it
                    # (otherwise os.replace raises FileNotFoundError).
                    tmp.write_text(text)
                    os.replace(tmp, self.lessons_file)
                finally:
                    fcntl.flock(lockfh, fcntl.LOCK_UN)
        else:
            tmp.write_text(text)
            os.replace(tmp, self.lessons_file)

    @contextmanager
    def transaction(self):
        """Defer LESSONS.md writes until the outermost transaction exits.

        Inside the block, mutating ops (add/update/delete) update the
        in-memory dict immediately (so reads within the block see them) but
        skip the file write; exactly one ``_flush_to_disk`` runs on outermost
        exit. Nested calls only flush when depth returns to 0.

        Rollback (#8): if the block raises, the in-memory dict is restored to
        a deep snapshot taken on entry and NO flush runs -- a failed batch
        leaves the store (memory + disk) exactly as it was before, never
        half-applied.
        """
        self._batch_depth += 1
        snapshot = copy.deepcopy(self._lessons)  # rollback target (#8)
        ok = False
        try:
            yield self
            ok = True
        finally:
            self._batch_depth -= 1
            if not ok:
                self._lessons = snapshot  # roll back; do not flush partial state
            elif self._batch_depth == 0:
                self._flush_to_disk()

    # ---- CRUD ----------------------------------------------------------

    def add_lesson(self, title: str, content: str, **metadata_kwargs) -> Lesson:
        """Create, persist, and return a new lesson.

        ``metadata_kwargs`` are forwarded to ``LessonMetadata.from_dict`` (so
        enum-string values like ``status="DEPRECATED"`` and ``tags=[...]``
        work). A duplicate title raises ValueError — no silent overwrite.
        """
        if title in self._lessons:
            raise ValueError(f"Lesson with title {title!r} already exists")
        metadata = LessonMetadata.from_dict(metadata_kwargs if metadata_kwargs else None)
        lesson = Lesson(title=title, content=content, metadata=metadata)
        self._lessons[title] = lesson
        self._save_lessons()
        return lesson

    def get_lesson(self, title: str) -> Optional[Lesson]:
        """Return the lesson with exact title, or None."""
        return self._lessons.get(title)

    def get_all_lessons(self) -> list[Lesson]:
        """Return every lesson (insertion order)."""
        return list(self._lessons.values())

    def get_active_lessons(self) -> list[Lesson]:
        """Return lessons whose status is ACTIVE."""
        return [l for l in self._lessons.values() if l.metadata.status == Status.ACTIVE]

    def update_lesson_metadata(self, title: str, **updates) -> None:
        """Update metadata fields of an existing lesson.

        Raises ValueError if the title is not found. The current metadata is
        merged with ``updates`` and rebuilt via ``LessonMetadata.from_dict``
        so validation (success_rate range, count invariant, grace_until rule)
        is re-applied — invalid values raise ValueError with a field name.
        """
        if title not in self._lessons:
            raise ValueError(f"No lesson with title {title!r}")
        lesson = self._lessons[title]
        merged = lesson.metadata.to_dict()
        merged.update(updates)
        lesson.metadata = LessonMetadata.from_dict(merged)
        self._save_lessons()

    def delete_lesson(self, title: str) -> bool:
        """Remove a lesson by title. Returns True if removed, False if absent."""
        if title in self._lessons:
            del self._lessons[title]
            self._save_lessons()
            return True
        return False

    # ---- query ---------------------------------------------------------

    def search_lessons(self, query: str) -> list[Lesson]:
        """Case-insensitive substring search across title AND content."""
        needle = query.lower()
        return [
            l
            for l in self._lessons.values()
            if needle in l.title.lower() or needle in l.content.lower()
        ]

    def get_lessons_by_tag(self, tag: str) -> list[Lesson]:
        """Return lessons whose metadata.tags contains ``tag``."""
        return [l for l in self._lessons.values() if tag in l.metadata.tags]
