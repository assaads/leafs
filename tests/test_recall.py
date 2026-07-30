import shutil, tempfile, unittest
from datetime import date, timedelta
from leafs.journal import MemoryJournal
from leafs.recall import recall


class TestRecall(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="recall-")
        self.j = MemoryJournal(self.d)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_returns_matching_ranked_and_capped(self):
        # Two auth hits with DIFFERENT scores: the first is recent + tagged
        # auth+backend, the second is old + auth-only. recency (+0.5) breaks
        # the tie so the ranking is well-defined and assertable (A3).
        today = date.today().isoformat()
        old = (date.today() - timedelta(days=400)).isoformat()
        self.j.append("auth token expiry bug", tags=["auth", "backend"], ts=today)
        self.j.append("docker build cache", tags=["docker", "infra"])
        self.j.append("auth refresh flow", tags=["auth"], ts=old)
        hits = recall(self.j, query="auth", active_domains=["auth"], cap=10)
        texts = [h["text"] for h in hits]
        self.assertEqual(len(hits), 2)                 # only the two auth memories
        self.assertIn("auth token expiry bug", texts)
        # A3: ranked -- the higher-scoring hit (recent + auth match) comes first.
        self.assertEqual(hits[0]["text"], "auth token expiry bug")
        self.assertEqual(hits[1]["text"], "auth refresh flow")
        # cap respected
        self.assertLessEqual(len(recall(self.j, query="", cap=1)), 1)
        # empty query returns all (ranked)
        self.assertEqual(len(recall(self.j, query="")), 3)

    def test_negative_cap_returns_empty(self):
        # E8: a negative cap must not become end-relative slicing (hits[:-1]
        # returned all-but-one). Clamp to >= 0.
        self.j.append("a", tags=["x"])
        self.j.append("b", tags=["x"])
        self.assertEqual(recall(self.j, "", cap=-1), [])
        self.assertEqual(recall(self.j, "", cap=0), [])


if __name__ == "__main__":
    unittest.main()
