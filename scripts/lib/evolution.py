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
