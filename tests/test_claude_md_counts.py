"""A count CLAUDE.md states about the code matches the code, and a new count cannot be added without saying how it is checked
(scripts/check_claims.py, owner approved 2026-12-22).

Review found a stale count in CLAUDE.md again and again and no check ever did: b5f9a5a, c6afef7 and 9c7a3af each recounted
what the commit before had left stale. This test runs the fast part of the check on the real CLAUDE.md and on edited copies of
it, so it fails on a stale number, on a count phrase nobody registered and on a phrase that moved, each with the message that
names the fix. The slow runner (`--slow`, claims measured against old commits) is tested on a throwaway repository.

Prove it on the past: export the files of a commit before a recount and point the check at them,
    git archive <commit> CLAUDE.md scripts tests | tar -x -C <folder>
    KIT_CLAIMS_ROOT=<folder> python scripts/check_claims.py
(the same override works for this module: `KIT_CLAIMS_ROOT=<folder> python -m unittest test_claude_md_counts`).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(HERE))
import check_claims as cc  # noqa: E402
from git_env import run_git  # noqa: E402

CHECK = SCRIPTS / "check_claims.py"
REAL_TEXT = cc.read_text(cc.ROOT, "CLAUDE.md")
PHRASE = "the module (23 tests) gives"  # a fast claim at HEAD; the tests below edit the number


def run_check(root: Path | None, *args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "KIT_CLAIMS_ROOT"}
    if root is not None:
        env["KIT_CLAIMS_ROOT"] = str(root)
    return subprocess.run([sys.executable, str(CHECK), *args], capture_output=True, text=True, encoding="utf-8", env=env)


def make_tree(base: Path, claude: str = REAL_TEXT) -> Path:
    """A folder with what the fast check reads: CLAUDE.md, the runner's comments, the test modules and the fixtures."""
    (base / "scripts").mkdir(parents=True)
    (base / "tests" / "fixtures").mkdir(parents=True)
    (base / "CLAUDE.md").write_bytes(claude.encode("utf-8"))
    shutil.copy(cc.ROOT / "scripts" / "run_tests.py", base / "scripts")
    for path in (cc.ROOT / "tests").iterdir():
        if path.is_file():
            shutil.copy(path, base / "tests")
    for path in (cc.ROOT / "tests" / "fixtures").iterdir():
        if path.is_file():
            shutil.copy(path, base / "tests" / "fixtures")
    return base


class RealTextTest(unittest.TestCase):
    def test_every_count_in_claude_md_matches_the_code(self) -> None:
        self.assertEqual([], cc.claim_problems(REAL_TEXT))

    def test_the_measured_seconds_comments_name_the_current_count(self) -> None:
        self.assertEqual([], cc.measured_problems())

    def test_every_historical_slot_has_a_repro_and_a_known_metric(self) -> None:
        """The default check only needs a historical claim to be registered with the command that reproduces it."""
        historical = 0
        for claim in cc.CLAIMS:
            slots = claim.phrase.count(cc.SLOT)
            values = claim.fast(cc.ROOT)
            self.assertEqual(slots, len(values), claim.phrase)
            for index, value in enumerate(values):
                if value is not None:
                    continue
                historical += 1
                repro = claim.repro[index]
                self.assertIsInstance(repro, cc.Repro, f"{claim.phrase} slot {index + 1}")
                self.assertIn(repro.metric.partition(":")[0], ("failures", "test", "lines"))
                self.assertTrue((cc.ROOT / "tests" / (repro.module + ".py")).is_file(), repro.module)
        self.assertGreater(historical, 5)

    def test_the_static_test_count_is_what_unittest_loads_for_every_module_the_registry_names(self) -> None:
        """A1: a module that makes tests another way (generated methods, load_tests) is not counted right by `count_tests`;
        the failure names the module. Fix: register its count with a function that asks unittest, or drop the claim."""
        modules = cc.counted_modules(cc.ROOT)
        sys.path.insert(0, str(cc.ROOT / "tests"))
        try:
            for name in sorted(modules):
                loaded = unittest.defaultTestLoader.loadTestsFromName(name).countTestCases()
                self.assertEqual(loaded, cc.count_tests(cc.ROOT, name), f"{name}: unittest loads {loaded} tests, the AST count differs")
        finally:
            sys.path.remove(str(cc.ROOT / "tests"))


