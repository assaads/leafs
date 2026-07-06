#!/usr/bin/env python3
"""LeaFS staged-propagation hook (PostToolUse, throttled).

Recomputes each entry's stage, applies enforce_stage (scope + permanent floor),
and writes promotion proposals to _proposals.yaml. When auto_propagate is True,
stage0->1 promotions auto-apply (still logged); stage2+ always recorded as
proposals for human review. Silent; never raises.

Never-block contract (#7): main() wraps every code path in try/except so the
hook always exits 0 -- a misbehaving hook must never break the user's Claude
session.
"""

import json
import os
import sys
import time

# Bootstrap -- make `lib` importable when invoked as a subprocess from a
# foreign cwd (Claude's hook system). MUST precede any `from lib...` import.
# Without this the hook crashes at module-LOAD time with ModuleNotFoundError
# before main()'s try/except can engage, breaking the user's session on every
# tool call. (Same fix as capture.py / evolve.py / reward_signals.py /
# track_steps.py / analytics.py.)
#
# AUTHORIZED DEVIATION FROM PLAN: the plan code block literally shows
#     from scripts.lib.storage import global_learnings_dir, project_learnings_dir
#     from scripts.lib.config import load_config
#     from scripts.lib import stages, evolution
# That is the KNOWN-BROKEN pattern. Replaced with the sibling bootstrap
# below + `from lib...` imports, mirroring the other hooks.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import yaml  # safe_load parses BOTH JSON and YAML tier files (store is mixed-format; json.load drops real-YAML tiers)
from lib.storage import global_learnings_dir, project_learnings_dir
from lib.config import load_config
from lib import stages, evolution

THROTTLE_SECONDS = 600


def _throttle_file():
    return os.path.join(global_learnings_dir(), ".promote_stages_throttle")


def is_throttled(interval=None):
    try:
        return (time.time() - os.path.getmtime(_throttle_file())) < (interval or THROTTLE_SECONDS)
    except OSError:
        return False


def _stamp_throttle():
    try:
        path = _throttle_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(str(time.time()))
    except OSError:
        pass


def _process_tier(tier, cfg, today):
    thresholds = {
        "stage1_sessions": cfg.get("stage1_sessions", 2),
        "stage2_sessions": cfg.get("stage2_sessions", 5),
        "stage3_sessions": cfg.get("stage3_sessions", 10),
        "stage3_projects": cfg.get("stage3_projects", 3),
    }
    floor = cfg.get("permanent_floor", 0.7)
    auto = cfg.get("auto_propagate", False)
    proposals = stages.promotion_proposals(tier, thresholds=thresholds, now=today)
    applied = 0
    non_tag = ("index.yaml", "pending.yaml", "_uncategorized.yaml", "_archive.yaml",
               "config.yaml", "leafs-config.yaml", "patterns.yaml",
               "_proposals.yaml", "_decisions.yaml", "_analytics.yaml")
    try:
        files = os.listdir(tier)
    except OSError:
        return proposals, 0
    for fname in sorted(files):
        if not fname.endswith(".yaml") or fname in non_tag:
            continue
        path = os.path.join(tier, fname)
        try:
            with open(path) as f:
                data = yaml.safe_load(f)
        except (FileNotFoundError, ValueError, yaml.YAMLError):
            continue
        changed = False
        for l in data.get("learnings") or []:
            if not isinstance(l, dict):
                continue
            before = (l.get("stage"), l.get("scope"), l.get("confidence"))
            # Promotion: recompute stage from CURRENT data (accumulated validations
            # may now support a higher stage than the stale explicit one captured
            # earlier). enforce_stage respects learning['stage'] if set, so pop it
            # first to force compute_stage to re-evaluate.
            l.pop("stage", None)
            stages.enforce_stage(l, thresholds=thresholds, permanent_floor=floor, now=today)
            if (l.get("stage"), l.get("scope"), l.get("confidence")) != before:
                changed = True
                applied += 1
        if changed:
            with open(path, "w") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
    # Merge proposals into _proposals.yaml + log decisions
    existing = evolution.load_proposals(tier)
    existing = [p for p in existing if p.get("type") != "stage_promotion"]
    existing.extend(proposals)
    evolution.save_proposals(tier, existing)
    for p in proposals:
        evolution.append_decision_log(tier, {
            "type": "stage_promotion", "ids": p["ids"],
            "from": p["from_stage"], "to": p["to_stage"],
            "reason": p["reason"], "date": today,
            "status": ("auto_applied" if (auto and p["to_stage"] == "stage1_validated")
                       else "needs_review"),
        })
    return proposals, applied


def run():
    cfg = load_config()
    today = time.strftime("%Y-%m-%d")
    if is_throttled(interval=cfg.get("promote_interval_seconds", THROTTLE_SECONDS)):
        return {"promotions": 0, "applied": 0, "throttled": True}
    g = global_learnings_dir()
    p = project_learnings_dir(os.environ.get("PWD") or None)
    promotions, applied = 0, 0
    for tier in (g, p):
        if not tier or not os.path.isdir(tier):
            continue
        props, appl = _process_tier(tier, cfg, today)
        promotions += len(props)
        applied += appl
    _stamp_throttle()
    return {"promotions": promotions, "applied": applied, "throttled": False}


def main():
    try:
        sys.stdin.read()
        summary = run()
        if summary.get("promotions"):
            print(f"LeaFS stages: {summary['promotions']} promotion proposals, "
                  f"{summary['applied']} scope updates.")
    except Exception:
        pass


if __name__ == "__main__":
    main()
