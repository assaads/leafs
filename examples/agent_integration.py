"""leaFS -- AI agent integration example.

Demonstrates how an autonomous agent (LLM tool-caller, coding assistant,
CI bot) embeds leaFS to turn its own outcomes into a durable, searchable
knowledge base. The loop is:

    1. SEARCH relevant lessons before acting.
    2. ACT (the agent does its task -- here it just "attempts" a deploy).
    3. LEARN a lesson from the outcome of the action.
    4. RECORD an application (success/failure + time saved) of any lesson
       that was actually used, so the metrics reflect real-world value.

Run it:

    python3 examples/agent_integration.py

The example uses a throwaway store and log under a tempfile.mkdtemp() dir
so running it never pollutes your working tree with ./leafs-data.
"""

from __future__ import annotations

import os
import sys
import tempfile

# Make the repo root importable when running this file directly
# (`python3 examples/agent_integration.py`) without `pip install -e .`.
# If leaFS is pip-installed, this line is harmless.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from leafs import leaFS


def main() -> int:
    # Use an ephemeral store + log so this script is side-effect-free.
    workdir = tempfile.mkdtemp(prefix="leafs-agent-")
    store_path = os.path.join(workdir, "store")
    log_path = os.path.join(workdir, "logs")

    # The facade is the single entry point: store + tracker + reviewer +
    # metrics are composed for you.
    fs = leaFS(store_path, log_path)

    print("=" * 60)
    print("leaFS agent integration example")
    print(f"(ephemeral store: {workdir})")
    print("=" * 60)

    # ------------------------------------------------------------------ #
    # 1. Seed the knowledge base with two lessons the agent "already has".
    #    learn(title, content, **metadata) -- the metadata kwargs are
    #    forwarded to LessonMetadata (lesson_type / confidence / tags ...).
    # ------------------------------------------------------------------ #
    fs.learn(
        "Always pin base images by digest",
        "Pin Docker base images with @sha256:... so a rebuild can never "
        "silently pull a newer, breaking layer.",
        lesson_type="KNOWLEDGE",
        confidence="HIGH",
        tags=["infra", "docker", "reproducibility"],
    )
    fs.learn(
        "Run db migrations before rolling the app",
        "Apply database migrations BEFORE starting the new app revision; "
        "the app expects the new schema at boot.",
        lesson_type="HARNESS",
        confidence="HIGH",
        tags=["infra", "database", "deploy"],
    )

    # ------------------------------------------------------------------ #
    # 2. SEARCH before acting -- the agent has a deploy task. It queries
    #    the knowledge base for anything it should remember first.
    # ------------------------------------------------------------------ #
    print("\n[before deploy] searching: 'migrations'")
    hits = fs.search("migrations")
    for lesson in hits:
        print(f"  - {lesson.title}")

    # ------------------------------------------------------------------ #
    # 3. APPLY the lesson the agent actually used, then record the outcome.
    #    apply() returns False if the lesson is missing -- the agent treats
    #    that as "no guidance available" rather than an error.
    # ------------------------------------------------------------------ #
    used = fs.apply(
        "Run db migrations before rolling the app",
        success=True,
        time_saved=25,                       # minutes saved this time
        context="deploy service-a to staging",
    )
    print(f"\n[after deploy] applied lesson recorded: {used}")

    # The agent also tried to deploy WITHOUT pinning once and got burned.
    # It LEARNS a new lesson from that outcome.
    fs.learn(
        "Pin Caddy base image by digest",
        "Caddy:latest moved to a new distro and broke the entrypoint; pin "
        "by digest so the base layer is immutable across rebuilds.",
        lesson_type="KNOWLEDGE",
        confidence="HIGH",
        tags=["infra", "docker", "caddy"],
    )
    print("\n[learned] recorded new lesson: 'Pin Caddy base image by digest'")

    # ------------------------------------------------------------------ #
    # 4. METRICS -- the agent periodically reports how much value the
    #    knowledge base is producing (for dashboards / reward signals).
    # ------------------------------------------------------------------ #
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

    # Optional: export a Prometheus textfile for node_exporter's textfile
    # collector, so the agent's learning loop shows up in Grafana.
    prom_path = os.path.join(workdir, "leafs.prom")
    fs.export_metrics("prometheus", prom_path)
    print(f"\n[export] prometheus snapshot written -> {prom_path}")

    print("\nDone. Exit 0.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
