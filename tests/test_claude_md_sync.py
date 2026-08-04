"""Tests for the guarded, idempotent CLAUDE.md auto-sync block."""

import os
import pytest
from scripts.lib import claude_md_sync as cms
from scripts.lib import mental_models as mm


OPEN = "<!-- leafs:auto-pattern-classes -->"
CLOSE = "<!-- /leafs:auto-pattern-classes -->"


def _validated_model(mid="MM1", level="4a", name="seam-mismatch"):
    return {"id": mid, "level": level, "name": name,
            "relational_skeleton": "s", "defense": "d", "tell_signals": ["t"],
            "instance_ids": ["L1"], "distinct_domains": ["infra", "config"],
            "validation_status": "validated", "reinforced": 1,
            "created": "2026-08-04", "last_reinforced": "2026-08-04"}


class TestSync:
    def test_inserts_block_on_first_run_after_anchor(self, tmp_path):
        tier = str(tmp_path)
        mm.save_mental_model(tier, _validated_model())
        claude = tmp_path / "CLAUDE.md"
        claude.write_text("# Proj\n\n## Pattern Classes\n\nSome hand note.\n")
        cfg = {"layer4_claude_md_path": str(claude),
               "layer4_claude_md_anchor": "## Pattern Classes"}
        result = cms.sync(tier, cfg)
        content = claude.read_text()
        assert OPEN in content and CLOSE in content
        assert "seam-mismatch" in content
        assert result["inserted_markers"] is True

    def test_idempotent_regen_changes_content_when_model_changes(self, tmp_path):
        tier = str(tmp_path)
        mm.save_mental_model(tier, _validated_model(name="alpha"))
        claude = tmp_path / "CLAUDE.md"
        # Seed a GENUINE prior managed block (starts with the @leafs-managed
        # signature) so the idempotent-regen path engages, not the conflict-abort.
        prior = f"{cms._SIGNATURE}\n\n### alpha (4a)\n- **Skeleton:** s\n"
        claude.write_text(f"# Proj\n\n## Pattern Classes\n\n{OPEN}\n{prior}\n{CLOSE}\n")
        cfg = {"layer4_claude_md_path": str(claude), "layer4_claude_md_anchor": "## Pattern Classes"}
        cms.sync(tier, cfg)
        # now rename the model
        models = mm.load_mental_models(tier)
        models[0]["name"] = "beta"
        mm.save_mental_models(tier, models)
        cms.sync(tier, cfg)
        content = claude.read_text()
        assert "beta" in content and "alpha" not in content

    def test_aborts_when_hand_edits_overlap_markers(self, tmp_path):
        tier = str(tmp_path)
        mm.save_mental_model(tier, _validated_model())
        claude = tmp_path / "CLAUDE.md"
        # user put content INSIDE markers that isn't the managed block
        claude.write_text(f"# Proj\n\n## Pattern Classes\n\n{OPEN}\nMY HAND EDIT\n{CLOSE}\n")
        cfg = {"layer4_claude_md_path": str(claude), "layer4_claude_md_anchor": "## Pattern Classes"}
        result = cms.sync(tier, cfg)
        assert result["synced"] is False
        assert result.get("conflict") is True
        # file untouched
        assert "MY HAND EDIT" in claude.read_text()

    def test_only_validated_and_4b_synced_not_weak(self, tmp_path):
        tier = str(tmp_path)
        weak = _validated_model(mid="MMw", name="weak-model"); weak["validation_status"] = "weak"
        good = _validated_model(mid="MMg", name="good-model")
        mm.save_mental_models(tier, [weak, good])
        claude = tmp_path / "CLAUDE.md"
        claude.write_text("# Proj\n\n## Pattern Classes\n\nnote\n")
        cfg = {"layer4_claude_md_path": str(claude), "layer4_claude_md_anchor": "## Pattern Classes"}
        cms.sync(tier, cfg)
        content = claude.read_text()
        assert "good-model" in content
        assert "weak-model" not in content
