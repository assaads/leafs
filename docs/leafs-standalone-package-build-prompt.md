# Build Prompt — leaFS Standalone Python Package

Ready to paste into a FRESH Claude Code session. Run this one line first:

```
/bmad-quick-dev-teams-reviewed-tdd-v2
```

Then paste everything below the next `---`.

---

## Task

Create a new git branch `feat/leafs-standalone-package` stemming from `master`,
and implement the leaFS standalone Python package specified below in full, via
TDD (RED → GREEN → REFACTOR) with mandatory per-step DeepSeek review, following
the skill's workflow exactly. Commit per phase as the spec dictates.

> Branch base note: all prior `feat/v2`, `feat/v3`, and `session/*` work is
> ALREADY merged into `master` (verified: `git branch --no-merged master` is
> empty; `master` == `origin/master`). `master` is the clean consolidated base.
> Do NOT branch from the stale `feat/v3` pointer. The leaFS standalone package
> exists on NO branch today (0% implemented) — this is greenfield.

## Repo context (read this first)

This repository is the **LeaFS Claude Code plugin**, already at v4 on `master`:
`hooks/` + `scripts/lib/{config, storage, retrieval, domains, promotion,
analytics, attribution, evolution, feedback, governance, lifecycle, rewards,
stages}.py` + migrations `v2→v3→v4`. The spec below asks for a SEPARATE,
repo-agnostic, standalone Python **package** named `leafs`.

Build it **ADDITIVELY**. Do NOT modify, refactor, rename, or break the existing
plugin, its hooks, its `scripts/`, or its tests.

## Resolved decisions (already made — do NOT halt to re-ask these)

1. **Layout / README protection** — Build the package additively at repo root:
   `leafs/` package, `config/`, `examples/`, and the spec's four test files
   inside the EXISTING `tests/` dir (the names `test_core.py`, `test_tracker.py`,
   `test_reviewer.py`, `test_integration.py` do NOT collide with current plugin
   tests — verified). The existing ROOT `README.md` (plugin docs) MUST remain
   untouched; the package README goes at `leafs/README.md`. `setup.py` and
   `requirements.txt` are additive at root.
2. **YAML config, stdlib-only** — Python's stdlib has no YAML parser and the
   spec forbids external deps. Write a tiny hand-rolled YAML reader sufficient
   for the flat `leafs_config.yaml` schema (scalars, nested tables, lists,
   null/`~`). On parse failure, fall back to defaults + env vars. Do NOT add
   PyYAML or any dependency.
3. **Tests** — Use the `unittest` API as the spec requires; tests MUST also run
   clean under `pytest tests/`. Use `tempfile` for isolation. Independent,
   setUp/tearDown.
4. **Import path** — `from leafs import leaFS` must work with `leafs/` at repo
   root (`leafs/__init__.py` exports the facade).
5. **Implementation order** — Follow the spec's Phase 1 → Phase 10 exactly,
   committing after each phase with the spec's commit messages.

## Success gate

After Phase 10, all of these must pass before declaring done:
`pip install -e .` · `from leafs import leaFS` · every Success Criteria item in
the spec · `pytest tests/` green · CLI `leafs-cli` works · examples run clean ·
existing plugin tests still green (no regressions).

---

## TARGET SPECIFICATION (verbatim)

The complete leaFS specification follows below this line.

  SPECIFICATION: leaFS - Learning from Execution and Failure System
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

PROJECT OVERVIEW
----------------
Name: leaFS (Learning from Execution and Failure System)
Type: Standalone Python package for self-improvement systems
Target: AI agents, development workflows, any codebase
Inspiration: SIA (hexo-ai/sia) - adapted for operational intelligence

OBJECTIVE
---------
Build a repo-agnostic, self-improving system that:

1. Captures lessons from failures, unexpected behaviors, and discoveries
2. Stores lessons with rich metadata for tracking and analysis
3. Automatically reviews and maintains the knowledge base
4. Provides insights into what's working and what's not
5. Integrates seamlessly into any workflow via simple API/CLI

