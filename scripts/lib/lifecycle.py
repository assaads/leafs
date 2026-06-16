"""
LeaFS — Lifecycle Module: metrics, lineage, provisional state, lesson class.

Adapts SIA (Self-Improving Agent) patterns to LeaFS' structured YAML model.

Patterns implemented:
- Explicit evaluation metrics (applied_count, success/failure, time saved)
- Generation lineage (derived_from, lineage[], status)
- Provisional / rollback grace period
- Harness vs weight lesson classification

Design rules (match storage.py conventions):
- Stdlib only.
- Null-safe: every public function tolerates missing fields / bad input.
- I/O functions (record_application, add_lineage_entry) never raise — they
  return False on any failure, True on a successful mutation.
- Pure helpers operate on dict copies; they never mutate the caller's dict.
"""

import json
import os
import re
from datetime import datetime, timedelta


# ---------------------------------------------------------------------------
# Valid value sets (mirrors storage.py constants; duplicated to keep this
# module importable standalone for classify / pure helpers)
# ---------------------------------------------------------------------------

LESSON_CLASS_VALUES = ["harness", "weight", "process"]
STATUS_VALUES = ["active", "stale", "deprecated", "superseded"]

# Default provisional grace period (days)
DEFAULT_GRACE_DAYS = 7

# A/B variant winner policy (SIA pattern 5):
# a group resolves when every variant has >= VARIANT_MIN_APPLICATIONS AND the
# success-rate gap between the best and second-best variant is >=
# VARIANT_WIN_GAP. promote_variant_winner returns False (undecided) otherwise.
VARIANT_MIN_APPLICATIONS = 3
VARIANT_WIN_GAP = 0.20

# Files that are not tag files — skipped when scanning a tier dir
_NON_TAG_FILES = ("index.yaml", "pending.yaml", "_uncategorized.yaml")


# ---------------------------------------------------------------------------
# Date helpers
# ---------------------------------------------------------------------------

def _today():
    """Return today's date as YYYY-MM-DD (UTC)."""
    return datetime.utcnow().strftime("%Y-%m-%d")


def _add_days(date_str, days):
    """Add `days` to a YYYY-MM-DD date string. Returns input on parse failure."""
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d")
        return (d + timedelta(days=days)).strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return date_str


# ---------------------------------------------------------------------------
# I/O helpers (local — avoid coupling to storage.py private names)
# ---------------------------------------------------------------------------

def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError, ValueError):
        return {}


