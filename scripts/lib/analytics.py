"""LeaFS v4 cross-session analytics.

Computes error frequency (by category + technology), coverage gaps,
improvement trends, cross-project patterns, and time-saved totals.
Periodic only — never on the retrieval path. Pure functions; never raises.
"""

import json
import os
import yaml
from datetime import datetime, timedelta

_NON_TAG_FILES = ("index.yaml", "pending.yaml", "_uncategorized.yaml",
                  "_archive.yaml", "config.yaml", "leafs-config.yaml",
                  "patterns.yaml", "_proposals.yaml", "_decisions.yaml",
                  "_analytics.yaml")


def _read_json(path):
    try:
        with open(path) as f:
            return yaml.safe_load(f)
    except (FileNotFoundError, ValueError, yaml.YAMLError):
        return None


def _iter_learnings(tier_dir):
    try:
        files = os.listdir(tier_dir)
    except OSError:
        return
    for fname in sorted(files):
        if not fname.endswith(".yaml") or fname in _NON_TAG_FILES:
            continue
        data = _read_json(os.path.join(tier_dir, fname))
        learnings = (data or {}).get("learnings")
        if isinstance(learnings, list):
            for l in learnings:
                if isinstance(l, dict):
                    yield l


def _metrics(learning):
    m = learning.get("metrics") or {}
    return m if isinstance(m, dict) else {}


def error_frequency_by_category(tier_dir):
    by_ft, by_step = {}, {}
    for l in _iter_learnings(tier_dir):
        ft = l.get("failure_type")
        if ft:
            by_ft[ft] = by_ft.get(ft, 0) + 1
        sc = l.get("failure_step_category")
        if sc:
            by_step[sc] = by_step.get(sc, 0) + 1
    return {"failure_type": by_ft, "failure_step_category": by_step}


def error_frequency_by_technology(tier_dir):
    by_tech = {}
    for l in _iter_learnings(tier_dir):
        for t in (l.get("tags") or l.get("domains") or []):
            by_tech[t] = by_tech.get(t, 0) + 1
    return by_tech


def coverage_gaps(tier_dir, min_confidence=0.7):
    """Categories with failures but no high-confidence entry → candidate to create."""
    with_failures = set()
    high_conf = set()
    for l in _iter_learnings(tier_dir):
        ft = l.get("failure_type")
        if not ft:
            continue
        m = _metrics(l)
        if m.get("failures", 0) > 0:
            with_failures.add(ft)
        if l.get("confidence", 0) >= min_confidence:
            high_conf.add(ft)
    return sorted(with_failures - high_conf)


def improvement(tier_dir, window_days=30):
    """Compare aggregate success_rate of recent vs older entries."""
    cutoff = datetime.utcnow() - timedelta(days=window_days)

    def _rate(bucket):
        if not bucket:
            return None
        applied = sum(_metrics(l).get("applied_count", 0) for l in bucket)
        if not applied:
            return None
        succ = sum(_metrics(l).get("successes", 0) for l in bucket)
        return succ / applied

    recent, older = [], []
    for l in _iter_learnings(tier_dir):
        created = (l.get("created") or (l.get("created_at") or "")[:10])
        try:
            d = datetime.strptime(created, "%Y-%m-%d")
        except (ValueError, TypeError):
            continue
        (recent if d >= cutoff else older).append(l)

    r_rate = _rate(recent)
    o_rate = _rate(older)
    direction = "unknown"
    if r_rate is not None and o_rate is not None:
        direction = "improving" if r_rate > o_rate else ("flat" if r_rate == o_rate else "worsening")
    return {"recent_success_rate": r_rate or 0.0,
            "older_success_rate": o_rate or 0.0,
            "direction": direction,
            "recent_n": len(recent), "older_n": len(older)}


