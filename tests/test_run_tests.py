"""The strict-skip decision of scripts/run_tests.py: an allowed reason passes, anything else fails."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_tests  # noqa: E402

ALLOWED = {"needs Windows"}
RUNNER = Path(run_tests.__file__).resolve()


class UnexpectedSkipsTest(unittest.TestCase):
    def test_allowed_reason_passes(self) -> None:
        self.assertEqual(run_tests.unexpected_skips([("t", "needs Windows")], ALLOWED), [])

    def test_unknown_reason_fails(self) -> None:
        self.assertEqual(run_tests.unexpected_skips([("t", "uvx is not installed")], ALLOWED), [("t", "uvx is not installed")])

    def test_typo_in_an_allowed_reason_fails(self) -> None:
        self.assertEqual(len(run_tests.unexpected_skips([("t", "needs Windows.")], ALLOWED)), 1)
        self.assertEqual(len(run_tests.unexpected_skips([("t", "needs windows")], ALLOWED)), 1)

    def test_a_prefix_of_an_allowed_reason_fails(self) -> None:
        self.assertEqual(len(run_tests.unexpected_skips([("t", "needs")], ALLOWED)), 1)

    def test_only_the_unknown_ones_are_returned(self) -> None:
        got = run_tests.unexpected_skips([("a", "needs Windows"), ("b", "no Chrome/Edge found")], ALLOWED)
        self.assertEqual(got, [("b", "no Chrome/Edge found")])

    def test_the_real_allowlist_has_no_tool_skips(self) -> None:
        for reasons in run_tests.ALLOWED_SKIPS.values():
            for reason in reasons:
                self.assertNotRegex(reason, r"uvx|Chrome|Edge|bash")


class AllowedSkipsPerPlatformTest(unittest.TestCase):
    def test_each_platform_gets_its_own_reasons(self) -> None:
        self.assertIn("directory junctions are Windows-only", run_tests.allowed_skips("linux"))
        self.assertNotIn("directory junctions are Windows-only", run_tests.allowed_skips("win32"))
        self.assertIn("on Windows //?/ is the extended-length prefix", run_tests.allowed_skips("win32"))
        self.assertNotIn("on Windows //?/ is the extended-length prefix", run_tests.allowed_skips("linux"))

    def test_an_unknown_platform_allows_nothing(self) -> None:
        self.assertEqual(run_tests.allowed_skips("plan9"), set())

    def test_default_is_this_platform(self) -> None:
        self.assertEqual(run_tests.allowed_skips(), run_tests.ALLOWED_SKIPS.get(sys.platform, set()))


class StrictModeTest(unittest.TestCase):
    def test_unset_and_zero_are_off(self) -> None:
        self.assertFalse(run_tests.strict_mode([], {}))
        self.assertFalse(run_tests.strict_mode([], {"KIT_STRICT_SKIPS": "0"}))

    def test_one_and_the_flag_are_on(self) -> None:
        self.assertTrue(run_tests.strict_mode([], {"KIT_STRICT_SKIPS": "1"}))
        self.assertTrue(run_tests.strict_mode(["--strict"], {}))
        self.assertTrue(run_tests.strict_mode(["--strict"], {"KIT_STRICT_SKIPS": "0"}))

    def test_any_other_value_is_an_error_naming_the_accepted_ones(self) -> None:
        for value in ("true", "yes", "", "2", "1 "):
            with self.assertRaisesRegex(ValueError, r"use 0 \(off\) or 1 \(on\)"):
                run_tests.strict_mode([], {"KIT_STRICT_SKIPS": value})


def payload(ids: list[str], kinds: dict[str, str] | None = None, **extra) -> dict:
    kinds = kinds or {}
    outcomes = [{"id": i, "kind": kinds.get(i, "pass"), "reason": ""} for i in ids]
    return {"module": "m.py", "loaded": len(ids), "loaded_ids": ids, "outcomes": outcomes, "complete": True, **extra}


class EvaluateTest(unittest.TestCase):
    def test_all_passed_exit_zero_has_no_problem(self) -> None:
        outcomes, problems = run_tests.evaluate("m.py", payload(["m.A.t1", "m.A.t2"]), 0)
        self.assertEqual((len(outcomes), problems), (2, []))

    def test_a_failure_with_exit_one_is_not_a_module_problem(self) -> None:
        _, problems = run_tests.evaluate("m.py", payload(["m.A.t1", "m.A.t2"], {"m.A.t2": "fail"}), 1)
        self.assertEqual(problems, [])

    def test_no_result_file_is_a_problem_whatever_the_exit_code(self) -> None:
        for code in (0, 1):
            _, problems = run_tests.evaluate("m.py", None, code)
            self.assertRegex(problems[0], r"m\.py: no complete result file")

    def test_missing_complete_marker_is_a_problem(self) -> None:
        data = payload(["m.A.t1"])
        del data["complete"]
        _, problems = run_tests.evaluate("m.py", data, 0)
        self.assertRegex(problems[0], "no complete result file")

    def test_fewer_outcomes_than_loaded_is_a_problem(self) -> None:
        data = payload(["m.A.t1", "m.A.t2", "m.A.t3"])
        data["outcomes"] = data["outcomes"][:2]
        _, problems = run_tests.evaluate("m.py", data, 0)
        self.assertRegex(problems[0], r"1 of 3 loaded tests have no outcome \(first: m\.A\.t3\)")

    def test_zero_loaded_is_a_problem(self) -> None:
        _, problems = run_tests.evaluate("m.py", payload([]), 0)
        self.assertEqual(problems, ["m.py: loaded 0 tests"])

    def test_nonzero_exit_with_every_test_passing_is_a_problem(self) -> None:
        _, problems = run_tests.evaluate("m.py", payload(["m.A.t1"]), 3)
        self.assertEqual(problems, ["m.py: exit code 3 although every test passed"])

    def test_nonzero_exit_with_only_skips_is_a_problem(self) -> None:
        _, problems = run_tests.evaluate("m.py", payload(["m.A.t1"], {"m.A.t1": "skip"}), 1)
        self.assertRegex(problems[0], "exit code 1 although every test passed")

    def test_timeout_is_a_problem_naming_the_module(self) -> None:
        _, problems = run_tests.evaluate("m.py", None, None, 5)
        self.assertEqual(problems, ["m.py: timed out after 5 s, killed with its child processes"])

    def test_a_class_level_skip_covers_the_tests_of_that_class(self) -> None:
        data = payload(["m.A.t1", "m.A.t2", "m.B.t1"])
        data["outcomes"] = [{"id": "setUpClass (m.A)", "kind": "skip", "reason": "no tool"},
                            {"id": "m.B.t1", "kind": "pass", "reason": ""}]
        _, problems = run_tests.evaluate("m.py", data, 0)
        self.assertEqual(problems, [])

    def test_a_class_level_skip_does_not_cover_another_class(self) -> None:
        data = payload(["m.A.t1", "m.B.t1"])
        data["outcomes"] = [{"id": "setUpClass (m.A)", "kind": "skip", "reason": "x"}]
        _, problems = run_tests.evaluate("m.py", data, 0)
        self.assertRegex(problems[0], "m.B.t1")


class IdSetTest(unittest.TestCase):
    def test_equal_sets_are_fine_whatever_the_split(self) -> None:
        self.assertEqual([], run_tests.id_set_problems(["a.T.x", "b.T.y"], [["b.T.y"], ["a.T.x"]]))

    def test_a_missing_id_is_named(self) -> None:
        problems = run_tests.id_set_problems(["a.T.x", "b.T.y"], [["a.T.x"]])
        self.assertEqual(1, len(problems))
        self.assertIn("1 missing (first: b.T.y)", problems[0])

    def test_an_extra_id_is_named_and_the_list_is_cut_after_three(self) -> None:
        problems = run_tests.id_set_problems(["a.T.x"], [["a.T.x", "e.1", "e.2", "e.3", "e.4"]])
        self.assertEqual(1, len(problems))
        self.assertIn("4 extra (first: e.1, e.2, e.3, ...)", problems[0])


class PlanningTest(unittest.TestCase):
    def test_longest_first_and_unknown_modules_before_known(self) -> None:
        got = run_tests.order_modules(["test_check_kit", "test_new", "test_guard_hook", "test_prose_gate_differential"])
        self.assertEqual(got, ["test_new", "test_prose_gate_differential", "test_guard_hook", "test_check_kit"])

    def test_default_jobs_never_exceeds_modules_or_drops_below_one(self) -> None:
        self.assertEqual(run_tests.default_jobs(1), 1)
        self.assertLessEqual(run_tests.default_jobs(11), 11)

    def test_default_timeout_is_three_times_the_longest_module(self) -> None:
        self.assertEqual(run_tests.default_timeout(), 3 * max(run_tests.MEASURED_SECONDS.values()))

    def test_summary_ok_and_failed_use_unittests_wording(self) -> None:
        zero = {k: 0 for k in ("pass", "fail", "error", "skip", "expected_failure", "unexpected_success")}
        self.assertEqual(run_tests.summary_line(3, 1.5, {**zero, "pass": 3}, 0), "Ran 3 tests in 1.500s\n\nOK")
        self.assertEqual(run_tests.summary_line(1, 1.0, {**zero, "pass": 1, "skip": 1}, 0), "Ran 1 test in 1.000s\n\nOK (skipped=1)")
        self.assertEqual(run_tests.summary_line(4, 2.0, {**zero, "fail": 1, "error": 1, "skip": 2}, 1),
                         "Ran 4 tests in 2.000s\n\nFAILED (failures=1, errors=1, module_problems=1, skipped=2)")

    def test_a_refused_skip_alone_makes_the_verdict_failed_not_ok(self) -> None:
        zero = {k: 0 for k in ("pass", "fail", "error", "skip", "expected_failure", "unexpected_success")}
        self.assertEqual(run_tests.summary_line(2, 1.0, {**zero, "pass": 1, "skip": 1}, 0, 1),
                         "Ran 2 tests in 1.000s\n\nFAILED (unexpected_skips=1, skipped=1)")


def run_runner(files: dict[str, str], *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """The runner on a throwaway tests folder holding `files`."""
    with tempfile.TemporaryDirectory() as folder:
        for name, text in files.items():
            (Path(folder) / name).parent.mkdir(parents=True, exist_ok=True)
            (Path(folder) / name).write_text(textwrap.dedent(text), encoding="utf-8")
        base = {k: v for k, v in os.environ.items() if k != "KIT_STRICT_SKIPS"}
        return subprocess.run([sys.executable, str(RUNNER), "--tests-dir", folder, *args], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", env={**base, **(env or {})}, timeout=120)


GOOD = """
    import unittest
    class T(unittest.TestCase):
        def test_a(self): pass
        def test_b(self): pass
