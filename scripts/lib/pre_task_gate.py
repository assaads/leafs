"""Pre-task risk gate — pure scoring + formatting helpers.

Given the set of learnings relevant to the current prompt (already filtered by
tag via ``storage.detect_tags``), rank which ones represent a *recurring past
failure* worth warning about before work begins. This is the LeaFS analog of
the article's "upstream filter / strategist screens the brief" loop: instead of
learning only AFTER a mistake, surface relevant past failures proactively.

Pure functions only — no I/O. The hook entrypoint (scripts/pre_task_gate.py)
does the stdin/store work and calls into here.
"""

# A learning is treated as a "risk" if it carries a failure signal.
# failure_type / fix_category are populated by bug_capture.py + evolution;
# a high applied_count means we have hit this before repeatedly.
_FAILURE_KEYS = ("failure_type", "fix_category")


def _is_risk(learning):
    """True if the learning represents a recurring failure worth gating on.

    A learning is a risk if it carries an explicit failure signal
    (failure_type / fix_category) AND has been applied at least once OR is at
    least moderately confident. A high-confidence learning with no explicit
    failure key is still admitted (it will rank below a failure-keyed item) so
    that strong-but-non-failure guidance can be surfaced too. Only LOW-confidence
    learnings with no failure signal are excluded as not-yet-a-risk.
    """
    metrics = learning.get("metrics") or {}
    applied = metrics.get("applied_count", 0) if isinstance(metrics, dict) else 0
    conf = float(learning.get("confidence", 0.0) or 0.0)
    has_failure = any(learning.get(k) for k in _FAILURE_KEYS)
    if has_failure:
        # A failure-type learning that has only ever been seen once and is low
        # confidence is not yet a "recurring" risk.
        return applied >= 1 or conf >= 0.6
    # No explicit failure key: admit only high-confidence guidance so it can be
    # ranked (lower than any failure-keyed item). Low-confidence noise is
    # excluded entirely (spec matrix: "low-conf-no-failure excluded").
    return conf >= 0.6


def score_risk(learnings):
    """Rank learnings by how much of a recurring risk they pose.

    Returns a list of ``{"rule", "score", "reason"}`` dicts, highest score
    first, containing ONLY items that pass ``_is_risk``. Score is a weighted
    blend of confidence and recurrence (applied_count), clamped to [0, 1].
    """
    items = []
    for l in learnings:
        if not isinstance(l, dict) or not _is_risk(l):
            continue
        conf = max(0.0, min(1.0, float(l.get("confidence", 0.0) or 0.0)))
        metrics = l.get("metrics") or {}
        applied = metrics.get("applied_count", 0) if isinstance(metrics, dict) else 0
        # recurrence saturates at 5 occurrences
        recurrence = max(0.0, min(1.0, applied / 5.0))
        score = round(max(0.0, min(1.0, 0.5 * conf + 0.5 * recurrence)), 4)
        reason_bits = []
        if l.get("failure_type"):
            reason_bits.append(f"failure_type={l['failure_type']}")
        if l.get("fix_category"):
            reason_bits.append(f"fix_category={l['fix_category']}")
        reason_bits.append(f"seen {applied}x")
        items.append({
            "rule": l.get("rule", ""),
            "score": score,
            "reason": ", ".join(reason_bits),
        })
    items.sort(key=lambda d: d["score"], reverse=True)
    return items


def format_warning(prompt, risk_items, max_items=3):
    """Format the additionalContext body. Empty string if nothing to say."""
    if not risk_items:
        return ""
    lines = ["LEAFS PAST-FAILURE RISK — relevant recurring failures for this task:"]
    for item in risk_items[:max_items]:
        lines.append(f"  • {item['rule']}  ({item['reason']})")
    lines.append("Review the above before proceeding; do not repeat these failures.")
    return "\n".join(lines)
