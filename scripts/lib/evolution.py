"""LeaFS v4 automated evolution control plane.

Scanners propose promotions, merges, contradictions, refinements, patterns.
run_evolution orchestrates them, persists proposals + an audit log, and
archives stale entries recoverably. Never auto-commits structural changes
except archive (which is reversible). Never raises.
"""

import json
import os
import re as _re
from datetime import datetime, timedelta

PROPOSAL_TYPES = ("promotion", "merge", "contradiction", "refinement", "pattern")

_NON_TAG_FILES = ("index.yaml", "pending.yaml", "_uncategorized.yaml",
                  "_archive.yaml", "config.yaml", "leafs-config.yaml",
                  "patterns.yaml", "_proposals.yaml", "_decisions.yaml",
                  "mental_models.yaml", "meta_habits.yaml")


# ---------------------------------------------------------------------------
# Persistence helpers
# ---------------------------------------------------------------------------

def _read_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return default


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def load_proposals(tier_dir):
    data = _read_json(os.path.join(tier_dir, "_proposals.yaml"), None)
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("proposals"), list):
        return data["proposals"]
    return []


def save_proposals(tier_dir, proposals):
    _write_json(os.path.join(tier_dir, "_proposals.yaml"), proposals)


def load_decisions(tier_dir):
    data = _read_json(os.path.join(tier_dir, "_decisions.yaml"), None)
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("decisions"), list):
        return data["decisions"]
    return []


def append_decision_log(tier_dir, decision):
    log = load_decisions(tier_dir)
    log.append(decision)
    _write_json(os.path.join(tier_dir, "_decisions.yaml"), log)


def _iter_tag_files(tier_dir):
    try:
        for fname in sorted(os.listdir(tier_dir)):
            if not fname.endswith(".yaml") or fname in _NON_TAG_FILES:
                continue
            yield fname
    except OSError:
        return


def _load_tag(tier_dir, fname):
    return _read_json(os.path.join(tier_dir, fname), {"learnings": []})


def _save_tag(tier_dir, fname, data):
    _write_json(os.path.join(tier_dir, fname), data)


# ---------------------------------------------------------------------------
# Stale archival (recoverable)
# ---------------------------------------------------------------------------

def archive_stale(tier_dir, now=None, max_age_days=30, min_confidence=0.3):
    """Move old, low-confidence, unused entries to _archive.yaml.

    Recoverable: archived entries keep archived=True + a lineage note in
    _archive.yaml. Returns list of archived ids.
    """
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    cutoff = datetime.utcnow() - timedelta(days=max_age_days)
    archive_path = os.path.join(tier_dir, "_archive.yaml")
    archive = _read_json(archive_path, {"learnings": []})
    if not isinstance(archive.get("learnings"), list):
        archive["learnings"] = []

    archived_ids = []
    for fname in _iter_tag_files(tier_dir):
        data = _load_tag(tier_dir, fname)
        learnings = data.get("learnings")
        if not isinstance(learnings, list):
            continue
        kept = []
        for l in learnings:
            created_str = l.get("created") or (l.get("created_at") or "")[:10]
            conf = l.get("confidence", 0.5)
            try:
                created = datetime.strptime(created_str, "%Y-%m-%d")
            except (ValueError, TypeError):
                kept.append(l)
                continue
            metrics = l.get("metrics") or {}
            applied = metrics.get("applied_count", 0) if isinstance(metrics, dict) else 0
            is_stale = (created < cutoff and conf < min_confidence and applied == 0)
            if is_stale:
                l["archived"] = True
                lineage = l.setdefault("lineage", [])
                lineage.append({"date": today, "note": "archived: stale (old, low-confidence, unused)"})
                archive["learnings"].append(l)
                archived_ids.append(l.get("id"))
            else:
                kept.append(l)
        if len(kept) != len(learnings):
            data["learnings"] = kept
            _save_tag(tier_dir, fname, data)

    if archived_ids:
        _write_json(archive_path, archive)
        append_decision_log(tier_dir, {
            "type": "archive", "ids": archived_ids,
            "reason": "stale: old + low-confidence + unused",
            "date": today,
        })
    return archived_ids


# ---------------------------------------------------------------------------
# Scanners
# ---------------------------------------------------------------------------

def _all_learnings(tier_dir):
    """Yield (fname, index, learning) for every learning across tag files."""
    for fname in _iter_tag_files(tier_dir):
        data = _load_tag(tier_dir, fname)
        for i, l in enumerate(data.get("learnings") or []):
            if isinstance(l, dict):
                yield fname, i, l


def propose_promotions(tier_dir, min_confidence=0.9, min_sessions=5, now=None):
    """Propose permanent-rule promotion for validated, high-confidence, well-applied entries.

    Gate uses real data: confidence + validated flag + applied_count.
    Returns proposals (does NOT mutate).
    """
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    proposals = []
    for fname, _i, l in _all_learnings(tier_dir):
        conf = l.get("confidence", 0.0)
        metrics = l.get("metrics") or {}
        applied = metrics.get("applied_count", 0) if isinstance(metrics, dict) else 0
        if (conf >= min_confidence and l.get("validated") is True
                and applied >= min_sessions):
            proposals.append({
                "type": "promotion",
                "ids": [l.get("id")],
                "reason": f"confidence {conf:.2f} >= {min_confidence}, validated, "
                          f"applied {applied}x >= {min_sessions}",
                "proposal": {"action": "promote_to_permanent_rule",
                             "rule": l.get("rule", "")},
                "severity": "info",
                "created": today,
            })
    return proposals


