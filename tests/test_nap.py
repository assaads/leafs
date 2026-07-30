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

    def test_apply_nap_rejects_empty_summary_does_not_brick(self):
        # B4: an empty/whitespace summary must be rejected (return False) so it
        # never writes a header-only record. Without the guard the block gets
        # "built" with the storage header as its summary text and can never be
        # rebuilt (level_count already counts it) -> permanently bricked.
        for i in range(2):
            self.j.append(f"m{i}")
        self.assertFalse(apply_nap(self.j, 0, 2, ""))
        self.assertFalse(apply_nap(self.j, 0, 2, "   "))
        # block is still pending/buildable (NOT bricked) and nothing was written
        self.assertIn((0, 2), self.j.buildable())
        self.assertIsNone(self.j.get_summary(0, 2))


class TestNapCLIAndQueue(unittest.TestCase):
    """B1 (CLI inclusive range) + B6 (nap_queue returns children-ready only)."""

    def setUp(self):
        import tempfile
        self.tmps = []
        self._stores = []

    def tearDown(self):
        import shutil
        for d in self.tmps:
            shutil.rmtree(d, ignore_errors=True)

    def _new_store(self):
        import tempfile
        store = tempfile.mkdtemp(prefix="nap-cli-store-")
        log = tempfile.mkdtemp(prefix="nap-cli-log-")
        self.tmps.extend([store, log])
        return store, log

    def test_cli_nap_parses_inclusive_range(self):
        # B1: the CLI nap command displays/prompts with INCLUSIVE ranges
        # ("leafs nap 0-1"). The dispatch must convert inclusive->half-open,
        # so "0-1" maps to block (0, 2). With the half-open bug it called
        # nap(0,1) -> size<2 -> rejected, breaking the whole nap workflow.
        import contextlib
        import io
        from leafs.cli import main
        from leafs.integration import leaFS

        store, log = self._new_store()
        fs = leaFS(store, log)
        fs.learn("a lesson", "body")
        fs.learn("b lesson", "body")
        fs.temporal_context()  # seed the on-disk journal with 2 records

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = main(["nap", "0-1", "merged AB summary", "--store", store, "--log", log])
        self.assertEqual(rc, 0)
        self.assertIn("ok", out.getvalue())
        # the (0, 2) block is now built on disk (read via a fresh journal view)
        from leafs.journal import MemoryJournal
        j2 = MemoryJournal(store + "/journal")
        self.assertEqual(j2.get_summary(0, 2), "merged AB summary")

    def test_nap_queue_returns_only_children_ready_blocks(self):
        # B6: nap_queue must return pending() (children-ready, smallest-first),
        # not buildable() (which includes size-4/8 roll-ups whose children are
        # not built). apply_nap rejects blocks whose children aren't built, so
        # buildable() would direct the agent at blocks nap cannot compress.
        from leafs.integration import leaFS
        from leafs.nap import apply_nap

        store, log = self._new_store()
        fs = leaFS(store, log)
        for i in range(8):
            fs.learn(f"lesson {i}", "body")
        fs.temporal_context()  # seed 8 records

        queue = fs.nap_queue(limit=8)
        sizes = {hi - lo for lo, hi in queue}
        # only size-2 leaf blocks (children are raw memories that always exist)
        self.assertTrue(sizes <= {2}, f"expected only size-2 blocks, got {sizes}")
        # every returned block is children-ready -> apply_nap succeeds on each
        for lo, hi in queue:
            self.assertTrue(
                apply_nap(fs.journal, lo, hi, f"summary {lo}"),
                f"block ({lo},{hi}) was queued but apply_nap rejected it",
            )


if __name__ == "__main__":
    unittest.main()
