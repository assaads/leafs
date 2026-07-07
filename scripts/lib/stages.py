"""LeaFS v4 staged-propagation system.

Four stages gated by REAL session validations (not time). Each stage expands
retrieval reach (scope) and Stage 3 carries a permanent confidence floor.
Pure functions; never raises.
"""

STAGE_VALUES = [
    "stage0_temporary",
    "stage1_validated",
    "stage2_tested",
    "stage3_permanent",
]

_STAGE_SCOPE = {
    "stage0_temporary": "local",
    "stage1_validated": "project",
    "stage2_tested": "user",
    "stage3_permanent": "user",
}


def _vh(learning):
    """Return a list validation_history (never None)."""
    vh = learning.get("validation_history")
    return vh if isinstance(vh, list) else []


def distinct_sessions(validation_history):
    ids = {e.get("session_id") for e in (validation_history or [])
           if isinstance(e, dict) and e.get("session_id")}
    return len(ids)


def distinct_projects(validation_history):
    projects = {e.get("project") for e in (validation_history or [])
                if isinstance(e, dict) and e.get("project")}
    return len(projects)


def compute_stage(learning, thresholds=None):
    """Return the highest stage the learning has earned."""
    t = thresholds or {}
    s1_sessions = t.get("stage1_sessions", 2)
    s2_sessions = t.get("stage2_sessions", 5)
    s3_sessions = t.get("stage3_sessions", 10)
    s3_projects = t.get("stage3_projects", 3)
    s1_conf = t.get("stage1_confidence", 0.5)
    s2_conf = t.get("stage2_confidence", 0.7)
    s3_conf = t.get("stage3_confidence", 0.9)

    vh = _vh(learning)
    sessions = distinct_sessions(vh)
    projects = distinct_projects(vh)
    conf = float(learning.get("confidence", 0.0) or 0.0)

    if sessions >= s3_sessions and projects >= s3_projects and conf > s3_conf:
        return "stage3_permanent"
    if sessions >= s2_sessions and conf > s2_conf:
        return "stage2_tested"
    if sessions >= s1_sessions and conf > s1_conf:
        return "stage1_validated"
    return "stage0_temporary"


def record_validation(learning, session_id, project, reward, now=None):
    """Append a validation entry, deduped per session_id. Mutates."""
    if not session_id:
        return learning
    vh = _vh(learning)
    if any(e.get("session_id") == session_id for e in vh if isinstance(e, dict)):
        return learning  # already validated from this session
    vh.append({"session_id": session_id, "project": project,
               "reward": reward, "at": now})
    learning["validation_history"] = vh
    return learning


def enforce_stage(learning, thresholds=None, permanent_floor=0.7, now=None):
    """Set learning.stage from data, map to scope, apply Stage-3 floor."""
    stage = learning.get("stage") or compute_stage(learning, thresholds=thresholds)
    learning["stage"] = stage
    # Stage maps to a scope default, but governance owns preference scope
    # (preferences may be project OR local per Plan 03). Skip scope override for
    # preferences so enforce_preference_scope's user->project / local-stays-local
    # rules survive enforce_stage. Reconciles Plan 07 stage-scope with Plan 03
    # preference-scope (test_consolidate_preference_downgraded_to_project).
    if learning.get("type") != "preference":
        scope = _STAGE_SCOPE.get(stage, "local")
        learning["scope"] = scope
    if stage == "stage3_permanent":
        try:
            if float(learning.get("confidence", 0.0) or 0.0) < permanent_floor:
                learning["confidence"] = permanent_floor
        except (TypeError, ValueError):
            learning["confidence"] = permanent_floor
    return learning


_STAGE_ORDER = {s: i for i, s in enumerate(STAGE_VALUES)}


def promotion_proposals(tier_dir, thresholds=None, now=None):
    """Propose promotion for entries whose earned stage exceeds their stored stage.

    Walks tag files. Returns proposals; does NOT mutate.
    """
    import json, os
    today = now or "2026-07-05"
    proposals = []
    non_tag = ("index.yaml", "pending.yaml", "_uncategorized.yaml",
               "_archive.yaml", "config.yaml", "leafs-config.yaml",
               "patterns.yaml", "_proposals.yaml", "_decisions.yaml",
               "_analytics.yaml")
    try:
        files = os.listdir(tier_dir)
    except OSError:
        return proposals
    for fname in sorted(files):
        if not fname.endswith(".yaml") or fname in non_tag:
            continue
        try:
            with open(os.path.join(tier_dir, fname)) as f:
                data = json.load(f)
        except (FileNotFoundError, ValueError):
            continue
        for l in data.get("learnings") or []:
            if not isinstance(l, dict):
                continue
            current = l.get("stage", "stage0_temporary")
            earned = compute_stage(l, thresholds=thresholds)
            if _STAGE_ORDER.get(earned, 0) > _STAGE_ORDER.get(current, 0):
                needs_review = _STAGE_ORDER[earned] >= 2  # stage2+
                proposals.append({
                    "type": "stage_promotion",
                    "ids": [l.get("id")],
                    "from_stage": current,
                    "to_stage": earned,
                    "reason": f"earned via {distinct_sessions(_vh(l))} sessions, "
                              f"confidence {float(l.get('confidence', 0)):.2f}",
                    "needs_review": needs_review,
                    "severity": "warn" if needs_review else "info",
                    "created": today,
                })
    return proposals
