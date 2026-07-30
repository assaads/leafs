"""leaFS command-line interface.

Phase 8 of the standalone package. ``main`` is importable and testable
(``from leafs.cli import main``); ``scripts/leafs-cli.py`` is a thin shim
that calls it, and ``setup.py`` wires ``leafs-cli=leafs.cli:main`` as a
console_scripts entry point. Stdlib-only (argparse).

Design notes (see spec frontmatter ``assumptions``):
- ``main(argv=None) -> int`` takes an optional argv for testability and
  returns an exit code (0 success, non-zero on error); errors are printed
  to stderr.
- ``--store`` / ``--log`` are global flags accepted by every subcommand
  (declared on a shared parent parser so they may appear AFTER the
  subcommand, e.g. ``leafs-cli learn T C --store X --log Y``). When
  omitted they fall through to the facade's arg > env > config > default
  resolution.
- ``learn`` forwards ``--type`` / ``--confidence`` / ``--tags`` to the
  facade; the store coerces enum-name strings to enum members via
  ``LessonMetadata.from_dict``, so CLI callers use plain strings.
- ``apply`` exits 1 with a clear message when the lesson is missing
  (facade returns False); success exits 0.
- Unexpected exceptions at the CLI boundary are caught and reported as a
  non-zero exit with a helpful stderr message (never a traceback to the
  end user).
"""

from __future__ import annotations

import argparse
import sys
from typing import Optional, Sequence

from leafs.integration import leaFS
from leafs.utils import load_config

__all__ = ["main"]


