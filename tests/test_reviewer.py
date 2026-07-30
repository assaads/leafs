"""Tests for leaFS standalone package -- review engine (Phase 4).

LessonReviewer: find_stale_lessons, find_duplicates, extract_patterns,
generate_review_report. Strict TDD -- these tests were written FIRST and
drive the implementation in leafs/reviewer.py.
"""

import os
import re
import shutil
import tempfile
import time
import unittest
from datetime import date, timedelta

from leafs.core import LessonStore
from leafs.reviewer import LessonReviewer


def _days_ago(n: int) -> str:
    """Return YYYY-MM-DD string for n days before today."""
    return (date.today() - timedelta(days=n)).isoformat()


class _ReviewerTestBase(unittest.TestCase):
    """Shared harness: tempdir-backed LessonStore + reviewer per test."""

    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="leafs-review-test-")
        self.store = LessonStore(self.tmpdir)
        self.reviewer = LessonReviewer(self.store)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)


class TestFindStaleLessons(_ReviewerTestBase):
    """find_stale_lessons: threshold sensitivity + days_inactive correctness."""

    def test_recent_lesson_not_stale(self):
        self.store.add_lesson(
            "Fresh", "body", last_applied=_days_ago(5)
        )
        stale = self.reviewer.find_stale_lessons(days_threshold=30)
        self.assertEqual(stale, [])

    def test_old_lesson_is_stale_with_correct_days_inactive(self):
        self.store.add_lesson(
            "Old", "body", last_applied=_days_ago(40)
        )
        stale = self.reviewer.find_stale_lessons(days_threshold=30)
        self.assertEqual(len(stale), 1)
        info = stale[0]
        self.assertEqual(info["title"], "Old")
        self.assertEqual(info["last_applied"], _days_ago(40))
        self.assertGreaterEqual(info["days_inactive"], 40)

    def test_never_applied_lesson_is_stale_with_none_days(self):
        # default last_applied is None -> is_stale True
        self.store.add_lesson("Never", "body")
        stale = self.reviewer.find_stale_lessons(days_threshold=30)
        self.assertEqual(len(stale), 1)
        info = stale[0]
        self.assertEqual(info["title"], "Never")
        self.assertIsNone(info["last_applied"])
        self.assertIsNone(info["days_inactive"])

    def test_threshold_lowering_flips_a_borderline_lesson_to_stale(self):
        self.store.add_lesson(
            "Border", "body", last_applied=_days_ago(10)
        )
        # 30-day threshold: not stale
        self.assertEqual(self.reviewer.find_stale_lessons(30), [])
        # 5-day threshold: now stale
        stale = self.reviewer.find_stale_lessons(5)
        self.assertEqual(len(stale), 1)
        self.assertEqual(stale[0]["title"], "Border")

    def test_non_active_lesson_is_never_stale(self):
        self.store.add_lesson(
            "Deprecated",
            "body",
            last_applied=_days_ago(40),
            status="DEPRECATED",
        )
        self.assertEqual(self.reviewer.find_stale_lessons(30), [])

    def test_only_stale_subset_returned_among_mixed(self):
        self.store.add_lesson("Fresh", "b", last_applied=_days_ago(1))
        self.store.add_lesson("StaleA", "b", last_applied=_days_ago(50))
        self.store.add_lesson("StaleB", "b", last_applied=_days_ago(100))
        titles = {s["title"] for s in self.reviewer.find_stale_lessons(30)}
        self.assertEqual(titles, {"StaleA", "StaleB"})


