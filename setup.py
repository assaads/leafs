"""Minimal functional setup for the leaFS standalone package.

Phase 8 wires only what is needed for the ``leafs-cli`` console_scripts
entry point to resolve. Phase 9 (Documentation) enriches this with full
metadata: author, license, long_description, classifiers, etc.
"""

from setuptools import find_packages, setup

setup(
    name="leafs",
    version="0.1.0",
    packages=find_packages(exclude=["tests", "tests.*"]),
    entry_points={
        "console_scripts": [
            "leafs-cli=leafs.cli:main",
        ],
    },
    python_requires=">=3.11",
)
