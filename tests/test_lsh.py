"""Tests for MinHash + LSH candidate generation (deferred-work #4)."""

import unittest

from leafs.lsh import minhash_signature, candidate_pairs, _shingles


class TestShingles(unittest.TestCase):
    def test_word_shingles_k3(self) -> None:
        self.assertEqual(
            _shingles("the quick brown fox", k=3),
            {"the quick brown", "quick brown fox"},
        )

    def test_short_text_returns_single_shingle(self) -> None:
        self.assertEqual(_shingles("a b", k=3), {"a b"})

    def test_lowercased(self) -> None:
        self.assertEqual(_shingles("The THE"), _shingles("the the"))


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


if __name__ == "__main__":
    unittest.main()
