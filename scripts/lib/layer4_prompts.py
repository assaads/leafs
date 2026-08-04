"""Load the (user-editable) layer-4 synthesize prompt with a bundled fallback.

The B executor asks Claude-in-session to run schema induction. The prompt is
the single highest-leverage artifact, so it lives in
config/layer4_prompts/synthesize.md and is user-overridable. If the file is
absent (or unreadable), a bundled default is returned — the hook never crashes
on a missing prompt file.
"""

import os


_BUNDLED_DEFAULT = """You are extracting a transferable mental model from a cluster of bug-fix lessons
that are NOT the same bug but appear to come from the same underlying place.
They may share no keywords — look for the shared STRUCTURE, not shared words.

Candidate cluster (instance summaries):
{cluster_summaries}

Perform structural alignment: find the common relational skeleton — what does
each incident's producer PROMISE vs its consumer ASSUME, and where do they
diverge? Then return a JSON object ONLY:

{{
  "name": "<kebab-case handle>",
  "relational_skeleton": "<2-3 sentences: the shared relational structure>",
  "defense": "<one sentence: the defensive stance>",
  "tell_signals": ["<signal 1>", "<signal 2>", "<signal 3>"]
}}

If no structure fits ALL instances, return {{"name": null}} with a "note" field.
"""


def _bundled_default_path() -> str:
    """Path to the repo-bundled default prompt."""
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "config", "layer4_prompts", "synthesize.md",
    )


def load_synthesize_prompt(config: dict) -> str:
    """Return the synthesize prompt text.

    Order of resolution:
      1. config['layer4_prompt_dir']/['layer4_prompt_file'] if present+readable
         (this is the USER override).
      2. The repo-bundled config/layer4_prompts/synthesize.md.
      3. The in-memory _BUNDLED_DEFAULT (never fails).
    """
    prompt_dir = config.get("layer4_prompt_dir")
    prompt_file = config.get("layer4_prompt_file", "synthesize.md")
    # 1. Config-dir override
    if prompt_dir:
        candidate = os.path.join(prompt_dir, prompt_file)
        try:
            with open(candidate, "r", encoding="utf-8") as f:
                return f.read()
        except OSError:
            pass
    # 2. Repo-bundled default
    try:
        with open(_bundled_default_path(), "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        pass
    # 3. In-memory fallback
    return _BUNDLED_DEFAULT
