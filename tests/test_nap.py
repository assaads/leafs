import shutil, tempfile, unittest
from leafs.journal import MemoryJournal, SUMMARY_CHARS
from leafs.nap import nap_prompt, apply_nap


class TestNap(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="nap-")
        self.j = MemoryJournal(self.d)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_nap_prompt_mentions_range_budget_and_command(self):
        p = nap_prompt(0, 2, remaining=3)
        self.assertIn("0-1", p)
        self.assertIn(str(SUMMARY_CHARS), p)
        self.assertIn("leafs nap", p)
        self.assertIn("3", p)

    def test_apply_nap_builds_and_clears_buildable(self):
        for i in range(4):
            self.j.append(f"m{i}")
        self.assertIn((0, 2), self.j.buildable())
        ok = apply_nap(self.j, 0, 2, "merged summary of m0+m1")
        self.assertTrue(ok)
        self.assertNotIn((0, 2), self.j.buildable())
        self.assertEqual(self.j.get_summary(0, 2), "merged summary of m0+m1")

    def test_apply_nap_rejects_parent_with_unbuilt_children(self):
        # P3: apply_nap on a size-4 block whose size-2 children are not yet
        # built must return False -- otherwise build_summary would feed the
        # compressor EMPTY child summaries and create a parent without children
        # (breaks the dense-prefix invariant).
        for i in range(4):
            self.j.append(f"m{i}")
        # No size-2 summaries built yet -> (0,4)'s children (0,2)/(2,4) absent.
        self.assertFalse(apply_nap(self.j, 0, 4, "x"))
        # build the two size-2 children, then the parent becomes acceptable
        self.j.build_summary(0, 2, compressor=lambda l, h, r: "AB")
        self.j.build_summary(2, 4, compressor=lambda l, h, r: "CD")
        self.assertTrue(apply_nap(self.j, 0, 4, "merged ABCD"))
        self.assertEqual(self.j.get_summary(0, 4), "merged ABCD")


if __name__ == "__main__":
    unittest.main()
