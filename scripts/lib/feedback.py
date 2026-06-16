"""
LeaFS — Feedback Agent Module: scan + apply for memory health.

SIA pattern 3 (feedback agent): surfaces stale lessons, near-duplicate pairs,
repeated-pattern skill candidates, and expired-provisional learnings, then
optionally applies the bounded, safe mutations (status -> stale + lineage
notes). Deletion is never performed — stale/expired become `status: stale` so
decay + humans still see them.

Design rules (match storage.py/lifecycle.py conventions):
- Stdlib only.
- Null-safe: every public function tolerates missing fields / bad input /
  unreadable files and returns a safe default (empty report / zeroed counts),
  never raises.
- scan_tier is a PURE READ — it never mutates the tier.
- apply_scan mutates only flagged items; an empty scan mutates nothing.
"""

import os
from datetime import datetime, timedelta

# Defensive import of storage helpers — works whether this module is loaded
# as `scripts.lib.feedback` (pytest from project root) or `lib.feedback`
# (runners that sys.path.insert the scripts dir). Each helper has a tiny
# local fallback so a missing import degrades to a safe empty result rather
# than raising.
def _import_storage():
    for mod_path in ("scripts.lib.storage", "lib.storage"):
        try:
            mod = __import__(mod_path, fromlist=["x"])
            return mod
        except ImportError:
            continue
    return None

_storage = _import_storage()


def _fingerprint(rule):
    if _storage is not None:
        try:
            return _storage.learning_fingerprint(rule)
        except Exception:
            pass
    # Fallback: md5 of normalized text (mirrors storage.learning_fingerprint).
    import hashlib
    import re
    normalized = re.sub(r"\s+", " ", (rule or "").strip().lower())
    return hashlib.md5(normalized.encode("utf-8")).hexdigest()


def _word_set(text):
    if _storage is not None:
        try:
            return _storage._word_set(text)
        except Exception:
            pass
    import re
    return set(re.findall(r"[a-z0-9_]+", (text or "").lower()))


def _jaccard(a, b):
    if _storage is not None:
        try:
            return _storage._jaccard_similarity(a, b)
        except Exception:
            pass
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


# ---------------------------------------------------------------------------
# Policy constants (defaults; overridable in callers if needed)
# ---------------------------------------------------------------------------

# A learning is stale when status=="active" AND last_seen_at older than this
# many days AND metrics.applied_count==0.
STALE_DAYS = 30

# A fingerprint occurring on >= this many learnings is a skill candidate.
SKILL_CANDIDATE_MIN = 3

# Two learnings with Jaccard similarity >= this are near-duplicates.
DEDUP_THRESHOLD = 0.8

# Files that are not tag files — skipped when scanning a tier dir.
_NON_TAG_FILES = ("index.yaml", "pending.yaml", "_uncategorized.yaml")


# ---------------------------------------------------------------------------
# Date helpers
# ---------------------------------------------------------------------------

def _parse_date(date_str):
    """Parse a YYYY-MM-DD string into a datetime.date. Returns None on failure."""
    try:
        return datetime.strptime(str(date_str), "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def _today_date(now=None):
    """Return a date object for `now` (YYYY-MM-DD string) or today UTC."""
    if now:
        d = _parse_date(now)
        if d is not None:
            return d
    return datetime.utcnow().date()


# ---------------------------------------------------------------------------
# I/O helpers (local — avoid coupling to storage.py private names)
# ---------------------------------------------------------------------------

def _read_json(path):
    try:
        import json
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError, ValueError):
        return {}


