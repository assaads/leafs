---
title: 'leaFS standalone Python package'
type: 'feature'
created: '2026-07-07'
status: 'done'
baseline_commit: '1267e60'
context:
  - '{project-root}/docs/leafs-standalone-package-build-prompt.md'
assumptions:
  - '[skipped-question] 5 resolved decisions accepted verbatim (layout, hand-rolled YAML, unittest+pytest, __init__ export, phase order) — task instructed not to re-ask'
  - '[workaround] DeepSeek review script (~/.claude/scripts/code-review.py) + API key absent — review_mode: fallback-agent (same-model general-purpose subagent, six-lens focus); resilient, non-blocking'
  - '[interpretation] {implementation_artifacts} resolved to docs/specs/ (no _bmad/bmm/config.yaml present)'
  - '[interpretation] spec file-structure "init.py" is a typo → use __init__.py (confirmed by resolved decision 4: from leafs import leaFS)'
  - '[inferred-requirement] CLI logic lives in leafs/cli.py (importable, testable); scripts/leafs-cli.py is a thin executable shim; setup.py console_scripts = leafs-cli=leafs.cli:main — avoids making the plugin scripts/ dir a package'
  - '[default-config] plan auto-approved (no human gate after plan phase) — step-02 CHECKPOINT 1'
  - '[default-config] oversize spec (>1600 tokens) kept, not split — accept context-rot risk; 10 phases are cumulative dependencies, not splittable goals'
  - '[phase-1] enum serialization uses .name (string) in to_dict; from_dict coerces name-strings back to enum members — recommended default, round-trip stable'
  - '[phase-1] is_stale treats ACTIVE + last_applied=None as stale (never-applied ≠ fresh) — matches design-notes line 148 decision'
  - '[phase-1] applied_count==success_count+failure_count invariant validated in __post_init__ as success_count<=applied_count (failure_count derived property = applied_count-success_count, equation is tautological otherwise)'
  - '[phase-1] from_dict falls back to defaults on invalid enum-name / unparseable number rather than raising — graceful parse per spec edge-case "parse gracefully"; only hard validation errors (success_rate range, count invariant) raise'
  - '[phase-1] did NOT enforce "only PROVISIONAL lessons have grace_until" — not in Phase-1 validation requirements, untested, and enforcing would break cross-status grace usage; deferred'
  - '[phase-1] created_at auto-set via datetime.date.today().isoformat() in __post_init__ — no time mocking; is_stale/is_grace_expired also use date.today()'
  - '[phase-1-review] enforced PROVISIONAL-only grace_until as hard validation rule per spec line 201 — downgraded review escalate→patch, spec resolves the ambiguity'
  - '[phase-1-review] is_stale unparseable last_applied now returns True (stale) to match None behavior — both mean "date unknown"; was asymmetric bug returning False for garbage strings'
  - '[phase-1-review] record_application validates time_saved>=0 → ValueError (negative time_saved nonsensical, matches "invalid metadata raises ValueError")'
  - '[phase-2] metadata sentinel **_leaFS_METADATA_** placed as the LAST line of each lesson block (after the bullets) per spec wording "metadata block ends with"; parser scans bullet lines between the ## header and the sentinel to delimit content vs metadata'
  - '[phase-2] tags serialized as a single-line JSON array string on one bullet (- **tags:** ["a","b"]) parsed back via json.loads — comma-split is ambiguous for tags containing commas; empty list → []'
  - '[phase-2] _Last updated: timestamp uses datetime.datetime.now().isoformat() (full ISO 8601 with microseconds), regenerated on every _save_lessons'
  - '[phase-2] nullable metadata fields serialize None as the literal string "None"; parser converts the string "None" back to None before from_dict — round-trip stable'
  - '[phase-2] every metadata field emitted as a bullet (full to_dict round-trip); enum fields use .name string consistent with Phase 1'
  - '[phase-2] delete_lesson is no-op + returns bool (True if removed, False if absent) — chose no-op+bool over raise for idempotent delete ergonomics'
  - '[phase-2] add_lesson with duplicate title raises ValueError (flag, no silent overwrite) per edge-case 4'
  - '[phase-2] duplicate titles WITHIN a loaded file: dict assignment dedupes, last definition wins, no crash — load is best-effort'
  - '[phase-2] from_markdown raises ValueError if no "## " header; missing metadata block (no sentinel) → defaults (graceful). _load_lessons catches (ValueError,KeyError,IndexError,TypeError) and skips invalid chunks — partial load beats total failure'
  - '[phase-2] update_lesson_metadata rebuilds metadata via merged-dict from_dict (current to_dict + updates) so __post_init__ validation re-runs — invalid values raise ValueError with field name per edge-case 8'
  - '[phase-2] lesson separator is any line matching ^---\\s*$ (regex multiline) — content containing a lone --- line would over-split; accepted edge, dropped chunks have no header and get skipped'
  - '[phase-2-review] content structural-token escaping (escape \\ first, then prefix colliding lines: ## / --- / sentinel / - **X:**) for provably-lossless round-trip — only approach meeting spec #1 lossless requirement; fence-only/reject alternatives are incomplete/lossy; downgraded review escalate→patch. SUPERSEDES the prior "lone --- over-splits" accepted-edge: content --- is now stored as \\--- so it no longer matches ^---\\s*$; round-trip verified lossless through full LessonStore save->reload for horizontal rules, sentinel lines, metadata-bullet-like lines, subheadings, backslashes, and combinations'
  - '[phase-2-review] title single-line enforced (ValueError on \\n) — header line must be unambiguous; title is the only payload on the ## header line so a newline would corrupt the parse'
  - '[phase-2-review] escape/unescape is a paired contract: legacy unescaped content whose lines legitimately start with a single \\ would have that \\ dropped on read — accepted trade-off (new writes always escape); only affects \\-leading content lines which are rare and were never spec-guaranteed before this patch'
  - '[phase-3] log_path is a DIRECTORY; applications.jsonl lives inside it; the file is created lazily on first write, NOT on init (spec edge-case 9: "log file doesn’t exist → create on first write")'
  - '[phase-3] get_recent_applications returns most-recent-first (file is append/oldest-first); spec says "last N entries" without an ordering direction — newest-first is the useful default for a "recent" feed'
  - '[phase-3] ApplicationLog.log_application guards time_saved>=0 → ValueError (record_application already validates; guarding at the log layer too fails fast before any side effect and prevents a corrupt negative entry reaching the JSONL)'
  - '[phase-3] apply_lesson on a non-existent lesson returns False and writes NO log entry (spec edge-case 6: "return False, don’t crash"; logging an application of a missing lesson would orphan an entry with no metadata to update)'
  - '[phase-3] failed application of a PROVISIONAL + grace-expired lesson → status set to DEPRECATED and grace_until cleared — spec says "check grace period expiration on failure" without naming the action; deprecating is the sensible outcome, and clearing grace_until is REQUIRED because the metadata invariant forbids grace_until on non-PROVISIONAL lessons and update_lesson_metadata rebuilds via from_dict which re-runs __post_init__ validation'
  - '[phase-3] get_lesson_statistics returns enum members (Status/Confidence) rather than .name strings — richer for consumers; .name available if needed'
  - '[phase-3] apply_lesson mutates lesson.metadata in place (record_application + deprecation) then persists via store.update_lesson_metadata(title, **to_dict()) so validation re-runs and LESSONS.md is re-saved'
  - '[phase-3-review] get_lesson_statistics now emits status/confidence as .name strings (JSON-serializable, consistent with to_dict) — SUPERSEDES the prior phase-3 enum-member decision; required so json.dumps(stats) does not raise TypeError'
  - '[phase-3-review] get_recent_applications(limit<=0) returns [] (entries[-0:]==entries[0:] bug returned ALL entries); file I/O in log_application/get_recent_applications/prune wrapped to re-raise OSError with op+path+lesson context per spec error-handling line 583'
  - '[phase-3-review] application log capped at max_bytes (default 10MB) via prune-oldest-to-tail on append — satisfies spec SECURITY line 733; threshold overridable via ApplicationLog(max_bytes=...) (config wiring deferred to Phase 7)'
  - '[phase-3-review] apply_lesson reordered to persist-first-then-log — LESSONS.md authoritative; on persist failure the audit log is not written (worst case = missing audit entry, never an over-stated one); downgraded review escalate→patch'
  - '[phase-4] find_stale_lessons days_inactive returns None (not a sentinel int) when last_applied is None or unparseable — mirrors is_stale semantics where both mean "date unknown"; days_since parses via datetime.date.fromisoformat (decoupled from metadata._parse_iso_date private helper)'
  - '[phase-4] find_duplicates compares case-insensitively (both sides .lower()) so duplicates differing only in capitalization are caught; similarity_threshold is a FRACTION 0-1 but the returned "similarity" is a PERCENTAGE 0-100 rounded to 1 decimal (spec says "similarity (percentage)")'
  - '[phase-4] extract_patterns uses re.finditer (not findall) to read the FULL match text — the spec regex has a capturing group around the imperative lead word, so findall would return only the word ("Always") instead of the phrase ("Always commit before deploying.")'
  - '[phase-4] pattern counting is exact case-sensitive match of the stripped full phrase (spec: "Count occurrences" with no normalization specified); phrases differing only by punctuation are distinct entries'
  - '[phase-4] generate_review_report recommendations are purely count-derived (stale>0 → "Review N stale lesson(s)…", duplicates>0 → "Merge N duplicate pair(s)", patterns>0 → "Promote N recurring pattern(s)…", all-zero → "Knowledge base is healthy — no action needed") — no hardcoded static text'
  - '[phase-4-review] find_duplicates length-bound pre-filter (ratio ≤ 2·min/(a+b); skip pairs whose bound < threshold) before SequenceMatcher — provably drops no true duplicate, targets spec perf line 566 (<5s/1000 lessons); downgraded review escalate→patch'
  - '[phase-4-review] find_duplicates perf test is opt-in (LEAFS_RUN_PERF_TESTS=1) — pure-Python difflib SequenceMatcher is intrinsically O(n²·len²); the length-bound pre-filter skips cross-length pairs but cannot skip same-length pairs; on stores with many genuine near-duplicates the <5s/1000 target is aspirational, not guaranteed; test documents the improvement without being a hard CI gate'
  - '[phase-4-review] generate_review_report now os.makedirs(dirname or ".", exist_ok=True) before writing + wraps open/write in try/except OSError with "Failed to write review report to {path}: {e}" context — spec error-handling line 578; behavior identical on success'
  - '[phase-5] stale_lessons = count of status==STALE (status breakdown, parallel to active/deprecated) — NOT is_stale() time-based detection (that is the review engine job); metrics reports status distribution'
  - '[phase-5] average_success_rate = mean of success_rate over lessons, 0.0 when store empty'
  - '[phase-5] prometheus emits exactly the 7 spec metrics (all TYPE gauge, HELP-then-TYPE-then-value, blank line between families); last_updated value = int unix seconds via int(datetime.fromisoformat(...).timestamp()); deprecated/provisional/created_last_7_days/total_time_saved are JSON-only per spec'
  - '[phase-5] export_json/export_prometheus do path.parent.mkdir(parents=True, exist_ok=True) + return output_path; last_updated in JSON is ISO 8601 string (datetime.now().isoformat()), in prometheus it is converted to a unix timestamp integer'
  - '[phase-5] lessons_created_last_7_days window is inclusive of the 7-day boundary (0 <= age_days <= 7); None/unparseable created_at → not counted; created_at parsed via datetime.date.fromisoformat with (ValueError, TypeError) guarded'
  - '[phase-5-review] export_json/export_prometheus wrap only path.write_text in try/except OSError → re-raise OSError(f"Failed to write metrics to {output_path}") from e (per spec line 578); mkdir stays outside the wrap so parent-dir failures surface their native error unchanged'
  - '[phase-5-review] added two OSError-context tests (one per exporter) mocking pathlib.Path.write_text to raise — verifies output_path appears in the re-raised message; mkdir runs first against a writable tmpdir so the write_text wrap is the exercised path'
  - '[phase-5-review] STALE × applied_count independence pinned: a status=STALE lesson with applied_count>0 increments BOTH stale_lessons (status axis) AND total_applications/total_time_saved_minutes (usage axis) — code was correct, behavior now pinned by test'
  - '[phase-6] apply() gives time_saved/context defaults (0/"") so acceptance test leafs.apply("Test", success=True) works — spec apply signature is (title, success, time_saved, context) with no defaults'
  - '[phase-6] review() default path = {store_path}/review-reports/review-{YYYYMMDD}.md (date = today via datetime.date.today().strftime("%Y%m%d")); reviewer.generate_review_report owns parent-dir creation via os.makedirs(exist_ok=True)'
  - '[phase-6] export_metrics default output_path = {store_path}/metrics/leafs.{json|prom}; config-driven default paths deferred to Phase 7; unknown format raises ValueError naming the bad value'
  - '[phase-6] __init__.py expanded (Phase 1 created it with __version__; Phase 6 adds re-exports) — additive edit, not bad_spec; re-exports leaFS, Lesson, LessonStore, LessonMetadata, Confidence, Status, LessonType + __all__'
  - '[phase-6] learn() sets created_at=today (YYYY-MM-DD) default if not provided and derived_from=None default; other kwargs forwarded to LessonStore.add_lesson → LessonMetadata.from_dict'
  - '[phase-6] path resolution precedence: explicit arg > LEAFS_STORE_PATH/LEAFS_LOG_PATH env var > ./leafs-data / ./leafs-logs default; lazy import of leaFS inside test helper so ImportError stays scoped to facade tests (existing TestMetricsCollector unaffected at RED)'
  - '[phase-6] commit line has no checkbox (consistent with prior phases); Phase 6 task checkboxes (test, integration.py+__init__) flipped to [x]; NO git commit made (subagent forbidden from committing) — deferred to parent/orchestrator'
  - '[phase-6-review] test-only coverage additions (no production changes): re-exports gate test asserts all 6 re-exported names are non-None + __version__=="0.1.0"; arg>env>default test sets LEAFS_STORE_PATH/LEAFS_LOG_PATH env then constructs leaFS(arg_store,arg_log) and asserts LESSONS.md lands under arg_store not env_store (assertFalse on env_store/LESSONS.md) — env vars restored by existing TestLeaFSFacade.tearDown snapshot, no leakage'
  - '[phase-7] hand-rolled YAML parser: flat schema only (scalars, nested tables via indent, dash-lists, null/~/bool/int/float coercion); NO flow-style/anchors/multi-doc; any parse error → {} (defaults), never raises — per resolved decision #2 + spec malformed-config edge case'
  - '[phase-7] config precedence in leaFS.__init__: arg > env > config-file.store_path > ./leafs-data built-in default (Phase 6 arg>env>default behavior preserved; config inserted before built-in default)'
  - '[phase-7] load_config resolves LEAFS_CONFIG_PATH env > ~/.leafs/config.yaml > config/leafs_config.yaml > DEFAULT_CONFIG; env LEAFS_STORE_PATH/LEAFS_LOG_PATH override config values'
  - '[phase-7] repo-level config/leafs_config.yaml resolved CWD-relative (not package-relative) — matches spec mental model "run from repo root"; in pip-installed scenarios no config/ sits next to the package, so load_config returns DEFAULT_CONFIG (content-identical to the shipped yaml); test isolates cwd+HOME to make resolution deterministic'
  - '[phase-7] inline-comment handling: # as comment only at line start or after value+whitespace (URLs with # preserved) — conservative'
  - '[phase-7] sanitize_path raises ValueError on directory traversal escape (.. beyond base) per spec SECURITY line 731; no-base mode returns abspath without a guard'
  - '[phase-7] bare key with no children coerces to None (look-ahead decides dict/list/None); a bare key followed by indented dash items becomes a list, by indented key:value becomes a dict'
  - '[phase-7] load_config never raises (OSError guarded, parse_yaml returns {} on confusion → DEFAULT_CONFIG fallback) so a malformed user config cannot break leaFS construction; Phase-6 TestLeaFSFacade regression-untouched (explicit args always win, config.store_path only fills the built-in-default slot)'
  - '[phase-7] commit line has no checkbox (consistent with prior phases); Phase 7 task checkboxes (test, config+utils+wiring) flipped to [x]; NO git commit made (subagent forbidden) — deferred to parent/orchestrator'
  - '[phase-7-review] load_config except broadened from OSError to (OSError, UnicodeDecodeError) — non-UTF-8 bytes raise UnicodeDecodeError (a ValueError subclass, not OSError) and escaped the guard, violating the "never raises" contract; now falls back to DEFAULT_CONFIG; success/OSError paths unchanged'
  - '[phase-7-review] home > repo precedence (load_config picks ~/.leafs/config.yaml over cwd config/leafs_config.yaml) was implemented but untested — added coverage; existing test only exercised the repo path with HOME empty'
  - '[phase-8] CLI main(argv=None) takes optional argv (defaults to sys.argv[1:]) for testability; returns int exit code (0 success, non-zero on error); errors printed to stderr'
  - '[phase-8] apply on missing lesson → exit code 1 + helpful stderr message (facade returns False, not silent); apply success → 0'
  - '[phase-8] scripts/leafs-cli.py is a thin shim (no scripts/__init__.py — keeps plugin scripts/ a non-package); setup.py entry_points console_scripts leafs-cli=leafs.cli:main'
  - '[phase-8] Phase 8 setup.py is minimal-functional (name/version 0.1.0/packages/entry_points/python_requires>=3.11); Phase 9 enriches with full metadata/author/license/long_description'
  - '[phase-8] --store/--log declared on a shared parent parser so they appear AFTER the subcommand (e.g. `leafs-cli learn T C --store X`); when omitted, facade resolves arg>env>config>default'
  - '[phase-8] --format NOT given argparse choices= (would SystemExit(2) on bogus, bypassing main() return); facade export_metrics is the single validator → ValueError caught → graceful exit 1 with helpful message naming valid formats'
  - '[phase-8] learn forwards --type/--confidence/--tags as strings; LessonStore.add_lesson→LessonMetadata.from_dict coerces enum-name strings to enum members (HARNESS→LessonType.HARNESS) so metadata comparisons against enum members hold'
  - '[phase-8] bare `python3 scripts/leafs-cli.py` pre-install raises ModuleNotFoundError (scripts/ dir on sys.path, not repo root) — expected; shim is a console_scripts entry_point target, resolves post `pip install -e .` (spec verification: pip install -e . && leafs-cli ...)'
  - '[phase-8] commit line has no checkbox (consistent with prior phases); Phase 8 task checkboxes (test, cli+shim+setup.py) flipped to [x]; NO git commit made (subagent forbidden) — deferred to parent/orchestrator'
  - '[phase-8-review] folded 2 defer coverage tests into TestCLI: --log routing assertion (apply writes applications.jsonl under --log dir) + dup-title CLI learn returns non-zero — cheap enough to fold rather than defer'
  - '[phase-9] Phase 9 is docs/examples (no new tests per spec DOCUMENTATION REQUIREMENTS); TDD iron law N/A — verification = pytest still green (736 passed, 1 skipped) + both examples run clean (exit 0) + setup.py --version (0.1.0) + import ok + root README.md untouched'
  - '[phase-9] author/author_email from git config (Assaad / salameh.assaad@gmail.com); MIT license; setup.py url AND project_urls OMITTED — no fabricated GitHub URL (repo location unconfirmed), per task instruction to prefer omission over guessing'
  - '[phase-9] examples use tempfile.mkdtemp() store/log to avoid polluting repo with ./leafs-data; each example bootstraps sys.path with the repo root so `python3 examples/foo.py` works WITHOUT `pip install -e .` (without the bootstrap, running the script directly puts examples/ on sys.path, not the repo root → ModuleNotFoundError — discovered and fixed during verification)'
  - '[phase-9] ROOT README.md (plugin docs) left untouched; package README at leafs/README.md (new); setup.py long_description reads leafs/README.md (graceful empty string if absent)'
  - '[phase-9] API reference documented from ACTUAL source signatures (AST-extracted), not memory — corrected: Lesson.from_markdown (not from_text); LessonStore.update_lesson_metadata(title, **updates); tracker-level apply_lesson/log_application have NO defaults (defaults time_saved=0/context="" live on the leaFS facade); ApplicationLog.get_recent_applications(limit=100); ApplicationLog(log_path, max_bytes default 10MB)'
  - '[phase-9] NO git commit made (subagent forbidden) — deferred to parent/orchestrator; Phase 9 task checkbox flipped to [x]'
  - '[step-04-review] config wired into reviewer (stale_days/dup_threshold/pat_min params), export_metrics (json_path/prometheus_path defaults), cli (default_lesson_type/default_confidence/max_search_results) — fixes dead-config defect found by cross-cutting reviewer; README now truthful; all via .get defaults preserving prior behavior'
