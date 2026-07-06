"""Layered retrieval system for LeaFS v2.

Provides domain-aware, layered retrieval with scoring and ranking.
"""

import os
from datetime import datetime, timezone, timedelta
from scripts.lib.config import load_config
from scripts.lib.domains import ALL_DOMAINS, DOMAIN_KEYWORDS, DOMAIN_TO_AGENT_MAP
from scripts.lib.storage import load_index, load_tag_file, global_learnings_dir, project_scope_dir


# Default constants
MAX_ITEMS_DEFAULT = 50
MAX_CHARS_DEFAULT = 8000


# Domain pack definitions
DOMAIN_PACKS = {
    domain: {
        "domain": domain,
        "keywords": DOMAIN_KEYWORDS.get(domain, []),
        "agent_targets": DOMAIN_TO_AGENT_MAP.get(domain, []),
        "markdown_file": f".claude/knowledge/{domain}.md",
        "priority": 0,
    }
    for domain in ALL_DOMAINS
}

# Set priorities (lower = higher priority)
DOMAIN_PACKS["docker"]["priority"] = 1
DOMAIN_PACKS["kubernetes"]["priority"] = 2
DOMAIN_PACKS["terraform"]["priority"] = 3
DOMAIN_PACKS["backend"]["priority"] = 4
DOMAIN_PACKS["fastapi"]["priority"] = 5
DOMAIN_PACKS["database"]["priority"] = 6
DOMAIN_PACKS["auth"]["priority"] = 7
DOMAIN_PACKS["testing"]["priority"] = 8
DOMAIN_PACKS["cicd"]["priority"] = 9
DOMAIN_PACKS["frontend"]["priority"] = 10
DOMAIN_PACKS["general"]["priority"] = 11


def load_domain_pack(domain):
    """Load domain pack information.

    Args:
        domain: Domain name

    Returns:
        Domain pack dict
    """
    return DOMAIN_PACKS.get(domain, {
        "domain": domain,
        "keywords": [],
        "agent_targets": [],
        "markdown_file": "",
        "priority": 99,
    })


def retrieve_layered(
    project_root=None,
    domains=None,
    max_items=None,
    max_chars=None,
    current_scope=None,
):
    """Perform layered retrieval of learnings.

    Args:
        project_root: Optional project root path
        domains: List of active domains
        max_items: Maximum number of learnings to return
        max_chars: Maximum character limit
        current_scope: Current scope context (user/project/local)

    Returns:
        Formatted string with relevant learnings
    """
    config = load_config()

    if max_items is None:
        max_items = config.get("retrieval_max_items", MAX_ITEMS_DEFAULT)
    if max_chars is None:
        max_chars = config.get("retrieval_max_chars", MAX_CHARS_DEFAULT)

    # Collect learnings from multiple sources
    all_learnings = []
    active_domains = domains or []

    # 1. Load from user scope (global learnings)
    user_dir = global_learnings_dir()
    _collect_learnings_from_tier(user_dir, all_learnings, active_domains, current_scope)

    # 2. Load from project scope if project_root provided
    if project_root:
        project_dir = project_scope_dir(project_root)
        if project_dir and os.path.exists(project_dir):
            _collect_learnings_from_tier(project_dir, all_learnings, active_domains, current_scope)

    # 3. Score and rank
    scored = [(l, score_learning(l, active_domains, current_scope)) for l in all_learnings]
    scored.sort(key=lambda x: x[1], reverse=True)

    # 4. Select top N
    selected = [l for l, s in scored[:max_items]]

    # 5. Format output
    result = format_compact_output(selected, max_chars)

    # 6. Add markdown summaries if space permits
    if project_root and len(result) < max_chars * 0.8:
        markdown = _load_markdown_summaries(project_root, active_domains, max_chars - len(result))
        if markdown:
            result = markdown + "\n\n" + result

    return result


def _collect_learnings_from_tier(tier_dir, learnings, active_domains, current_scope):
    """Collect learnings from a tier directory.

    Args:
        tier_dir: Path to tier directory
        learnings: List to append learnings to
        active_domains: List of active domains for filtering
        current_scope: Current scope for scoring
    """
    if not os.path.exists(tier_dir):
        return

    index = load_index(tier_dir)
    for tag_name, tag_info in index.get("tags", {}).items():
        tag_file = tag_info.get("file", f"{tag_name}.yaml")
        tag_data = load_tag_file(tier_dir, tag_file)

        for learning in tag_data.get("learnings", []):
            # Add scope context
            learning["_tier_scope"] = "user" if "learnings" in tier_dir else "project"
            learnings.append(learning)


