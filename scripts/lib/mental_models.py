"""LeaFS layer-4 artifacts: MentalModel (4a/4b) and MetaHabit (5).

System of record files (JSON content, .yaml extension — matches LeaFS convention):
  mental_models.yaml  — list of MentalModel dicts (levels 4a and 4b)
  meta_habits.yaml    — list of MetaHabit dicts (level 5)

Pure storage + promotion-ladder gating here. Detection lives in
layer4_detect; validation in layer4_validate; synthesis in layer4_executors.
"""

import json
import os


# ---------------------------------------------------------------------------
# File helpers (mirror evolution.py _read_json/_write_json shape, local copy
# to avoid an import cycle: evolution.py imports nothing from this module, but
# keeping storage local keeps mental_models.py independently testable).
# ---------------------------------------------------------------------------

def _read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) and all(isinstance(x, dict) for x in data) else default
    except (OSError, json.JSONDecodeError, ValueError):
        return default


def _write_json(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
    except OSError:
        pass


def _models_path(tier_dir):
    return os.path.join(tier_dir, "mental_models.yaml")


def _meta_habits_path(tier_dir):
    return os.path.join(tier_dir, "meta_habits.yaml")


# ---------------------------------------------------------------------------
# MentalModel load / save
# ---------------------------------------------------------------------------

def load_mental_models(tier_dir) -> list:
    """Return list of MentalModel dicts (empty if missing or corrupt)."""
    return _read_json(_models_path(tier_dir), [])


def save_mental_model(tier_dir, model: dict) -> None:
    """Append a MentalModel to mental_models.yaml (creates file if absent)."""
    models = load_mental_models(tier_dir)
    # Replace if same id exists (idempotent upsert).
    models = [m for m in models if m.get("id") != model.get("id")]
    models.append(model)
    _write_json(_models_path(tier_dir), models)


def save_mental_models(tier_dir, models: list) -> None:
    """Overwrite mental_models.yaml with the full list (used by promotion pass)."""
    _write_json(_models_path(tier_dir), models)


# ---------------------------------------------------------------------------
# MetaHabit load / save
# ---------------------------------------------------------------------------

def load_meta_habits(tier_dir) -> list:
    return _read_json(_meta_habits_path(tier_dir), [])


def save_meta_habit(tier_dir, meta_habit: dict) -> None:
    habits = load_meta_habits(tier_dir)
    habits = [m for m in habits if m.get("id") != meta_habit.get("id")]
    habits.append(meta_habit)
    _write_json(_meta_habits_path(tier_dir), habits)


def save_meta_habits(tier_dir, habits: list) -> None:
    _write_json(_meta_habits_path(tier_dir), habits)


# ---------------------------------------------------------------------------
# Promotion ladder: 4a -> 4b (named class -> general habit)
# ---------------------------------------------------------------------------

def try_promote_to_4b(tier_dir, model: dict, min_reinforcements: int = 2) -> dict:
    """Promote a 4a MentalModel to 4b (add a disposition) when it has been
    validated AND reinforced by >= min_reinforcements NEW incidents from a
    domain not in its original distinct_domains (the cross-domain gate).

    Returns the (possibly promoted) model dict. Never mutates the file —
    caller persists. Never raises.
    """
    try:
        if model.get("level") != "4a":
            return model
        if model.get("validation_status") != "validated":
            return model
        new_reinfs = model.get("new_domain_reinforcements") or []
        original = set(model.get("distinct_domains") or [])
        fresh = [d for d in new_reinfs if d not in original]
        if len(fresh) < min_reinforcements:
            return model
        promoted = dict(model)
        promoted["level"] = "4b"
        promoted["promoted_from"] = "4a"
        promoted["disposition"] = (
            "Default to distrust-then-verify at every integration boundary "
            "of this class."
        )
        promoted["promotion_evidence"] = {
            "cross_domain_reinforcements": len(fresh),
            "earliest_domains": sorted(original),
            "new_domains_confirmed": sorted(set(fresh)),
        }
        return promoted
    except Exception:
        return model


# ---------------------------------------------------------------------------
# Disconfirmation decay (the anti-frozen-lesson guard)
# ---------------------------------------------------------------------------

def apply_disconfirmation(tier_dir, model: dict) -> dict:
    """Decrement reinforced; flip validated->weak when it hits 0.

    The disconfirmation signal (model failed to apply when invoked) is
    recorded by the caller via this call. Floors reinforced at 0. Returns
    the (possibly decayed) model dict. Never mutates the file. Never raises.
    """
    try:
        updated = dict(model)
        prev = int(updated.get("reinforced", 0))
        r = max(0, prev - 1)
        updated["reinforced"] = r
        # Only weaken when a real decrement occurred (prev >= 1). If reinforced
        # was already 0 there is nothing to decay — flooring is a no-op and the
        # status must not flip (no disconfirmation event actually happened).
        if prev >= 1 and r == 0 and updated.get("validation_status") == "validated":
            updated["validation_status"] = "weak"
        return updated
    except Exception:
        return model
