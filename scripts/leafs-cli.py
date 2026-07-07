#!/usr/bin/env python3
"""leaFS CLI executable shim.

Delegates to :func:`leafs.cli.main`. Kept intentionally thin so all CLI
logic lives in the importable, testable ``leafs.cli`` module; this file
just provides an executable entry point (and is wired as the
``leafs-cli`` console_scripts target by ``setup.py``).

Note: there is deliberately NO ``scripts/__init__.py`` -- the plugin
``scripts/`` directory is a collection of standalone scripts, not a
package, and adding ``__init__.py`` would change that.
"""
from leafs.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