CORE PRINCIPLES
---------------
- Repo-agnostic: Works with ANY project, not tied to CCC or any specific repo
- Minimal dependencies: Python standard library only (no pip installs required)
- Simple integration: Drop-in API/CLI for any workflow
- Persistence: Markdown-based storage (human-readable, git-friendly)
- Automation: Scheduled reviews, metrics export, maintenance

SYSTEM ARCHITECTURE
-------------------
leaFS consists of 6 core components:

1. METADATA ENGINE
   - Define lesson metadata schema (LessonMetadata dataclass)
   - Support status tracking (ACTIVE/STALE/DEPRECATED/PROVISIONAL)
   - Support lesson types (HARNESS/WEIGHT/KNOWLEDGE)
   - Support confidence levels (HIGH/MEDIUM/LOW)
   - Track application history (applied_count, success_rate, time_saved)
   - Track lineage (derived_from, refined, created_at)
   - Implement metadata validation and serialization

2. LESSON STORE
   - Create Lesson class (title, content, metadata)
   - Create LessonStore class for storage management
   - Store lessons in markdown format (LESSONS.md)
   - Implement CRUD operations (add, get, update, delete, search)
   - Support full-text search across titles and content
   - Implement tag-based filtering
   - Handle markdown parsing and generation

3. TRACKING SYSTEM
   - Create ApplicationLog class (JSONL format)
   - Create LessonTracker class
   - Record lesson applications with success/failure outcome
   - Track time saved per application
   - Update lesson metadata automatically on application
   - Calculate success rates and confidence adjustments
   - Detect stale lessons (no recent application)
   - Handle grace periods for PROVISIONAL lessons

4. REVIEW ENGINE
   - Create LessonReviewer class
   - Detect stale lessons (configurable threshold)
   - Find duplicate lessons (similarity-based, configurable threshold)
   - Extract recurring patterns (imperative phrases appearing N+ times)
   - Generate markdown review reports
   - Provide actionable recommendations
   - Support automated flagging of lessons

5. METRICS SYSTEM
   - Create MetricsCollector class
   - Collect: total_lessons, active/stale/deprecated counts
   - Collect: total_applications, total_time_saved, avg_success_rate
   - Collect: lesson creation rate (last 7 days)
   - Export metrics in JSON format
   - Export metrics in Prometheus textfile format
   - Support custom output paths

6. INTEGRATION LAYER
   - Create main leaFS class (facade for all components)
   - Provide simple API: learn(), apply(), search(), get_lesson(), review()
   - Create CLI tool (leafs-cli) with subcommands
   - Support environment variables for configuration
   - Provide examples for agent integration
   - Provide examples for workflow integration

TECHNICAL REQUIREMENTS
----------------------

Language: Python 3.11+
Dependencies: Standard library ONLY (no external packages)
Storage: Markdown files (LESSONS.md in store directory)
Logging: JSONL format for application logs
Configuration: YAML file (leafs_config.yaml)

REQUIREMENTS BY COMPONENT

1. METADATA ENGINE

REQUIREMENTS:
- Define LessonMetadata as dataclass with ALL these fields:
  * applied_count: int (default 0)
  * last_applied: str | None (YYYY-MM-DD format)
  * time_saved_minutes: int (default 0)
  * success_rate: float (default 100.0, 0-100)
  * success_count: int (default 0)
  * total_attempts: int (default 0)
  * confidence: enum HIGH/MEDIUM/LOW (default MEDIUM)
  * derived_from: str | None (source context)
  * refined: str | None (later improvements)
  * status: enum ACTIVE/STALE/DEPRECATED/PROVISIONAL (default ACTIVE)
  * grace_until: str | None (for PROVISIONAL lessons)
  * lesson_type: enum HARNESS/WEIGHT/KNOWLEDGE (default KNOWLEDGE)
  * rollback_commit: str | None (git hash)
  * tags: list[str] (default empty list)
  * created_at: str (YYYY-MM-DD)

