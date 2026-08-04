"""Tests for layer-4 soft-gate validation (held-out classification)."""

import pytest
from scripts.lib import layer4_validate as val
from scripts.lib.layer4_detect import CandidateCluster


def _cluster(ids):
    return CandidateCluster(
        instance_ids=ids, shared_tags=[], distinct_domains=2,
        trigger="sweep", fingerprint="abc", domains=["infra", "config"],
    )


def _learning_text(lid):
    return {lid: {"id": lid, "rule": f"rule {lid}", "why": f"why {lid}"}}


def test_validated_when_executor_classifies_held_out():
    # executor induces from k-1, says "yes the held-out kth is a member"
    executor = lambda train_ids, candidate_id, texts: True
    cluster = _cluster(["L1", "L2", "L3", "L4"])
    texts = {k: _learning_text(k)[k] for k in ["L1", "L2", "L3", "L4"]}
    result = val.validate_cluster(cluster, executor, texts)
    assert result.verdict == "validated"


def test_weak_when_executor_rejects_held_out():
    executor = lambda train_ids, candidate_id, texts: False
    cluster = _cluster(["L1", "L2", "L3", "L4"])
    texts = {k: _learning_text(k)[k] for k in ["L1", "L2", "L3", "L4"]}
    result = val.validate_cluster(cluster, executor, texts)
    assert result.verdict == "weak"


def test_provisional_when_too_few_instances():
    executor = lambda *a, **k: True
    cluster = _cluster(["L1", "L2"])  # only 2
    result = val.validate_cluster(cluster, executor, {})
    assert result.verdict == "provisional"


def test_provisional_when_executor_raises():
    def boom(*a, **k):
        raise RuntimeError("api down")
    cluster = _cluster(["L1", "L2", "L3", "L4"])
    texts = {k: _learning_text(k)[k] for k in ["L1", "L2", "L3", "L4"]}
    result = val.validate_cluster(cluster, boom, texts)
    assert result.verdict == "provisional"


def test_always_returns_cluster_forward():
    executor = lambda *a, **k: False
    cluster = _cluster(["L1", "L2", "L3", "L4"])
    texts = {k: _learning_text(k)[k] for k in ["L1", "L2", "L3", "L4"]}
    result = val.validate_cluster(cluster, executor, texts)
    # soft gate: never drops — cluster carried forward even when weak
    assert result.cluster is cluster
