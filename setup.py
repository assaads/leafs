"""Packaging metadata for the leaFS standalone package.

leaFS is a tag-indexed, stdlib-only lesson-learning system. This setup
declares the full package metadata and the ``leafs-cli`` console_scripts
entry point. The package has no third-party runtime dependencies.

Phase 8 wired the entry point; Phase 9 (Documentation) enriched this with
full PyPI-style metadata (author, license, classifiers, long_description).
"""

import os

from setuptools import find_packages, setup


def _read_long_description() -> str:
    """Read the package README as ``long_description``.

    Returns an empty string if the README is absent so ``setup.py`` remains
    runnable in environments that haven't checked out the package README.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    readme_path = os.path.join(here, "leafs", "README.md")
    if not os.path.isfile(readme_path):
        return ""
    with open(readme_path, encoding="utf-8") as fh:
        return fh.read()


setup(
    name="leafs",
    version="0.1.0",
    author="Assaad",
    author_email="salameh.assaad@gmail.com",
    description=(
        "leaFS -- a tag-indexed, stdlib-only lesson-learning system for "
        "AI agents and development workflows."
    ),
    long_description=_read_long_description(),
    long_description_content_type="text/markdown",
    license="MIT",
    packages=find_packages(exclude=["tests", "tests.*"]),
    python_requires=">=3.11",
    entry_points={
        "console_scripts": [
            "leafs-cli=leafs.cli:main",
        ],
    },
    classifiers=[
        "Development Status :: 3 - Alpha",
        "Intended Audience :: Developers",
        "License :: OSI Approved :: MIT License",
        "Operating System :: OS Independent",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Programming Language :: Python :: 3.13",
        "Topic :: Software Development :: Libraries :: Python Modules",
        "Topic :: Software Development :: Documentation",
    ],
    keywords="lessons-learned, knowledge-management, ai-agents, llm, learning-loop",
)
