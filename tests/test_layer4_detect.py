"""Tests for layer-4 cluster detection (inline + sweep triggers).

NOTE: fixtures use tag names `infra` and `backend` (NOT `config`) because
`config.yaml` is a reserved non-tag filename in evolution._NON_TAG_FILES —
writing a tag file named `config.yaml` would silently lose its learnings to
the skip-list. Same for `patterns`, `index`, `pending`, etc.
"""

import json
import os
import pytest
from scripts.lib import layer4_detect as det


def _tier(tmp_path):
    os.makedirs(str(tmp_path), exist_ok=True)
    with open(os.path.join(str(tmp_path), "index.yaml"), "w") as f:
        json.dump({"version": 4, "tags": {}}, f)
    return str(tmp_path)


def _write_tag(tier, tag, learnings):
    with open(os.path.join(tier, f"{tag}.yaml"), "w") as f:
        json.dump({"tag": tag, "learnings": learnings}, f)


def _learning(lid, tags, fix_category=None):
    l = {"id": lid, "rule": f"rule {lid}", "why": "why",
         "tags": tags, "confidence": 0.8, "type": "bugfix"}
    if fix_category:
        l["fix_category"] = fix_category
    return l


class TestSweepDetector:
    def test_detects_cluster_spanning_min_domains(self, tmp_path):
        tier = _tier(tmp_path)
        _write_tag(tier, "infra", [
            _learning("L1", ["infra", "backend"], fix_category="seam-mismatch"),
            _learning("L2", ["infra"], fix_category="seam-mismatch"),
        ])
        _write_tag(tier, "backend", [
            _learning("L3", ["backend", "frontend"], fix_category="seam-mismatch"),
        ])
        clusters = det.propose_mental_models(tier, min_count=3, min_domains=2, now="2026-08-04")
        assert len(clusters) == 1
        c = clusters[0]
        assert set(c.instance_ids) == {"L1", "L2", "L3"}
        assert c.distinct_domains >= 2
        assert c.trigger == "sweep"

    def test_no_cluster_when_below_min_count(self, tmp_path):
        tier = _tier(tmp_path)
        _write_tag(tier, "infra", [_learning("L1", ["infra"], fix_category="seam"),
                                   _learning("L2", ["backend"], fix_category="seam")])
        assert det.propose_mental_models(tier, min_count=3, min_domains=2) == []

    def test_no_cluster_when_single_domain(self, tmp_path):
        tier = _tier(tmp_path)
        _write_tag(tier, "infra", [
            _learning("L1", ["infra"], fix_category="seam"),
            _learning("L2", ["infra"], fix_category="seam"),
            _learning("L3", ["infra"], fix_category="seam"),
        ])
        # all infra — only 1 domain, below min_domains=2
        assert det.propose_mental_models(tier, min_count=3, min_domains=2) == []

    def test_fingerprint_dedup_collapses_duplicate_clusters(self, tmp_path):
        tier = _tier(tmp_path)
        _write_tag(tier, "infra", [
            _learning("L1", ["infra", "backend"], fix_category="seam"),
            _learning("L2", ["infra", "frontend"], fix_category="seam"),
            _learning("L3", ["backend", "frontend"], fix_category="seam"),
        ])
        clusters = det.propose_mental_models(tier, min_count=3, min_domains=2)
        assert len(clusters) == 1  # not 3 (one per pair)


class TestInlineDetector:
    def test_refines_layer3_proposal_into_cluster(self, tmp_path):
        tier = _tier(tmp_path)
        _write_tag(tier, "infra", [
            _learning("L1", ["infra", "backend"], fix_category="seam"),
            _learning("L2", ["infra"], fix_category="seam"),
            _learning("L3", ["backend"], fix_category="seam"),
        ])
        layer3 = [{"type": "diff-pattern", "ids": ["L1", "L2", "L3"],
                   "proposal": {"fix_category": "seam"}}]
        clusters = det.detect_inline(layer3, tier, min_domains=2, now="2026-08-04")
        assert len(clusters) == 1
        assert clusters[0].trigger == "inline"
        assert set(clusters[0].instance_ids) == {"L1", "L2", "L3"}

    def test_inline_skips_single_domain_layer3_proposal(self, tmp_path):
        tier = _tier(tmp_path)
        _write_tag(tier, "infra", [
            _learning("L1", ["infra"], fix_category="seam"),
            _learning("L2", ["infra"], fix_category="seam"),
            _learning("L3", ["infra"], fix_category="seam"),
        ])
        layer3 = [{"type": "diff-pattern", "ids": ["L1", "L2", "L3"],
                   "proposal": {"fix_category": "seam"}}]
        assert det.detect_inline(layer3, tier, min_domains=2) == []