class TestFindDuplicates(_ReviewerTestBase):
    """find_duplicates: difflib avg(title+content), threshold behavior."""

    def test_very_similar_pair_returned_dissimilar_not(self):
        self.store.add_lesson(
            "Always commit before deploying",
            "Always commit before deploying. It saves time.",
        )
        self.store.add_lesson(
            "Always commit before deploy",
            "Always commit before deploying. It saves time.",
        )
        self.store.add_lesson(
            "Database indexing", "Use indexes on foreign keys."
        )
        dups = self.reviewer.find_duplicates(similarity_threshold=0.7)
        # exactly one duplicate pair (the two similar lessons)
        self.assertEqual(len(dups), 1)
        pair = dups[0]
        titles = {pair["lesson1"], pair["lesson2"]}
        self.assertEqual(
            titles, {"Always commit before deploying", "Always commit before deploy"}
        )
        # similarity is a percentage 0-100
        self.assertGreaterEqual(pair["similarity"], 70.0)
        self.assertLessEqual(pair["similarity"], 100.0)

    def test_raise_threshold_drops_marginal_pairs(self):
        self.store.add_lesson(
            "Always commit before deploying",
            "Always commit before deploying. It saves time.",
        )
        self.store.add_lesson(
            "Always commit before deploy",
            "Always commit before deploying. It saves time.",
        )
        # threshold 0.99 -> the near-duplicates no longer qualify
        self.assertEqual(
            self.reviewer.find_duplicates(similarity_threshold=0.99), []
        )

    def test_empty_store_yields_no_duplicates(self):
        self.assertEqual(self.reviewer.find_duplicates(0.7), [])

    # ---- length-bound pre-filter correctness (Patch 2) ------------------

    def test_pre_filter_keeps_highly_similar_pair(self):
        # Two lessons with distinct but similar titles + identical content
        # (similarity well above threshold) must survive the length-bound
        # pre-filter and still be returned.
        self.store.add_lesson(
            "Always commit before deploying",
            "Always commit before deploying. It saves time.",
        )
        self.store.add_lesson(
            "Always commit before deploy",
            "Always commit before deploying. It saves time.",
        )
        dups = self.reviewer.find_duplicates(similarity_threshold=0.7)
        self.assertEqual(len(dups), 1)
        pair = dups[0]
        titles = {pair["lesson1"], pair["lesson2"]}
        self.assertEqual(
            titles,
            {"Always commit before deploying", "Always commit before deploy"},
        )
        # similarity well above threshold
        self.assertGreater(pair["similarity"], 70.0)

    def test_pre_filter_still_excludes_dissimilar_pair(self):
        # A dissimilar pair must still be excluded (pre-filter or not).
        self.store.add_lesson(
            "Deploy Safely", "Always commit before deploying."
        )
        self.store.add_lesson(
            "Database Indexing", "Use indexes on foreign keys."
        )
        dups = self.reviewer.find_duplicates(similarity_threshold=0.7)
        self.assertEqual(dups, [])

    @unittest.skipUnless(
        bool(os.environ.get("LEAFS_RUN_PERF_TESTS")),
        "perf sanity (opt-in: set LEAFS_RUN_PERF_TESTS=1 to run)",
    )
    def test_find_duplicates_perf_for_300_lessons(self):
        # Lightweight perf sanity (spec line 566: <5s/1000 lessons). Opt-in
        # (LEAFS_RUN_PERF_TESTS=1) so it never flakes CI. Data has a bimodal
        # length distribution (270 short + 30 long) so the length-bound
        # pre-filter skips cross-length pairs. Measured ~1s on dev hardware.
        for n in range(270):
            self.store.add_lesson(
                f"S{n}", chr(97 + n % 26) * (8 + n % 12)
            )
        for n in range(30):
            self.store.add_lesson(
                f"L{n}", chr(97 + n % 26) * (200 + n % 50)
            )
        start = time.perf_counter()
        self.reviewer.find_duplicates(similarity_threshold=0.7)
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 5.0, f"find_duplicates took {elapsed:.2f}s")

    # ---- case-insensitive duplicate detection (Patch 3) -----------------

    def test_case_insensitive_titles_still_detected_as_duplicate(self):
        # Titles differ ONLY in case; content identical -> must be detected
        # as a duplicate (case-insensitive comparison is implemented but was
        # previously untested).
        self.store.add_lesson("Deploy Safely", "Always commit before deploying.")
        self.store.add_lesson("deploy safely", "Always commit before deploying.")
        dups = self.reviewer.find_duplicates(similarity_threshold=0.7)
        self.assertEqual(len(dups), 1)
        pair = dups[0]
        titles = {pair["lesson1"], pair["lesson2"]}
        self.assertEqual(titles, {"Deploy Safely", "deploy safely"})
        self.assertEqual(pair["similarity"], 100.0)