def _write_json(path, data):
    try:
        dirname = os.path.dirname(path)
        if dirname:
            os.makedirs(dirname, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
    except OSError:
        pass


def _default_metrics():
    return {
        "applied_count": 0,
        "successes": 0,
        "failures": 0,
        "time_saved_min": 0,
        "last_applied": None,
    }


def _ensure_metrics(learning):
    """Return the learning's metrics dict, initializing + coercing values.

    Existing non-numeric values (e.g. applied_count="5" from hand-edited YAML)
    are reset to defaults so arithmetic never raises. bool is rejected
    explicitly — it subclasses int in Python (True + 1 == 2).

    NOTE: this MUTATES learning (sets learning['metrics'], rewrites keys). For
    read/inspect phases that must not mutate the caller's dict, use
    _metrics_snapshot instead.
    """
    defaults = _default_metrics()
    m = learning.get("metrics")
    if not isinstance(m, dict):
        m = {}
        learning["metrics"] = m
    for k, default in defaults.items():
        v = m.get(k, default)
        if k == "last_applied":
            if v is not None and not isinstance(v, str):
                v = None
        else:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                v = default
        m[k] = v
    return m


def _metrics_snapshot(learning):
    """Return a coerced COPY of the learning's metrics without mutating it.

    Pure (read/inspect) variant of _ensure_metrics: builds the same numeric
    defaults on a fresh dict so the caller's in-memory tag structure is not
    mutated as a side effect of inspection. Used by ranking/gap-check phases
    that only need to READ metric values.
    """
    defaults = _default_metrics()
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
# Lesson classification (SIA pattern 7: harness vs weight)
# ---------------------------------------------------------------------------

# Weight signals: tunable config parameters / limits
WEIGHT_SIGNALS = [
    "timeout", "retries", "retry", "max_tokens", "concurrency",
    "batch_size", "_seconds", "rate_limit", "poll_interval", "max_attempts",
]

# Harness signals: workflow / skill / process / tooling choices
HARNESS_SIGNALS = [
    "workflow", "skill", "use claude code", "run tests", "before commit",
    "before merging", "pipeline", "ci/cd", "deploy step", "checklist",
    "use the cli", "agent for",
]


def classify_lesson_class(text):
    """Classify a learning as harness, weight, or process.

    Args:
        text: Learning rule or raw context.

    Returns:
        One of LESSON_CLASS_VALUES. Defaults to "process". Handles None.
    """
    if not text:
        return "process"

    text_lower = text.lower()

    # Weight first — substring match: config param names are often underscore-
    # joined (timeout_seconds, max_tokens), so word boundaries would break them.
    for signal in WEIGHT_SIGNALS:
        if signal in text_lower:
            return "weight"

    # Harness via word-boundary regex — prevents substring FPs like "skill"
    # matching "multi-skilled" or "agent for" matching "agent foreign".
    for signal in HARNESS_SIGNALS:
        if re.search(r"\b" + re.escape(signal) + r"\b", text_lower):
            return "harness"

    return "process"


# ---------------------------------------------------------------------------
# Provisional / grace period (SIA pattern 6: rollback mechanism)
# ---------------------------------------------------------------------------

def make_provisional(learning, grace_days=DEFAULT_GRACE_DAYS, now=None):
    """Mark a learning as provisional with a grace-period expiry.

    Args:
        learning: Learning dict (not mutated — a copy is returned).
        grace_days: Grace period length in days.
        now: Override "today" as YYYY-MM-DD (testing). Defaults to today UTC.

    Returns:
        Copy of learning with provisional=True and provisional_until set.
    """
    result = dict(learning)
    base = now or _today()
    result["provisional"] = True
    result["provisional_until"] = _add_days(base, grace_days)
    return result


def is_provisional_expired(learning, now=None):
    """Check whether a provisional learning's grace period has elapsed.

    Non-provisional learnings, or provisional ones without an expiry, are
    treated as not expired.

    Args:
        learning: Learning dict.
        now: Override "today" as YYYY-MM-DD (testing).

    Returns:
        True if provisional and the grace period has elapsed.
    """
    if not learning.get("provisional"):
        return False
    until = learning.get("provisional_until")
    if not until:
        return False
    today = now or _today()
    return until < today


def validate_learning(learning):
    """Mark a learning as validated (clears provisional state).

    Args:
        learning: Learning dict (not mutated).

    Returns:
        Copy of learning with validated=True, provisional=False.
    """
    result = dict(learning)
    result["validated"] = True
    result["provisional"] = False
    return result


# ---------------------------------------------------------------------------
# Validation gate (SIA pattern 4: isolated "validate before promote" policy)
# ---------------------------------------------------------------------------

def should_promote(learning, now=None):
    """Policy gate: decide whether a learning may be promoted.

    Encodes the "validate before promote" rule as a pure function so the
    feedback agent / consolidator can gate promotion without coupling to the
    promotion code path itself.

    Args:
        learning: Learning dict (not mutated).
        now: Override "today" as YYYY-MM-DD (testing).

    Returns:
        Tuple (ok: bool, reason: str):
        - provisional + unvalidated + grace not expired → (False,
          "provisional: awaiting validation")
        - provisional + unvalidated + grace expired → (False,
          "grace expired, needs review")
        - validated → (True, "validated")
        - non-provisional or missing fields → (True, "mature")
    """
    if learning.get("validated"):
        return (True, "validated")

    if not learning.get("provisional"):
        return (True, "mature")

    # Provisional + unvalidated — is grace still open?
    if is_provisional_expired(learning, now=now):
        return (False, "grace expired, needs review")
    return (False, "provisional: awaiting validation")


def validate_proposed(learning, applied_success=False, contradicted=False):
    """Validate a provisional learning based on observed outcome.

    Pure policy: a learning graduates to validated ONLY when it was applied
    successfully and was not contradicted. Otherwise it stays as-is. The
    caller's dict is never mutated.

    Args:
        learning: Learning dict (not mutated).
        applied_success: Whether the most recent application succeeded.
        contradicted: Whether the learning was contradicted in practice.

    Returns:
        Copy of learning. Validated (validated=True, provisional=False) only
        when applied_success and not contradicted; otherwise an unchanged copy.
    """
    result = dict(learning)
    if applied_success and not contradicted:
        result["validated"] = True
        result["provisional"] = False
    return result


# ---------------------------------------------------------------------------
# Lineage (SIA pattern 2: generation lineage tracking)
# ---------------------------------------------------------------------------

def derive_learning(child, parent_id, now=None):
    """Mark a child learning as derived from a parent, entering provisional.

    Args:
        child: Learning dict (not mutated).
        parent_id: Parent learning id or event reference.
        now: Override "today" as YYYY-MM-DD (testing).

    Returns:
        Copy of child with derived_from=parent_id and provisional state set.
    """
    result = make_provisional(child, now=now)
    result["derived_from"] = parent_id
    return result


def add_lineage_entry(tier_dir, learning_id, note, now=None):
    """Append a lineage entry to a learning and stamp last_seen_at.

    Updates ALL learnings matching learning_id across tag files (ids are
    nominally unique per tier, but if a duplicate exists every copy is updated
    so none diverge). Non-tag files (no 'learnings' list) are skipped.

    Args:
        tier_dir: Tier directory path.
        learning_id: Id of the learning to update.
        note: Lineage note text.
        now: Override "today" as YYYY-MM-DD (testing).

    Returns:
        True if at least one learning was found and updated, False otherwise.
        Never raises.
    """
    today = now or _today()
    try:
        filenames = os.listdir(tier_dir)
    except OSError:
        return False

    found = False
    for fname in filenames:
        if not fname.endswith(".yaml") or fname in _NON_TAG_FILES:
            continue

        path = os.path.join(tier_dir, fname)
        tag_data = _read_json(path)
        learnings = tag_data.get("learnings")
        if not isinstance(learnings, list):
            continue  # not a tag file (e.g. leafs-config.yaml, index)

        matched = False
        for l in learnings:
            if l.get("id") == learning_id:
                lineage = l.get("lineage")
                if not isinstance(lineage, list):
                    lineage = []
                    l["lineage"] = lineage
                lineage.append({"date": today, "note": note})
                l["last_seen_at"] = today
                matched = True

        if matched:
            _write_json(path, tag_data)
            found = True

    return found


# ---------------------------------------------------------------------------
# Metrics recording (SIA pattern 1: explicit evaluation metrics)
# ---------------------------------------------------------------------------

def record_application(tier_dir, learning_id, success=True, time_saved_min=0, now=None):
    """Record an application of a learning and its outcome.

    Increments metrics.applied_count (+ successes or failures), accumulates
    time_saved_min, and stamps last_applied + last_seen_at. Updates ALL
    learnings matching learning_id across tag files (ids are nominally unique
    per tier, but if a duplicate exists every copy is updated so none diverge).
    Non-tag files (no 'learnings' list) are skipped. Coerces malformed metric
    values via _ensure_metrics so arithmetic never raises.

    Args:
        tier_dir: Tier directory path.
        learning_id: Id of the learning applied.
        success: Whether the application succeeded.
        time_saved_min: Estimated minutes saved by applying this learning.
        now: Override "today" as YYYY-MM-DD (testing).

    Returns:
        True if at least one learning was found and updated, False otherwise.
        Never raises.
    """
    today = now or _today()
    try:
        filenames = os.listdir(tier_dir)
    except OSError:
        return False

    found = False
    for fname in filenames:
        if not fname.endswith(".yaml") or fname in _NON_TAG_FILES:
            continue

        path = os.path.join(tier_dir, fname)
        tag_data = _read_json(path)
        learnings = tag_data.get("learnings")
        if not isinstance(learnings, list):
            continue  # not a tag file

        matched = False
        for l in learnings:
            if l.get("id") == learning_id:
                m = _ensure_metrics(l)
                m["applied_count"] = m.get("applied_count", 0) + 1
                if success:
                    m["successes"] = m.get("successes", 0) + 1
                else:
                    m["failures"] = m.get("failures", 0) + 1
                m["time_saved_min"] = m.get("time_saved_min", 0) + max(0, time_saved_min)
                m["last_applied"] = today
                l["last_seen_at"] = today
                matched = True

        if matched:
            _write_json(path, tag_data)
            found = True

    return found


# ---------------------------------------------------------------------------
# A/B variant tracking (SIA pattern 5: variants riding superseded/validated)
# ---------------------------------------------------------------------------

def _success_rate(metrics):
    """Compute success_rate = successes / applied_count. 0.0 on no data/bad."""
    try:
        applied = metrics.get("applied_count", 0)
        successes = metrics.get("successes", 0)
        if not applied:
            return 0.0
        return successes / applied
    except (AttributeError, TypeError, ZeroDivisionError):
        return 0.0


def _generate_group_id():
    """Generate a unique-ish variant-group id (stdlib only)."""
    import uuid
    return "vg-" + uuid.uuid4().hex[:8]


def create_variant_group(tier_dir, ids, group=None):
    """Assign the given learning ids to a single A/B variant group.

    Writes `variant_group=<id>` + `variant_outcome="undecided"` on every
    matching learning across tag files. Existing groups are overwritten.

    Args:
        tier_dir: Tier directory path.
        ids: Iterable of learning ids to group together.
        group: Optional explicit group id. If None, one is generated.

    Returns:
        The group id string, or None if no learning was found/matched.
        Never raises.
    """
    group_id = group or _generate_group_id()
    id_set = set(ids or [])
    if not id_set:
        return None

    try:
        filenames = os.listdir(tier_dir)
    except OSError:
        return None

    found = False
    for fname in filenames:
        if not fname.endswith(".yaml") or fname in _NON_TAG_FILES:
            continue
        path = os.path.join(tier_dir, fname)
        tag_data = _read_json(path)
        learnings = tag_data.get("learnings")
        if not isinstance(learnings, list):
            continue

        matched = False
        for l in learnings:
            if l.get("id") in id_set:
                l["variant_group"] = group_id
                l["variant_outcome"] = "undecided"
                matched = True

        if matched:
            _write_json(path, tag_data)
            found = True

    return group_id if found else None


def record_variant_outcome(tier_dir, learning_id, success=True, now=None):
    """Record an application outcome for a variant learning.

    Bumps metrics (applied_count + successes/failures) on the matching
    learning. The variant_outcome is recomputed group-wide via
    promote_variant_winner by callers when they judge data sufficient — this
    function only accumulates raw evidence. Never raises.

    Args:
        tier_dir: Tier directory path.
        learning_id: Id of the variant learning applied.
        success: Whether the application succeeded.
        now: Override "today" as YYYY-MM-DD (testing).

    Returns:
        True if at least one learning was found and updated, False otherwise.
    """
    return record_application(tier_dir, learning_id, success=success, now=now)


def promote_variant_winner(tier_dir, group):
    """Promote the winning variant of a group, superseding the losers.

    Policy (Design Notes): the group resolves when EVERY variant has
    `metrics.applied_count >= VARIANT_MIN_APPLICATIONS` AND the success-rate
    gap between the best variant and the best of the rest is >=
    VARIANT_WIN_GAP. When data is sufficient, the best variant is marked
    `validated=True` + `variant_outcome="winner"`; every other variant is
    marked `status="superseded"`, `variant_outcome="loser"`, and
    `superseded_by=<winner_id>`. Otherwise this is a no-op returning False.

    Args:
        tier_dir: Tier directory path.
        group: Variant group id.

    Returns:
        True if a winner was promoted, False if undecided / no-op.
        Never raises.
    """
    if not group:
        return False

    try:
        filenames = os.listdir(tier_dir)
    except OSError:
        return False

    # Collect every variant member, grouped by tag file for write-back.
    members = []  # list of (path, tag_data, learning, index)
    for fname in filenames:
        if not fname.endswith(".yaml") or fname in _NON_TAG_FILES:
            continue
        path = os.path.join(tier_dir, fname)
        tag_data = _read_json(path)
        learnings = tag_data.get("learnings")
        if not isinstance(learnings, list):
            continue
        for i, l in enumerate(learnings):
            if l.get("variant_group") == group:
                members.append((path, tag_data, l, i))

    if not members:
        return False

    # Insufficient data: any variant below the min-applications threshold.
    # Inspect phase — use _metrics_snapshot (pure) so the caller's in-memory
    # tag structure is NOT mutated as a side effect of inspection.
    for _path, _td, l, _i in members:
        m = _metrics_snapshot(l)
        if m.get("applied_count", 0) < VARIANT_MIN_APPLICATIONS:
            return False

    # Rank by success rate descending; ties broken by id (ascending) so the
    # winner is deterministic when two variants have identical success rates.
    ranked = sorted(members, key=lambda t: (
        -_success_rate(_metrics_snapshot(t[2])), str(t[2].get("id"))))
    winner_rate = _success_rate(_metrics_snapshot(ranked[0][2]))
    best_other_rate = (_success_rate(_metrics_snapshot(ranked[1][2]))
                       if len(ranked) > 1 else 0.0)
    # Exact success-rate ties yield gap 0.0 → undecided by design: variants
    # must diverge (gap >= VARIANT_WIN_GAP) to resolve a winner. Two variants
    # with identical success rates are intentionally treated as no-winner.
    if (winner_rate - best_other_rate) < VARIANT_WIN_GAP:
        return False

    winner_id = ranked[0][2].get("id")

    # Apply outcomes + write back each touched tag file exactly once.
    touched = {}  # path -> tag_data
    today = _today()
    for path, tag_data, l, _i in ranked:
        if l.get("id") == winner_id:
            l["validated"] = True
            l["variant_outcome"] = "winner"
            l["last_seen_at"] = today
        else:
            l["status"] = "superseded"
            l["variant_outcome"] = "loser"
            l["superseded_by"] = winner_id
            l["last_seen_at"] = today
        touched[path] = tag_data

    for path, tag_data in touched.items():
        _write_json(path, tag_data)

    return True