def score_learning(learning, active_domains=None, current_scope=None,
                   current_failure_category=None):
    """Score a learning for relevance.

    Args:
        learning: Learning dict
        active_domains: List of active domains
        current_scope: Current scope context
        current_failure_category: Optional v4 step-attribution category from
            the active session; a matching learning gets a ranking bonus.

    Returns:
        Numeric score (higher = more relevant)
    """
    score = 0.0
    domains = learning.get("domains", learning.get("tags", []))
    scope = learning.get("scope", "project")

    # Domain match boost (2.0 per domain)
    if active_domains:
        for domain in active_domains:
            if domain in domains:
                score += 2.0

    # Scope match boost (1.5)
    if current_scope and scope == current_scope:
        score += 1.5

    # Confidence factor (0.5 multiplier)
    confidence = learning.get("confidence", 0.5)
    score += confidence * 0.5

    # Recurrence boost (0.2 per occurrence)
    recurrence = learning.get("recurrence_count", 0)
    score += recurrence * 0.2

    # Recency bonus (decay over time)
    last_seen = learning.get("last_seen_at", "")
    if last_seen:
        try:
            if "T" in last_seen:
                dt = datetime.fromisoformat(last_seen.replace("Z", "+00:00"))
            else:
                dt = datetime.strptime(last_seen, "%Y-%m-%d")
            days_old = (datetime.now(timezone.utc) - dt).days
            if days_old < 7:
                score += 0.5
            elif days_old < 30:
                score += 0.2
        except (ValueError, TypeError):
            pass

    # Type priority
    ltype = learning.get("type", "")
    if ltype == "decision":
        score += 0.3
    elif ltype == "architectural":
        score += 0.3
    elif ltype == "bugfix":
        score += 0.1

    # v4 governance: quality bonus (bounded, additive — preserves existing semantics)
    quality = (learning.get("quality_score") or {}).get("total", 0.5)
    try:
        score += float(quality) * 0.5
    except (TypeError, ValueError):
        pass

    # v4 step-attribution: bonus when the learning's failure category matches
    # the session's likely current failure category.
    if current_failure_category and learning.get("failure_step_category") == current_failure_category:
        score += 0.5

    return score


def format_compact_output(learnings, max_chars):
    """Format learnings as compact output.

    Args:
        learnings: List of learning dicts
        max_chars: Maximum character limit

    Returns:
        Formatted string
    """
    if not learnings:
        return ""

    lines = []
    current_len = 0

    for learning in learnings:
        lid = learning.get("id", "???")
        rule = learning.get("rule", "")
        ltype = learning.get("type", "")
        scope_detail = learning.get("scope_detail", "")

        # Build entry
        entry = f"- [{lid}]"

        # Type badge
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

        # Scope detail (concise)
        if scope_detail and scope_detail not in ("project-wide", "global"):
            entry += f" ({scope_detail})"

        # Check if adding would exceed limit
        if current_len + len(entry) + 1 > max_chars:
            break

        lines.append(entry)
        current_len += len(entry) + 1  # +1 for newline

    return "\n".join(lines)


def _load_markdown_summaries(project_root, active_domains, max_chars):
    """Load markdown summaries for active domains.

    Args:
        project_root: Project root path
        active_domains: List of active domains
        max_chars: Character limit

    Returns:
        Formatted markdown summaries string
    """
    if not project_root or not active_domains:
        return ""

    summaries = []
    current_len = 0

    for domain in active_domains:
        # Try to load domain knowledge file
        knowledge_path = os.path.join(project_root, ".claude", "knowledge", f"{domain}.md")
        if not os.path.exists(knowledge_path):
            continue

        try:
            with open(knowledge_path, "r") as f:
                content = f.read()

            # Add header if space permits
            header = f"## {domain.capitalize()}\n"
            if current_len + len(header) + len(content) > max_chars:
                # Truncate content if needed
                remaining = max_chars - current_len - len(header) - 20
                if remaining > 100:
                    content = content[:remaining] + "..."
                else:
                    continue

            summaries.append(header + content)
            current_len += len(header) + len(content)
        except OSError:
            continue

    return "\n\n".join(summaries)
