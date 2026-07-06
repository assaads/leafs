"""LeaFS reward-signal hook (UserPromptSubmit).

Reads the user's prompt, detects implicit reward signals (positive/negative
words, duplicate questions), and attributes them to tag-matched learnings
via lib.rewards.record_reward. Silent on success; never raises.
"""

import json
import os
import sys

# Bootstrap: make `lib` importable when the hook is invoked as a subprocess
# from a cwd that is not the worktree root (Claude's hook system).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lib import storage
from lib.storage import global_learnings_dir, project_learnings_dir, detect_tags
from lib.config import load_config
from lib.rewards import (
    classify_signal, detect_duplicate_question, record_reward,
)
from lib.stages import record_validation


def _state_file():
    return os.path.join(global_learnings_dir(), ".session_questions.json")


def _load_question_state(path):
    try:
        with open(path) as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
    except (FileNotFoundError, ValueError):
        pass
    return []


def _append_question_state(path, text, window):
    prior = _load_question_state(path)
    prior.append(text)
    prior = prior[-window:]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(prior, f)


def _collect_ids_for_tags(tier_dir, tags, cap):
    """Return up to `cap` learning ids whose tags intersect `tags`."""
    if not tags or not tier_dir:
        return []
    target = set(tags)
    ids = []
    try:
        filenames = os.listdir(tier_dir)
    except OSError:
        return ids
    for fname in filenames:
        if not fname.endswith(".yaml"):
            continue
        if fname in ("index.yaml", "pending.yaml", "_uncategorized.yaml",
                     "_archive.yaml", "config.yaml", "leafs-config.yaml",
                     "patterns.yaml"):
            continue
        try:
            with open(os.path.join(tier_dir, fname)) as f:
                data = json.load(f)
        except (FileNotFoundError, ValueError):
            continue
        for l in data.get("learnings") or []:
            lt = set(l.get("tags") or l.get("domains") or [])
            if lt & target:
                if l.get("id"):
                    ids.append(l["id"])
                if len(ids) >= cap:
                    return ids
    return ids


def _record_validations(tier_dir, ids, session_id, project, reward):
    """Stamp a validation_history entry on each attributed learning (deduped)."""
    target = set(ids)
    non_tag = ("index.yaml", "pending.yaml", "_uncategorized.yaml", "_archive.yaml",
               "config.yaml", "leafs-config.yaml", "patterns.yaml",
               "_proposals.yaml", "_decisions.yaml", "_analytics.yaml")
    try:
        files = os.listdir(tier_dir)
    except OSError:
        return
    for fname in files:
        if not fname.endswith(".yaml") or fname in non_tag:
            continue
        path = os.path.join(tier_dir, fname)
        try:
            with open(path) as f:
                data = json.load(f)
        except (FileNotFoundError, ValueError):
            continue
        changed = False
        for l in data.get("learnings") or []:
            if l.get("id") in target:
                record_validation(l, session_id, project, reward)
                changed = True
        if changed:
            with open(path, "w") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)


def run(raw_stdin):
    """Entry point that takes the raw stdin string (testable)."""
    try:
        data = json.loads(raw_stdin) if raw_stdin else {}
    except (json.JSONDecodeError, ValueError):
        return
    prompt = (data.get("prompt") or data.get("message") or "").strip()
    if not prompt:
        return

    cfg = load_config()
    if not cfg.get("rewards_enabled", True):
        return

    delta = cfg.get("reward_confidence_delta", 0.05)
    window = cfg.get("reward_window_size", 10)
    cap = cfg.get("reward_attribution_max", 5)
    dup_thresh = cfg.get("duplicate_question_threshold", 0.75)
    qwindow = cfg.get("session_question_window", 20)

    tags = detect_tags(text=prompt) or []

    signal = classify_signal(prompt)

    # Duplicate-question detection — independent signal source.
    state_path = _state_file()
    prior = _load_question_state(state_path)
    is_dup = detect_duplicate_question(prior, prompt, threshold=dup_thresh)
    _append_question_state(state_path, prompt, qwindow)

    if is_dup:
        signal = ("negative", 1.0)  # prior answer was unhelpful
    if not signal:
        return

    g_dir = global_learnings_dir()
    p_dir = project_learnings_dir(os.environ.get("PWD") or None)

    session_id = os.environ.get("LEAFS_SESSION_ID") or os.environ.get("PWD") or "session"
    project_name = os.path.basename(os.environ.get("PWD") or "") or None
    attributed = 0
    for tier in (p_dir, g_dir):
        if not tier:
            continue
        ids = _collect_ids_for_tags(tier, tags, cap)
        if ids:
            attributed += record_reward(tier, ids, signal[0], delta=delta,
                                        window_size=window)
            # Record a validation entry per session (advances staged propagation)
            try:
                _record_validations(tier, ids, session_id, project_name, signal[0])
            except Exception:
                pass
        if attributed >= cap:
            break


def main():
    try:
        run(sys.stdin.read())
    except Exception:
        pass  # never crash the hook


if __name__ == "__main__":
    main()
