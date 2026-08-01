"""Tests that bug_capture stamps fix_category via diff_categories."""

from scripts import bug_capture


def test_detect_bug_classifies_null_guard():
    # detect_bug returns the learning dict; it should now carry fix_category.
    # tool_result carries the bug signal keyword so detect_bug fires and
    # _extract_rule produces a rule.
    data = {
        "tool_name": "Edit",
        "tool_input": {
            "file_path": "x.py",
            "old_string": "return user.name",
            "new_string": "if user is None:\n    return None\nreturn user.name",
        },
        "tool_result": "adding a null check guard",
    }
    res = bug_capture.detect_bug(data)
    assert res is not None
    # res must carry a 'fix_category' key (None or a category string).
    assert "fix_category" in res
    assert res["fix_category"] == "null-guard"


def test_detect_bug_no_category_when_no_signal():
    # A bug-signal edit that does NOT match a category still returns the
    # learning with fix_category=None (not omitted, not raised).
    data = {
        "tool_name": "Edit",
        "tool_input": {
            "file_path": "x.py",
            "old_string": "a = 1",
            "new_string": "a = 2",
        },
        "tool_result": "fix this bug now",  # generic bug signal so detect_bug fires
    }
    res = bug_capture.detect_bug(data)
    # detect_bug may or may not fire depending on _extract_rule; if it fires,
    # fix_category must be a key (None or a string), never absent.
    if res is not None:
        assert "fix_category" in res


def test_detect_bug_race_category_via_signal():
    data = {
        "tool_name": "Edit",
        "tool_input": {
            "file_path": "x.py",
            "old_string": "self.counter += 1",
            "new_string": "with self._lock:\n    self.counter += 1",
        },
        "tool_result": "fixed a race condition",
    }
    res = bug_capture.detect_bug(data)
    assert res is not None
    assert res.get("fix_category") == "race-concurrency"
