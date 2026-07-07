"""LeaFS v4 step-level failure attribution.

Classifies WHERE in the reasoning chain a failure occurred and attributes
it to a specific tool-call step. Pure functions; never raises.
"""

import re

STEP_CATEGORIES = [
    "requirements_misunderstanding",
    "planning_error",
    "execution_error",
    "knowledge_gap",
    "tool_misuse",
    "style_convention_violation",
]

# Keyword → category (first match wins; order matters — specific first).
_CATEGORY_KEYWORDS = [
    ("requirements_misunderstanding",
     [r"\bmisunderst\w+\b", r"\bnot what i (?:asked|wanted|meant)\b",
      r"\bi (?:wanted|meant|expected)\b", r"\bwrong (?:task|requirement)\b"]),
    ("planning_error",
     [r"\bwrong (?:approach|strategy|plan)\b", r"\bshould have\b",
      r"\binstead of (?:doing|approach)\b", r"\bbetter (?:way|approach)\b"]),
    ("execution_error",
     [r"\btypo\b", r"\bsyntax (?:error|wrong)\b", r"\bright (?:idea|approach) but\b",
      r"\bclose but\b", r"\balmost\b", r"\boff by\b"]),
    ("knowledge_gap",
     [r"\bdidn'?t know\b", r"\bdid not know\b", r"\bunaware\b", r"\bmissing (?:info|context)\b",
      r"\byou need to know\b", r"\bnot aware\b"]),
    ("tool_misuse",
     [r"\bwrong (?:function|method|api|tool|command)\b", r"\bused the wrong\b",
      r"\bdeprecated\b", r"\bshouldn'?t use\b"]),
    ("style_convention_violation",
     [r"\bconvention\b", r"\bnaming\b", r"\bstyle\b", r"\blint\b", r"\bformat(ting)?\b"]),
]

# Fallback: map Plan 01 failure_type → step category.
FAILURE_TYPE_TO_STEP = {
    "wrong_approach": "planning_error",
    "wrong_api_or_tool": "tool_misuse",
    "wrong_syntax": "execution_error",
    "wrong_assumption": "requirements_misunderstanding",
    "incomplete_solution": "execution_error",
    "hallucinated_info": "knowledge_gap",
    "style_preference": "style_convention_violation",
    # "other" → no mapping (returns None)
}

_CATEGORY_RES = [
    (cat, [re.compile(p, re.I) for p in pats]) for cat, pats in _CATEGORY_KEYWORDS
]


def classify_failure_step(text, failure_type=None):
    """Classify WHERE the failure is. Returns a category or None."""
    if text:
        low = text
        for cat, patterns in _CATEGORY_RES:
            if any(p.search(low) for p in patterns):
                return cat
    if failure_type and failure_type in FAILURE_TYPE_TO_STEP:
        return FAILURE_TYPE_TO_STEP[failure_type]
    return None


def parse_step(payload):
    """Turn a PostToolUse payload into a step record."""
    tool = (payload.get("tool_name") or "").strip()
    tool_input = payload.get("tool_input") or {}
    tool_result = str(payload.get("tool_result") or "")
    file_path = tool_input.get("file_path") or "" if isinstance(tool_input, dict) else ""
    summary_bits = [tool]
    if file_path:
        summary_bits.append(file_path)
    # Truncate result to keep the log small
    summary = " ".join(summary_bits)
    if tool_result:
        summary += " | " + tool_result[:120]
    return {"tool": tool, "file": file_path, "summary": summary or "(empty step)"}


def attribute_to_learning(learning, category, step_index, now=None):
    """Stamp a learning with the attributed failure step (mutates)."""
    learning["failure_step_category"] = category
    learning["failure_step_index"] = step_index
    lineage = learning.get("lineage")
    if not isinstance(lineage, list):
        lineage = []
        learning["lineage"] = lineage
    lineage.append({
        "date": now,
        "note": f"attributed to step {step_index} ({category})",
    })
    return learning
