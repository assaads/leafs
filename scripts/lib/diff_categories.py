"""Diff-and-learn fix-category taxonomy + classifier (article Loop 2).

A shared, ordered taxonomy of fix categories so that recurring fixes can be
counted across DISTINCT instances and proposed as standing rules (after >=3
distinct occurrences, human-approved — see evolution.propose_diff_patterns).

Classifier inputs:
- old_string / new_string: the Edit/Write tool's before/after
- signal_text: optional surrounding text (commit msg, captured signal) carrying
  explicit fix keywords

Categories are ordered most-specific-first; the first match wins. Returns
(category, confidence) or None when evidence is too weak to classify.
"""

import re

# (category, [compiled patterns searched against combined text], base_confidence)
# "combined text" = signal_text + " " + new_string + " " + old_string
FIX_CATEGORIES = [
    ("missing-import", [re.compile(r"\bmissing import\b", re.I),
                        re.compile(r"\badded? import\b", re.I),
                        re.compile(r"^import \w+$", re.M)], 0.85),
    ("off-by-one", [re.compile(r"\boff[- ]by[- ]one\b", re.I),
                    re.compile(r"range\(.+,\s*.+\s*-\s*1\)"),
                    re.compile(r"range\(.+\+\s*1\b")], 0.85),
    ("race-concurrency", [re.compile(r"\brace (?:condition|car )?\b", re.I),
                          re.compile(r"\bdeadlock\b", re.I),
                          re.compile(r"\bwith\s+[\w.]+_?lock\b", re.I),
                          re.compile(r"\bthreading\.Lock\b"),
                          re.compile(r"\basyncio\.Lock\b")], 0.85),
    ("resource-leak", [re.compile(r"\b(?:resource|fd|file|connection|handle) leak\b", re.I),
                       re.compile(r"\bwith\s+open\b"),
                       re.compile(r"\bcontextlib\.closing\b")], 0.80),
    ("null-guard", [re.compile(r"\bnull check\b", re.I),
                    re.compile(r"\b(?:is|==)\s+None\b"),
                    re.compile(r"\bguard(?:ing)?\s+(?:against\s+)?null\b", re.I)], 0.80),
    ("error-handling", [re.compile(r"\btry:\b"),
                        re.compile(r"\bexcept\b"),
                        re.compile(r"\b(?:raise|return)\s+40[0-9]"),
                        re.compile(r"\bgraceful(?:ly)?\b.*\bhandle", re.I)], 0.75),
    ("type-coerce", [re.compile(r"\b(?:int|str|float|bool|list|dict)\([^)]*\)"),
                     re.compile(r"\btype(?:-?cast|ing|error)\b", re.I)], 0.70),
    ("logic-inversion", [re.compile(r"\bif\s+not\b"),
                         re.compile(r"\binvert(?:ed|ing)?\s+(?:the\s+)?logic\b", re.I),
                         re.compile(r"\bflipped?\s+(?:the\s+)?condition\b", re.I)], 0.65),
]

# Catch-all keywords that, with no specific category, still indicate a fix.
_GENERIC_FIX_SIGNALS = re.compile(
    r"\b(?:fix|fixed|fixing|bug|patch|root cause|workaround)\b", re.I)


def classify_fix(old_string="", new_string="", tool_name="", signal_text=""):
    """Classify an edit into a fix category.

    Returns ``(category, confidence)`` or ``None`` if evidence is too weak.
    Pure function. Categories are tried most-specific-first; first match wins.
    """
    old_string = old_string or ""
    new_string = new_string or ""
    signal_text = signal_text or ""
    combined = f"{signal_text} {new_string} {old_string}".strip()

    for category, patterns, base in FIX_CATEGORIES:
        for pat in patterns:
            if pat.search(combined):
                return (category, base)

    # Weak catch-all: a fix signal keyword with no specific category.
    if _GENERIC_FIX_SIGNALS.search(signal_text):
        return ("other-fix", 0.60)

    return None