def propose_merges(tier_dir, threshold=0.8, now=None, model_fn=None):
    """Propose merging near-duplicate entries with overlapping tags.

    Pairwise find_similar within each tag file at `threshold`. Returns proposals.
    When ``model_fn(rule_a, rule_b) -> str`` is supplied, a flagged pair is
    actually merged (``merged_rule`` is set on the proposal); when ``None``,
    today's flag-only behavior is preserved. A model exception falls back to
    ``merged_rule=None`` so no API/model error is fatal.
    """
    from scripts.lib.storage import find_similar
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    proposals = []
    seen_pairs = set()
    for fname in _iter_tag_files(tier_dir):
        data = _load_tag(tier_dir, fname)
        learnings = data.get("learnings") or []
        for i, a in enumerate(learnings):
            if not isinstance(a, dict):
                continue
            # Search the slice AFTER i: excludes self (which would always
            # self-match on fingerprint at 1.0) and avoids double-counting pairs.
            rest = learnings[i + 1:]
            sim = find_similar(rest, a.get("rule", ""), threshold=threshold)
            if sim is None:
                continue
            idx, score = sim
            idx = idx + i + 1  # offset slice index back into full list
            if idx <= i:
                continue  # each pair once (redundant after slice, kept for safety)
            b = learnings[idx]
            if not isinstance(b, dict):
                continue
            tags_a = set(a.get("tags") or a.get("domains") or [])
            tags_b = set(b.get("tags") or b.get("domains") or [])
            if not (tags_a & tags_b):  # overlapping tags required
                continue
            pair = tuple(sorted([a.get("id"), b.get("id")]))
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            text_a = a.get("rule", "")
            text_b = b.get("rule", "")
            proposal = {
                "type": "merge",
                "ids": list(pair),
                "reason": f"similarity {score:.2f} >= {threshold}, overlapping tags "
                          f"{sorted(tags_a & tags_b)}",
                "proposal": {"action": "merge", "rule": text_a},
                "severity": "info",
                "created": today,
            }
            if model_fn is not None:
                try:
                    proposal["merged_rule"] = model_fn(text_a, text_b)
                except Exception:
                    proposal["merged_rule"] = None  # model failed -> keep flag-only
            proposals.append(proposal)
    return proposals


_AFFIRM_TERMS = ("use", "always", "do ", "prefer", "add", "enable", "should")
_NEGATE_TERMS = ("don't", "do not", "never", "avoid", "stop", "not ", "disable", "don?t")


def _negation_score(rule):
    low = (rule or "").lower()
    if any(t in low for t in _NEGATE_TERMS):
        return 1.0
    if any(t in low for t in _AFFIRM_TERMS):
        return 0.0
    return 0.5


def _word_set(text):
    return set(_re.findall(r"[a-z0-9_]+", (text or "").lower()))


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def propose_contradictions(tier_dir, similarity_floor=0.3, now=None):
    """Flag pairs that are topically similar but one affirms while the other negates.

    Pairwise within each tag file. Returns proposals; never auto-resolves.
    """
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    proposals = []
    for fname in _iter_tag_files(tier_dir):
        data = _load_tag(tier_dir, fname)
        learnings = data.get("learnings") or []
        for i, a in enumerate(learnings):
            if not isinstance(a, dict):
                continue
            na = _negation_score(a.get("rule", ""))
            wa = _word_set(a.get("rule", ""))
            for b in learnings[i + 1:]:
                if not isinstance(b, dict):
                    continue
                nb = _negation_score(b.get("rule", ""))
                if abs(na - nb) < 1.0:  # need one fully affirm, one fully negate
                    continue
                sim = _jaccard(wa, _word_set(b.get("rule", "")))
                if sim >= similarity_floor:
                    proposals.append({
                        "type": "contradiction",
                        "ids": [a.get("id"), b.get("id")],
                        "reason": f"opposite guidance on same topic (similarity {sim:.2f}); "
                                  f"needs human resolution",
                        "proposal": {"action": "resolve_conflict",
                                     "rule_a": a.get("rule", ""),
                                     "rule_b": b.get("rule", "")},
                        "severity": "warn",
                        "created": today,
                    })
    return proposals


def _accuracy(learning):
    """dynamic_accuracy (reward window) if present, else success_rate."""
    rw = learning.get("reward_window")
    if isinstance(rw, list) and rw:
        pos = sum(1 for e in rw if e.get("signal") == "positive")
        return pos / len(rw)
    metrics = learning.get("metrics") or {}
    if isinstance(metrics, dict):
        applied = metrics.get("applied_count", 0)
        if applied:
            return metrics.get("successes", 0) / applied
    return None


