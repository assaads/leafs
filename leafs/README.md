# leaFS

> A tag-indexed, **stdlib-only** lesson-learning system for AI agents and
> development workflows.

leaFS turns outcomes into a durable, searchable knowledge base. Every lesson
you (or your agent) captures is persisted as markdown, indexed by tag,
tracked across applications, and surfaced as metrics. The thesis is simple:
**the second time you hit a problem should be cheaper than the first**.

- **No third-party dependencies.** Runs on the Python standard library
  (`>= 3.11`). No PyYAML, no requests, no framework lock-in.
- **One facade.** `from leafs import leaFS` is the entire entry point.
- **Markdown-backed.** Lessons are human-readable files you can `git diff`,
  review in a PR, and grep.
- **Measurable.** Every application records success/failure and
  time-saved, so you can quantify how much the knowledge base is worth.

---

## Contents

- [Objectives](#objectives)
- [Quick start](#quick-start)
- [Architecture](#architecture)
- [API reference](#api-reference)
- [CLI reference](#cli-reference)
- [Configuration](#configuration)
- [Integration examples](#integration-examples)
- [Metrics dashboard setup](#metrics-dashboard-setup)
- [Contributing](#contributing)
- [License](#license)

---

## Objectives

1. **Learn from every outcome** -- bugfixes, incidents, agent corrections,
   and gotchas are captured as structured lessons, not lost in chat logs.
2. **Apply before acting** -- search the knowledge base for relevant lessons
   before a task, so hard-won knowledge is reused instead of re-derived.
3. **Measure the value** -- track applications (success/failure, minutes
   saved) and export metrics so the learning loop is observable.
4. **Stay maintainable** -- a periodic review surfaces stale, duplicate, and
   pattern lessons so the knowledge base stays trustworthy as it grows.
5. **Stay portable** -- stdlib-only and markdown-backed, so leaFS embeds
   anywhere: a CLI, an LLM agent tool, a CI step, or a git hook.

---

## Quick start

```bash
# from the repo root -- editable install wires the `leafs-cli` entry point
pip install -e .
```

```python
from leafs import leaFS

fs = leaFS()                       # defaults: ./leafs-data, ./leafs-logs
fs.learn(
    "Pin Docker base images by digest",
    "Pin with @sha256:... so a rebuild can never pull a breaking layer.",
    lesson_type="KNOWLEDGE",
    confidence="HIGH",
    tags=["infra", "docker"],
)

hits = fs.search("docker")         # -> [Lesson(...)]
fs.apply("Pin Docker base images by digest",
         success=True, time_saved=25, context="deploy staging")
print(fs.get_metrics())            # -> {... total_time_saved_minutes: 25 ...}
```

Or from the shell:

```bash
leafs-cli learn "Pin by digest" "Use @sha256:... --tags infra docker
leafs-cli search docker
leafs-cli apply "Pin by digest" --time-saved 25 --context "deploy staging"
leafs-cli list
leafs-cli review --output ./review.md
leafs-cli metrics --format prometheus --output ./leafs.prom
```

---

## Architecture

leaFS is a thin facade over six cooperating components. Each is independently
usable and independently testable.

```
                        +-----------------------------+
                        |           leaFS             |   <- public facade
                        |   (leafs/integration.py)    |      `from leafs import leaFS`
                        +-------------+---------------+
                                      | composes
   +--------------+----------+--------+---------+----------+--------------+
   |              |          |                   |          |              |
  METADATA      STORE      TRACKER           REVIEWER    METRICS      (CLI)
 metadata.py   core.py    tracker.py       reviewer.py  metrics.py    cli.py
   |              |          |                   |          |
LessonMeta-    Lesson +    ApplicationLog +    stale /    9-key
 data, enums    Lesson-     LessonTracker      duplicate  snapshot +
(Metadata,      Store       (apply -> update   / pattern   JSON +
 Status,        (markdown   metadata -> log)   reports    Prometheus
 Type, Conf.)    files)                                      export
```

| Component   | Module                | Responsibility                                                  |
|-------------|-----------------------|-----------------------------------------------------------------|
| Metadata    | `leafs/metadata.py`   | `LessonMetadata` + `Status`/`LessonType`/`Confidence` enums.   |
| Store       | `leafs/core.py`       | `Lesson` and `LessonStore` -- markdown-backed CRUD + search.   |
| Tracker     | `leafs/tracker.py`    | `ApplicationLog` (JSONL) + `LessonTracker` (apply + stats).    |
| Reviewer    | `leafs/reviewer.py`   | `LessonReviewer` -- stale / duplicate / pattern analysis.       |
| Metrics     | `leafs/metrics.py`    | `MetricsCollector` -- snapshot + JSON/Prometheus exporters.     |
| Integration | `leafs/integration.py`| `leaFS` facade composing all of the above.                      |
| CLI         | `leafs/cli.py`        | `leafs-cli` argparse front-end over the facade.                 |
| Utils       | `leafs/utils.py`      | Flat-YAML parser, config loader, path sanitizer.               |

**Data flow.** `leaFS.learn()` writes a markdown file via `LessonStore`;
`leaFS.apply()` updates that lesson's metadata and appends a JSONL line via
`LessonTracker`; `leaFS.review()` reads the store through `LessonReviewer`;
`leaFS.get_metrics()` / `export_metrics()` aggregate via `MetricsCollector`.

---

## API reference

All public names are re-exported from the package root:

```python
from leafs import (
    leaFS,            # facade
    Lesson,           # a single lesson (core)
    LessonStore,      # markdown-backed store (core)
    LessonMetadata,   # metadata + record_application / is_stale (metadata)
    Confidence,       # HIGH | MEDIUM | LOW
    Status,           # ACTIVE | STALE | DEPRECATED | PROVISIONAL
    LessonType,       # HARNESS | WEIGHT | KNOWLEDGE
    __version__,      # "0.1.0"
)
```

### `leaFS` -- the facade (`leafs/integration.py`)

The single entry point for almost all callers.

| Method                                              | Description                                                        |
|-----------------------------------------------------|--------------------------------------------------------------------|
| `leaFS(store_path=None, log_path=None)`             | Compose store + tracker + reviewer + metrics. Defaults from config/env. |
| `learn(title, content, **metadata)`                 | Create, persist, and return a new lesson. `**metadata` forwards to `LessonMetadata` (`lesson_type`, `confidence`, `tags`, ...). |
| `apply(lesson_title, success, time_saved=0, context="")` | Record one application of a lesson. Returns `False` if not found. |
| `search(query)`                                     | Return lessons whose title/content match `query` (case-insensitive). |
| `get_lesson(title)`                                 | Return the lesson with `title`, or `None` if absent.               |
| `get_all_lessons()`                                 | Return every lesson in the store (insertion order).               |
| `review(output_path=None)`                          | Generate a markdown review report and return its path.            |
| `get_metrics()`                                     | Return the full metrics snapshot dict (see [Metrics](#metrics-collector)). |
| `export_metrics(format, output_path=None)`          | Export metrics in `format` (`"json"` or `"prometheus"`). Returns the output path. `ValueError` on an unknown format. |

```python
fs = leaFS()
lesson = fs.learn("Title", "Body", tags=["infra"])   # -> Lesson
fs.apply("Title", success=True, time_saved=10)        # -> True / False
```

### `Lesson` (`leafs/core.py`)

| Method / attribute            | Description                                                 |
|-------------------------------|-------------------------------------------------------------|
| `Lesson(title, content, metadata=None, file_path=None)` | Construct a lesson. `metadata` defaults to a fresh `LessonMetadata`. |
| `.title`, `.content`, `.metadata`, `.file_path` | Public attributes.                                |
| `.to_markdown()`              | Render this lesson as markdown (no trailing newline).       |
| `Lesson.from_markdown(text)` (classmethod) | Parse a single lesson from its markdown text.      |

### `LessonStore` (`leafs/core.py`)

A markdown-backed store of lessons.

| Method                                            | Description                                                   |
|---------------------------------------------------|---------------------------------------------------------------|
| `LessonStore(store_path)`                         | Construct; `store_path` is created if absent.                |
| `add_lesson(title, content)`                      | Create, persist, and return a new lesson.                    |
| `get_lesson(title)`                               | Return the lesson with exact title, or `None`.               |
| `get_all_lessons()`                               | Return every lesson (insertion order).                       |
| `get_active_lessons()`                            | Return lessons whose status is `ACTIVE`.                     |
| `update_lesson_metadata(title, **updates)`         | Update metadata fields of an existing lesson.                |
| `delete_lesson(title)`                            | Remove a lesson by title. Returns `True` if removed, else `False`. |
| `search_lessons(query)`                           | Case-insensitive substring search across title AND content.  |
| `get_lessons_by_tag(tag)`                         | Return lessons whose `metadata.tags` contains `tag`.         |

### `LessonMetadata` (`leafs/metadata.py`)

Metadata tracked for every lesson.

| Method / attribute                                 | Description                                              |
|----------------------------------------------------|----------------------------------------------------------|
| `LessonMetadata(...)`                              | Construct with explicit fields (type, confidence, tags, status, ...). |
| `.record_application(success, time_saved)`         | Record one application of this lesson.                  |
| `.failure_count`                                   | Derived: `applied_count - success_count`.               |
| `.is_stale(days_threshold)`                        | `True` iff `ACTIVE` and (never applied OR last applied >= threshold days ago). |
| `.is_grace_expired()`                              | `True` iff `grace_until` is set and today is past it.   |
| `.to_dict()` / `LessonMetadata.from_dict(d)`       | Serialize / deserialize (enums become their name).      |
| `.applied_count`, `.success_count`, `.success_rate`, `.time_saved_minutes`, `.tags`, `.created_at`, `.last_applied_at` | Public fields. |

### Enums (`leafs/metadata.py`)

| Enum         | Members                                            |
|--------------|----------------------------------------------------|
| `Status`     | `ACTIVE`, `STALE`, `DEPRECATED`, `PROVISIONAL`     |
| `LessonType` | `HARNESS`, `WEIGHT`, `KNOWLEDGE`                   |
| `Confidence` | `HIGH`, `MEDIUM`, `LOW`                            |

### `LessonTracker` + `ApplicationLog` (`leafs/tracker.py`)

| Class / method                                          | Description                                        |
|---------------------------------------------------------|----------------------------------------------------|
| `ApplicationLog(log_path, max_bytes=10 MB)`             | Append-only JSONL log of lesson applications. `max_bytes` triggers rotation. |
| `.log_application(lesson_title, success, time_saved, context)` | Append one JSON entry (newline-terminated).        |
| `.get_recent_applications(limit=100)`                  | Up to `limit` entries, most-recent-first.         |
| `LessonTracker(lesson_store, log_path)`                | Tracks applications, reflects them in metadata.  |
| `.apply_lesson(lesson_title, success, time_saved, context)` | Update + persist metadata, then log it. (Defaults `time_saved=0`, `context=""` are added by the `leaFS` facade.) |
| `.get_lesson_statistics(lesson_title)`                  | Stats dict, or `None` if not found.              |

### `LessonReviewer` (`leafs/reviewer.py`)

Knowledge-maintenance analyzer over a `LessonStore`.

| Method                                            | Description                                                        |
|---------------------------------------------------|--------------------------------------------------------------------|
| `LessonReviewer(lesson_store)`                    | Construct (references the store, not a copy).                     |
| `.find_stale_lessons(days_threshold=30)`          | `ACTIVE` lessons not applied within `days_threshold` days.        |
| `.find_duplicates(similarity_threshold=0.7)`      | Lesson pairs whose average (title+content) ratio meets threshold. |
| `.extract_patterns(min_occurrences=3)`            | Imperative phrases occurring `>= min_occurrences` times.          |
| `.generate_review_report(output_path)`            | Run all three analyses, write markdown, return path.              |

### Metrics collector (`leafs/metrics.py`)

| Method                                            | Description                                                       |
|---------------------------------------------------|-------------------------------------------------------------------|
| `MetricsCollector(lesson_store)`                  | Construct.                                                        |
| `.collect_metrics()`                              | Return a **9-key** snapshot (see below).                          |
| `.export_json(output_path)`                       | Write `collect_metrics()` as JSON; return path.                   |
| `.export_prometheus(output_path)`                 | Write a Prometheus textfile-format snapshot; return path.         |

**Metrics snapshot keys** (`collect_metrics()`):

| Key                              | Meaning                                              |
|----------------------------------|------------------------------------------------------|
| `total_lessons`                  | Count of all lessons in the store.                   |
| `active_lessons`                 | Lessons with status `ACTIVE`.                        |
| `stale_lessons`                  | Lessons with status `STALE`.                         |
| `deprecated_lessons`             | Lessons with status `DEPRECATED`.                    |
| `total_applications`             | Sum of `applied_count` across lessons.               |
| `total_time_saved_minutes`       | Sum of `time_saved_minutes` across lessons.          |
| `average_success_rate`           | Mean `success_rate` across lessons (`0.0` if empty). |
| `lessons_created_last_7_days`    | Count of lessons created in the last 7 days.         |
| `last_updated`                   | ISO 8601 timestamp of the snapshot.                  |

### Utilities (`leafs/utils.py`)

| Function                                | Description                                                          |
|-----------------------------------------|----------------------------------------------------------------------|
| `parse_yaml(text)`                      | Parse a flat YAML string; returns `{}` on any parse confusion.      |
| `load_config(config_path=None)`         | Load the leaFS config dict (arg > env > config > default).          |
| `sanitize_path(path, base=None)`        | Resolve `path` (optionally under `base`) guarding against traversal. |

---

## CLI reference

`leafs-cli` is an argparse front-end over the facade. It accepts a subcommand
and two **global flags** that may appear after the subcommand:

```
leafs-cli [--store PATH] [--log PATH] <command> [command-args]
```

`--store` and `--log` override the store and log directories. When omitted,
resolution falls through to the facade's **arg > env > config > default**
chain (see [Configuration](#configuration)).

| Subcommand  | Arguments                                                       | Description                                            |
|-------------|-----------------------------------------------------------------|--------------------------------------------------------|
| `learn`     | `title` (pos), `content` (pos), `--type`, `--confidence`, `--tags <t1> <t2> ...` | Create and persist a lesson.             |
| `apply`     | `title` (pos), `--failed`, `--time-saved MIN`, `--context TXT` | Record an application of a lesson. Exits 1 if not found. |
| `search`    | `query` (pos)                                                   | Print titles matching the query.                       |
| `list`      | (none)                                                          | Print all lesson titles.                               |
| `review`    | `--output PATH`                                                 | Generate a markdown review report; print its path.     |
| `metrics`   | `--format {json,prometheus}`, `--output PATH`                   | Export metrics; print the output path.                 |

`main(argv=None) -> int` returns `0` on success and non-zero on error;
unexpected exceptions are caught and reported to stderr (never a traceback).

Examples:

```bash
leafs-cli learn "Pin by digest" "Use @sha256:..." \
    --type KNOWLEDGE --confidence HIGH --tags infra docker
leafs-cli apply "Pin by digest" --time-saved 25 --context "deploy staging"
leafs-cli search docker
leafs-cli list
leafs-cli review --output ./review.md
leafs-cli metrics --format prometheus --output ./leafs.prom
```

---

## Configuration

Configuration is resolved with a strict precedence:

> **CLI arg  >  environment variable  >  config file  >  built-in default**

### Environment variables

| Variable              | Overrides        |
|-----------------------|------------------|
| `LEAFS_STORE_PATH`    | `store_path`     |
| `LEAFS_LOG_PATH`      | `log_path`       |
| `LEAFS_CONFIG_PATH`   | config file path |

### Config file

By default leaFS looks for `config/leafs_config.yaml` (a documented example
lives at `config/example_config.yaml`). Point elsewhere with
`LEAFS_CONFIG_PATH`.

```yaml
# leaFS Configuration -- see config/example_config.yaml for fully-commented keys
store_path: ./leafs-data
log_path: ./leafs-logs

review:
  stale_threshold_days: 30
  duplicate_similarity_threshold: 0.7
  pattern_min_occurrences: 3

metrics:
  export_formats: [json, prometheus]
  prometheus_path: ./leafs-data/metrics/leafs.prom
  json_path: ./leafs-data/metrics/leafs.json

integration:
  auto_commit: false
  git_repo: null

cli:
  default_lesson_type: KNOWLEDGE
  default_confidence: MEDIUM
  max_search_results: 20
```

| Key                                       | Default                          | Meaning                                            |
|-------------------------------------------|----------------------------------|----------------------------------------------------|
| `store_path`                              | `./leafs-data`                   | Directory for lesson markdown files.              |
| `log_path`                                | `./leafs-logs`                   | Directory for the JSONL application log.          |
| `review.stale_threshold_days`             | `30`                             | Days before an untouched ACTIVE lesson is stale.  |
| `review.duplicate_similarity_threshold`   | `0.7`                            | 0-1 ratio for duplicate detection.                |
| `review.pattern_min_occurrences`          | `3`                              | Min occurrences to surface a recurring pattern.   |
| `metrics.prometheus_path`                 | `./leafs-data/metrics/leafs.prom`| Path written by `export_metrics("prometheus")`.   |
| `metrics.json_path`                       | `./leafs-data/metrics/leafs.json`| Path written by `export_metrics("json")`.         |
| `integration.auto_commit`                 | `false`                          | (Reserved) auto-commit lesson-file changes.       |
| `integration.git_repo`                    | `null`                           | (Reserved) git repo path; null = cwd.             |
| `cli.default_lesson_type`                 | `KNOWLEDGE`                      | Default `LessonType` when `--type` is omitted.    |
| `cli.default_confidence`                  | `MEDIUM`                         | Default `Confidence` when `--confidence` omitted. |
| `cli.max_search_results`                  | `20`                             | Cap on printed search results.                    |

---

## Integration examples

Two runnable, well-commented examples live under `examples/`:

| File                                  | Audience                      | Loop it demonstrates                                               |
|---------------------------------------|-------------------------------|--------------------------------------------------------------------|
| [`examples/agent_integration.py`](../examples/agent_integration.py)   | AI agents / LLM tool-callers  | search-before-acting, learn from outcome, apply + record, export metrics. |
| [`examples/development_workflow.py`](../examples/development_workflow.py) | Dev loops / git hooks / CI   | capture a bugfix, search related work, apply on recurrence, review, export JSON. |

Both use an ephemeral `tempfile` store, so running them never writes to your
working tree:

```bash
python3 examples/agent_integration.py      # exit 0
python3 examples/development_workflow.py   # exit 0
```

---

## Metrics dashboard setup

leaFS exports two formats suitable for dashboards:

### Prometheus (node_exporter textfile collector)

```bash
# one-shot export
leafs-cli metrics --format prometheus --output /var/lib/node_exporter/textfile/leafs.prom
```

Add the textfile collector to node_exporter (`--collector.textfile.directory`
= `/var/lib/node_exporter/textfile`) and the metrics appear in Prometheus.
Scrape on a cron for a live view:

```cron
*/5 * * * * cd /path/to/repo && leafs-cli metrics --format prometheus \
    --output /var/lib/node_exporter/textfile/leafs.prom
```

### JSON

```bash
leafs-cli metrics --format json --output ./leafs.json
```

Useful for ad-hoc dashboards, retro slides, or piping into `jq`:

```bash
jq '{total: .total_lessons, saved_min: .total_time_saved_minutes}' leafs.json
```

### Programmatic

```python
fs = leaFS()
print(fs.get_metrics())                 # dict, in-process
fs.export_metrics("json", "./leafs.json")
fs.export_metrics("prometheus", "./leafs.prom")
```

---

## Contributing

leaFS is stdlib-only and markdown-backed -- please keep it that way. PRs
that add a third-party runtime dependency will be declined unless the value
clearly outweighs the install/lock-in cost.

- **Lessons live as markdown.** New behavior must be reproducible from the
  lesson files alone (no hidden state outside the store + log dirs).
- **Keep the facade thin.** Most callers should only touch `leaFS`. Add new
  capability to the appropriate subsystem, then expose one method on the
  facade.
- **Tests stay independent.** Each test uses `tempfile` for isolation; no
  test should read or write the real `./leafs-data`.
- **Run the suite before pushing:**

  ```bash
  python3 -m pytest tests/ -q
  python3 examples/agent_integration.py
  python3 examples/development_workflow.py
  ```

- **Commit messages** follow Conventional Commits (`feat:`, `fix:`,
  `docs:`, ...).

---

## License

Released under the [MIT License](../LICENSE). Copyright (c) 2026 Assaad.
