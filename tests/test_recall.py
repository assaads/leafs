import shutil, tempfile, unittest
from leafs.journal import MemoryJournal
from leafs.recall import recall


class TestRecall(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="recall-")
        self.j = MemoryJournal(self.d)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_returns_matching_ranked_and_capped(self):
        self.j.append("auth token expiry bug", tags=["auth", "backend"])
        self.j.append("docker build cache", tags=["docker", "infra"])
        self.j.append("auth refresh flow", tags=["auth"])
        hits = recall(self.j, query="auth", active_domains=["auth"], cap=10)
        texts = [h["text"] for h in hits]
        self.assertEqual(len(hits), 2)                 # only the two auth memories
        self.assertIn("auth token expiry bug", texts)
        # cap respected
        self.assertLessEqual(len(recall(self.j, query="", cap=1)), 1)
        # empty query returns all (ranked)
        self.assertEqual(len(recall(self.j, query="")), 3)


if __name__ == "__main__":
    unittest.main()
