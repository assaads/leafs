"""LeaFS layer-4 cluster detection.

Two detectors feed one CandidateCluster queue:
  - propose_mental_models (SWEEP trigger): scans all learnings, groups by
    fix_category/failure_type, emits clusters spanning >= min_domains.
  - detect_inline (INLINE trigger): refines existing layer-3 proposals
    (propose_diff_patterns / propose_patterns output) that already recur.

Both are PURE — they read tag files via evolution._all_learnings and return
CandidateCluster objects. They never mutate learnings. The relational
confirmation (does this cluster really share a structure?) is the executor's
job (layer4_executors), not the detector's — the detector is the cheap MAC.
"""

import hashlib
from datetime import datetime
from dataclasses import dataclass, field


@dataclass
class CandidateCluster:
    instance_ids: list
    shared_tags: list
    distinct_domains: int
    trigger: str           # "sweep" | "inline"
    fingerprint: str
    domains: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "instance_ids": self.instance_ids,
            "shared_tags": self.shared_tags,
            "distinct_domains": self.distinct_domains,
            "trigger": self.trigger,
            "fingerprint": self.fingerprint,
            "domains": self.domains,
        }


def _fingerprint(ids: list) -> str:
    raw = ",".join(sorted(str(i) for i in ids))
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]


def _domains_for(learning: dict) -> set:
    """Tag-set for a learning (the 'domain' proxy)."""
    tags = learning.get("tags") or learning.get("domains") or []
    return set(tags) if isinstance(tags, list) else {tags}


def _evolution():
    """Resolve the evolution module in EITHER import universe.

    Tests run with the repo root on sys.path (``from scripts.lib import ...``).
    The PostToolUse hook subprocess runs with only ``scripts/`` on sys.path
    (``from lib import ...``). Try both so the detector works in both.
    """
    try:
        from scripts.lib import evolution as ev
        return ev
    except ImportError:
        from lib import evolution as ev
        return ev


def _all_learnings(tier_dir):
    """Yield (fname, index, learning) across tag files. Mirrors evolution._all_learnings
    but imported lazily + dual-resolved to avoid circular import + hook-subprocess
    ModuleNotFoundError."""
    ev = _evolution()
    yield from ev._all_learnings(tier_dir)


def _learnings_by_id(tier_dir) -> dict:
    out = {}
    for _fname, _i, l in _all_learnings(tier_dir):
        lid = l.get("id")
        if lid is not None:
            out[str(lid)] = l
    return out


def _build_cluster(ids: list, tier_dir, trigger: str) -> CandidateCluster:
    by_id = _learnings_by_id(tier_dir)
    domain_union = set()
    tag_count = {}
    for lid in ids:
        l = by_id.get(str(lid), {})
        for d in _domains_for(l):
            domain_union.add(d)
            tag_count[d] = tag_count.get(d, 0) + 1
    shared = sorted([t for t, c in tag_count.items() if c >= 2])
    return CandidateCluster(
        instance_ids=sorted(str(i) for i in ids),
        shared_tags=shared,
        distinct_domains=len(domain_union),
        trigger=trigger,
        fingerprint=_fingerprint(ids),
        domains=sorted(domain_union),
    )


def propose_mental_models(tier_dir, min_count=3, min_domains=2, now=None):
    """SWEEP detector: group learnings by fix_category/failure_type; emit a
    CandidateCluster for any group with >= min_count instances spanning
    >= min_domains distinct tags. Returns list[CandidateCluster]."""
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    by_key = {}  # (kind, value) -> set of learning ids
    for _fname, _i, l in _all_learnings(tier_dir):
        for kind in ("fix_category", "failure_type"):
            val = (l.get(kind) or "").strip()
            if val:
                by_key.setdefault((kind, val), set()).add(str(l.get("id")))
    clusters = []
    seen_fps = set()
    for (kind, val), ids in by_key.items():
        if len(ids) < min_count:
            continue
        cluster = _build_cluster(sorted(ids), tier_dir, trigger="sweep")
        if cluster.distinct_domains < min_domains:
            continue
        if cluster.fingerprint in seen_fps:
            continue
        seen_fps.add(cluster.fingerprint)
        clusters.append(cluster)
    return clusters


def detect_inline(layer3_proposals: list, tier_dir, min_domains=2, now=None):
    """INLINE detector: refine existing layer-3 proposals (diff-pattern /
    pattern type) whose instance ids span >= min_domains into CandidateClusters.
    Returns list[CandidateCluster]."""
    today = now or datetime.utcnow().strftime("%Y-%m-%d")
    clusters = []
    seen_fps = set()
    for prop in layer3_proposals or []:
        if prop.get("type") not in ("diff-pattern", "pattern"):
            continue
        ids = prop.get("ids") or []
        if len(ids) < 3:
            continue
        cluster = _build_cluster(ids, tier_dir, trigger="inline")
        if cluster.distinct_domains < min_domains:
            continue
        if cluster.fingerprint in seen_fps:
            continue
        seen_fps.add(cluster.fingerprint)
        clusters.append(cluster)
    return clusters
