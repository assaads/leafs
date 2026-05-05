"""Tests for hooks.json registration — TDD RED phase."""
import json
import os
import sys
import unittest

HOOKS_PATH = os.path.join(os.path.dirname(__file__), "..", "hooks", "hooks.json")


class TestHooksRegistration(unittest.TestCase):
    def test_hooks_json_exists(self):
        self.assertTrue(os.path.exists(HOOKS_PATH), "hooks/hooks.json must exist")

    def test_valid_json(self):
        with open(HOOKS_PATH) as f:
            data = json.load(f)
        self.assertIn("hooks", data)

    def test_user_prompt_submit_capture(self):
        with open(HOOKS_PATH) as f:
            data = json.load(f)
        hooks = data["hooks"]
        self.assertIn("UserPromptSubmit", hooks)
        commands = [h["hooks"][0]["command"] for entry in hooks["UserPromptSubmit"] for h in [entry]]
        self.assertTrue(any("capture.py" in c for c in commands))

    def test_session_start_retrieve(self):
        with open(HOOKS_PATH) as f:
            data = json.load(f)
        hooks = data["hooks"]
        self.assertIn("SessionStart", hooks)
        commands = [h["hooks"][0]["command"] for entry in hooks["SessionStart"] for h in [entry]]
        self.assertTrue(any("retrieve.py" in c for c in commands))

    def test_post_tool_use_consolidate(self):
        with open(HOOKS_PATH) as f:
            data = json.load(f)
        hooks = data["hooks"]
        self.assertIn("PostToolUse", hooks)
        all_commands = []
        for entry in hooks["PostToolUse"]:
            for h in entry.get("hooks", []):
                all_commands.append(h["command"])
        self.assertTrue(any("consolidate.py" in c for c in all_commands))

    def test_post_tool_use_propagate(self):
        with open(HOOKS_PATH) as f:
            data = json.load(f)
        hooks = data["hooks"]
        all_commands = []
        for entry in hooks.get("PostToolUse", []):
            for h in entry.get("hooks", []):
                all_commands.append(h["command"])
        self.assertTrue(any("propagate.py" in c for c in all_commands))

    def test_post_tool_use_bug_capture(self):
        with open(HOOKS_PATH) as f:
            data = json.load(f)
        hooks = data["hooks"]
        all_commands = []
        for entry in hooks.get("PostToolUse", []):
            for h in entry.get("hooks", []):
                all_commands.append(h["command"])
        self.assertTrue(any("bug_capture.py" in c for c in all_commands))

    def test_post_tool_use_review_capture(self):
        with open(HOOKS_PATH) as f:
            data = json.load(f)
        hooks = data["hooks"]
        all_commands = []
        for entry in hooks.get("PostToolUse", []):
            for h in entry.get("hooks", []):
                all_commands.append(h["command"])
        self.assertTrue(any("review_capture.py" in c for c in all_commands))

    def test_uses_plugin_root_variable(self):
        """All hook commands use CLAUDE_PLUGIN_ROOT."""
        with open(HOOKS_PATH) as f:
            data = json.load(f)
        for event, entries in data["hooks"].items():
            for entry in entries:
                for hook in entry.get("hooks", []):
                    self.assertIn("CLAUDE_PLUGIN_ROOT", hook["command"],
                                  f"Hook in {event} must use CLAUDE_PLUGIN_ROOT")


if __name__ == "__main__":
    unittest.main()
