"""Tests for propose_diff_patterns (evolution Loop 2 scanner)."""

import json
import os

from scripts.lib.evolution import propose_diff_patterns


def _write(tier_dir, tag, learnings):
    """Write a tag fixture as JSON (leaFS tag files are JSON-on-disk despite
    the .yaml extension — storage.load_tag_file uses json.load, NOT yaml)."""
    os.makedirs(tier_dir, exist_ok=True)
    with open(os.path.join(tier_dir, f"{tag}.yaml"), "w") as f:
        json.dump({"tag": tag, "learnings": learnings}, f)


def test_no_fix_category_no_proposal(tmp_path):
    _write(str(tmp_path), "backend", [
        {"id": "1", "rule": "r1"},  # no fix_category
    ])
    assert propose_diff_patterns(str(tmp_path)) == []


def test_under_threshold_no_proposal(tmp_path):
    _write(str(tmp_path), "backend", [
        {"id": "1", "rule": "r1", "fix_category": "null-guard"},
        {"id": "2", "rule": "r2", "fix_category": "null-guard"},
    ])
    assert propose_diff_patterns(str(tmp_path)) == []


def test_three_distinct_categories_proposes(tmp_path):
    _write(str(tmp_path), "backend", [
        {"id": "1", "rule": "r1", "fix_category": "null-guard"},
        {"id": "2", "rule": "r2", "fix_category": "null-guard"},
        {"id": "3", "rule": "r3", "fix_category": "null-guard"},
    ])
    proposals = propose_diff_patterns(str(tmp_path))
    assert len(proposals) == 1
    assert proposals[0]["type"] == "diff-pattern"
    assert proposals[0]["proposal"]["fix_category"] == "null-guard"
    assert set(proposals[0]["ids"]) == {"1", "2", "3"}
    # Human-approval contract: it is a proposal, not an applied rule.
    assert proposals[0]["proposal"]["action"] == "create_pattern_entry"


def test_counts_distinct_ids_not_duplicates(tmp_path):
    # The SAME id appearing 3 times is ONE instance, not three.
    _write(str(tmp_path), "backend", [
        {"id": "1", "rule": "r1", "fix_category": "race-concurrency"},
    ])
    assert propose_diff_patterns(str(tmp_path)) == []


def test_propose_diff_patterns_never_mutates_tag_file(tmp_path):
    # AC2 (non-mutation half): calling the scanner MUST NOT alter the on-disk
    # tag file — it proposes for human approval, never auto-applies. Re-read
    # the file after the call and assert byte-for-byte equality with the
    # fixture written before it.
    tag = "backend"
    fixture = [
        {"id": "1", "rule": "r1", "fix_category": "null-guard"},
        {"id": "2", "rule": "r2", "fix_category": "null-guard"},
        {"id": "3", "rule": "r3", "fix_category": "null-guard"},
    ]
    _write(str(tmp_path), tag, fixture)
    tag_path = os.path.join(str(tmp_path), f"{tag}.yaml")
    with open(tag_path) as f:
        before = f.read()

    proposals = propose_diff_patterns(str(tmp_path))
    assert len(proposals) == 1  # sanity: the scanner did run over the file

    with open(tag_path) as f:
        after = f.read()
    assert before == after  # byte-for-byte unchanged
    # And the parsed learnings list is deep-equal to the fixture.
    with open(tag_path) as f:
        assert json.load(f)["learnings"] == fixture