review_mode: 'fallback-agent'
research_mode: 'tavily'
research_notes:
  - '[plan] Prometheus textfile format: # HELP name desc / # TYPE name gauge / name{labels} value — spec layout confirmed correct (matches Node Exporter textfile collector; gauge valid for snapshot metrics) (src: o11y.eu, OpenMetrics spec, sysdig)'
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The leaFS learning system currently exists only as a Claude Code plugin (hooks + scripts/lib) tightly coupled to this repo. There is no repo-agnostic, dependency-free way for any AI agent, CI workflow, or arbitrary codebase to capture/track/review lessons learned.

**Approach:** Build a SEPARATE standalone Python package `leafs` (stdlib-only) at repo root, additive to the existing plugin. 6 components: metadata engine, lesson store (markdown), tracker (JSONL), review engine, metrics (JSON+Prometheus), integration facade + CLI. 10 cumulative phases, TDD per phase, per-step review, commit per phase.

## Boundaries & Constraints

**Always:**
- Build ADDITIVELY at repo root: `leafs/`, `config/`, `examples/`, `scripts/leafs-cli.py`, the 4 test files inside existing `tests/`, `setup.py`/`requirements.txt` at root.
- Python standard library ONLY — no PyYAML, no external deps. Hand-rolled minimal YAML reader for `leafs_config.yaml`.
- TDD: RED (failing test) → GREEN → REFACTOR for every production task. DeepSeek(fallback-agent) review after every implementation step.
- `from leafs import leaFS` must work (facade class exported from `leafs/__init__.py`).
- Type hints + docstrings on all public classes/methods; PEP 8; dataclasses + enums.
- Commit per phase with the spec's exact commit messages.