class TestExtractPatterns(_ReviewerTestBase):
    """extract_patterns: imperative-phrase regex + min_occurrences filter."""

    def test_phrase_meeting_threshold_returned_with_count(self):
        phrase = "Always commit before deploying."
        for title in ("L1", "L2", "L3"):
            self.store.add_lesson(title, f"{phrase} It helps.")
        pats = self.reviewer.extract_patterns(min_occurrences=3)
        matched = [p for p in pats if p["pattern"] == phrase]
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0]["occurrences"], 3)

    def test_phrase_below_threshold_excluded(self):
        phrase = "Never deploy on Fridays."
        # only 2 occurrences, threshold 3 -> excluded
        self.store.add_lesson("A", phrase)
        self.store.add_lesson("B", phrase)
        self.store.add_lesson("C", "Use indexes on foreign keys.")
        pats = self.reviewer.extract_patterns(min_occurrences=3)
        self.assertNotIn(phrase, [p["pattern"] for p in pats])

    def test_results_sorted_by_occurrences_desc(self):
        common = "Always commit before deploying."
        rare = "Avoid merging without tests."
        # common appears 4 times, rare 3 times
        for t in ("A", "B", "C", "D"):
            self.store.add_lesson(t, common)
        for t in ("E", "F", "G"):
            self.store.add_lesson(t, rare)
        pats = self.reviewer.extract_patterns(min_occurrences=3)
        counts = [p["occurrences"] for p in pats]
        self.assertEqual(counts, sorted(counts, reverse=True))
        self.assertGreater(counts[0], counts[-1])


