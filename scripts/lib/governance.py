"""LeaFS v4 data-governance layer.

Filters learning quality at ingest and folds quality into retrieval ranking.
All heuristics are lexical (no ML) — no GPU/network per project constraints.
Never raises; bad input → neutral defaults.
"""

import re

# Indicators that a rule is tied to a specific case rather than a principle.
_ONE_OFF_INDICATORS = [
    re.compile(r"\b\d+\.\d+\.\d+[a-z0-9.-]*\b", re.I),   # version 1.2.3-beta
    re.compile(r"/(?:Users|home|tmp|var|etc)/\S+"),       # absolute unix path
    re.compile(r"[A-Za-z]:\\\S+"),                        # windows path
    re.compile(r"\bLine\s+\d+", re.I),
    re.compile(r"\b0x[0-9a-f]+\b", re.I),
]

# Words that signal a generalizable principle.
_GENERALIZERS = [
    "always", "never", "use", "avoid", "prefer", "must", "should",
    "any", "every", "all", "before", "after", "when",
]

# Testable / verifiable terms.
_VERIFIABLE_TERMS = [
    "returns", "raises", "throws", "fails", "error", "exception",
    "assert", "test", "401", "403", "404", "500", "null", "undefined",
    "expir", "revok", "reject",
]

_HEDGE_WORDS = ["maybe", "probably", "might", "i think", "sort of", "kind of"]


def _rule_text(learning):
    parts = [learning.get("rule", ""), learning.get("why", "")]
    return " ".join(p for p in parts if p)


def detect_one_off(learning):
    """True if the rule references a highly specific case without a principle.

    Heuristic: contains a one-off indicator (version / path / line) AND does
    NOT contain any generalizer keyword.
    """
    text = _rule_text(learning)
    if not text:
        return False
    has_indicator = any(p.search(text) for p in _ONE_OFF_INDICATORS)
    if not has_indicator:
        return False
    low = text.lower()
    return not any(re.search(r"\b" + re.escape(g) + r"\b", low) for g in _GENERALIZERS)


def score_quality(learning):
    """Score a learning on specificity/generality/clarity/verifiability.

    Each component is 0..1; total is a weighted mean. Pure function.
    """
    rule = (learning.get("rule") or "").strip()
    low = rule.lower()
    words = re.findall(r"[a-z0-9_]+", low)

    # Specificity: best in a mid length-band; too short = vague, too long = rambling.
    n = len(rule)
    if n == 0:
        specificity = 0.0
    elif 20 <= n <= 160:
        specificity = 1.0
    elif 10 <= n < 20 or 160 < n <= 280:
        specificity = 0.6
    else:
        specificity = 0.3

    # Generality: presence of generalizer verbs.
    hits = sum(1 for g in _GENERALIZERS if re.search(r"\b" + re.escape(g) + r"\b", low))
    generality = min(1.0, hits / 2.0)

    # Clarity: penalize hedges; reward reasonable avg word length.
    hedge_count = sum(1 for h in _HEDGE_WORDS if h in low)
    clarity = max(0.0, 1.0 - 0.3 * hedge_count)
    if words:
        avg_len = sum(len(w) for w in words) / len(words)
        if 4.0 <= avg_len <= 8.0:
            clarity = min(1.0, clarity + 0.2)

    # Verifiability: presence of testable terms.
    v_hits = sum(1 for t in _VERIFIABLE_TERMS if t in low)
    verentiability = min(1.0, v_hits / 2.0)

    total = (0.25 * specificity + 0.30 * generality + 0.20 * clarity +
             0.25 * verentiability)
    return {
        "specificity": round(specificity, 3),
        "generality": round(generality, 3),
        "clarity": round(clarity, 3),
        "verentiability": round(verentiability, 3),
        "total": round(total, 3),
    }


def is_low_quality(learning, threshold=0.4):
    return score_quality(learning)["total"] < threshold


def enforce_preference_scope(learning):
    """Preferences never go global: clamp scope to project/local. Mutates."""
    if learning.get("type") == "preference" and learning.get("scope") == "user":
        learning["scope"] = "project"
    return learning


def classify(learning, one_off_enabled=True, quality_threshold=0.4):
    """Annotate a learning with governance flags. Returns the (mutated) dict.

    - quality_score: the full score dict
    - low_quality: True if total < quality_threshold
    - one_off: True if detect_one_off → forces scope 'local', saves original_scope
    """
    learning["quality_score"] = score_quality(learning)
    learning["low_quality"] = learning["quality_score"]["total"] < quality_threshold

    if one_off_enabled and detect_one_off(learning):
        learning["one_off"] = True
        if learning.get("scope") != "local":
            learning["original_scope"] = learning.get("scope")
            learning["scope"] = "local"
        tags = learning.get("tags") or []
        if "session-only" not in tags:
            learning["tags"] = tags + ["session-only"]
    else:
        learning.setdefault("one_off", False)

    return learning


def priority_score(learning, relevance, now=None, quality_default=0.5):
    """confidence × recency × relevance × quality, normalized to 0..1.

    `now` is YYYY-MM-DD (testing). recency decays over 90 days.
    """
    from datetime import datetime, date
    confidence = float(learning.get("confidence", 0.5) or 0.5)
    relevance = max(0.0, min(1.0, float(relevance or 0.0)))
    q = (learning.get("quality_score") or {}).get("total", quality_default)
    q = float(q or quality_default)

    last_seen = learning.get("last_seen_at") or learning.get("last_used") or ""
    recency = 1.0
    if last_seen and now:
        try:
            d = last_seen[:10]
            delta = (date.fromisoformat(now) - date.fromisoformat(d)).days
            recency = max(0.1, 1.0 - delta / 90.0)
        except (ValueError, TypeError):
            pass

    raw = confidence * relevance * recency * q
    return round(max(0.0, min(1.0, raw)), 4)
