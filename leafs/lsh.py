"""Near-duplicate candidate generation via MinHash + LSH (deferred-work #4).

Stdlib-only. Accelerates ``LessonReviewer.find_duplicates``: instead of running
the expensive ``difflib.SequenceMatcher.ratio()`` over all n*(n-1)/2 pairs, we
compute a MinHash signature per lesson, band it into LSH buckets, and surface
only pairs that collide in some bucket as candidates. The caller confirms each
candidate with the exact ratio, so confirmed results are byte-identical to the
all-pairs scan; LSH only prunes the search space.

Assumption [t4-probabilistic]: LSH can in theory miss a true duplicate whose
shingle-Jaccard similarity falls below the banding threshold. Default bands/rows
target Jaccard ~0.52 (well below the 0.7 default similarity), and the perf test
asserts zero loss on the fixed bimodal fixture.
"""

from __future__ import annotations

import hashlib
import random

__all__ = ["minhash_signature", "candidate_pairs"]

# Mersenne prime keeps (a*x + b) arithmetic in a comfortable int range.
_MERSENNE_PRIME = (1 << 31) - 1
_DEFAULT_NUM_PERM = 128
_DEFAULT_BANDS = 32
_LSH_SEED = 42


def _shingles(text: str, k: int = 3) -> set[str]:
    """Return the set of k-word shingles of ``text`` (lowercased).

    Text shorter than ``k`` words collapses to a single joined shingle so
    short lessons still get a stable, comparable signature. Empty text yields
    ``{""}``.
    """
    tokens = text.lower().split()
    if len(tokens) < k:
        return {" ".join(tokens)} if tokens else {""}
    return {" ".join(tokens[i : i + k]) for i in range(len(tokens) - k + 1)}


def _make_hash_functions(num_perm: int, seed: int) -> list:
    """Return ``num_perm`` universal hash functions h(s) = (a*x(s) + b) % p.

    Coefficients (a, b) come from a seeded PRNG so signatures are deterministic
    across runs. x(s) is a stable 64-bit digest of the string.
    """
    rng = random.Random(seed)
    funcs = []
    for _ in range(num_perm):
        a = rng.randint(1, _MERSENNE_PRIME - 1)
        b = rng.randint(0, _MERSENNE_PRIME - 1)

        def _h(s: str, a: int = a, b: int = b) -> int:
            digest = hashlib.sha256(s.encode("utf-8")).digest()[:8]
            x = int.from_bytes(digest, "big")
            return (a * x + b) % _MERSENNE_PRIME

        funcs.append(_h)
    return funcs


def minhash_signature(
    text: str, num_perm: int = _DEFAULT_NUM_PERM, seed: int = _LSH_SEED
) -> tuple[int, ...]:
    """Return the MinHash signature of ``text`` (length ``num_perm``).

    Each component is min over shingles of one hash function. Empty text yields
    a zero signature (all such docs collide and are confirmed by exact ratio,
    which defines them as 1.0-similar -- correct).
    """
    shingles = _shingles(text)
    if not shingles or shingles == {""}:
        return (0,) * num_perm
    funcs = _make_hash_functions(num_perm, seed)
    return tuple(min(f(s) for s in shingles) for f in funcs)


def candidate_pairs(
    signatures: list[tuple[int, ...]], bands: int = _DEFAULT_BANDS
) -> set[tuple[int, int]]:
    """Return the set of (i, j) candidate pairs (i < j) sharing an LSH bucket.

    Splits each signature into ``bands`` equal bands; two docs are candidates if
    they share the same band-slice in any band. Signatures shorter than
    ``bands`` fall back to a single band (the whole signature). Empty input →
    empty set.
    """
    if not signatures:
        return set()
    num_perm = len(signatures[0])
    rows = max(1, num_perm // bands)
    buckets: dict[tuple[int, int], list[int]] = {}
    for doc_idx, sig in enumerate(signatures):
        for b in range(bands):
            start = b * rows
            if start >= num_perm:
                break
            slice_ = sig[start : start + rows]
            key = (b, hash(slice_))
            buckets.setdefault(key, []).append(doc_idx)

    cands: set[tuple[int, int]] = set()
    for members in buckets.values():
        if len(members) < 2:
            continue
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                a, b = members[i], members[j]
                cands.add((a, b) if a < b else (b, a))
    return cands
