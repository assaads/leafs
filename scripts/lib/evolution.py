"""LeaFS v4 automated evolution control plane.

Scanners propose promotions, merges, contradictions, refinements, patterns.
run_evolution orchestrates them, persists proposals + an audit log, and
archives stale entries recoverably. Never auto-commits structural changes
except archive (which is reversible). Never raises.
"""

import json
import os
from datetime import datetime, timedelta

PROPOSAL_TYPES = ("promotion", "merge", "contradiction", "refinement", "pattern")

_NON_TAG_FILES = ("index.yaml", "pending.yaml", "_uncategorized.yaml",
                  "_archive.yaml", "config.yaml", "leafs-config.yaml",
                  "patterns.yaml", "_proposals.yaml", "_decisions.yaml")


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


def propose_merges(tier_dir, threshold=0.8, now=None):
    """Propose merging near-duplicate entries with overlapping tags.

    Pairwise find_similar within each tag file at `threshold`. Returns proposals.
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
            proposals.append({
                "type": "merge",
                "ids": list(pair),
                "reason": f"similarity {score:.2f} >= {threshold}, overlapping tags "
                          f"{sorted(tags_a & tags_b)}",
                "proposal": {"action": "merge",
                             "rule": a.get("rule", "")},
                "severity": "info",
                "created": today,
            })
    return proposals
