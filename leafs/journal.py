"""MemoryJournal -- append-only JSONL memory log + dense-prefix summary tree.

The temporal backbone for the (C) Hybrid retrieval design. Append-only kills
the rewrite-on-every-mutation write amplification, the last-writer-wins race,
and the duplicate-header corruption class that plague rewrite-in-place stores
(see docs/specs/deferred-work.md #2, #3).

Line number IS identity: memory ``i`` is line ``i`` of LOG.jsonl, so append is
O(1) and positional read is a single line seek -- no index file to keep in
sync. The summary tree lives in ``TREE/<size>`` as a *dense prefix* (OptMem
invariant): ``TREE/<s>`` always holds blocks ``0..k-1`` with no gaps, so
``file_len // record_len`` is exactly "how far this level got" -- ``level_count``
is one ``stat``, never a scan.

``pending()`` lists unbuilt blocks whose two halves already exist (raw memories
for size-2 blocks; built child summaries for larger blocks). With nothing
built, that is exactly the set of leaf (size-2) blocks -- the buildable
backlog. Higher levels appear only once their children are built, so the tree
fills bottom-up.

Stdlib-only. The summary compressor is injected so the agent (``nap``, Tier 2)
can supply real LLM compression; tests use a fake compressor.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

__all__ = ["MemoryJournal"]

_LOG_NAME = "LOG.jsonl"
_TREE_DIR = "TREE"
SUMMARY_CHARS = 280          # one summary line, OptMem-style budget
# Fixed-width record measured in BYTES (not chars): "#<lo>-<hi-1> <summary>"
# UTF-8 encoded then padded/truncated to exactly this many bytes, so
# ``file_size // _SUMMARY_REC`` is exactly the built-block count (dense prefix)
# and ``seek(idx * _SUMMARY_REC)`` always lands on a record boundary. The old
# char-count width drifted once a record held multibyte UTF-8 or once the
# implicit "\n" delimiter made each on-disk record 1 byte wider than the math
# assumed (>=312 records -> off-by-one in level_count, misaligned seeks).
_SUMMARY_REC = SUMMARY_CHARS + 32


def _encode_fixed_record(text: str) -> bytes:
    """Encode ``text`` to exactly ``_SUMMARY_REC`` bytes (UTF-8, safe pad).

    Pads short records with ASCII spaces (0x20). Truncates over-long records
    WITHOUT splitting a multibyte UTF-8 sequence: walks back past any trailing
    continuation byte (0x80-0xBF) to a leading byte, so the result is always
    valid UTF-8. There is no separate newline delimiter -- the padding IS the
    delimiter, so every on-disk record is exactly ``_SUMMARY_REC`` bytes.
    """
    b = text.encode("utf-8")
    if len(b) > _SUMMARY_REC:
        b = b[:_SUMMARY_REC]
        # Drop trailing UTF-8 continuation bytes (10xxxxxx) so we never cut a
        # code point in half; those bytes cannot start a character.
        while b and (b[-1] & 0xC0) == 0x80:
            b = b[:-1]
    return b.ljust(_SUMMARY_REC, b" ")


class MemoryJournal:
    """Append-only memory log + rebuildable dense-prefix summary tree."""

    def __init__(self, store_path: str) -> None:
        self.dir = Path(store_path)
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / _TREE_DIR).mkdir(exist_ok=True)
        self.log_path = self.dir / _LOG_NAME
        self._lock = threading.Lock()
        self._skipped_lines = 0
        # Touch the log so reads of an empty journal are well-defined.
        self.log_path.touch(exist_ok=True)

    # ---- append / read -------------------------------------------------

    def append(self, text: str, tags: Optional[list] = None,
               ts: Optional[str] = None) -> int:
        """Append one memory; return its 0-based index. O(1). Never rewrites.

        ``ts`` defaults to now (wall-clock). ``seed_from_lessons`` passes the
        lesson's ``created_at`` so the journal's high-water timestamp and the
        lesson-store clock stay the same (incremental sync compares them).
        """
        text = " ".join(str(text).split())[:SUMMARY_CHARS]
        # Count + write happen UNDER the lock as one atomic section. Counting
        # before acquiring the lock was a TOCTOU race: two threads could both
        # read the same line count and both stamp their record with the same
        # index ``i`` (breaking "line number IS identity").
        with self._lock:
            i = self._count_lines()
            record = {"i": i, "ts": ts or _now(), "text": text, "tags": list(tags or [])}
            # "a" mode -- the log only ever grows; never opened for write/truncate.
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return i

    def read(self, i: int) -> dict:
        """Return the i-th successfully-parsed record. Raises IndexError if out of range."""
        seen = 0
        lineno = -1
        with open(self.log_path, "r", encoding="utf-8") as f:
            for lineno, line in enumerate(f):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if seen == i:
                    return rec
                seen += 1
        raise IndexError(f"memory #{i} out of range (log has {seen} valid records)")

    def read_all(self) -> list[dict]:
        """All records in one pass. Corrupt/truncated lines are skipped
        (counted in ``skipped_lines``) rather than crashing the read.

        The corrupt-line counter is a LOCAL tally; only the final assignment to
        ``self._skipped_lines`` takes ``self._lock``. The file I/O itself is
        unlocked (a concurrent ``read_all`` would race on the counter, not on
        the read-only log file).
        """
        out: list[dict] = []
        skipped = 0
        if self.log_path.exists():
            with open(self.log_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        skipped += 1
        with self._lock:
            self._skipped_lines = skipped
        return out

    @property
    def skipped_lines(self) -> int:
        """Count of corrupt/truncated lines skipped by the last bulk read."""
        return self._skipped_lines

    def __len__(self) -> int:
        return self._count_lines()

    def _count_lines(self) -> int:
        """Number of memories = number of valid (parseable) log lines.

        Corrupt/truncated lines (e.g. a process killed mid-write) are not
        memories and are skipped, keeping ``__len__`` consistent with
        ``read_all`` / ``read``. Without this, a stray partial tail line
        would inflate ``len(journal)`` past the valid records and make
        ``cover(len(journal), ...)`` slice into empty member lists.
        """
        if not self.log_path.exists():
            return 0
        n = 0
        with open(self.log_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    json.loads(line)
                except json.JSONDecodeError:
                    continue
                n += 1
        return n

    def reset(self) -> None:
        """Wipe the on-disk log + summary tree for a fresh re-seed.

        Removes LOG.jsonl and every file under TREE/ (the dense-prefix levels)
        but keeps the directories so subsequent appends/builds stay valid. Used
        by an explicit re-sync (``leaFS.temporal_context(reseed=True)``):
        appending onto stale records would duplicate every lesson, so a reseed
        must start from an empty journal.
        """
        if self.log_path.exists():
            self.log_path.unlink()
        tree_dir = self.dir / _TREE_DIR
        if tree_dir.exists():
            for entry in tree_dir.iterdir():
                if entry.is_file():
                    entry.unlink()
        # Re-touch the log so reads of the now-empty journal are well-defined
        # (mirrors __init__'s invariant).
        self.log_path.touch(exist_ok=True)

    # ---- migration from a LessonStore ----------------------------------

    def seed_from_lessons(self, lessons, since: Optional[str] = None) -> int:
        """Append lesson titles not already present, oldest-first. Returns the
        count appended.

        Deduplication is by MEMBERSHIP -- ``(title, created_at)`` -- not by
        timestamp: a lesson is appended only if that pair is not already in the
        log. The previous timestamp skip (``created <= since``) silently dropped
        genuinely-new lessons whose ``created_at`` equalled the high-water
        (common -- ``created_at`` is date-granular and >1 lesson can share a
        day) or was backdated, so it is no longer used. ``since`` is kept in the
        signature for back-compat but membership is the authority.

        Order is by ``lesson.metadata.created_at`` so a high index means most
        recent -- what ``cover`` treats as the present. Tags migrate from
        ``lesson.metadata.tags``. The lesson's ``created_at`` is stamped as the
        record's ``ts`` so :meth:`last_created_at` shares one clock with the
        store.
        """
        ordered = sorted(
            lessons, key=lambda l: getattr(l.metadata, "created_at", "") or ""
        )
        existing = {(r.get("text"), r.get("ts")) for r in self.read_all()}
        added = 0
        for lesson in ordered:
            created = getattr(lesson.metadata, "created_at", "") or ""
            # B2: dedup on the SAME normalization ``append`` stores, not the raw
            # title. A title > SUMMARY_CHARS or with irregular whitespace has
            # stored != raw, so a raw-title key re-appended it on every sync.
            norm = " ".join(str(lesson.title).split())[:SUMMARY_CHARS]
            key = (norm, created)
            if key in existing:
                continue
            self.append(
                lesson.title,
                tags=list(getattr(lesson.metadata, "tags", []) or []),
                ts=created,
            )
            existing.add(key)
            added += 1
        return added

    def last_created_at(self) -> Optional[str]:
        """High-water ``created_at`` of records in the log (max ``ts``), or None if empty.

        Seeded records carry their lesson's ``created_at`` as ``ts``, so this is
        the created-at high-water used by incremental sync (:meth:`seed_from_lessons`
        ``since=``). Returns ``None`` for an empty journal (first-seed path).
        """
        records = self.read_all()
        if not records:
            return None
        return max((r.get("ts", "") or "") for r in records)

    # ---- summary tree (dense prefix) -----------------------------------

    def _tree_path(self, size: int) -> Path:
        return self.dir / _TREE_DIR / str(size)

    def level_count(self, size: int) -> int:
        """How many size-`size` blocks are built (the dense-prefix length)."""
        p = self._tree_path(size)
        if not p.exists():
            return 0
        return p.stat().st_size // _SUMMARY_REC

    def get_summary(self, lo: int, hi: int) -> Optional[str]:
        """Read the built summary text for [lo, hi), or None if not built.

        Returns ONLY the summary text -- the leading ``#<lo>-<hi-1> `` storage
        header is stripped. Callers (and ``TemporalRetriever``) prepend their
        own range prefix; leaking the header rendered ``[#0-1] #0-1 text``
        (range appeared twice). Reads BYTES (``seek``/``read`` in binary) so
        the fixed-width math is byte-correct for multibyte UTF-8 summaries.
        """
        size = hi - lo
        if size <= 0:
            return None
        idx = lo // size
        if idx >= self.level_count(size):
            return None
        with open(self._tree_path(size), "rb") as f:
            f.seek(idx * _SUMMARY_REC)
            chunk = f.read(_SUMMARY_REC)
        # E3: ``_encode_fixed_record`` truncates over-long records to the fixed
        # byte width and strips trailing CONTINUATION bytes, but a cut multibyte
        # sequence can leave a dangling LEADING byte at the record tail, making
        # the chunk invalid UTF-8. ``errors="replace"`` preserves the fixed-byte
        # layout and never crashes (a truncated tail renders with a replacement
        # char); the never-crash invariant matters more than exact equality.
        text = chunk.decode("utf-8", errors="replace").rstrip(" ")
        if not text:
            return None
        header = f"#{lo}-{hi - 1} "
        if text.startswith(header):
            text = text[len(header):]
        return text or None

    def build_summary(self, lo: int, hi: int,
                      compressor: Callable[[int, int, list[dict]], str]) -> str:
        """Build the summary for aligned power-of-two block [lo, hi).

        Enforces the dense-prefix + in-order rule: the block must be an aligned
        power of two, and it must be the next unbuilt block at its level
        (``lo // size == level_count(size)``). Size-2 blocks read their two raw
        memories; larger blocks read their two built child summaries.
        """
        size = hi - lo
        if size < 2 or (size & (size - 1)) != 0 or lo % size != 0:
            raise ValueError(f"[{lo},{hi}) is not an aligned power-of-two block")
        have = self.level_count(size)
        expected_index = lo // size
        if expected_index != have:
            raise ValueError(
                f"out-of-order build: [{lo},{hi}) is block #{expected_index} "
                f"but level {size} is only built through #{have - 1}"
            )
        if size == 2:
            children = [self.read(lo), self.read(lo + 1)]
        else:
            mid = (lo + hi) // 2
            children = [
                {"text": self.get_summary(lo, mid) or ""},
                {"text": self.get_summary(mid, hi) or ""},
            ]
        summary = compressor(lo, hi, children)[:SUMMARY_CHARS]
        # Fixed-BYTE-width record (no separate newline): the padding is the
        # delimiter, so each on-disk record is exactly _SUMMARY_REC bytes and
        # ``file_size // _SUMMARY_REC`` stays exact for multibyte UTF-8.
        record = f"#{lo}-{hi - 1} {summary}"
        data = _encode_fixed_record(record)
        with self._lock:
            with open(self._tree_path(size), "ab") as f:
                f.write(data)
        return summary

    def pending(self) -> list[tuple[int, int]]:
        """Buildable-but-unbuilt blocks whose two halves already exist (children-ready), smallest first.

        Size-2 blocks are ready when both raw memories exist; larger blocks are
        ready when both child summaries are built. With nothing built this is
        exactly the leaf (size-2) backlog; higher levels surface only as their
        children get built, so the tree fills bottom-up.

        Note: this is the *children-ready* subset -- it does NOT include
        higher-level roll-ups until their children are built. ``nap`` should
        consume :meth:`buildable` (all levels) instead. See F10.
        """
        T = len(self)
        todo: list[tuple[int, int]] = []
        size = 2
        while size <= T:
            have = self.level_count(size)
            for k in range(have, T // size):
                lo = k * size
                hi = lo + size
                if size == 2:
                    # raw children exist iff the block fits inside the log
                    todo.append((lo, hi))
                else:
                    mid = (lo + hi) // 2
                    if (self.get_summary(lo, mid) is not None
                            and self.get_summary(mid, hi) is not None):
                        todo.append((lo, hi))
            size *= 2
        return todo

    def buildable(self) -> list[tuple[int, int]]:
        """All buildable-but-unbuilt blocks at EVERY level.

        Unlike :meth:`pending` (children-ready only), this surfaces higher-level
        roll-up work too -- it is the input contract for ``nap``. Built from
        ``leafs.cover.buildable_blocks(T)`` minus already-built blocks.
        """
        from leafs.cover import buildable_blocks

        T = len(self)
        out: list[tuple[int, int]] = []
        for lo, hi in buildable_blocks(T):
            size = hi - lo
            idx = lo // size
            if idx >= self.level_count(size):
                out.append((lo, hi))
        return out

    def zoom(self, lo: int, hi: int) -> list:
        """Return the two halves of block [lo, hi): raw memory for a size-1
        half, else ``{"block": (a,b), "summary": <built or None>}``.

        A size-1 block (``hi - lo == 1``) has no halves -- ``mid == lo`` would
        make the first half ``(lo, lo)`` (degenerate). Return the single raw
        memory instead.

        E4: ``[lo, hi)`` must be an aligned power-of-two block (size 2**k with
        ``lo % size == 0``); otherwise the descent is meaningless and silently
        returns a wrong result. A size-1 block (2**0) is always valid.
        """
        size = hi - lo
        if size < 1 or (size & (size - 1)) != 0 or lo % size != 0:
            raise ValueError(f"[{lo},{hi}) is not an aligned power-of-two block")
        if size == 1:
            return [self.read(lo)]
        mid = (lo + hi) // 2
        out = []
        for a, b in ((lo, mid), (mid, hi)):
            if b - a == 1:
                out.append(self.read(a))
            else:
                out.append({"block": (a, b), "summary": self.get_summary(a, b)})
        return out


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