METHODS REQUIRED:
- to_dict() → dict: Serialize to dictionary
- from_dict(dict) → LessonMetadata: Deserialize from dictionary
- record_application(success: bool, time_saved: int): Update metadata
- is_stale(days_threshold: int = 30) → bool: Check if stale
- is_grace_expired() → bool: Check if grace period expired

VALIDATION RULES:
- success_rate must be 0-100
- applied_count = success_count + failure_count
- confidence auto-adjusts: 3+ successes = HIGH, 1+ = MEDIUM, failure = LOW
- Only ACTIVE lessons can be stale
- Only PROVISIONAL lessons have grace_until

2. LESSON STORE

REQUIREMENTS:
- Define Lesson class with:
  * title: str
  * content: str
  * metadata: LessonMetadata
  * file_path: Path | None

- Define LessonStore class with:
  * store_path: Path (directory containing LESSONS.md)
  * lessons_file: Path (store_path/LESSONS.md)
  * Internal storage: dict[str, Lesson]

METHODS REQUIRED:
- __init__(store_path: str): Initialize store, create directory if needed, load existing lessons
- _load_lessons(): Parse LESSONS.md, extract all lessons
- _save_lessons(): Write all lessons to LESSONS.md in markdown format
- add_lesson(title: str, content: str, **metadata_kwargs) → Lesson: Add new lesson
- get_lesson(title: str) → Lesson | None: Get by exact title
- get_all_lessons() → list[Lesson]: Get all lessons
- get_active_lessons() → list[Lesson]: Get only ACTIVE lessons
- update_lesson_metadata(title: str, **updates): Update metadata fields
- delete_lesson(title: str): Remove from store
- search_lessons(query: str) → list[Lesson]: Full-text search (case-insensitive)
- get_lessons_by_tag(tag: str) → list[Lesson]: Filter by tag

MARKDOWN FORMAT REQUIREMENTS:
- Each lesson starts with "## {Title}"
- Content follows header
- Metadata block ends with "**_leaFS_METADATA_**"
- Metadata fields as bullet points: "- **Field:** value"
- Lessons separated by "---" lines
- Include timestamp at top: "_Last updated: {timestamp}_"

PARSING REQUIREMENTS:
- Handle markdown parsing robustly (edge cases, missing fields)
- Parse metadata values correctly (int, float, enums, lists)
- Handle missing or malformed metadata gracefully

3. TRACKING SYSTEM

REQUIREMENTS:
- Define ApplicationLog class with:
  * log_path: Path (directory for applications.jsonl)

- Define LessonTracker class with:
  * store: LessonStore (reference to lesson store)
  * log: ApplicationLog

METHODS REQUIRED - ApplicationLog:
- __init__(log_path: str): Create directory, initialize log file
- log_application(lesson_title: str, success: bool, time_saved: int, context: str): Write JSONL entry
- get_recent_applications(limit: int = 100) → list[dict]: Read last N entries

METHODS REQUIRED - LessonTracker:
- __init__(lesson_store: LessonStore, log_path: str): Initialize
- apply_lesson(lesson_title: str, success: bool, time_saved: int, context: str) → bool:
  * Find lesson in store
  * Log application
  * Update lesson metadata (record_application)
  * Check grace period expiration on failure
  * Save store
- get_lesson_statistics(lesson_title: str) → dict | None: Return stats dict

JSONL FORMAT REQUIREMENTS:
Each entry must have:
- timestamp: str (ISO 8601)
- lesson_title: str

- success: bool

- time_saved_minutes: int
- context: str

4. REVIEW ENGINE

REQUIREMENTS:
- Define LessonReviewer class with:
  * store: LessonStore (reference to lesson store)

METHODS REQUIRED:
- __init__(lesson_store: LessonStore): Initialize
- find_stale_lessons(days_threshold: int = 30) → list[dict]:
  * Return list of dicts with: title, last_applied, days_inactive
  * Use LessonMetadata.is_stale()