class DetectorTest(unittest.TestCase):
    def problems(self, text: str) -> list[str]:
        return cc.claim_problems(text)

    def test_a_stale_count_names_the_line_the_phrase_the_stated_and_the_computed_value(self) -> None:
        text = REAL_TEXT.replace(PHRASE, "the module (24 tests) gives")
        self.assertNotEqual(text, REAL_TEXT)
        problems = self.problems(text)
        self.assertEqual(1, len(problems), problems)
        line = REAL_TEXT.count("\n", 0, REAL_TEXT.index(PHRASE)) + 1
        for part in (f"CLAUDE.md line {line}", "the module (24 tests) gives", "states 24", "has 23", "Fix:"):
            self.assertIn(part, problems[0])

    def test_a_new_count_phrase_fails_and_the_message_names_the_fix(self) -> None:
        for sentence in ("The module has 99 tests.", "It runs 12 subtests.", "There are 7 layouts here.", "Found 3 mutants.",
                         "That is 4 of 9 cases.", "the run gave failures=3", "It gave 3 errors.", "All 10 are caught, 9 mutants run."):
            with self.subTest(sentence=sentence):
                problems = self.problems(REAL_TEXT + "\n" + sentence + "\n")
                self.assertTrue(problems, "an unregistered count passed")
                self.assertIn("CLAIMS entry", problems[0])
                self.assertIn("NOT_CODE", problems[0])
                self.assertIn("scripts/check_claims.py", problems[0])

    def test_a_number_not_next_to_a_counted_noun_is_not_a_count(self) -> None:
        self.assertEqual([], self.problems(REAL_TEXT + "\nVersion 2.1.353 of 2026-12-22, port 8080, 3 files, PR #16, commit 60f3895.\n"))

    def test_a_registered_phrase_that_moved_is_reported(self) -> None:
        problems = self.problems(REAL_TEXT.replace(PHRASE, "the module (23 tests) now gives"))
        self.assertTrue(any("registered phrase not in CLAUDE.md" in p and "the module ({n} tests) gives" in p and "edit the phrase" in p for p in problems), problems)

    def test_a_not_code_phrase_that_moved_is_reported(self) -> None:
        problems = self.problems(REAL_TEXT.replace("over 90 days", "over 91 days"))
        self.assertTrue(any("NOT_CODE phrase not in CLAUDE.md" in p and "over 90 days" in p for p in problems), problems)

    def test_a_claim_with_a_slot_that_is_neither_computed_nor_reproducible_is_a_registry_error(self) -> None:
        claim = cc.Claim("the module ({n} tests) gives", lambda root: (None,), "nothing")
        problems = cc.claim_problems(REAL_TEXT, claims=(claim,), not_code={})
        self.assertTrue(any("registry error" in p and "neither a computed value nor a Repro" in p for p in problems), problems)

    def test_the_other_historical_numbers_of_a_phrase_are_not_compared_with_the_files(self) -> None:
        """A slot measured against an old commit is not a count of HEAD: changing it is for `--slow` to find."""
        text = REAL_TEXT.replace("failures=25 against 5443f32", "failures=26 against 5443f32")
        self.assertNotEqual(text, REAL_TEXT)
        self.assertEqual([], self.problems(text))


class MeasuredCommentTest(unittest.TestCase):
    def tree(self, comment: str, tests: int = 3) -> Path:
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        (base / "scripts").mkdir()
        (base / "tests").mkdir()
        (base / "scripts" / "run_tests.py").write_text(f'MEASURED_SECONDS = {{\n    "test_x": 1.0,  # {comment}\n}}\n', encoding="utf-8")
        body = "import unittest\nclass A(unittest.TestCase):\n" + "".join(f"    def test_{i}(self): pass\n" for i in range(tests))
        (base / "tests" / "test_x.py").write_text(body, encoding="utf-8")
        return base

    def test_a_bare_count_is_the_current_count(self) -> None:
        self.assertEqual([], cc.measured_problems(self.tree("one run, 3 tests")))
        problems = cc.measured_problems(self.tree("one run, 2 tests"))
        self.assertEqual(1, len(problems), problems)
        self.assertIn("`test_x`", problems[0])
        self.assertIn("2 tests", problems[0])
        self.assertIn("the module has 3 tests", problems[0])
        self.assertIn("then, 3 now", problems[0])

    def test_the_older_state_on_purpose_checks_only_its_current_part(self) -> None:
        self.assertEqual([], cc.measured_problems(self.tree("2 tests then, 3 now")))
        self.assertEqual([], cc.measured_problems(self.tree("2 tests then, 3 since the review")))
        self.assertEqual(1, len(cc.measured_problems(self.tree("2 tests then, 4 now"))))

    def test_only_the_first_count_of_a_comment_is_the_modules(self) -> None:
        self.assertEqual([], cc.measured_problems(self.tree("3 tests: 10 mutants, each against 1 or 2 tests")))
        self.assertEqual(1, len(cc.measured_problems(self.tree("4 tests: 10 mutants, each against 1 or 3 tests"))))

    def test_a_measurement_at_an_older_count_is_history(self) -> None:
        self.assertEqual([], cc.measured_problems(self.tree("3 tests (45.7 s at 2 tests)")))

    def test_inherited_and_mixin_methods_are_counted_once_per_test_case(self) -> None:
        base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, base, True)
        (base / "tests").mkdir()
        (base / "tests" / "test_y.py").write_text(
            "import unittest\nclass Mixin:\n    def test_shared(self): pass\nclass Base(unittest.TestCase):\n    def test_a(self): pass\n"
            "class Child(Base, Mixin):\n    def test_b(self): pass\nclass Helper:\n    def test_not_a_case(self): pass\n", encoding="utf-8")
        # Base: a; Child: a, b, shared (Mixin is a plain class of the module, found through the base list)
        self.assertEqual(4, cc.count_tests(base, "test_y"))