def propose_refinements(tier_dir, accuracy_floor=0.5, min_applied=3, now=None):
    """Flag entries whose current accuracy dropped (proxy: low acc + low conf + used)."""
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    proposals = []
    for _fname, _i, l in _all_learnings(tier_dir):
        metrics = l.get("metrics") or {}
        applied = metrics.get("applied_count", 0) if isinstance(metrics, dict) else 0
        if applied < min_applied:
            continue
        acc = _accuracy(l)
        if acc is None:
            continue
        if acc < accuracy_floor and l.get("confidence", 1.0) < accuracy_floor:
            proposals.append({
                "type": "refinement",
                "ids": [l.get("id")],
                "reason": f"accuracy {acc:.2f} < {accuracy_floor} and confidence "
                          f"{l.get('confidence', 0):.2f} low — environment may have changed",
                "proposal": {"action": "refine_rule", "rule": l.get("rule", "")},
                "severity": "warn",
                "created": today,
            })
    return proposals


def propose_patterns(tier_dir, min_count=3, now=None):
    """When a failure_type recurs min_count+ times, propose a candidate pattern entry."""
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    by_type = {}
    for _fname, _i, l in _all_learnings(tier_dir):
        ft = l.get("failure_type")
        if not ft:
            continue
        by_type.setdefault(ft, []).append(l.get("id"))
    proposals = []
    for ft, ids in by_type.items():
        if len(ids) >= min_count:
            proposals.append({
                "type": "pattern",
                "ids": ids,
                "reason": f"failure_type '{ft}' recurring {len(ids)}x — candidate pattern entry",
                "proposal": {"action": "create_pattern_entry",
                             "failure_type": ft,
                             "candidate_rule": f"Recurring {ft} failures — review and generalize"},
                "severity": "info",
                "created": today,
            })
    return proposals


def propose_diff_patterns(tier_dir, min_distinct=3, now=None):
    """When a fix_category recurs across >= min_distinct DISTINCT learnings,
    propose a candidate standing-rule entry for human approval.

    This is the article's diff-and-learn contract: count recurrence across
    distinct *instances* (not duplicate ids), propose only after the threshold,
    and NEVER auto-apply — the proposal lands in _proposals.yaml for review.
    Returns proposals (does NOT mutate).
    """
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    by_cat = {}  # fix_category -> set of distinct learning ids
    for _fname, _i, l in _all_learnings(tier_dir):
        cat = (l.get("fix_category") or "").strip()
        if not cat:
            continue
        lid = l.get("id")
        if lid is None:
            continue
        by_cat.setdefault(cat, set()).add(str(lid))
    proposals = []
    for cat, ids in by_cat.items():
        if len(ids) >= min_distinct:
            proposals.append({
                "type": "diff-pattern",
                "ids": sorted(ids),
                "reason": f"fix_category '{cat}' recurring across {len(ids)} "
                          f"distinct instances — candidate standing rule",
                "proposal": {
                    "action": "create_pattern_entry",
                    "fix_category": cat,
                    "candidate_rule": f"Recurring {cat} fixes — review and generalize into a standing rule",
                },
                "severity": "info",
                "created": today,
            })
    return proposals


def run_evolution(tier_dir, now=None, archive=True, config=None):
    """Run all scanners, persist proposals + decision log, archive stale.

    Returns {proposals, archived, decisions_added}. Never raises.
    """
    cfg = config or {}
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    proposals = []
    try:
        proposals += propose_promotions(
            tier_dir,
            min_confidence=cfg.get("evolve_promotion_confidence", 0.9),
            min_sessions=cfg.get("evolve_promotion_sessions", 5),
            now=today)
    except Exception:
        pass
    try:
        proposals += propose_merges(
            tier_dir,
            threshold=cfg.get("evolve_merge_threshold", 0.8), now=today)
    except Exception:
        pass
    try:
        proposals += propose_contradictions(tier_dir, now=today)
    except Exception:
        pass
    try:
        proposals += propose_refinements(tier_dir, now=today)
    except Exception:
        pass
    try:
        proposals += propose_patterns(
            tier_dir,
            min_count=cfg.get("evolve_pattern_min", 3), now=today)
    except Exception:
        pass
    try:
        proposals += propose_diff_patterns(
            tier_dir,
            min_distinct=cfg.get("evolve_diff_pattern_min_distinct", 3),
            now=today)
    except Exception:
        pass

    # Persist proposals (overwrite — fresh scan each run)
    try:
        save_proposals(tier_dir, proposals)
    except Exception:
        pass

    archived = []
    if archive:
        try:
            archived = archive_stale(
                tier_dir, now=today,
                max_age_days=cfg.get("evolution_stale_days", 30),
                min_confidence=cfg.get("evolution_stale_min_confidence", 0.3))
        except Exception:
            archived = []

    decisions_added = 0
    for p in proposals:
        append_decision_log(tier_dir, {
            "type": p["type"], "ids": p["ids"], "reason": p["reason"],
            "severity": p.get("severity", "info"), "date": today,
            "status": "proposed",
        })
        decisions_added += 1

    return {"proposals": proposals, "archived": archived,
            "decisions_added": decisions_added}