- find_duplicates(similarity_threshold: float = 0.7) → list[dict]:
  * Compare all lesson pairs
  * Calculate similarity as avg(title_similarity + content_similarity)
  * Use difflib.SequenceMatcher
  * Return list of dicts with: lesson1, lesson2, similarity (percentage)
- extract_patterns(min_occurrences: int = 3) → list[dict]:
  * Extract imperative phrases using regex: \b(Always|Never|Use|Avoid|Check|Ensure|Remember) [^.!?]*[.!?]
  * Count occurrences across all lessons
  * Return list of dicts with: pattern, occurrences
- generate_review_report(output_path: str) → str:
  * Run all analysis methods
  * Generate markdown report with sections:
    - Summary (counts)
    - Stale Lessons (list)
    - Potential Duplicates (list)
    - Recurring Patterns (list)
    - Recommendations (actionable items)
  * Write to output_path
  * Return output_path

REPORT FORMAT REQUIREMENTS:
- Title: "# leaFS Review Report"
- Timestamp: "**Generated:** {timestamp}"
- Sections as specified above
- Clear formatting with markdown headers and bullet points
- Include actionable recommendations

5. METRICS SYSTEM

REQUIREMENTS:
- Define MetricsCollector class with:
  * store: LessonStore (reference to lesson store)

METHODS REQUIRED:
- __init__(lesson_store: LessonStore): Initialize
- collect_metrics() → dict:
  * Return dict with ALL these keys:
    - total_lessons: int
    - active_lessons: int
    - stale_lessons: int
    - deprecated_lessons: int
    - total_applications: int (sum of all applied_count)
    - total_time_saved_minutes: int (sum of all time_saved_minutes)
    - average_success_rate: float (avg of all success_rate)
    - lessons_created_last_7_days: int
    - last_updated: str (ISO 8601)
- export_prometheus(output_path: str):
  * Write Prometheus textfile format
  * Include HELP and TYPE comments
  * Metrics: leafs_total_lessons, leafs_active_lessons, leafs_stale_lessons,
    leafs_total_applications, leafs_time_saved_minutes, leafs_avg_success_rate,
    leafs_last_updated (unix timestamp)
- export_json(output_path: str):
  * Write JSON file with collect_metrics() output

PROMETHEUS FORMAT REQUIREMENTS:
Standard textfile collector format:

HELP metric_name Description

TYPE metric_name gauge

metric_name value


6. INTEGRATION LAYER

REQUIREMENTS:
- Define leaFS class (facade) with:
  * store: LessonStore
  * tracker: LessonTracker
  * reviewer: LessonReviewer
  * metrics: MetricsCollector

METHODS REQUIRED:
- __init__(store_path: str | None, log_path: str | None):
  * Default paths: ./leafs-data and ./leafs-logs
  * Support environment variables: LEAFS_STORE_PATH, LEAFS_LOG_PATH
  * Initialize all components

- learn(title: str, content: str, **metadata) → Lesson:
  * Create new lesson with provided metadata
  * Set defaults: created_at, derived_from
  * Add to store and return

- apply(lesson_title: str, success: bool, time_saved: int, context: str) → bool:
  * Delegate to tracker.apply_lesson()
  * Return success boolean

- search(query: str) → list[Lesson]:
  * Delegate to store.search_lessons()

- get_lesson(title: str) → Lesson | None:
  * Delegate to store.get_lesson()

- get_all_lessons() → list[Lesson]:
  * Delegate to store.get_all_lessons()

- review(output_path: str | None) → str:
  * Default output: {store_path}/review-reports/review-YYYYMMDD.md
  * Delegate to reviewer.generate_review_report()
  * Return report path

- get_metrics() → dict:
  * Delegate to metrics.collect_metrics()

- export_metrics(format: str, output_path: str | None) → str:
  * Format: json or prometheus

  * Delegate to metrics.export_*()
  * Return output path

CLI REQUIREMENTS (scripts/leafs-cli.py):
- Entry point: leafs-cli command
- Subcommands: learn, apply, search, list, review, metrics
- Arguments:
  * Global: --store, --log
  * learn: title, content, --type, --confidence, --tags
  * apply: title, --failed, --time-saved, --context
  * search: query
  * list: (no args)
  * review: --output
  * metrics: --format, --output
