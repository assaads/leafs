"""Promotion engine for LeaFS v2.

Handles promotion of structured learnings to markdown and agent memory.
"""

import os
import re
from datetime import datetime, timezone
from scripts.lib.config import load_config
from scripts.lib.domains import DOMAIN_TO_AGENT_MAP, ALL_DOMAINS


def should_promote(learning, config=None):
    """Determine if a learning should be promoted.

    Args:
        learning: Learning dict
        config: Optional config dict (loads default if not provided)

    Returns:
        True if learning should be promoted, False otherwise
    """
    if config is None:
        config = load_config()

    # Check if promotion is enabled
    if not config.get("markdown_promotion_enabled", False):
        return False

    # Check confidence threshold
    confidence = learning.get("confidence", 0.5)
    conf_threshold = config.get("promotion_confidence_threshold", 0.85)
    if confidence >= conf_threshold:
        return True

    # Check recurrence threshold
    recurrence = learning.get("recurrence_count", 0)
    recur_threshold = config.get("promotion_recurrence_threshold", 3)
    if recurrence >= recur_threshold:
        return True

    # Check for explicit "remember:" marker
    raw_context = learning.get("raw_context", "") + learning.get("why", "")
    if "remember:" in raw_context.lower() or "note:" in raw_context.lower():
        return True

    # Decision and architectural types always promote
    ltype = learning.get("type", "")
    if ltype in ["decision", "architectural"]:
        return True

    return False


def determine_promotion_targets(learning, project_root=None):
    """Determine promotion targets for a learning.

    Args:
        learning: Learning dict
        project_root: Optional project root path

    Returns:
        List of target file paths
    """
    targets = []
    domains = learning.get("domains", learning.get("tags", []))
    scope = learning.get("scope", "project")
    ltype = learning.get("type", "")

    # Determine markdown targets
    if scope == "project" and project_root:
        # Domain-specific knowledge files
        for domain in domains:
            if domain in ALL_DOMAINS and domain != "general":
                targets.append(f".claude/knowledge/{domain}.md")

        # High-level decisions to CLAUDE.md
        if ltype in ["decision", "architectural"]:
            targets.append("CLAUDE.md")

    # Determine agent memory targets
    agent_targets = learning.get("agent_targets", [])
    if not agent_targets and domains:
        # Map domains to agents
        for domain in domains:
            agents = DOMAIN_TO_AGENT_MAP.get(domain, [])
            for agent in agents:
                if agent not in agent_targets:
                    agent_targets.append(agent)

    for agent in agent_targets:
        if scope == "project" and project_root:
            targets.append(f".claude/agent-memory/{agent}/MEMORY.md")
        elif scope == "user":
            targets.append(f"~/.claude/agent-memory/{agent}/MEMORY.md")
        elif scope == "local" and project_root:
            targets.append(f".claude/agent-memory-local/{agent}/MEMORY.md")

    return targets


def deduplicate_markdown_entry(existing_lines, new_entry):
    """Check if new entry is duplicate of existing.

    Args:
        existing_lines: List of existing markdown lines
        new_entry: New entry text

    Returns:
        True if duplicate, False otherwise
    """
    # Simple Jaccard similarity check
    def word_set(text):
        return set(re.findall(r"\w+", text.lower()))

    new_words = word_set(new_entry)

    for line in existing_lines:
        if not line.strip().startswith("-"):
            continue
        existing_words = word_set(line)
        if new_words and existing_words:
            intersection = len(new_words & existing_words)
            union = len(new_words | existing_words)
            if union > 0 and intersection / union >= 0.7:
                return True

    return False


def promote_to_markdown(learning, target_path, project_root=None):
    """Promote a learning to a markdown file.

    Args:
        learning: Learning dict
        target_path: Path to markdown file (relative to project_root or absolute)
        project_root: Optional project root for relative paths

    Returns:
        True if promoted, False if skipped (duplicate) or error
    """
    if not target_path:
        return False

    # Resolve absolute path
    if project_root and not os.path.isabs(target_path):
        full_path = os.path.join(project_root, target_path)
    else:
        full_path = target_path

    # Create directory if needed
    os.makedirs(os.path.dirname(full_path), exist_ok=True)

    # Generate entry
    entry = _format_markdown_entry(learning)

    # Check for duplicates
    existing_lines = []
    if os.path.exists(full_path):
        with open(full_path, "r") as f:
            existing_lines = f.readlines()

    if deduplicate_markdown_entry(existing_lines, entry):
        return False  # Skipped (duplicate)

    # Append entry
    with open(full_path, "a") as f:
        # Add newline if file doesn't end with one
        if existing_lines and not existing_lines[-1].endswith("\n"):
            f.write("\n")
        f.write(entry + "\n")

    return True


def promote_to_agent_memory(learning, target_dir):
    """Promote a learning to agent memory.

    Args:
        learning: Learning dict
        target_dir: Agent memory directory path

    Returns:
        True if promoted, False otherwise
    """
    if not target_dir:
        return False

    # Expand ~ if present
    target_dir = os.path.expanduser(target_dir)

    # Create directory
    os.makedirs(target_dir, exist_ok=True)

    memory_path = os.path.join(target_dir, "MEMORY.md")

    # Generate entry
    entry = _format_markdown_entry(learning, for_agent=True)

    # Check for duplicates
    existing_lines = []
    if os.path.exists(memory_path):
        with open(memory_path, "r") as f:
            existing_lines = f.readlines()

    if deduplicate_markdown_entry(existing_lines, entry):
        return False  # Skipped (duplicate)

    # Append entry
    with open(memory_path, "a") as f:
        if existing_lines and not existing_lines[-1].endswith("\n"):
            f.write("\n")
        f.write(entry + "\n")

    return True


def _format_markdown_entry(learning, for_agent=False):
    """Format a learning as a markdown entry.

    Args:
        learning: Learning dict
        for_agent: If True, format for agent memory (more concise)

    Returns:
        Formatted markdown string
    """
    lid = learning.get("id", "???")
    rule = learning.get("rule", "")
    ltype = learning.get("type", "")
    why = learning.get("why", "")
    scope_detail = learning.get("scope_detail", "")

    # Build entry
    entry = f"- [{lid}]"

    # Add type badge
    type_badges = {
        "preference": "pref",
        "bugfix": "fix",
        "pattern": "pattern",
        "reinforcement": "ok",
        "decision": "decision",
        "workaround": "workaround",
    }
    if ltype and ltype in type_badges:
        entry += f"[{type_badges[ltype]}]"

    entry += f" {rule}"

    # Add scope detail if relevant
    if scope_detail and scope_detail not in ("project-wide", "global"):
        entry += f" ({scope_detail})"

    # Add why if present and not for agent (agents prefer concise)
    if why and not for_agent:
        entry += f" — {why}"

    return entry