class TestGenerateReviewReport(_ReviewerTestBase):
    """generate_review_report: file written, format, seeded data, recommendations."""

    def _seed_rich_store(self) -> None:
        # one stale lesson
        self.store.add_lesson(
            "Stale Lesson", "body", last_applied=_days_ago(60)
        )
        # two near-duplicate lessons
        self.store.add_lesson(
            "Always commit before deploying",
            "Always commit before deploying. It saves time.",
        )
        self.store.add_lesson(
            "Always commit before deploy",
            "Always commit before deploying. It saves time.",
        )
        # recurring imperative pattern across 3 lessons
        phrase = "Always commit before deploying."
        self.store.add_lesson("P1", phrase)
        self.store.add_lesson("P2", phrase)
        self.store.add_lesson("P3", phrase)

    def test_returns_output_path_and_writes_file(self):
        out = os.path.join(self.tmpdir, "report.md")
        ret = self.reviewer.generate_review_report(out)
        self.assertEqual(ret, out)
        self.assertTrue(os.path.isfile(out))

    def test_report_creates_missing_parent_dirs(self):
        # output_path's parent dir does not exist yet -> generate_review_report
        # must auto-create it (os.makedirs exist_ok=True) and write the file.
        nested = os.path.join(self.tmpdir, "nested", "subdir", "report.md")
        self.assertFalse(os.path.exists(os.path.dirname(nested)))
        ret = self.reviewer.generate_review_report(nested)
        self.assertEqual(ret, nested)
        self.assertTrue(os.path.isfile(nested))
        with open(nested, "r") as f:
            text = f.read()
        self.assertIn("# leaFS Review Report", text)

    def test_report_contains_title_timestamp_and_all_sections(self):
        out = os.path.join(self.tmpdir, "report.md")
        self.reviewer.generate_review_report(out)
        with open(out, "r") as f:
            text = f.read()
        self.assertIn("# leaFS Review Report", text)
        self.assertIn("**Generated:**", text)
        self.assertIn("## Summary", text)
        self.assertIn("## Stale Lessons", text)
        self.assertIn("## Potential Duplicates", text)
        self.assertIn("## Recurring Patterns", text)
        self.assertIn("## Recommendations", text)

    def test_report_reflects_seeded_findings(self):
        self._seed_rich_store()
        out = os.path.join(self.tmpdir, "report.md")
        self.reviewer.generate_review_report(out)
        with open(out, "r") as f:
            text = f.read()
        # stale lesson title surfaces
        self.assertIn("Stale Lesson", text)
        # duplicate pair surfaces (both titles)
        self.assertIn("Always commit before deploying", text)

    def test_report_renders_recurring_pattern_days_and_similarity(self):
        # Completeness: assert the seeded recurring phrase renders in the
        # Recurring Patterns section, a days_inactive value renders for the
        # stale row, and a similarity percentage renders for a duplicate pair.
        self._seed_rich_store()
        out = os.path.join(self.tmpdir, "report.md")
        self.reviewer.generate_review_report(out)
        with open(out, "r") as f:
            text = f.read()

        # (a) seeded recurring phrase appears in the Recurring Patterns section
        patterns_section = text.split("## Recurring Patterns", 1)[1]
        # isolate to patterns section (stop at the next ## section header)
        patterns_body = patterns_section.split("\n##", 1)[0]
        self.assertIn("Always commit before deploying.", patterns_body)

        # (b) days_inactive value renders for the stale row (Stale Lesson is
        # 60 days old -> an integer days-inactive value appears)
        self.assertRegex(text, r"days inactive: \d+")

        # (c) a similarity percentage renders for a duplicate pair
        self.assertRegex(text, r"similarity: \d+(?:\.\d+)?%")

    def test_recommendations_derived_from_counts(self):
        self._seed_rich_store()
        out = os.path.join(self.tmpdir, "report.md")
        self.reviewer.generate_review_report(out)
        with open(out, "r") as f:
            text = f.read()
        # Recommendations section is between its header and EOF
        recs = text.split("## Recommendations", 1)[1]
        # at least one stale lesson -> recommendation should mention stale
        self.assertIn("stale", recs.lower())
        # one duplicate pair -> recommendation should mention merge/duplicate
        self.assertTrue(
            "merge" in recs.lower() or "duplicate" in recs.lower(),
            f"expected merge/duplicate recommendation, got: {recs!r}",
        )

    def test_empty_store_report_does_not_crash(self):
        out = os.path.join(self.tmpdir, "empty.md")
        self.reviewer.generate_review_report(out)
        self.assertTrue(os.path.isfile(out))
        with open(out, "r") as f:
            text = f.read()
        # summary present, lists empty -- no crash is the main assertion
        self.assertIn("## Summary", text)
        # zero totals reflected somewhere in the summary section
        summary = text.split("## Summary", 1)[1].split("##", 1)[0]
        self.assertIn("0", summary)


class TestFindDuplicatesLSH(_ReviewerTestBase):
    """LSH path must return a subset of the exact scan, identical for surfaced pairs."""

    def _bulk(self, n: int, prefix: str) -> None:
        for i in range(n):
            self.store.add_lesson(f"{prefix}-{i}", f"lesson body number {i} " * 5)

    def test_known_duplicates_are_found(self) -> None:
        self.store.add_lesson("Dup", "Always check the config file before deploy")
        self.store.add_lesson("Dup2", "Always check the config file before deploy")
        dups = self.reviewer.find_duplicates(0.7)
        pairs = {(d["lesson1"], d["lesson2"]) for d in dups}
        self.assertIn(("Dup", "Dup2"), pairs)

    def test_lsh_subset_of_exact(self) -> None:
        # Build a small corpus with one known near-dup pair.
        self.store.add_lesson("A", "configure the database connection pool carefully")
        self.store.add_lesson("B", "configure the database connection pool carefully")
        self._bulk(20, "filler")
        lsh_results = self.reviewer.find_duplicates(0.7)
        # Every pair LSH returns must have similarity >= threshold (confirmed
        # by exact ratio), i.e. no false positives.
        for d in lsh_results:
            self.assertGreaterEqual(d["similarity"] / 100.0, 0.7)

    def test_near_dup_word_substitution_is_found(self) -> None:
        # Regression (review findings #1/#5): a near-duplicate whose averaged
        # difflib ratio is ~0.84 (a real duplicate) but whose WORD-shingle
        # Jaccard is ~0.25 -- below the LSH threshold. Word-shingle MinHash
        # silently dropped this pair ~95% of the time; char-shingle MinHash
        # tracks the char-level ratio (Jaccard ~0.51) and finds it reliably.
        self.store.add_lesson(
            "Always check the config file", "Always check the config file"
        )
        self.store.add_lesson(
            "Always verify the config file", "Always verify the config file"
        )
        dups = self.reviewer.find_duplicates(0.7)
        pairs = {(d["lesson1"], d["lesson2"]) for d in dups}
        self.assertIn(
            ("Always check the config file", "Always verify the config file"), pairs
        )


