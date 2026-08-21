"""Safe helpers for the additive YAML file ``pending.yaml``.

These guard the two corruption classes documented in
``~/leafs-corruption-postmortem.md``:

* **Bug A — duplicate top-level ``learnings:`` headers.** A bad append (or a
  naive ``claude-sync pull`` block-paste) emits a fresh header instead of
  appending a ``  - rule:`` item. PyYAML ``safe_load`` then silently keeps
  only the LAST block, orphaning every entry before it.

* **Bug B — ``json.load`` on a YAML file.** ``storage._read_file`` used
  ``json.load``; pending.yaml is YAML, so the read raised and was swallowed
  to ``{}`` → consolidation saw an empty file. (Fixed in ``storage.py``; the
  invariant below catches any relapse or hand-edit regression.)

The helpers are pure (take a path), so they are unit-testable on tmp dirs
without touching the live ``~/.claude/learnings/pending.yaml``.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml


def count_top_headers(text: str, key: str = "learnings") -> int:
    """Count top-level ``key:`` headers (column 0). Healthy file == 1.

    Matches the bare header (``learnings:``), the flow-style empty list
    (``learnings: []`` — what ``yaml.safe_dump`` emits for an empty pending),
    and any inline-value form — but NOT indented keys nested inside entries.

    A ``key:`` line inside a literal/folded block scalar (``|`` / ``>``) body
    is indented under the YAML spec (block scalars require indentation), so it
    never reaches column 0 and is already excluded. (CR-D6 was investigated and
    reclassified not-a-bug for valid YAML: a block-scalar body at column 0 is
    itself malformed YAML that PyYAML mis-parses regardless of this count.)
    """
    pat = f"{key}:"
    return sum(1 for ln in text.splitlines() if ln.startswith(pat))


def count_rule_items(text: str) -> int:
    """Count ``- rule:`` items at ANY consistent indent.

    PyYAML ``safe_dump`` emits block sequences with the dash at column 0
    (``learnings:\\n- rule:``); the LeaFS hand-convention is 2-space indent
    (``  - rule:``). Both are valid YAML and parse identically, so we match
    either — do NOT hard-code the indent or a future ``safe_dump`` rewrite
    will false-fail.
    """
    return len(re.findall(r"^\s*-\s+rule:\s", text, re.M))


def check_pending_invariant(path, key: str = "learnings"):
    """Return ``(ok, message)`` for the single-header + parser==text invariant.

    ok is True iff the file has exactly one top-level ``key:`` header AND
    ``yaml.safe_load`` sees the same number of items as the text has
    ``- rule:`` lines. Catches both duplicate headers and parse drift.
    """
    p = Path(path)
    if not p.exists():
        return False, f"missing file: {p}"
    text = p.read_text(encoding="utf-8")
    headers = count_top_headers(text, key)
    if headers != 1:
        return False, f"expected 1 top-level `{key}:` header, got {headers}"
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        return False, f"yaml parse error: {e}"
    seen = len(data.get(key) or [])
    counted = count_rule_items(text)
    if seen != counted:
        return False, f"safe_load sees {seen} entries but text has {counted} `- rule:` items"
    return True, f"1 header + {seen} items, parser==text"


def safe_append_pending(path, entry: dict, key: str = "learnings") -> int:
    """Append ``entry`` to the list under ``key`` in the YAML file at ``path``.

    Two paths:

    * ``pending.yaml`` + key ``learnings`` (the LeaFS default): delegate to
      the LOCKED ``storage.append_pending`` (exclusive flock + atomic
      tmp/replace write), serialized against capture / consolidate / refine
      writers. Structurally incapable of emitting a duplicate header.

    * any other path/key: generic unlocked load→append→write via
      yaml.safe_load/safe_dump (no storage coupling — storage only knows
      about ``pending.yaml``/``learnings``).

    Raises TypeError if ``entry`` is not a dict. Returns the new list length.
    """
    if not isinstance(entry, dict):
        raise TypeError("entry must be a dict")
    p = Path(path)
    if p.name == "pending.yaml" and key == "learnings":
        # Local import: storage imports this module locally (avoid import cycle).
        from scripts.lib.storage import append_pending

        return append_pending(str(p.parent), entry)

    # Generic path: preserve the caller's file and key.
    data = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else None
    data = data if isinstance(data, dict) else {}
    items = data.get(key)
    items = items if isinstance(items, list) else []
    items.append(entry)
    data[key] = items
    p.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=False),
        encoding="utf-8",
    )
    return len(items)
