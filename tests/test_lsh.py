"""Tests for MinHash + LSH candidate generation (deferred-work #4)."""

import unittest

from leafs.lsh import minhash_signature, candidate_pairs, _shingles


class TestShingles(unittest.TestCase):
    def test_char_shingles_k3(self) -> None:
        # Character (not word) shingles: "abcde" -> {"abc", "bcd", "cde"}.
        self.assertEqual(_shingles("abcde", k=3), {"abc", "bcd", "cde"})

    def test_short_text_returns_single_shingle(self) -> None:
        # Text shorter than k collapses to the whole lowercased string.
        self.assertEqual(_shingles("ab", k=3), {"ab"})

    def test_empty_text(self) -> None:
        self.assertEqual(_shingles("", k=3), {""})

    def test_lowercased(self) -> None:
        self.assertEqual(_shingles("THE"), _shingles("the"))


class TestMinHashSignature(unittest.TestCase):
    def test_identical_text_identical_signature(self) -> None:
        self.assertEqual(
            minhash_signature("same content here"),
            minhash_signature("same content here"),
        )

    def test_similar_text_higher_jaccard_than_disjoint(self) -> None:
        sig_a = minhash_signature("alpha beta gamma delta epsilon")
        sig_b = minhash_signature("alpha beta gamma delta zeta")
        sig_c = minhash_signature("completely different words here now")
        # estimated Jaccard = fraction of equal signature positions
        j_ab = sum(x == y for x, y in zip(sig_a, sig_b)) / len(sig_a)
        j_ac = sum(x == y for x, y in zip(sig_a, sig_c)) / len(sig_a)
        self.assertGreater(j_ab, j_ac)

    def test_signature_length(self) -> None:
        self.assertEqual(len(minhash_signature("x y z", num_perm=64)), 64)


class TestCandidatePairs(unittest.TestCase):
    def test_duplicates_collide_as_candidates(self) -> None:
        sigs = [
            minhash_signature("the quick brown fox jumps"),
            minhash_signature("the quick brown fox jumps"),  # exact dup
            minhash_signature("totally unrelated content here"),
        ]
        cands = candidate_pairs(sigs, bands=32)
        self.assertIn((0, 1), cands)
        self.assertNotIn((0, 2), cands)
        self.assertNotIn((1, 2), cands)

    def test_empty_input(self) -> None:
        self.assertEqual(candidate_pairs([], bands=32), set())

    def test_uneven_num_perm_uses_all_components(self) -> None:
        # num_perm=10, bands=6 -> 10 is not divisible by 6. The old code used
        # rows = 10//6 = 1 and covered only indices 0-5, SILENTLY dropping
        # indices 6-9. Two sigs that differ in [0:8] but match in [8:10] must
        # collide (band 5 = [8:10] matches) -- the old code missed this because
        # it never banded the trailing components. #10.
        sig_a = (1, 2, 3, 4, 5, 6, 7, 8, 9, 9)
        sig_b = (8, 7, 6, 5, 4, 3, 2, 1, 9, 9)  # differ in [0:8], match in [8:10]
        cands = candidate_pairs([sig_a, sig_b], bands=6)
        self.assertIn((0, 1), cands)


if __name__ == "__main__":
    unittest.main()
