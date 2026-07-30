"""Tests for the retrieval-mode config + the SessionStart hybrid branch.

Strict TDD: written FIRST, drives the config-default change and the
``retrieve.py`` mode dispatch. Asserts on ``CONFIG_DEFAULTS`` directly so it
is deterministic (no dependency on the user's home config file), mirroring how
``tests/test_config.py`` imports ``scripts.lib.config``.
"""

import os
import tempfile
import unittest

from scripts.lib.config import CONFIG_DEFAULTS, validate_config


class TestRetrievalConfigDefaults(unittest.TestCase):
    def test_hybrid_is_default_mode(self):
        self.assertEqual(CONFIG_DEFAULTS["retrieval_mode"], "hybrid")
        self.assertEqual(CONFIG_DEFAULTS["retrieval_max_lines"], 96)

    def test_validate_config_accepts_default_hybrid(self):
        # CONFIG_DEFAULTS now carries mode="hybrid"; validation must accept it.
        self.assertEqual(validate_config(CONFIG_DEFAULTS.copy()), [])

    def test_validate_config_accepts_temporal_mode(self):
        cfg = CONFIG_DEFAULTS.copy()
        cfg["retrieval_mode"] = "temporal"
        self.assertEqual(validate_config(cfg), [])

    def test_validate_config_still_rejects_unknown_mode(self):
        cfg = CONFIG_DEFAULTS.copy()
        cfg["retrieval_mode"] = "nonsense"
        self.assertTrue(validate_config(cfg))


class TestRetrieveHybridBranch(unittest.TestCase):
    """The extracted temporal-context helper used by retrieve.main().

    Hermetic: points LEAFS_STORE_PATH at a seeded tempdir so the helper's
    ``leaFS()`` reads the fixtures, never the user's real store.
    """

    def test_temporal_context_helper_returns_bounded_context(self):
        from scripts.lib.config import load_config
        from scripts.retrieve import _temporal_context

        with tempfile.TemporaryDirectory(prefix="leafs-retr-") as d:
            # Isolate BOTH paths so leaFS() (no-arg, env-driven) never writes
            # to ./leafs-data or ./leafs-logs in CWD.
            os.environ["LEAFS_STORE_PATH"] = d
            os.environ["LEAFS_LOG_PATH"] = d
            try:
                from leafs.integration import leaFS

                fs = leaFS(d, d)
                fs.learn("alpha rule", "body", tags=["backend"])
                fs.learn("beta rule", "body", tags=["backend"])
                ctx = _temporal_context(load_config(), ["backend"])
                self.assertIsInstance(ctx, str)
                self.assertLessEqual(len(ctx.splitlines()), 96)
                self.assertIn("alpha", ctx)
            finally:
                os.environ.pop("LEAFS_STORE_PATH", None)
                os.environ.pop("LEAFS_LOG_PATH", None)

    def test_temporal_context_helper_never_raises(self):
        from scripts.retrieve import _temporal_context

        # No store / broken config -> must return "" silently, never raise.
        with tempfile.TemporaryDirectory(prefix="leafs-retr-empty-") as d:
            os.environ["LEAFS_STORE_PATH"] = d
            os.environ["LEAFS_LOG_PATH"] = d
            try:
                ctx = _temporal_context({"retrieval_max_lines": 96}, None)
                self.assertEqual(ctx, "")
            finally:
                os.environ.pop("LEAFS_STORE_PATH", None)
                os.environ.pop("LEAFS_LOG_PATH", None)


if __name__ == "__main__":
    unittest.main()
