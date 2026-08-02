"""Hermetic tests for the pending.yaml invariant + safe-append helpers.

Guards Bug A (duplicate ``learnings:`` headers) and the safe-append path.
Does NOT touch the live ``~/.claude/learnings/pending.yaml`` — uses tmp
fixtures so the test is deterministic and isolated.
"""

import textwrap

from scripts.lib.safe_pending import (
    check_pending_invariant,
    count_rule_items,
    count_top_headers,
    safe_append_pending,
)

CLEAN = textwrap.dedent(
    """\
    learnings:
      - rule: one
        tags: [infra]
      - rule: two
        tags: [backend]
    """
)

# Mimic the real corruption: 5 duplicate top-level headers, 4 items total
# as text but safe_load keeps only the last block (1 item).
CORRUPTED = textwrap.dedent(
    """\
    learnings:
      - rule: a
    learnings:
      - rule: b
    learnings:
      - rule: c
    learnings:
      - rule: d
    """
)


def test_clean_file_passes_invariant(tmp_path):
    p = tmp_path / "pending.yaml"
    p.write_text(CLEAN)
    ok, msg = check_pending_invariant(p)
    assert ok, msg
    assert "2 items" in msg


def test_corrupted_file_fails_invariant(tmp_path):
    p = tmp_path / "pending.yaml"
    p.write_text(CORRUPTED)
    ok, msg = check_pending_invariant(p)
    assert not ok
    assert "got 4" in msg  # 4 duplicate headers


def test_invariant_catches_parser_text_mismatch(tmp_path):
    # A file safe_load reads as 1 item but text shows 2 `- rule:` lines
    # (e.g. a 2nd header was renamed but items left dangling) — mismatch.
    p = tmp_path / "pending.yaml"
    p.write_text("learnings:\n  - rule: only\njunk:\n  - rule: orphan\n")
    ok, msg = check_pending_invariant(p)
    # 'junk:' is a 2nd top-level key — header count still 1 for `learnings`,
    # but the orphan - rule under junk inflates the text count vs parse count.
    assert not ok


def test_empty_pending_passes_invariant(tmp_path):
    """Post-consolidation pending.yaml is empty: yaml.safe_dump([]) ->
    `learnings: []` (flow-style). The invariant must accept this healthy state."""
    p = tmp_path / "pending.yaml"
    p.write_text("learnings: []\n")
    ok, msg = check_pending_invariant(p)
    assert ok, msg
    assert "0 items" in msg


def test_safe_append_never_emits_second_header(tmp_path):
    p = tmp_path / "pending.yaml"
    p.write_text(CLEAN)
    n = safe_append_pending(p, {"rule": "three", "tags": ["config"]})
    assert n == 3
    text = p.read_text()
    assert count_top_headers(text) == 1
    ok, _ = check_pending_invariant(p)
    assert ok


def test_safe_append_creates_file_if_missing(tmp_path):
    p = tmp_path / "pending.yaml"
    n = safe_append_pending(p, {"rule": "first", "tags": ["infra"]})
    assert n == 1
    ok, msg = check_pending_invariant(p)
    assert ok, msg


def test_count_rule_items_tolerates_both_indents():
    zero_indent = "learnings:\n- rule: a\n- rule: b\n"  # safe_dump style
    two_indent = "learnings:\n  - rule: a\n  - rule: b\n"  # hand style
    assert count_rule_items(zero_indent) == 2
    assert count_rule_items(two_indent) == 2


def test_indented_block_scalar_body_not_counted_as_header():
    """A ``learnings:`` line inside a properly-indented ``why: |`` block scalar
    body is NOT a top-level header (CR-D6 investigation). Block-scalar bodies
    are indented under the YAML spec, so they never reach column 0 and are
    already excluded by the column-0 ``startswith`` check.
    """
    block_scalar = textwrap.dedent(
        """\
        learnings:
          - rule: x
            tags: [infra]
            why: |
              learnings: this line is indented block-scalar content, not a header
        """
    )
    assert count_top_headers(block_scalar) == 1


def test_invariant_passes_indented_block_scalar_file(tmp_path):
    """End-to-end: a valid file with an indented block-scalar body passes."""
    block_scalar = textwrap.dedent(
        """\
        learnings:
          - rule: x
            tags: [infra]
            why: |
              learnings: inside the indented block scalar
        """
    )
    p = tmp_path / "pending.yaml"
    p.write_text(block_scalar)
    ok, msg = check_pending_invariant(str(p))
    assert ok, f"indented block-scalar file should pass invariant, got: {msg}"