def cross_project_patterns(tier_dirs, min_tiers=2):
    """failure_types appearing in >= min_tiers distinct tiers → global candidate."""
    type_to_tiers = {}
    for tier in tier_dirs:
        seen = set()
        for l in _iter_learnings(tier):
            ft = l.get("failure_type")
            if ft:
                seen.add(ft)
        for ft in seen:
            type_to_tiers.setdefault(ft, 0)
            type_to_tiers[ft] += 1
    return sorted(ft for ft, n in type_to_tiers.items() if n >= min_tiers)


def time_saved_total(tier_dir):
    total = 0
    for l in _iter_learnings(tier_dir):
        total += _metrics(l).get("time_saved_min", 0)
    return total


def compute_analytics(tier_dir, project_tiers=None, window_days=30, now=None):
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    project_tiers = [t for t in (project_tiers or []) if t and os.path.isdir(t)]
    all_tiers = [tier_dir] + project_tiers
    return {
        "computed_at": today,
        "error_frequency": error_frequency_by_category(tier_dir),
        "error_frequency_by_technology": error_frequency_by_technology(tier_dir),
        "coverage_gaps": coverage_gaps(tier_dir),
        "improvement": improvement(tier_dir, window_days=window_days),
        "cross_project_patterns": cross_project_patterns(all_tiers),
        "time_saved_min": sum(time_saved_total(t) for t in all_tiers),
    }


def _analytics_path(tier_dir):
    return os.path.join(tier_dir, "_analytics.yaml")


def load_analytics(tier_dir):
    data = _read_json(_analytics_path(tier_dir))
    return data if isinstance(data, dict) else {}


def save_analytics(tier_dir, analytics):
    path = _analytics_path(tier_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(analytics, f, indent=2, ensure_ascii=False)


def run_analytics(tier_dir, project_tiers=None, window_days=30, now=None,
                  persist=True):
    analytics = compute_analytics(tier_dir, project_tiers=project_tiers,
                                  window_days=window_days, now=now)
    if persist:
        try:
            save_analytics(tier_dir, analytics)
        except Exception:
            pass
    return analytics


def query(tier_dir, q):
    """Answer a free-text query against the cached analytics file.

    Keyword-routed: 'top'/'recurring' → frequency ranking; 'gap'/'coverage'
    → coverage gaps; 'trend'/'improv' → improvement block; otherwise if the
    query matches a known technology/category, filter; else full report.
    """
    a = load_analytics(tier_dir)
    if not a:
        return "No analytics yet. Run: python3 scripts/analytics.py --compute"
    ql = (q or "").lower()

    if "top" in ql or "recurring" in ql:
        freq = a.get("error_frequency", {}).get("failure_type", {})
        ranked = sorted(freq.items(), key=lambda kv: kv[1], reverse=True)
        lines = [f"Top recurring failure types:"]
        lines += [f"  {k}: {v}x" for k, v in ranked[:5]]
        return "\n".join(lines) or "No failure-type data."

    if "gap" in ql or "coverage" in ql:
        gaps = a.get("coverage_gaps", [])
        if not gaps:
            return "No coverage gaps — every failure category has a high-confidence entry."
        return "Coverage gaps (failures with no high-confidence entry):\n  " + "\n  ".join(gaps)

    if "trend" in ql or "improv" in ql:
        imp = a.get("improvement", {})
        return (f"Improvement: {imp.get('direction', 'unknown')} "
                f"(recent {imp.get('recent_success_rate', 0):.2f} vs "
                f"older {imp.get('older_success_rate', 0):.2f})")

    # Technology/category filter
    tech = a.get("error_frequency_by_technology", {})
    ft = a.get("error_frequency", {}).get("failure_type", {})
    hits = []
    for key, val in {**tech, **ft}.items():
        if ql and ql in key.lower():
            hits.append(f"{key}: {val}")
    if hits:
        return f"Matches for '{q}':\n  " + "\n  ".join(hits)

    # Full report fallback
    return json.dumps(a, indent=2)