def _write_json(path, data):
    try:
        import json
        dirname = os.path.dirname(path)
        if dirname:
            os.makedirs(dirname, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
    except OSError:
        pass


def _empty_report():
    """Return a fresh empty scan report."""
    return {"stale": [], "duplicates": [], "skill_candidates": [],
            "expired_provisional": []}


def _empty_counts():
    """Return a fresh empty apply-counts summary."""
    return {"stale": 0, "duplicates": 0, "skill_candidates": 0,
            "expired_provisional": 0}


# ---------------------------------------------------------------------------
# Field accessors (null-safe coercion)
# ---------------------------------------------------------------------------

def _safe_metrics(learning):
    """Return the learning's metrics dict coerced to numeric defaults."""
    defaults = {"applied_count": 0, "successes": 0, "failures": 0,
                "time_saved_min": 0, "last_applied": None}
    m = learning.get("metrics")
    if not isinstance(m, dict):
        m = {}
    out = {}
    for k, default in defaults.items():
        v = m.get(k, default)
        if k == "last_applied":
            if v is not None and not isinstance(v, str):
                v = None
        else:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                v = default
        out[k] = v
    return out


# ---------------------------------------------------------------------------
# Scanner (SIA pattern 3: pure read — never mutates)
# ---------------------------------------------------------------------------

def scan_tier(tier_dir, now=None):
    """Scan a tier dir and report memory-health findings.

    Reads every tag file (skips index/pending/_uncategorized/non-tag files)
    and returns a report with four keys:
      - stale: ids of active lessons older than STALE_DAYS with applied_count==0
      - duplicates: pairs of ids with Jaccard similarity >= DEDUP_THRESHOLD
      - skill_candidates: list of {fingerprint, count, ids} for fingerprints
        appearing on >= SKILL_CANDIDATE_MIN learnings
      - expired_provisional: ids of provisional, unvalidated, expired learnings

    Args:
        tier_dir: Tier directory path.
        now: Override "today" as YYYY-MM-DD (testing).

    Returns:
        Report dict. Empty/missing dir → empty report. Never raises.
    """
    report = _empty_report()
    today = _today_date(now)

    try:
        filenames = os.listdir(tier_dir)
    except OSError:
        return report

    # Gather all learnings with a back-reference to their tag file.
    all_learnings = []  # list of dicts {id, rule, learning, fingerprint}
    for fname in filenames:
        if not fname.endswith(".yaml") or fname in _NON_TAG_FILES:
            continue
        path = os.path.join(tier_dir, fname)
        tag_data = _read_json(path)
        learnings = tag_data.get("learnings")
        if not isinstance(learnings, list):
            continue
        for l in learnings:
            lid = l.get("id")
            if not lid:
                continue
            rule = l.get("rule", "") or ""
            fp = l.get("_fingerprint")
            if not fp:
                # Compute on the fly for old records lacking a fingerprint.
                fp = _fingerprint(rule)
            all_learnings.append({"id": lid, "rule": rule,
                                  "learning": l, "fingerprint": fp,
                                  # Precompute the word set once per learning so
                                  # the pairwise Jaccard loop doesn't recompute
                                  # _word_set(b) on every inner iteration.
                                  "words": _word_set(rule)})

    # --- Stale + expired provisional (per-learning) ---
    for entry in all_learnings:
        l = entry["learning"]
        status = l.get("status", "active")
        if status == "active":
            last = l.get("last_seen_at")
            last_d = _parse_date(last) if last else None
            if last_d is not None:
                age_days = (today - last_d).days
                m = _safe_metrics(l)
                if age_days > STALE_DAYS and m["applied_count"] == 0:
                    report["stale"].append(entry["id"])

        # Expired provisional: provisional + unvalidated + grace elapsed.
        if l.get("provisional") and not l.get("validated"):
            until = l.get("provisional_until")
            until_d = _parse_date(until) if until else None
            if until_d is not None and until_d < today:
                report["expired_provisional"].append(entry["id"])

    # --- Duplicates (pairwise, Jaccard) ---
    seen_pairs = set()
    for i, a in enumerate(all_learnings):
        wa = a["words"]
        for b in all_learnings[i + 1:]:
            # Exact fingerprint match counts as a duplicate pair.
            if a["fingerprint"] == b["fingerprint"] and a["rule"]:
                pair = tuple(sorted([a["id"], b["id"]]))
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    report["duplicates"].append(list(pair))
                continue
            wb = b["words"]
            if _jaccard(wa, wb) >= DEDUP_THRESHOLD:
                pair = tuple(sorted([a["id"], b["id"]]))
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    report["duplicates"].append(list(pair))

    # --- Skill candidates (fingerprint frequency) ---
    fp_counts = {}
    for entry in all_learnings:
        fp_counts.setdefault(entry["fingerprint"], []).append(entry["id"])
    for fp, ids in fp_counts.items():
        if len(ids) >= SKILL_CANDIDATE_MIN:
            report["skill_candidates"].append(
                {"fingerprint": fp, "count": len(ids), "ids": sorted(ids)})

    return report


# ---------------------------------------------------------------------------
# Apply (bounded mutations: status -> stale + lineage notes)
# ---------------------------------------------------------------------------

def apply_scan(tier_dir, scan, now=None):
    """Apply the bounded, safe mutations implied by a scan report.

    Only two classes of finding cause mutations:
      - stale: status -> "stale" + lineage note mentioning stale
      - expired_provisional: status -> "stale" + lineage note "grace expired"

    Duplicates and skill_candidates are reporting-only — they are never
    auto-resolved (human decision). An empty scan mutates nothing.

    Args:
        tier_dir: Tier directory path.
        scan: Report dict from scan_tier (or equivalent shape).
        now: Override "today" as YYYY-MM-DD (testing).

    Returns:
        Counts summary {stale, duplicates, skill_candidates, expired_provisional}
        reflecting how many learnings were mutated. Never raises; a missing
        tier yields zeroed counts.
    """
    counts = _empty_counts()
    if not scan:
        return counts

    stale_ids = set(scan.get("stale", []) or [])
    expired_ids = set(scan.get("expired_provisional", []) or [])

    if not stale_ids and not expired_ids:
        # Reporting-only findings → nothing to mutate.
        counts["duplicates"] = len(scan.get("duplicates", []) or [])
        counts["skill_candidates"] = len(scan.get("skill_candidates", []) or [])
        return counts

    today = now or datetime.utcnow().strftime("%Y-%m-%d")

    try:
        filenames = os.listdir(tier_dir)
    except OSError:
        return counts

    for fname in filenames:
        if not fname.endswith(".yaml") or fname in _NON_TAG_FILES:
            continue
        path = os.path.join(tier_dir, fname)
        tag_data = _read_json(path)
        learnings = tag_data.get("learnings")
        if not isinstance(learnings, list):
            continue

        touched = False
        for l in learnings:
            lid = l.get("id")
            if lid is None:
                continue

            # A learning can appear in BOTH stale and expired_provisional (an
            # expired-provisional learning is also old + unapplied). These two
            # categories are INDEPENDENT: apply every applicable lineage note
            # and count the learning in every category scan_tier flagged it for,
            # but mutate status only once. (elif previously dropped one note +
            # undercounted one category — see spec I/O matrix.)
            is_stale = lid in stale_ids
            is_expired = lid in expired_ids
            if not (is_stale or is_expired):
                continue

            notes = []
            if is_expired:
                notes.append("grace expired, unvalidated — feedback agent")
                counts["expired_provisional"] += 1
            if is_stale:
                notes.append("stale: inactive and unapplied — feedback agent")
                counts["stale"] += 1

            l["status"] = "stale"
            l["last_seen_at"] = today
            lineage = l.get("lineage")
            if not isinstance(lineage, list):
                lineage = []
                l["lineage"] = lineage
            for note in notes:
                lineage.append({"date": today, "note": note})
            touched = True

        if touched:
            _write_json(path, tag_data)

    counts["duplicates"] = len(scan.get("duplicates", []) or [])
    counts["skill_candidates"] = len(scan.get("skill_candidates", []) or [])
    return counts