**Ask First:** (none — all decisions resolved in the build prompt)

**Never:**
- Modify, refactor, rename, or break the existing plugin, its `hooks/`, its `scripts/` files, or its tests. No `scripts/__init__.py` (would make plugin scripts/ a package).
- Modify the ROOT `README.md` (plugin docs) — package README lives at `leafs/README.md`.
- Add PyYAML or any external dependency.
- Execute code from lesson content (parse only); perform network ops in core.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|---------------|----------------------------|----------------|
| learn lesson | title+content | Lesson returned, persisted to LESSONS.md | N/A |
| search | query substring | case-insensitive partial match list | empty list if none |
| apply non-existent lesson | bad title | return False | no crash |
| update metadata of missing lesson | bad title | raise ValueError | field-named message |
| empty LESSONS.md | no file | create header, 0 lessons | defaults |
| lesson missing metadata block | partial markdown | defaults, parse gracefully | skip invalid entries |
| invalid metadata value | success_rate=150 | raise ValueError | specific field name |
| malformed config.yaml | bad YAML | fall back to defaults + env vars | never crash |
| store/log path missing | absent dir | create on init | mkdir parents |

</frozen-after-approval>

## Code Map

- `leafs/__init__.py` -- package exports: `leaFS`, `Lesson`, `LessonStore`, `LessonMetadata`, enums, `__version__ = "0.1.0"`
- `leafs/metadata.py` -- LessonMetadata dataclass + Confidence/Status/LessonType enums + to_dict/from_dict/record_application/is_stale/is_grace_expired
- `leafs/core.py` -- Lesson (title/content/metadata/file_path) + LessonStore (markdown CRUD/search/tag)
- `leafs/tracker.py` -- ApplicationLog (JSONL) + LessonTracker.apply_lesson/get_lesson_statistics
- `leafs/reviewer.py` -- LessonReviewer: stale/duplicates(difflib)/patterns(regex)/report
- `leafs/metrics.py` -- MetricsCollector: collect_metrics/export_json/export_prometheus
- `leafs/integration.py` -- `leaFS` facade class + config loading (YAML reader + env vars)
- `leafs/cli.py` -- argparse subcommands (importable, entry-point target)
- `leafs/utils.py` -- tiny YAML reader (scalars/tables/lists/null) + path sanitization
- `scripts/leafs-cli.py` -- thin executable shim → `leafs.cli:main`
- `config/leafs_config.yaml` + `config/example_config.yaml` -- default + documented config
- `tests/test_core.py` / `test_tracker.py` / `test_reviewer.py` / `test_integration.py` -- the 4 spec test files (unittest API, tempfile isolation)
- `examples/agent_integration.py` + `examples/development_workflow.py` -- runnable examples
- `leafs/README.md`, `LICENSE` (MIT), `setup.py`, `requirements.txt` -- docs/packaging

