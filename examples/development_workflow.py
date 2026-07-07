"""leaFS -- development workflow integration example.

Demonstrates how a human development loop (or a dev-experience script wired
into git hooks / CI) uses leaFS to capture lessons from bug fixes and to
surface them again before the same bug is reintroduced:

    1. CAPTURE a lesson right after a non-trivial bugfix (what went wrong,
       why, and the rule that prevents it).
    2. SEARCH the knowledge base when starting related work.
    3. APPLY the lesson on the next occurrence and record the outcome so
       confidence and time-saved metrics stay honest.
    4. REVIEW the whole knowledge base (stale / duplicate / pattern
       detection) and EXPORT metrics for a dashboard.

Run it:

    python3 examples/development_workflow.py

The example uses a throwaway store and log under a tempfile.mkdtemp() dir
so running it never pollutes your working tree with ./leafs-data.
"""

from __future__ import annotations

import os
import sys
import tempfile

# Make the repo root importable when running this file directly
# (`python3 examples/development_workflow.py`) without `pip install -e .`.
# If leaFS is pip-installed, this line is harmless.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from leafs import leaFS


def main() -> int:
    workdir = tempfile.mkdtemp(prefix="leafs-dev-")
    store_path = os.path.join(workdir, "store")
    log_path = os.path.join(workdir, "logs")
    fs = leaFS(store_path, log_path)

    print("=" * 60)
    print("leaFS development workflow example")
    print(f"(ephemeral store: {workdir})")
    print("=" * 60)

    # ------------------------------------------------------------------ #
    # 1. CAPTURE -- you just fixed a bug that cost you an hour. Write the
    #    lesson immediately so the next occurrence is a 2-minute fix.
    # ------------------------------------------------------------------ #
    fs.learn(
        "Never source a dotenv .env in bash",
        ".env values may contain shell-UNSAFE characters (regexes with '(' "
        "or '|'). Use a safe line-by-line loader (split on first '='), "
        "never `set -a && source .env` -- it exits 2 on a bad value.",
        lesson_type="KNOWLEDGE",
        confidence="HIGH",
        tags=["infra", "config", "bash", "ansible"],
    )
    fs.learn(
        "Commit VPS hotfixes back to the repo",
        "ansible-pull's git module defaults to force=no; any uncommitted "
        "file on the VPS blocks ALL config sync. Hotfixes must be pushed "
        "back, not just left on disk.",
        lesson_type="HARNESS",
        confidence="HIGH",
        tags=["infra", "ansible", "gitops"],
    )
    print("\n[capture] recorded 2 bugfix lessons")

    # ------------------------------------------------------------------ #
    # 2. SEARCH -- you're about to touch a deployment script. Check the
    #    knowledge base for anything related first.
    # ------------------------------------------------------------------ #
    print("\n[search] query='ansible'")
    for lesson in fs.search("ansible"):
        print(f"  - {lesson.title}")

    # ------------------------------------------------------------------ #
    # 3. APPLY -- the same .env bug bit you AGAIN, but this time you
    #    remembered the rule. Record that the lesson applied successfully
    #    and how much time it saved vs. the original incident.
    # ------------------------------------------------------------------ #
    fs.apply(
        "Never source a dotenv .env in bash",
        success=True,
        time_saved=55,
        context="nightly cloudcli update timer revived",
    )
    fs.apply(
        "Commit VPS hotfixes back to the repo",
        success=True,
        time_saved=40,
        context="Caddyfile hotfix pushed back before next pull",
    )
    print("\n[apply] recorded 2 successful applications")

    # ------------------------------------------------------------------ #
    # 4. REVIEW -- periodically run the knowledge-maintenance analyzer.
    #    It finds stale lessons (not applied recently), near-duplicates,
    #    and recurring imperative patterns, then writes a markdown report.
    # ------------------------------------------------------------------ #
    report_path = os.path.join(workdir, "review.md")
    fs.review(report_path)
    print(f"\n[review] report written -> {report_path}")

    # ------------------------------------------------------------------ #
    # 5. EXPORT METRICS -- JSON snapshot for a dashboard / retro slide.
    # ------------------------------------------------------------------ #
    metrics_path = os.path.join(workdir, "metrics.json")
    fs.export_metrics("json", metrics_path)

    metrics = fs.get_metrics()
    print("\n[metrics]")
    for key in (
        "total_lessons",
        "active_lessons",
        "total_applications",
        "total_time_saved_minutes",
        "average_success_rate",
    ):
        print(f"  {key}: {metrics[key]}")
    print(f"\n[export] json metrics written -> {metrics_path}")

    print("\nDone. Exit 0.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
