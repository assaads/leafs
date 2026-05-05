#!/usr/bin/env python3
"""
LeaFS — Propagation Hook: after an Edit, scan for similar patterns elsewhere.

Receives PostToolUse JSON on stdin. If tool_name is "Edit", extracts
old_string/new_string, greps the project for other occurrences, and
suggests applying the same change.

Respects on/off toggle from leafs-config.yaml. Never crashes.
"""

import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lib.storage import load_config, ensure_dir

# ---------------------------------------------------------------------------
# Throttle
# ---------------------------------------------------------------------------

THROTTLE_FILE = os.path.join(
    os.path.expanduser("~"), ".claude", "learnings", ".last_propagate"
)


def _check_throttle(seconds):
    try:
        if os.path.exists(THROTTLE_FILE):
            with open(THROTTLE_FILE, "r") as f:
                last = float(f.read().strip())
            if time.time() - last < seconds:
                return False
    except (OSError, ValueError):
        pass
    return True


def _stamp_throttle():
    try:
        ensure_dir(os.path.dirname(THROTTLE_FILE))
        with open(THROTTLE_FILE, "w") as f:
            f.write(str(time.time()))
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Project root detection
# ---------------------------------------------------------------------------

def _find_project_root():
    """Walk up from CWD to find a git repo root."""
    path = os.getcwd()
    for _ in range(10):
        if os.path.isdir(os.path.join(path, ".git")):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return os.getcwd()


# ---------------------------------------------------------------------------
# Scanning
# ---------------------------------------------------------------------------

def _scan_for_pattern(old_string, file_ext, edited_file, project_root, config):
    """Grep for old_string across the project. Returns list of matching file paths."""
    exclude_dirs = config.get("exclude_dirs", [])
    max_results = config.get("max_suggestions", 10)
    timeout = config.get("scan_timeout_seconds", 5)

    if not old_string or len(old_string) < config.get("min_old_string_length", 5):
        return []

    # Build grep command
    cmd = ["grep", "-r", "-l", "--include=*" + file_ext]

    for d in exclude_dirs:
        cmd.extend(["--exclude-dir=" + d])

    cmd.append("--")
    cmd.append(old_string)
    cmd.append(project_root)

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (subprocess.TimeoutExpired, OSError):
        return []

    if result.returncode != 0:
        return []

    # Parse results, exclude the file that was just edited
    matches = []
    edited_basename = os.path.basename(edited_file) if edited_file else ""

    for line in result.stdout.strip().split("\n"):
        if not line:
            continue
        # grep -l output is just file paths
        filepath = line.strip()
        if edited_file and os.path.abspath(filepath) == os.path.abspath(edited_file):
            continue
        if edited_basename and os.path.basename(filepath) == edited_basename:
            # Also skip if same filename (different dir) — likely related
            pass
        matches.append(filepath)
        if len(matches) >= max_results:
            break

    return matches


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            return

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return

        # Only process Edit tool
        tool_name = data.get("tool_name", "")
        if tool_name != "Edit":
            return

        tool_input = data.get("tool_input", {})
        old_string = tool_input.get("old_string", "")
        new_string = tool_input.get("new_string", "")
        file_path = tool_input.get("file_path", "")

        if not old_string or not new_string:
            return

        # Load config
        config = load_config()

        if not config.get("propagation_enabled", True):
            return

        # Throttle check
        throttle_secs = config.get("throttle_seconds", 30)
        if not _check_throttle(throttle_secs):
            return

        # Skip if change is too small
        min_len = config.get("min_old_string_length", 5)
        if len(old_string) < min_len:
            return

        # Skip excluded paths
        exclude_dirs = config.get("exclude_dirs", [])
        file_path_lower = file_path.lower()
        for d in exclude_dirs:
            if d.lower() in file_path_lower.split(os.sep):
                return

        # Determine file extension
        _, ext = os.path.splitext(file_path)
        if not ext:
            return

        # Find project root
        project_root = _find_project_root()

        # Scan for similar patterns
        matches = _scan_for_pattern(old_string, ext, file_path, project_root, config)

        if not matches:
            return

        # Stamp throttle
        _stamp_throttle()

        # Format suggestion
        match_list = "\n".join(
            "  - " + os.path.relpath(m, project_root) for m in matches[:10]
        )

        old_preview = old_string[:80] + ("..." if len(old_string) > 80 else "")
        new_preview = new_string[:80] + ("..." if len(new_string) > 80 else "")

        suggestion = (
            f"LEAFS PROPAGATION: Similar pattern found in {len(matches)} file(s). "
            f"Consider applying the same change:\n{match_list}\n\n"
            f'Changed: "{old_preview}" → "{new_preview}"'
        )

        response = {
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": suggestion,
            }
        }
        print(json.dumps(response))

    except Exception:
        pass


if __name__ == "__main__":
    main()
