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


if __name__ == "__main__":
    unittest.main()
