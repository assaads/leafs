"""leaFS configuration utilities -- Phase 7.

Hand-rolled, dependency-free YAML reader scoped to leaFS's *flat* config
schema (top-level scalars, one level of nested tables, dash-lists under a
table key). This is NOT a general YAML parser -- no flow style, no anchors,
no multi-document support, no tags. Per resolved design decision #2 the
package stays stdlib-only (no PyYAML dependency).

Public surface:

* :data:`DEFAULT_CONFIG` -- the built-in fallback config (matches
  ``config/leafs_config.yaml``).
* :func:`parse_yaml` -- best-effort flat-schema YAML reader; returns ``{}``
  on any parse confusion so callers fall back to defaults (never raises).
* :func:`load_config` -- resolves, reads and env-overrides the config dict.
* :func:`sanitize_path` -- path-traversal guard (spec SECURITY line 731).

The reader is conservative on purpose: ~80 lines covering exactly the leaFS
schema. Anything it cannot understand makes it return ``{}`` rather than
raise, so a malformed config never takes the package down -- the caller
silently gets :data:`DEFAULT_CONFIG`.
"""

from __future__ import annotations

import copy
import os
import re
from typing import Optional

__all__ = ["DEFAULT_CONFIG", "parse_yaml", "load_config", "sanitize_path"]


# Default configuration -- mirrors config/leafs_config.yaml verbatim. Used
# when no config file resolves or a resolved file fails to parse.
DEFAULT_CONFIG: dict = {
    "store_path": "./leafs-data",
    "log_path": "./leafs-logs",
    "review": {
        "stale_threshold_days": 30,
        "duplicate_similarity_threshold": 0.7,
        "pattern_min_occurrences": 3,
    },
    "metrics": {
        "export_formats": ["json", "prometheus"],
        "prometheus_path": "./leafs-data/metrics/leafs.prom",
        "json_path": "./leafs-data/metrics/leafs.json",
    },
    "integration": {
        "auto_commit": False,
        "git_repo": None,
    },
    "cli": {
        "default_lesson_type": "KNOWLEDGE",
        "default_confidence": "MEDIUM",
        "max_search_results": 20,
    },
    "log": {
        "max_bytes": 10 * 1024 * 1024,  # 10 MB; bounds applications.jsonl
    },
}


# Inline comment: whitespace + '#'. A '#' NOT preceded by whitespace (e.g. the
# '#' inside ``http://host/path#fragment``) is preserved -- conservative so
# URL values don't get truncated.
_INLINE_COMMENT = re.compile(r"\s+#.*$")


def _strip_comment(line: str) -> str:
    """Return ``line`` with comments removed.

    Full-line comments (``# foo``) collapse to ``""``; inline comments
    (``key: val  # note``) are trimmed. A ``#`` glued directly to a value
    with no preceding whitespace is left intact.
    """
    if line.lstrip(" ").startswith("#"):
        return ""
    m = _INLINE_COMMENT.search(line)
    if m:
        return line[: m.start()]
    return line


def _coerce(val: str):
    """Coerce a raw YAML scalar string to its Python value."""
    if val == "" or val.lower() == "null" or val == "~":
        return None
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    try:
        return int(val)
    except ValueError:
        pass
    try:
        return float(val)
    except ValueError:
        pass
    if (len(val) >= 2 and val[0] == '"' and val[-1] == '"') or (
        val[0] == "'" and val[-1] == "'"
    ):
        return val[1:-1]
    return val