class SlowRunnerTest(unittest.TestCase):
    """The rerun on a throwaway repository: the script of an old commit is `probe.txt`, holding how many subtests fail."""

    def setUp(self) -> None:
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        self.repo = self.base / "repo"
        (self.repo / "tests").mkdir(parents=True)
        (self.repo / "tests" / "test_probe.py").write_text(
            "import os, unittest\nclass T(unittest.TestCase):\n    def test_many(self):\n"
            "        for i in range(int(open(os.environ['PROBE_PATH']).read())):\n"
            "            with self.subTest(i=i):\n                self.fail('x')\n", encoding="utf-8")
        self.git("init", "-q")
        self.commits = []
        for count in (3, 0):
            (self.repo / "probe.txt").write_text(str(count), encoding="utf-8")
            self.git("add", ".")
            self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", f"probe {count}")
            self.commits.append(self.git("rev-parse", "HEAD").stdout.strip())
        self.patch = cc.REPO
        cc.REPO = self.repo
        self.addCleanup(setattr, cc, "REPO", self.patch)

    def git(self, *args: str) -> subprocess.CompletedProcess:
        done = run_git("-C", str(self.repo), *args, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(0, done.returncode, done.stderr)
        return done

    def repro(self, commit: str, metric: str = "failures") -> cc.Repro:
        return cc.Repro(commit, "probe.txt", "PROBE_PATH", "test_probe", metric)

    def claim(self, commit: str) -> cc.Claim:
        return cc.Claim("probe gave {n} failures", lambda root: (None,), "", (self.repro(commit),))

    def test_the_rerun_reads_the_number_of_the_old_commit(self) -> None:
        self.assertEqual(3, cc.rerun(self.repro(self.commits[0]), self.repo)[0])
        self.assertEqual(3, cc.rerun(self.repro(self.commits[0], "test:test_many"), self.repo)[0])
        self.assertEqual(0, cc.rerun(self.repro(self.commits[1]), self.repo)[0])

    def test_a_stated_number_that_differs_is_a_mismatch_and_one_that_matches_is_reported(self) -> None:
        mismatches, unable, report = cc.slow("probe gave 5 failures\n", (self.claim(self.commits[0]),), self.repo)
        self.assertEqual([], unable)
        self.assertEqual([], report)
        self.assertEqual(1, len(mismatches))
        self.assertIn("states 5", mismatches[0])
        self.assertIn("rerun gives 3", mismatches[0])
        mismatches, unable, report = cc.slow("probe gave 3 failures\n", (self.claim(self.commits[0]),), self.repo)
        self.assertEqual(([], []), (mismatches, unable))
        self.assertEqual(1, len(report))

    def test_a_commit_that_is_not_there_is_not_run_and_never_counted_as_passed(self) -> None:
        mismatches, unable, report = cc.slow("probe gave 3 failures\n", (self.claim("0" * 40),), self.repo)
        self.assertEqual(([], []), (mismatches, report))
        self.assertEqual(1, len(unable))
        self.assertIn("not run", unable[0])
        self.assertIn("0" * 40, unable[0])


class ProcessTest(unittest.TestCase):
    def test_the_check_exits_0_on_the_real_tree(self) -> None:
        done = run_check(None)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("match CLAUDE.md and the code", done.stdout)

    def test_a_stale_count_is_exit_1_with_the_fix_on_stderr(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = make_tree(Path(temp, "tree"), REAL_TEXT.replace(PHRASE, "the module (24 tests) gives"))
            done = run_check(root)
        self.assertEqual(1, done.returncode, done.stdout + done.stderr)
        self.assertIn("states 24", done.stderr)
        self.assertIn("has 23", done.stderr)

    def test_a_tree_that_cannot_be_read_is_exit_2_never_1_or_a_traceback(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            done = run_check(Path(temp))
        self.assertEqual(2, done.returncode, done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertIn("cannot read", done.stderr)

    def test_the_fast_part_takes_well_under_the_budget(self) -> None:
        """Requirement: the default part adds under 2 s to the test run (this module's own wall time is what run_tests prints)."""
        import time
        started = time.monotonic()
        cc.claim_problems(REAL_TEXT)
        cc.measured_problems()
        self.assertLess(time.monotonic() - started, 1.0)


if __name__ == "__main__":
    unittest.main()
