"""LeaFS layer-4 CLAUDE.md auto-sync (guarded, idempotent).

Validated MentalModels (level 4a) and promoted ones (4b) are written into a
DELINEATED block inside CLAUDE.md so they reach the agent's system prompt.
The block lives between fixed markers:

    <!-- leafs:auto-pattern-classes -->
    ...managed content...
    <!-- /leafs:auto-pattern-classes -->

Rules (the user approved auto-sync-always but it must never clobber hand-edits):
  - First run (markers absent): INSERT the marker block once, immediately after
    the configured anchor heading.
  - Subsequent runs (markers present): REPLACE only the content between markers,
    never anything outside.
  - Conflict (markers present but the between-markers content is NOT a prior
    managed block — i.e. hand-edits landed inside): ABORT, leave file untouched.
  - Idempotent + reversible: re-running yields the same block; removing a model
    from mental_models.yaml removes it from the block.
"""

import os
import re


OPEN_MARKER = "<!-- leafs:auto-pattern-classes -->"
CLOSE_MARKER = "<!-- /leafs:auto-pattern-classes -->"
# The managed block always begins with this signature line, so we can tell a
# genuine managed block from a hand-edited one.
_SIGNATURE = "<!-- @leafs-managed -->"


def _mental_models():
    """Resolve mental_models in EITHER import universe (tests vs hook subprocess)."""
    try:
        from scripts.lib import mental_models as mm
        return mm
    except ImportError:
        from lib import mental_models as mm
        return mm


def _default_claude_md_path() -> str:
    return os.path.join(os.path.expanduser("~"), ".claude", "CLAUDE.md")


def _render_block(models: list) -> str:
    """Render the managed block content (between markers) from validated models."""
    lines = [_SIGNATURE, ""]
    synced = [m for m in models if m.get("validation_status") == "validated"
              or m.get("level") == "4b"]
    if not synced:
        lines.append("(No validated mental models yet.)")
    for m in synced:
        name = m.get("name", m.get("id", "?"))
        lines.append(f"### {name} ({m.get('level', '4a')})")
        lines.append(f"- **Skeleton:** {m.get('relational_skeleton', '')}")
        lines.append(f"- **Defense:** {m.get('defense', '')}")
        if m.get("level") == "4b" and m.get("disposition"):
            lines.append(f"- **Disposition:** {m.get('disposition')}")
        signals = m.get("tell_signals") or []
        if signals:
            lines.append("- **Tell signals:** " + "; ".join(signals))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def sync(tier_dir, config: dict) -> dict:
    """Sync validated MentalModels into the CLAUDE.md block. Returns a result dict.
    Never raises."""
    try:
        mm = _mental_models()
        path = config.get("layer4_claude_md_path") or _default_claude_md_path()
        anchor = config.get("layer4_claude_md_anchor", "## Pattern Classes")
        models = mm.load_mental_models(tier_dir)
        managed_content = _render_block(models)

        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
        except OSError:
            content = ""

        # Case 1: markers absent → first-run insert after anchor.
        if OPEN_MARKER not in content:
            block = f"{OPEN_MARKER}\n{managed_content}{CLOSE_MARKER}"
            if anchor and anchor in content:
                new_content = content.replace(anchor, anchor + "\n\n" + block, 1)
            else:
                new_content = content.rstrip() + "\n\n" + block + "\n"
            with open(path, "w", encoding="utf-8") as f:
                f.write(new_content)
            n = sum(1 for m in models if m.get("validation_status") == "validated" or m.get("level") == "4b")
            return {"synced": True, "inserted_markers": True, "path": path, "models_synced": n}

        # Case 2: markers present. Extract current between-marker content.
        pattern = re.compile(re.escape(OPEN_MARKER) + r"(.*?)" + re.escape(CLOSE_MARKER), re.DOTALL)
        m = pattern.search(content)
        if not m:
            return {"synced": False, "reason": "open marker without close marker", "path": path}
        current_between = m.group(1)
        # Conflict check: if the existing block does NOT start with our signature,
        # a human edited inside the markers → abort.
        if not current_between.lstrip().startswith(_SIGNATURE):
            return {"synced": False, "conflict": True,
                    "reason": "hand-edits detected inside managed markers; aborting",
                    "path": path}
        # Replace between-marker content.
        new_block = f"{OPEN_MARKER}\n{managed_content}{CLOSE_MARKER}"
        new_content = content[:m.start()] + new_block + content[m.end():]
        with open(path, "w", encoding="utf-8") as f:
            f.write(new_content)
        n = sum(1 for m in models if m.get("validation_status") == "validated" or m.get("level") == "4b")
        return {"synced": True, "inserted_markers": False, "path": path, "models_synced": n}
    except Exception as e:
        return {"synced": False, "reason": f"exception: {e}"}
