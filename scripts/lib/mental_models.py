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