"""


class RunnerEndToEndTest(unittest.TestCase):
    """Planted modules in a throwaway --tests-dir: each way a module can go wrong must give a non-zero exit and a reason."""

    def assertFails(self, files: dict[str, str], *args: str, message: str, env: dict | None = None) -> None:
        done = run_runner(files, *args, env=env)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(message, done.stderr)

    def test_good_modules_pass_and_are_counted(self) -> None:
        done = run_runner({"test_one.py": GOOD, "test_two.py": GOOD}, "--jobs", "2")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Ran 4 tests", done.stderr)
        self.assertIn("===== test_one.py", done.stdout)

    def test_a_failing_test(self) -> None:
        self.assertFails({"test_x.py": GOOD.replace("def test_b(self): pass", "def test_b(self): self.fail('boom')")},
                         message="FAIL test_x.T.test_b")

    def test_exit_zero_at_import(self) -> None:
        self.assertFails({"test_x.py": "import sys\nsys.exit(0)\n"}, message="ERROR unittest.loader._FailedTest.test_x")

    def test_hard_exit_after_three_of_four_tests(self) -> None:
        text = """
            import os, unittest
            class T(unittest.TestCase):
                def test_1(self): pass
                def test_2(self): pass
                def test_3(self): pass
                def test_4(self): os._exit(0)
        """
        self.assertFails({"test_x.py": text}, message="test_x.py: no complete result file")

    def test_import_error_is_a_failing_test(self) -> None:
        self.assertFails({"test_x.py": "import nonexistent_module_for_the_runner_test\n"}, message="ERROR unittest.loader._FailedTest.test_x")

    def test_empty_module(self) -> None:
        self.assertFails({"test_x.py": "# no tests\n"}, message="test_x.py: loaded 0 tests")

    def test_timeout_kills_the_module_and_names_it(self) -> None:
        text = "import time, unittest\nclass T(unittest.TestCase):\n    def test_slow(self): time.sleep(60)\n"
        started = __import__("time").monotonic()
        self.assertFails({"test_x.py": text}, "--module-timeout", "3", message="test_x.py: timed out after 3 s")
        self.assertLess(__import__("time").monotonic() - started, 30)

    def test_setupclass_skip_fails_in_strict_mode_and_passes_otherwise(self) -> None:
        text = """
            import unittest
            class T(unittest.TestCase):
                @classmethod
                def setUpClass(cls): raise unittest.SkipTest("tool missing")
                def test_a(self): pass
        """
        self.assertFails({"test_x.py": text}, "--strict", message="UNEXPECTED SKIP setUpClass (test_x.T): tool missing")
        self.assertEqual(run_runner({"test_x.py": text}).returncode, 0)

    def test_strict_failure_prints_failed_never_ok(self) -> None:
        text = "import unittest\nclass T(unittest.TestCase):\n    @unittest.skip('odd reason')\n    def test_a(self): pass\n"
        done = run_runner({"test_x.py": text}, "--strict")
        self.assertEqual(done.returncode, 1)
        self.assertIn("FAILED (unexpected_skips=1, skipped=1)", done.stderr)
        self.assertNotIn("\nOK", done.stderr)

    def test_a_test_in_a_package_runs_and_its_failure_is_reported(self) -> None:
        files = {"test_top.py": GOOD, "sub/__init__.py": "", "sub/test_nested.py": GOOD.replace("def test_b(self): pass", "def test_b(self): self.fail('nested')")}
        done = run_runner(files)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("FAIL sub.test_nested.T.test_b", done.stderr)
        self.assertIn("Ran 4 tests", done.stderr)

    def test_a_test_defined_in_a_package_init_runs_like_discover(self) -> None:
        init = "import unittest\nclass InInit(unittest.TestCase):\n    def test_in_init(self): self.fail('in __init__')\n"
        done = run_runner({"test_top.py": GOOD, "sub/__init__.py": init, "sub/test_n.py": GOOD})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("FAIL sub.InInit.test_in_init", done.stderr)
        self.assertIn("Ran 5 tests", done.stderr)

    def test_a_test_package_named_like_an_imported_module_fails_closed(self) -> None:
        done = run_runner({"test_top.py": GOOD, "json/__init__.py": "", "json/test_j.py": GOOD})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)

    def test_a_lister_that_drops_a_module_turns_the_run_red_through_the_id_set(self) -> None:
        """A stdlib change that moves the stand-in class (simulated by sitecustomize in every child) makes the lister
        miss the module that fails to import; the run still fails, naming the id."""
        with tempfile.TemporaryDirectory() as hook:
            (Path(hook) / "sitecustomize.py").write_text("import unittest.loader as l\nl._FailedTest.__module__ = 'unittest._moved'\n", encoding="utf-8")
            done = run_runner({"test_ok.py": GOOD, "test_bad.py": "import nonexistent_module_for_the_runner_test\n"}, env={"PYTHONPATH": hook})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("test id set differs from unittest discover: 1 missing (first: unittest._moved._FailedTest.test_bad)", done.stderr)

    def test_two_modules_with_one_basename_in_different_packages_both_run(self) -> None:
        files = {"a/__init__.py": "", "a/test_same.py": GOOD, "b/__init__.py": "", "b/test_same.py": GOOD}
        done = run_runner(files)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Ran 4 tests", done.stderr)
        self.assertIn("===== a/test_same.py", done.stdout)
        self.assertIn("===== b/test_same.py", done.stdout)

    def test_a_folder_without_init_is_not_discovered_like_unittest(self) -> None:
        done = run_runner({"test_top.py": GOOD, "plain/test_hidden.py": GOOD.replace("pass", "self.fail('x')")})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Ran 2 tests", done.stderr)

    def test_a_failed_import_in_a_package_is_a_failing_test(self) -> None:
        done = run_runner({"sub/__init__.py": "", "sub/test_bad.py": "import nonexistent_module_for_the_runner_test\n"})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("ERROR", done.stderr)

    def test_a_dying_lister_fails_the_run(self) -> None:
        done = run_runner({"test_x.py": GOOD, "sub/__init__.py": "import os; os._exit(0)\n", "sub/test_y.py": GOOD})
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("listing the test modules", done.stderr)

    def test_a_leaked_grandchild_does_not_stop_the_summary(self) -> None:
        text = """
            import subprocess, sys, unittest
            class T(unittest.TestCase):
                def test_spawn(self):
                    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(8)"])
        """
        done = run_runner({"test_g.py": text, "test_h.py": GOOD})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)  # every test passed: a leaked process is a note, not a result
        self.assertIn("Ran 3 tests", done.stderr)
        self.assertIn("OK", done.stderr)

    def test_bad_strict_value_exits_2_before_running_anything(self) -> None:
        done = run_runner({"test_x.py": GOOD}, env={"KIT_STRICT_SKIPS": "yes"})
        self.assertEqual(done.returncode, 2)
        self.assertNotIn("=====", done.stdout)

    def test_a_folder_without_test_modules_fails(self) -> None:
        self.assertEqual(run_runner({"other.py": ""}).returncode, 1)

    def test_serial_and_parallel_give_the_same_summary(self) -> None:
        files = {"test_one.py": GOOD, "test_two.py": GOOD}
        tail = lambda done: done.stderr.splitlines()[0].split(" in ")[0]  # noqa: E731
        self.assertEqual(tail(run_runner(files, "--jobs", "1")), tail(run_runner(files, "--jobs", "2")))
        self.assertEqual(tail(run_runner(files, "--jobs", "1")), "Ran 4 tests")


if __name__ == "__main__":
    unittest.main()