@unittest.skipUnless(
    bool(os.environ.get("LEAFS_RUN_PERF_TESTS")),
    "perf (opt-in: set LEAFS_RUN_PERF_TESTS=1 to run)",
)
class TestFindDuplicatesPerfLSH(_ReviewerTestBase):
    def test_1000_lessons_under_5_seconds(self) -> None:
        # 1000 lessons with distinct content: the per-lesson index is woven
        # into every token so char-shingles are essentially unique per lesson
        # (few spurious LSH collisions) -- the common case for a real lesson
        # store (mostly-distinct lessons, occasional near-duplicates). One
        # planted near-duplicate of L500 (identical body) proves candidates
        # surface and exact-confirm. See [t4-perf-fixture].
        def _body(i: int) -> str:
            return f"lesson {i}: " + " ".join(f"x{i}{c}{i}" for c in "abcdefgh")

        for i in range(1000):
            self.store.add_lesson(f"L{i}", _body(i))
        self.store.add_lesson("L500-dup", _body(500))
        start = time.perf_counter()
        dups = self.reviewer.find_duplicates(0.7)
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 5.0, f"find_duplicates took {elapsed:.2f}s")
        pairs = {(d["lesson1"], d["lesson2"]) for d in dups}
        self.assertIn(("L500", "L500-dup"), pairs)

    def test_denser_corpus_under_5_seconds(self) -> None:
        # Denser than the sparse 1000-fixture: shared sentence structure yields
        # many candidate pairs (~11k for 150 lessons) that the exact ratio then
        # confirms/rejects -- exercises the confirmation step the sparse fixture
        # sidesteps. Still comfortably under <5s. (#6)
        def _body(i: int) -> str:
            return (
                f"always review the merge request carefully before approving "
                f"batch {i} item {i}"
            )

        for i in range(150):
            self.store.add_lesson(f"D{i}", _body(i))
        self.store.add_lesson("D10-dup", _body(10))
        start = time.perf_counter()
        dups = self.reviewer.find_duplicates(0.7)
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 5.0, f"find_duplicates took {elapsed:.2f}s")
        pairs = {(d["lesson1"], d["lesson2"]) for d in dups}
        self.assertIn(("D10", "D10-dup"), pairs)


class TestFindDuplicatesPerfSmoke(_ReviewerTestBase):
    """Non-gated perf smoke (review #6): runs in EVERY CI run (no
    ``LEAFS_RUN_PERF_TESTS`` gate) so a gross find_duplicates regression is
    caught even when the opt-in perf tests are skipped. Lighter than the gated
    1000-lesson test to avoid CI flakiness."""

    def test_150_distinct_under_2_seconds_with_dup_found(self) -> None:
        def _body(i: int) -> str:
            return f"lesson {i}: " + " ".join(f"y{i}{c}{i}" for c in "abcdef")

        for i in range(150):
            self.store.add_lesson(f"S{i}", _body(i))
        self.store.add_lesson("S50-dup", _body(50))
        start = time.perf_counter()
        dups = self.reviewer.find_duplicates(0.7)
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 2.0, f"smoke find_duplicates took {elapsed:.2f}s")
        pairs = {(d["lesson1"], d["lesson2"]) for d in dups}
        self.assertIn(("S50", "S50-dup"), pairs)


if __name__ == "__main__":
    unittest.main()
