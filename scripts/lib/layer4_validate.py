"""LeaFS layer-4 validation: soft-gate held-out classification.

Induces a tentative schema from k-1 of a cluster's instances (via the
configured executor), then tests whether that schema classifies the held-out
kth instance as a member. Emits a verdict:
  validated  — held-out classified as a member
  provisional — too few instances (<4) OR executor unavailable/raised
  weak       — held-out NOT classified as a member

ALWAYS returns the candidate forward (soft gate). The verdict tags it; it is
never dropped. Rationale: LLM self-critique has a ~95% false-negative rate
(Stechly/PRISM 2024) — silently dropping on its say-so is dangerous. The
real oracle is reinforced-over-time (recorded elsewhere).
"""

from dataclasses import dataclass


@dataclass
class ValidationResult:
    cluster: object              # the CandidateCluster, carried forward
    verdict: str                 # "validated" | "provisional" | "weak"
    held_out_id: str = ""
    detail: str = ""


def validate_cluster(cluster, executor_fn, texts: dict, min_for_held_out: int = 4):
    """Run held-out classification on a cluster.

    Args:
        cluster: a CandidateCluster.
        executor_fn: callable(train_ids: list, candidate_id: str, texts: dict) -> bool.
            Returns True if the schema induced from train_ids classifies
            candidate_id as a member. (Injected — never a real LLM in tests.)
        texts: {learning_id: {rule, why, ...}} for the cluster's instances.
        min_for_held_out: need >= this many instances to attempt held-out.

    Returns ValidationResult. Never raises.
    """
    ids = list(cluster.instance_ids)
    if len(ids) < min_for_held_out:
        return ValidationResult(cluster=cluster, verdict="provisional",
                                detail=f"only {len(ids)} instances (<{min_for_held_out})")
    held_out = ids[-1]
    train_ids = ids[:-1]
    try:
        is_member = bool(executor_fn(train_ids, held_out, texts))
    except Exception as e:
        return ValidationResult(cluster=cluster, verdict="provisional",
                                held_out_id=held_out, detail=f"executor raised: {e}")
    verdict = "validated" if is_member else "weak"
    return ValidationResult(cluster=cluster, verdict=verdict,
                            held_out_id=held_out)