- Use argparse for CLI parsing
- Print helpful output for each command
- Handle errors gracefully

FILE STRUCTURE REQUIREMENTS
----------------------------

Create this exact directory structure:


leafs/
├── init.py
├── core.py              # Lesson class, LessonStore class
├── metadata.py          # LessonMetadata dataclass, enums
├── tracker.py           # LessonTracker, ApplicationLog
├── reviewer.py          # LessonReviewer class
├── metrics.py           # MetricsCollector class
├── integration.py       # leaFS facade class
└── utils.py             # Helper functions (if needed)

config/
├── leafs_config.yaml    # Default configuration
└── example_config.yaml  # Fully documented example

scripts/
└── leafs-cli.py         # CLI tool (executable)

tests/
├── test_core.py         # Test core.py
├── test_tracker.py      # Test tracker.py
├── test_reviewer.py     # Test reviewer.py
└── test_integration.py  # Test integration.py

examples/
├── agent_integration.py # Example for AI agent integration
└── development_workflow.py  # Example for dev workflow integration

README.md
LICENSE
setup.py
requirements.txt        # Empty or minimal


CONFIGURATION REQUIREMENTS
--------------------------

Create config/leafs_config.yaml with these sections:

```yaml
# leaFS Configuration

# Storage
store_path: ./leafs-data
log_path: ./leafs-logs

# Review settings
review:
  stale_threshold_days: 30
  duplicate_similarity_threshold: 0.7
  pattern_min_occurrences: 3

# Metrics
metrics:
  export_formats:
    - json
    - prometheus
  prometheus_path: ./leafs-data/metrics/leafs.prom
  json_path: ./leafs-data/metrics/leafs.json

# Integration
integration:
  auto_commit: false
  git_repo: null
  
# CLI defaults
cli:
  default_lesson_type: KNOWLEDGE
  default_confidence: MEDIUM
  max_search_results: 20

The config system should:

• Load from ~/.leafs/config.yaml if exists
• Support environment variable overrides
• Provide sensible defaults for all values

TESTING REQUIREMENTS

For each component, write unit tests:

test_core.py:

• Test Lesson creation and serialization
• Test Lesson markdown parsing (to_markdown, from_markdown)
• Test LessonStore CRUD operations
• Test search functionality
• Test tag filtering

test_tracker.py:

• Test ApplicationLog writing and reading
• Test LessonTracker.apply_lesson()
• Test metadata updates on application
• Test stale detection
• Test statistics collection

test_reviewer.py:

• Test stale lesson detection
• Test duplicate finding
• Test pattern extraction
• Test report generation

test_integration.py:

• Test full workflow (learn → apply → review → metrics)
• Test CLI commands
• Test integration examples

Use unittest framework. Each test should be independent.
Use tempfile for isolated test directories.

DOCUMENTATION REQUIREMENTS

README.md must include:

• Project overview and objectives
• Quick start guide (installation and basic usage)
• Architecture diagram
• API reference (all public methods with docstrings)
• CLI reference (all commands and arguments)
• Configuration reference (all config options)
• Integration examples (agent and workflow)
• Metrics dashboard setup
• Contributing guidelines

setup.py must include:

• Package metadata (name, version, author, etc.)
• Entry points for CLI (leafs-cli)
• Standard library dependencies only
• Proper package discovery

examples/ directory must include:

• agent_integration.py: Show how AI agents use leaFS
• development_workflow.py: Show how dev workflows use leaFS
• Both examples should be runnable and well-commented

PERFORMANCE REQUIREMENTS

• Load 1000 lessons in < 1 second

• Search across 1000 lessons in < 100ms
• Generate review report for 1000 lessons in < 5 seconds
• Export metrics in < 100ms
• CLI commands should respond in < 500ms for typical usage

ERROR HANDLING REQUIREMENTS

All methods must handle edge cases:

• Lesson not found: Return None or raise ValueError with clear message
• Malformed markdown: Parse gracefully, skip invalid entries
• Missing metadata: Use default values
• Invalid metadata values: Raise ValueError with specific field name
• File I/O errors: Catch and re-raise with context
• Invalid configuration: Raise ValueError with specific key/path

LOGGING REQUIREMENTS

Use Python logging module:

• Log lesson additions at INFO level
• Log lesson applications at DEBUG level
• Log review operations at INFO level
• Log errors at ERROR level with stack traces
• Support log file configuration via config.yaml

BACKWARD COMPATIBILITY

• markdown format must be stable (don't break existing LESSONS.md)
• API should be backward compatible (don't remove public methods)
• Config format changes must be documented and versioned

IMPLEMENTATION ORDER

Phase 1: Metadata Engine

• Create leafs/metadata.py
• Implement LessonMetadata dataclass
• Implement all required methods
• Write unit tests
• Commit: "feat: add metadata schema"

Phase 2: Lesson Store

• Create leafs/core.py
• Implement Lesson class
• Implement LessonStore class
• Implement markdown parsing/generation
• Write unit tests
• Commit: "feat: add lesson store"

Phase 3: Tracking System

• Create leafs/tracker.py
• Implement ApplicationLog class
• Implement LessonTracker class
• Write unit tests
• Commit: "feat: add lesson tracking"

Phase 4: Review Engine

• Create leafs/reviewer.py
• Implement LessonReviewer class
• Implement all review methods
• Write unit tests
• Commit: "feat: add review engine"

Phase 5: Metrics System

• Create leafs/metrics.py
• Implement MetricsCollector class
• Implement export methods
• Write unit tests
• Commit: "feat: add metrics system"

Phase 6: Integration Layer

• Create leafs/integration.py
• Implement leaFS facade class
• Create leafs/init.py with public API exports
• Write integration tests
• Commit: "feat: add integration layer"

Phase 7: Configuration

• Create config/leafs_config.yaml
• Create config/example_config.yaml
• Implement config loading logic in integration.py
• Commit: "feat: add configuration system"

Phase 8: CLI Tool

• Create scripts/leafs-cli.py
• Implement all subcommands
• Add executable permissions
• Write CLI tests
• Commit: "feat: add CLI tool"

Phase 9: Documentation

• Create README.md with all sections
• Create LICENSE (MIT)
• Create setup.py
• Create requirements.txt
• Create examples/
• Commit: "docs: add documentation and examples"

Phase 10: Final Testing

• Run full test suite: python -m pytest tests/
• Test CLI manually with all commands
• Test integration examples
• Verify performance requirements
• Commit: "test: final testing and validation"

VALIDATION CHECKLIST

After implementation, verify:

[ ] All components have unit tests
[ ] All tests pass (pytest tests/)
[ ] CLI commands work correctly
[ ] Examples run without errors
[ ] README.md is complete and accurate
[ ] setup.py installs correctly
[ ] Markdown parsing handles edge cases
[ ] Search is case-insensitive and works with partial matches
[ ] Review report generates correctly
[ ] Metrics export in both formats
[ ] Configuration loads from file and env vars
[ ] Error messages are clear and helpful
[ ] Performance requirements met
[ ] Logging works as expected
[ ] No external dependencies (standard library only)

QUALITY REQUIREMENTS

Code style:

• Follow PEP 8
• Use type hints for all function signatures
• Include docstrings for all public classes and methods
• Use descriptive variable names

• Keep functions focused and small (< 50 lines)
• Use dataclasses for data containers
• Use enums for fixed value sets

Testing:

• Unit test coverage > 80%
• Each test is independent

• Use setUp/tearDown for test isolation
• Mock file I/O where appropriate

Documentation:

• All public methods have docstrings
• Docstrings include: description, parameters, returns, raises
• README.md includes usage examples
• Code examples are runnable and tested

SECURITY REQUIREMENTS

• No code execution from lesson content (parsing only)
• Sanitize file paths to prevent directory traversal
• Validate metadata values to prevent injection
• Limit log file size to prevent disk exhaustion
• No network operations in core components

DEPLOYMENT REQUIREMENTS

Package should be:

• Installable via pip: pip install leafs
• Installable from source: pip install -e .
• Have executable CLI: leafs-cli
• Work on Python 3.11+
• Work on Linux, macOS, Windows
• Have no external dependencies

DELIVERABLES

1. Source code in leafs/ directory (all 7 files)
2. Configuration files in config/ directory
3. CLI tool in scripts/leafs-cli.py
4. Test suite in tests/ directory (4 test files)
5. Examples in examples/ directory (2 example files)
6. Documentation: README.md, LICENSE, setup.py, requirements.txt
7. Working package that can be installed and used

SUCCESS CRITERIA

Project is successful when:

1. Can install: pip install -e .
2. Can import: from leafs import leaFS
3. Can learn lesson: leafs.learn("Test", "Content")
4. Can search: leafs.search("Test")
5. Can apply: leafs.apply("Test", success=True)
6. Can review: leafs.review()
7. Can get metrics: leafs.get_metrics()
8. CLI works: leafs-cli learn "Test" "Content"
9. All tests pass: pytest tests/
10. Examples run without errors
11. README.md is complete and accurate

EDGE CASES TO HANDLE

1. Empty LESSONS.md file (create header, no lessons)
2. Lesson with missing metadata block (use defaults)
3. Lesson with malformed metadata (skip or use partial)
4. Duplicate lesson titles (merge or flag)
5. Search returns no results (return empty list)
6. Apply non-existent lesson (return False, don't crash)
7. Update non-existent lesson metadata (raise ValueError)
8. Invalid metadata values (raise ValueError with field name)
9. Log file doesn't exist (create on first write)
10. Store path doesn't exist (create on init)

ACCEPTANCE TESTS

Run these tests to verify implementation:

# Test 1: Basic workflow
from leafs import leaFS
leafs = leaFS("./test-store", "./test-logs")

# Learn
lesson = leafs.learn("Test", "Content")
assert lesson.title == "Test"

# Search
results = leafs.search("Test")
assert len(results) == 1

# Apply
success = leafs.apply("Test", success=True, time_saved=5)
assert success == True

# Review
report = leafs.review()
assert Path(report).exists()

# Metrics
metrics = leafs.get_metrics()
assert metrics["total_lessons"] == 1
assert metrics["total_applications"] == 1

print("✓ Test 1 passed")

# Test 2: Persistence
leafs2 = leaFS("./test-store", "./test-logs")
lessons = leafs2.get_all_lessons()
assert len(lessons) == 1

print("✓ Test 2 passed")

# Test 3: Metadata
lesson = leafs.get_lesson("Test")
assert lesson.metadata.applied_count == 1
assert lesson.metadata.success_rate == 100.0

print("✓ Test 3 passed")

# Test 4: Stale detection
from datetime import datetime, timedelta
# (manually set last_applied to 30+ days ago)
# assert lesson.metadata.is_stale(30) == True

print("✓ All acceptance tests passed")

RECOMMENDED APPROACH

1. Start with Phase 1 (metadata.py) - foundational
2. Build incrementally, testing after each phase
3. Use git commits to track progress
4. Run pytest after each phase
5. Manually test CLI as you build it
6. Refactor if you find better patterns
7. Keep code clean and documented

ENVIRONMENT VARIABLES

Support these environment variables:

• LEAFS_STORE_PATH: Override default store path
• LEAFS_LOG_PATH: Override default log path
• LEAFS_CONFIG_PATH: Override default config path

If not set, use:

• Store: ./leafs-data
• Log: ./leafs-logs

• Config: ~/.leafs/config.yaml (or config/leafs_config.yaml)

VERSIONING

Initial version: 0.1.0

Follow semantic versioning:

• MAJOR: Breaking changes
• MINOR: New features (backward compatible)
• PATCH: Bug fixes

Include version in setup.py and package init.py.

END OF SPECIFICATION
