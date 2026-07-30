"""Near-duplicate candidate generation via MinHash + LSH (deferred-work #4).

Stdlib-only. Accelerates ``LessonReviewer.find_duplicates``: instead of running
the expensive ``difflib.SequenceMatcher.ratio()`` over all n*(n-1)/2 pairs, we
compute a MinHash signature per lesson, band it into LSH buckets, and surface
only pairs that collide in some bucket as candidates. The caller confirms each
candidate with the exact ratio, so confirmed results are byte-identical to the
all-pairs scan; LSH only prunes the search space.

Assumption [t4-probabilistic]: LSH is still a probabilistic prefilter in
theory, but shingles are CHARACTER n-grams (k=5) so the Jaccard it bands on
tracks the char-level ``difflib`` ratio that ``find_duplicates`` confirms. This
closes the false-negative window that word shingles opened -- a single word
swap barely dents char overlap but gutted word-Jaccard (review findings #1/#5).
Default bands/rows target Jaccard ~0.52, comfortably below the 0.7 default
similarity.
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
# Character-shingle width. Characters (not words) so Jaccard tracks the
# char-level difflib ratio find_duplicates confirms (review findings #1/#5).
_SHINGLE_K = 5


def _shingles(text: str, k: int = _SHINGLE_K) -> set[str]:
    """Return the set of k-CHARACTER shingles of ``text`` (lowercased).

    Character shingles (not word shingles) so the Jaccard similarity the LSH
    bands on tracks the char-level ``difflib`` ratio that ``find_duplicates``
    confirms -- a word-substitution pair like "always check" vs "always verify"
    has high difflib ratio and high char-shingle overlap, so LSH surfaces it as
    a candidate (word shingles gave low overlap here and silently missed it).
    Text shorter than ``k`` chars collapses to the whole lowercased string;
    empty text yields ``{""}``.
    """
    s = text.lower()
    if len(s) < k:
        return {s} if s else {""}
    return {s[i : i + k] for i in range(len(s) - k + 1)}


def _make_coefficients(num_perm: int, seed: int) -> list[tuple[int, int]]:
    """Return ``num_perm`` (a, b) coefficient pairs from a seeded PRNG.

    Each pair defines h(s) = (a*x(s) + b) % p where x(s) is the shingle digest.
    """
    rng = random.Random(seed)
    return [
        (rng.randint(1, _MERSENNE_PRIME - 1), rng.randint(0, _MERSENNE_PRIME - 1))
        for _ in range(num_perm)
    ]


# Coefficients are deterministic (fixed seed) -- build once, reuse across every
# signature (review finding #7).
_COEFFICIENTS_CACHE: dict[tuple[int, int], list[tuple[int, int]]] = {}


def _get_coefficients(num_perm: int, seed: int) -> list[tuple[int, int]]:
    """Memoized ``_make_coefficients`` (deterministic -> safe to cache)."""
    key = (num_perm, seed)
    coeffs = _COEFFICIENTS_CACHE.get(key)
    if coeffs is None:
        coeffs = _make_coefficients(num_perm, seed)
        _COEFFICIENTS_CACHE[key] = coeffs
    return coeffs


def _shingle_int(s: str) -> int:
    """Stable 64-bit integer digest of a shingle (sha256, first 8 bytes)."""
    return int.from_bytes(hashlib.sha256(s.encode("utf-8")).digest()[:8], "big")


def minhash_signature(
    text: str, num_perm: int = _DEFAULT_NUM_PERM, seed: int = _LSH_SEED
) -> tuple[int, ...]:
    """Return the MinHash signature of ``text`` (length ``num_perm``).

    Each component is min over shingles of one hash function h(s) = (a*x+b) % p.
    The per-shingle digest x(s) is computed ONCE and reused across all
    ``num_perm`` functions -- char-shingling yields many shingles per doc, so
    recomputing sha256 per (function, shingle) was the hot path (review #7).
    Empty text yields a zero signature (all such docs collide and are confirmed
    by exact ratio, which defines them as 1.0-similar -- correct).
    """
    shingles = _shingles(text)
    if not shingles or shingles == {""}:
        return (0,) * num_perm
    coeffs = _get_coefficients(num_perm, seed)
    xs = [_shingle_int(s) for s in shingles]
    p = _MERSENNE_PRIME
    return tuple(min((a * x + b) % p for x in xs) for a, b in coeffs)


def candidate_pairs(
    signatures: list[tuple[int, ...]], bands: int = _DEFAULT_BANDS
) -> set[tuple[int, int]]:
    """Return the set of (i, j) candidate pairs (i < j) sharing an LSH bucket.

    Partitions each signature into ``bands`` contiguous, as-even-as-possible
    slices; two docs are candidates if they share the same slice in any band.
    Every component lands in exactly one band (no trailing drop when num_perm
    isn't divisible by bands; review #10). Empty input → empty set.
    """
    if not signatures:
        return set()
    num_perm = len(signatures[0])
    # Boundaries that partition [0, num_perm) into ``bands`` contiguous, as-
    # even-as-possible slices so EVERY component lands in exactly one band.
    # For the default 128/32 this is identical to fixed rows=4. (review #10)
    boundaries = [round(b * num_perm / bands) for b in range(bands + 1)]
    buckets: dict[tuple[int, int], list[int]] = {}
    for doc_idx, sig in enumerate(signatures):
        for b in range(bands):
            start, end = boundaries[b], boundaries[b + 1]
            if end <= start:
                continue  # degenerate (more bands than perms): empty band
            slice_ = sig[start:end]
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