def _build_parser(config: Optional[dict] = None) -> argparse.ArgumentParser:
    """Construct the argparse parser with all subcommands.

    ``--store`` / ``--log`` are declared on a shared parent parser so each
    subcommand accepts them (the flags follow the subcommand on the CLI).
    When ``config`` is supplied, the ``learn`` subcommand's ``--type`` /
    ``--confidence`` defaults come from ``config['cli']`` (the
    README-documented keys); absent keys fall back to the prior hardcoded
    defaults (KNOWLEDGE / MEDIUM) so behavior is preserved.
    """
    cli_cfg = (config or {}).get("cli", {}) if config else {}
    default_type = cli_cfg.get("default_lesson_type", "KNOWLEDGE")
    default_confidence = cli_cfg.get("default_confidence", "MEDIUM")

    parser = argparse.ArgumentParser(
        prog="leafs-cli",
        description="leaFS -- learn, apply, search, review, and measure lessons.",
    )
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--store", default=None, help="store directory path")
    common.add_argument("--log", default=None, help="log directory path")

    sub = parser.add_subparsers(dest="command", required=True)

    # learn -------------------------------------------------------------
    p_learn = sub.add_parser(
        "learn", parents=[common], help="create and persist a lesson"
    )
    p_learn.add_argument("title", help="lesson title (single line)")
    p_learn.add_argument("content", help="lesson content (free-form markdown)")
    p_learn.add_argument(
        "--type",
        dest="lesson_type",
        default=default_type,
        help=(
            "lesson type: HARNESS, WEIGHT, or KNOWLEDGE "
            f"(default {default_type})"
        ),
    )
    p_learn.add_argument(
        "--confidence",
        default=default_confidence,
        help=(
            "confidence: HIGH, MEDIUM, or LOW "
            f"(default {default_confidence})"
        ),
    )
    p_learn.add_argument(
        "--tags", nargs="+", default=[], help="tags for the lesson"
    )

    # apply -------------------------------------------------------------
    p_apply = sub.add_parser(
        "apply", parents=[common], help="record an application of a lesson"
    )
    p_apply.add_argument("title", help="lesson title to apply")
    p_apply.add_argument(
        "--failed",
        action="store_true",
        help="record the application as unsuccessful (default: success)",
    )
    p_apply.add_argument(
        "--time-saved", type=int, default=0, help="minutes saved (default 0)"
    )
    p_apply.add_argument(
        "--context", default="", help="free-form application context"
    )

    # search ------------------------------------------------------------
    p_search = sub.add_parser(
        "search", parents=[common], help="search lessons by query"
    )
    p_search.add_argument("query", help="search query")

    # recall ------------------------------------------------------------
    p_recall = sub.add_parser(
        "recall", parents=[common], help="on-demand search over the temporal journal"
    )
    p_recall.add_argument("query", help="search terms (text/tags)")
    p_recall.add_argument("--cap", type=int, default=96, help="max results")

    # zoom --------------------------------------------------------------
    p_zoom = sub.add_parser(
        "zoom", parents=[common], help="expand a block into its two halves"
    )
    p_zoom.add_argument("range", help="block range lo-hi, e.g. 0-3 (inclusive)")

    # nap ---------------------------------------------------------------
    p_nap = sub.add_parser(
        "nap", parents=[common], help="write a compressed summary for a block"
    )
    p_nap.add_argument("range", help="block range lo-hi, e.g. 0-1")
    p_nap.add_argument("summary", help="the compressed one-line summary")
    p_next = sub.add_parser(
        "nap-next", parents=[common], help="show the next blocks needing compression"
    )
    p_next.add_argument("--limit", type=int, default=8)

    # list --------------------------------------------------------------
    sub.add_parser("list", parents=[common], help="list all lesson titles")

    # review ------------------------------------------------------------
    p_review = sub.add_parser(
        "review", parents=[common], help="generate a markdown review report"
    )
    p_review.add_argument(
        "--output", default=None, help="output report path (default under store)"
    )

    # metrics -----------------------------------------------------------
    p_metrics = sub.add_parser(
        "metrics", parents=[common], help="export metrics as json or prometheus"
    )
    # NOTE: --format is validated by the facade (export_metrics raises
    # ValueError on an unknown format) rather than via argparse choices=, so
    # an invalid value surfaces as a graceful non-zero exit with a helpful
    # stderr message instead of argparse's SystemExit(2). The facade is the
    # single source of truth for valid formats (json/prometheus).
    p_metrics.add_argument(
        "--format",
        default="json",
        help="export format: json or prometheus (default json)",
    )
    p_metrics.add_argument(
        "--output", default=None, help="output metrics path (default under store)"
    )

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the leaFS CLI. Returns 0 on success, non-zero on error.

    ``argv`` defaults to ``sys.argv[1:]`` when ``None`` (production). Tests
    pass an explicit list so no subprocess is needed. Config is loaded once
    (``leafs.utils.load_config``) and feeds both the argparse defaults
    (``--type`` / ``--confidence``) and the search-results cap
    (``cli.max_search_results``); the facade loads its own copy for
    store/log path resolution.
    """
    config = load_config()
    parser = _build_parser(config)
    args = parser.parse_args(argv)
    fs = leaFS(args.store, args.log)
    cmd = args.command
    cli_cfg = config.get("cli", {})
    max_search = cli_cfg.get("max_search_results", 20)

    try:
        if cmd == "learn":
            fs.learn(
                args.title,
                args.content,
                lesson_type=args.lesson_type,
                confidence=args.confidence,
                tags=args.tags,
            )
            print(f"Learned: {args.title}")
            return 0

        if cmd == "apply":
            ok = fs.apply(
                args.title,
                success=not args.failed,
                time_saved=args.time_saved,
                context=args.context,
            )
            if not ok:
                print(
                    f"Error: lesson not found: {args.title}", file=sys.stderr
                )
                return 1
            print(f"Applied: {args.title}")
            return 0

        if cmd == "search":
            results = fs.search(args.query)
            if not results:
                print("No matches found.")
                return 0
            # Cap printed results per config (default 20); never error on overflow.
            results = results[:max_search]
            for lesson in results:
                print(lesson.title)
            return 0

        if cmd == "recall":
            for hit in fs.recall(args.query, cap=args.cap):
                print(f"[#{hit.get('i')}] {hit.get('text','')}")
            return 0

        if cmd == "zoom":
            lo_s, hi_s = args.range.split("-")
            # B5: zoom displays inclusive labels (#2-3); parse inclusive->half-open
            # so a displayed label round-trips. "zoom 0-3" -> block [0,4).
            for half in fs.zoom(int(lo_s), int(hi_s) + 1):
                if "text" in half:
                    print(f"[#{half.get('i')}] {half.get('text','')}")
                else:
                    blk = half["block"]
                    print(f"[#{blk[0]}-{blk[1] - 1}] {half.get('summary') or '(unbuilt)'}")
            return 0

        if cmd == "nap":
            lo_s, hi_s = args.range.split("-")
            # The displayed range / nap_prompt / help are INCLUSIVE (e.g.
            # "0-1" means memories #0 and #1 = block [0, 2)). Convert to the
            # half-open API: hi_s + 1. Without this, "leafs nap 0-1" mapped to
            # nap(0,1) (size<2) and was always rejected -- the whole nap
            # workflow was unusable.
            print("ok" if fs.nap(int(lo_s), int(hi_s) + 1, args.summary) else "rejected")
            return 0

        if cmd == "nap-next":
            for lo, hi in fs.nap_queue(limit=args.limit):
                print(f"{lo}-{hi - 1}")
            return 0

        if cmd == "list":
            for lesson in fs.get_all_lessons():
                print(lesson.title)
            return 0

        if cmd == "review":
            path = fs.review(args.output)
            print(f"Review report: {path}")
            return 0

        if cmd == "metrics":
            path = fs.export_metrics(args.format, args.output)
            print(f"Metrics exported: {path}")
            return 0

    except Exception as exc:  # noqa: BLE001 -- CLI boundary: graceful errors
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    # Unreachable when subparsers are required, but guard defensively.
    parser.print_help(sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
