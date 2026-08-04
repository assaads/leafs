"""LeaFS evolution control-plane hook (PostToolUse, throttled).

Runs lib.evolution.run_evolution on global + project tiers, persists
proposals + audit log, prints a one-line summary. Silent on success;
never raises. Throttled to one run per evolve_interval_seconds.

Never-block contract (#7): main() wraps every code path in try/except so
the hook always exits 0 — a misbehaving hook must never break the user's
Claude session. The sys.path bootstrap below is required so the import
succeeds when Claude invokes this script as a subprocess from an
arbitrary cwd (see scripts/capture.py, scripts/reward_signals.py).
"""

import json
import os
import sys
import time

# ---------------------------------------------------------------------------
# Bootstrap — make `lib` importable when invoked as a subprocess from a
# foreign cwd. MUST precede any `from lib...` import. Without this the hook
# crashes at module-LOAD time with ModuleNotFoundError before main()'s
# try/except can engage, breaking the user's session on every tool call.
# (Same fix as reward_signals.py commit 213b9577.)
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib.storage import global_learnings_dir, project_learnings_dir
from lib.config import load_config
from lib import evolution
from lib import (layer4_detect, layer4_validate, layer4_executors,
                 layer4_prompts, mental_models, claude_md_sync)


THROTTLE_SECONDS = 300  # default; overridable via config evolve_interval_seconds


def _throttle_file():
    return os.path.join(global_learnings_dir(), ".evolve_throttle")


def is_throttled(path=None, interval=None):
    path = path or _throttle_file()
    interval = interval if interval is not None else THROTTLE_SECONDS
    try:
        last = os.path.getmtime(path)
        return (time.time() - last) < interval
    except OSError:
        return False


def _stamp_throttle(path=None):
    path = path or _throttle_file()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(str(time.time()))
    except OSError:
        pass


def run():
    cfg = load_config()
    interval = cfg.get("evolve_interval_seconds", THROTTLE_SECONDS)
    if is_throttled(interval=interval):
        return {"proposals": [], "archived": [], "decisions_added": 0, "throttled": True}

    g_dir = global_learnings_dir()
    p_dir = project_learnings_dir(os.environ.get("PWD") or None)

    proposals, archived, decisions = [], [], 0
    for tier in (g_dir, p_dir):
        if not tier or not os.path.isdir(tier):
            continue
        result = evolution.run_evolution(tier, config=cfg)
        proposals += result["proposals"]
        archived += result["archived"]
        decisions += result["decisions_added"]

    _stamp_throttle()
    return {"proposals": proposals, "archived": archived,
            "decisions_added": decisions, "throttled": False}


def run_layer4(cfg):
    """Run the layer-4 pipeline on the global tier.

    B executor (default): returns an additionalContext string for the hook to
    emit (Claude-in-session does the synthesis), or None if no cluster/signal.
    A executor: appends proposals to _proposals.yaml, returns None.
    C executor: calls the LLM, persists, returns None.
    Also runs claude_md_sync (guarded) + the meta-habits pass on cadence.
    Never raises; returns None on any failure.
    """
    try:
        if not cfg.get("layer4_enabled", True):
            return None
        g_dir = global_learnings_dir()
        if not g_dir or not os.path.isdir(g_dir):
            return None
        executor = cfg.get("layer4_executor", "B")
        min_count = cfg.get("layer4_min_instances", 3)
        min_domains = cfg.get("layer4_min_domains", 2)
        now = time.strftime("%Y-%m-%d")

        # Stage 1: detect (inline + sweep)
        clusters = []
        if cfg.get("layer4_inline_trigger", True):
            layer3 = evolution.load_proposals(g_dir)
            clusters += layer4_detect.detect_inline(layer3, g_dir, min_domains=min_domains, now=now)
        if cfg.get("layer4_sweep_trigger", True):
            clusters += layer4_detect.propose_mental_models(g_dir, min_count=min_count, min_domains=min_domains, now=now)

        if not clusters:
            if cfg.get("layer4_claude_md_sync", True):
                claude_md_sync.sync(g_dir, cfg)
            return None

        by_id = {str(l.get("id")): l for _f, _i, l in evolution._all_learnings(g_dir)}

        prompt = layer4_prompts.load_synthesize_prompt(cfg)
        additional_contexts = []
        for cluster in clusters:
            texts = {lid: by_id.get(lid, {}) for lid in cluster.instance_ids}
            validation = layer4_validate.validate_cluster(
                cluster, executor_fn=lambda *a, **k: True, texts=texts)
            if executor == "B":
                out = layer4_executors.synthesize_inline_B(cluster, prompt, texts)
                if out.get("additionalContext"):
                    additional_contexts.append((cluster, validation.verdict, out["additionalContext"]))
            elif executor == "A":
                prop = layer4_executors.synthesize_proposal_A(cluster, prompt, texts, now=now)
                existing = evolution.load_proposals(g_dir)
                existing.append(prop)
                evolution.save_proposals(g_dir, existing)
            elif executor == "C":
                out = layer4_executors.synthesize_api_C(
                    cluster, texts,
                    api_command=cfg.get("layer4_api_command", "claude -p"),
                    api_timeout=cfg.get("layer4_api_timeout", 60))
                model = out.get("model")
                if model and model.get("name"):
                    model.update({"level": "4a", "instance_ids": cluster.instance_ids,
                                  "distinct_domains": cluster.domains,
                                  "validation_status": validation.verdict,
                                  "reinforced": 0, "created": now, "last_reinforced": now})
                    mental_models.save_mental_model(g_dir, model)

        # Level-5 meta-habits pass (cadenced by a run counter, not wall-clock).
        counter_path = os.path.join(g_dir, ".layer5_counter")
        interval = cfg.get("layer4_meta_habits_interval_runs", 144)
        try:
            n = int(open(counter_path).read().strip()) + 1
        except (OSError, ValueError):
            n = 1
        try:
            with open(counter_path, "w") as f:
                f.write(str(n))
        except OSError:
            pass
        if n % max(1, interval) == 0:
            for mh in mental_models.propose_meta_habits(
                    g_dir,
                    min_dispositions=cfg.get("layer4_meta_habits_min_dispositions", 2),
                    now=now):
                mental_models.save_meta_habit(g_dir, mh)

        if cfg.get("layer4_claude_md_sync", True):
            claude_md_sync.sync(g_dir, cfg)

        if executor == "B" and additional_contexts:
            _cluster, verdict, ctx = additional_contexts[0]
            return ctx
        return None
    except Exception:
        return None


def main():
    try:
        # Drain stdin (PostToolUse payload) — we don't use it, but must read it.
        sys.stdin.read()
        cfg = load_config()
        summary = run()
        layer4_ctx = run_layer4(cfg)
        if layer4_ctx:
            response = {
                "hookSpecificOutput": {
                    "hookEventName": "PostToolUse",
                    "additionalContext": layer4_ctx,
                }
            }
            print(json.dumps(response))
        elif summary["proposals"] or summary["archived"]:
            print(f"LeaFS evolution: {len(summary['proposals'])} proposals, "
                  f"{len(summary['archived'])} archived.")
    except Exception:
        pass  # never crash the hook


if __name__ == "__main__":
    main()