def parse_yaml(text: str) -> dict:
    """Parse ``text`` as leaFS-flat YAML; return ``{}`` on any confusion.

    Supports top-level scalars, one level of nested tables (``key:`` followed
    by indented ``key: value`` lines), and dash-lists under a table key.
    Anything else raises internally and is caught -> ``{}``.
    """
    try:
        # Pre-clean: strip comments / blanks, capture (indent, content).
        cleaned: list[tuple[int, str]] = []
        for raw in text.splitlines():
            line = _strip_comment(raw)
            if not line.strip():
                continue
            content = line.strip()
            indent = len(line) - len(line.lstrip(" "))
            cleaned.append((indent, content))

        root: dict = {}
        # Stack of (indent, container-dict) for nested tables.
        stack: list[tuple[int, dict]] = [(-1, root)]
        # When a bare ``key:`` is followed by dash items, remember the list
        # object and its key indent so subsequent items can append.
        open_list: Optional[tuple[list, int]] = None

        i = 0
        n = len(cleaned)
        while i < n:
            indent, content = cleaned[i]

            # ---- list item ----
            if content == "-" or content.startswith("- "):
                if open_list is None or indent <= open_list[1]:
                    raise ValueError("dangling list item without owning key")
                item_raw = content[1:].strip()
                open_list[0].append(_coerce(item_raw))
                i += 1
                continue

            # Non-list line closes any open list at this indent or shallower.
            if open_list is not None and indent <= open_list[1]:
                open_list = None

            if ":" not in content:
                raise ValueError("unparseable line: " + content)

            key, _, val = content.partition(":")
            key = key.strip()
            val = val.strip()

            # Pop to the parent whose indent is strictly less than ours.
            while len(stack) > 1 and stack[-1][0] >= indent:
                stack.pop()
            parent = stack[-1][1]

            if val == "":
                # Bare key -- look ahead to decide dict / list / None.
                has_child = False
                child_is_list = False
                if i + 1 < n:
                    next_indent, next_content = cleaned[i + 1]
                    if next_indent > indent:
                        has_child = True
                        child_is_list = (
                            next_content == "-" or next_content.startswith("- ")
                        )
                if not has_child:
                    parent[key] = None
                elif child_is_list:
                    lst: list = []
                    parent[key] = lst
                    open_list = (lst, indent)
                else:
                    d: dict = {}
                    parent[key] = d
                    stack.append((indent, d))
            else:
                parent[key] = _coerce(val)
            i += 1

        return root
    except Exception:
        return {}


def _resolve_config_path(explicit: Optional[str]) -> Optional[str]:
    """Resolve the config file path per precedence: arg > env > home > repo."""
    if explicit:
        return explicit
    env_path = os.environ.get("LEAFS_CONFIG_PATH")
    if env_path:
        return env_path
    home_cfg = os.path.expanduser("~/.leafs/config.yaml")
    if os.path.isfile(home_cfg):
        return home_cfg
    # Repo-level default, resolved relative to CWD (LOG assumption).
    cwd_cfg = os.path.join("config", "leafs_config.yaml")
    if os.path.isfile(cwd_cfg):
        return cwd_cfg
    return None


def load_config(config_path: Optional[str] = None) -> dict:
    """Load the leaFS config dict.

    Path resolution: explicit ``config_path`` arg > ``LEAFS_CONFIG_PATH`` env
    var > ``~/.leafs/config.yaml`` (if present) > ``config/leafs_config.yaml``
    relative to CWD (if present) > :data:`DEFAULT_CONFIG`.

    On an unreadable file or a parse that yields ``{}`` (malformed), falls
    back to :data:`DEFAULT_CONFIG` -- never raises.

    Finally, ``LEAFS_STORE_PATH`` / ``LEAFS_LOG_PATH`` env vars override the
    ``store_path`` / ``log_path`` keys on top of whatever was loaded.
    """
    path = _resolve_config_path(config_path)
    config: Optional[dict] = None
    if path and os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeDecodeError):
            config = None
        else:
            parsed = parse_yaml(text)
            if parsed:  # non-empty dict
                config = parsed
    if config is None:
        config = copy.deepcopy(DEFAULT_CONFIG)

    # Env-var overrides sit above the file but below an explicit leaFS() arg
    # (the arg wiring lives in leafs.integration.leaFS.__init__).
    env_store = os.environ.get("LEAFS_STORE_PATH")
    if env_store:
        config["store_path"] = env_store
    env_log = os.environ.get("LEAFS_LOG_PATH")
    if env_log:
        config["log_path"] = env_log
    return config


def sanitize_path(path: str, base: Optional[str] = None) -> str:
    """Resolve ``path`` (optionally under ``base``) and guard against traversal.

    If ``base`` is given, the resolved absolute path must remain within it;
    a ``..`` escape raises :class:`ValueError` (spec SECURITY line 731).
    Returns the resolved absolute path.
    """
    if base is not None:
        base_abs = os.path.abspath(base)
        resolved = os.path.abspath(os.path.join(base_abs, path))
        if resolved != base_abs and not resolved.startswith(base_abs + os.sep):
            raise ValueError(
                f"path {path!r} escapes base directory {base!r}"
            )
        return resolved
    return os.path.abspath(path)