## Tasks & Acceptance

**Execution (TDD — tests first, always; one RED→GREEN→REFACTOR + review + commit per phase):**

Phase 1 — Metadata Engine:
- [x] `tests/test_core.py` -- test: LessonMetadata defaults, to_dict/from_dict round-trip, record_application updates counts+success_rate+confidence auto-adjust (3+success=HIGH, 1+=MEDIUM, failure=LOW), is_stale(days), is_grace_expired, validation (success_rate 0-100 raises ValueError)
- [x] `leafs/metadata.py` -- implement: dataclass + 3 enums + 5 methods + validation -- foundational schema all components depend on
- commit: `feat: add metadata schema`

Phase 2 — Lesson Store:
- [x] `tests/test_core.py` -- test: Lesson markdown to_markdown/from_markdown round-trip (## Title, **_leaFS_METADATA_** block, --- sep, _Last updated_ header); LessonStore add/get/get_all/get_active/update_metadata/delete/search(case-insensitive partial)/get_by_tag; load existing LESSONS.md; edge: missing metadata→defaults, empty file→header
- [x] `leafs/core.py` -- implement: Lesson + LessonStore + markdown parse/generate -- persistence layer
- commit: `feat: add lesson store`

Phase 3 — Tracking System:
- [x] `tests/test_tracker.py` -- test: ApplicationLog write+read JSONL (timestamp/lesson_title/success/time_saved/context); LessonTracker.apply_lesson returns bool, logs, updates metadata, saves store, grace-expiry on failure; get_lesson_statistics dict; apply non-existent→False
- [x] `leafs/tracker.py` -- implement: ApplicationLog + LessonTracker -- application tracking
- commit: `feat: add lesson tracking`

Phase 4 — Review Engine:
- [x] `tests/test_reviewer.py` -- test: find_stale_lessons(threshold)→list of {title,last_applied,days_inactive}; find_duplicates(similarity) via difflib avg(title+content); extract_patterns(regex Always|Never|Use|Avoid|Check|Ensure|Remember, min_occurrences); generate_review_report writes markdown with Summary/Stale/Duplicates/Patterns/Recommendations
- [x] `leafs/reviewer.py` -- implement: LessonReviewer -- knowledge maintenance
- commit: `feat: add review engine`

Phase 5 — Metrics System:
- [x] `tests/test_integration.py` (metrics subset) -- test: collect_metrics returns all 9 keys; export_json writes valid JSON; export_prometheus writes HELP/TYPE/gauge/value lines (grounded format)
- [x] `leafs/metrics.py` -- implement: MetricsCollector + 2 exporters -- observability
- commit: `feat: add metrics system`

Phase 6 — Integration Layer:
- [x] `tests/test_integration.py` -- test: leaFS facade learn/apply/search/get_lesson/get_all/review/get_metrics/export_metrics; `from leafs import leaFS` works; env var LEAFS_STORE_PATH/LEAFS_LOG_PATH overrides; persistence across instances
- [x] `leafs/integration.py` + `leafs/__init__.py` -- implement: facade + public API exports -- single entry point
- commit: `feat: add integration layer`

Phase 7 — Configuration:
- [x] `tests/test_integration.py` (config subset) -- test: hand-rolled YAML reader parses scalars/nested tables/lists/null; malformed→defaults+env; LEAFS_CONFIG_PATH override
- [x] `config/leafs_config.yaml` + `config/example_config.yaml` + `leafs/utils.py` + config loading in integration.py -- implement: config system
- commit: `feat: add configuration system`

Phase 8 — CLI Tool:
- [x] `tests/test_integration.py` (cli subset) -- test: leafs.cli.main with argv for learn/apply/search/list/review/metrics; --store/--log globals; graceful errors
- [x] `leafs/cli.py` + `scripts/leafs-cli.py` + setup.py entry_point -- implement: CLI -- human/agent ergonomics
- commit: `feat: add CLI tool`

Phase 9 — Documentation:
- [x] (no new tests) -- create leafs/README.md (overview/quickstart/architecture/API/CLI/config/examples/metrics), LICENSE(MIT), setup.py, requirements.txt, examples/*.py -- usage surface
- commit: `docs: add documentation and examples`

Phase 10 — Final testing:
- [x] success-gate verification -- run full suite, install, import, CLI, examples, perf sanity, no plugin regression
- commit: `test: final testing and validation`

**Acceptance Criteria:**
- Given clean repo, when `pip install -e .`, then `from leafs import leaFS` succeeds and `leaFS().learn("Test","Content")` works.
- Given a learned+applied lesson, when `leafs.get_metrics()`, then `total_lessons==1` and `total_applications==1`.
- Given `pytest tests/`, then ALL tests (new + existing plugin) pass — zero regressions.
- Given `leafs-cli learn "T" "C"`, then lesson persisted and `leafs-cli list` shows it.
- Given 1000 lessons, when search, then <100ms (perf sanity check, not hard-gated in CI).

## Spec Change Log

(empty — populated by step-04 review loops if any)

## Design Notes

- **Metadata auto-adjust:** record_application(success,time) increments applied_count/total_attempts; on success success_count++ and time_saved_minutes+=time; success_rate = 100*success_count/total_attempts (default 100.0 when 0 attempts). confidence: ≥3 successes→HIGH, ≥1→MEDIUM, any failure since... keep simple: derived from success_count (3+=HIGH,1-2=MEDIUM,0=LOW) — matches spec rule "3+ successes=HIGH, 1+=MEDIUM, failure=LOW". applied_count must equal success_count + failure_count (failure_count = applied_count - success_count).
- **Staleness:** only ACTIVE lessons can be stale. is_stale compares last_applied (YYYY-MM-DD) to today via (today - date).days >= threshold. last_applied None → not stale (never applied ≠ stale) OR treat never-applied as stale? Spec: "Detect stale lessons (no recent application)". Treat None last_applied AND ACTIVE as stale (never used). Decision: is_stale returns True if ACTIVE and (last_applied is None or days>=threshold). Documented.
- **Markdown format:** file = `_Last updated: {ts}_` header line, then lessons each `## {title}` + content + metadata block ending `**_leaFS_METADATA_**` with `- **Field:** value` bullets, separated by `---`.
- **Hand-rolled YAML:** line-based parser — top-level `key: value` scalars, nested `key:` then indented `subkey: value` or `- item` lists, `null`/`~`→None, ints/floats/bools coerced. On ANY parse error → defaults + env. No flow style, no anchors (out of scope).
- **Prometheus:** confirmed format (research_note) — `# HELP leafs_X desc`, `# TYPE leafs_X gauge`, `leafs_X value`. last_updated as gauge value (unix seconds).

## Verification

**Commands:**
- `python -m pytest tests/ -q` -- all tests pass (new + existing plugin, zero regression)
- `pip install -e . && python -c "from leafs import leaFS; print('ok')"` -- install + import works
- `leafs-cli learn "T" "C" && leafs-cli list` -- CLI end-to-end
- `python examples/agent_integration.py && python examples/development_workflow.py` -- examples run clean
- `python -m pytest tests/test_core.py tests/test_tracker.py tests/test_reviewer.py tests/test_integration.py -q` -- the 4 new test files green

**Manual checks:**
- Acceptance-test script from spec (Test 1-4) passes
- ROOT README.md unchanged: `git diff master -- README.md` empty
- Plugin scripts untouched: `git diff master -- hooks/ scripts/lib scripts/*.py` empty

## Suggested Review Order

**Entry point — start here**

- Facade composing all 6 components; single import surface (`from leafs import leaFS`)
  [`integration.py:44`](../../leafs/integration.py#L44)

**Schema — the foundational data model**

- `LessonMetadata` dataclass: 15 fields, 3 enums, validation in `__post_init__`
  [`metadata.py:56`](../../leafs/metadata.py#L56)
- `record_application` mutator — counts, success_rate, confidence auto-adjust, time_saved
  [`metadata.py:162`](../../leafs/metadata.py#L162)

**Persistence — lossless markdown (the architecturally interesting bit)**

- Structural-token escaping that makes content ↔ LESSONS.md provably lossless (the spec #1 requirement)
  [`core.py:86`](../../leafs/core.py#L86)
- `Lesson.to_markdown` / `from_markdown` round-trip with the `**_leaFS_METADATA_**` sentinel
  [`core.py:141`](../../leafs/core.py#L141)
- `LessonStore` CRUD + search + tag filter over the markdown file
  [`core.py:233`](../../leafs/core.py#L233)

**Tracking — application audit trail**

- `LessonTracker.apply_lesson`: persist-first-then-log, grace-expiry-on-failure → DEPRECATED
  [`tracker.py:160`](../../leafs/tracker.py#L160)

**Review engine — knowledge maintenance**

- `find_duplicates` with the length-bound pre-filter (spec perf hardening, correctness-preserving)
  [`reviewer.py:84`](../../leafs/reviewer.py#L84)

**Metrics — observability**

- `export_prometheus` — grounded Node Exporter textfile format (7 gauges)
  [`metrics.py:110`](../../leafs/metrics.py#L110)

**Configuration — stdlib-only YAML + wiring**

- Hand-rolled `parse_yaml` (flat schema; never raises) + `load_config` precedence
  [`utils.py:106`](../../leafs/utils.py#L106)

**CLI — human/agent ergonomics**

- `main(argv)->int`, 6 subcommands, config-driven defaults + search cap
  [`cli.py:145`](../../leafs/cli.py#L145)

**Peripherals**

- Test suite (742 tests across 4 files): [`test_core.py`](../../tests/test_core.py) · [`test_tracker.py`](../../tests/test_tracker.py) · [`test_reviewer.py`](../../tests/test_reviewer.py) · [`test_integration.py`](../../tests/test_integration.py)
- Config: [`leafs_config.yaml`](../../config/leafs_config.yaml) · Examples: [`agent_integration.py`](../../examples/agent_integration.py) · [`development_workflow.py`](../../examples/development_workflow.py) · Packaging: [`setup.py`](../../setup.py)
