"""scripts/grok_probe.py: the tests of tests/test_grok_probe.py fail when the probe is changed in a way that matters.

Review rounds 2 and 3 found tests that stayed green on a broken probe (a mutant that logged a raw value, one that kept a key
that is a path, one that wrote a non-ASCII character, one that replaced the key style `both`, one that dropped `isascii`).
So the suite carries its own mutation check: `MUTANTS` is a declared list of (name, edits of exact old snippets, tests that
must catch it, platforms where it must be caught). For each mutant this module

  * requires the old snippet to occur exactly once in the current scripts/grok_probe.py, so the list cannot go stale
    silently when the probe changes (an edit of the snippet makes this test fail and says which one),
  * writes the mutated source to a temporary file, checks that it still compiles, and runs only the named tests against it
    through `GROK_PROBE_PATH` (a targeted subset, mutants in parallel),
  * runs only the mutants whose platform list holds `sys.platform` (the plain-append mutant is Windows only: on POSIX a plain
    O_APPEND write of one line loses none, so no test can tell it from the original; there is no `skipTest`, the entry is
    simply not selected),
  * requires the run to fail; and a control run of the same tests on the unchanged source must pass, so a harness that fails
    for another reason cannot make a mutant look caught.

This module always mutates the repo's own scripts/grok_probe.py: `GROK_PROBE_PATH` is for the other module.
"""
from __future__ import annotations

import ast
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "scripts" / "grok_probe.py"
T = "tests.test_grok_probe."
SHAPE = T + "GrokProbeShapeTest."
LOG = T + "GrokProbeLogTest."
STDIN = T + "GrokProbeStdinTest."

# (name, [(exact old snippet, new snippet), ...] applied together, the tests that must fail with it, the `sys.platform` values
# where it must be caught, or ANY)
Edit = tuple[str, str]
ANY = None
WINDOWS = ("win32",)  # a plain O_APPEND write loses no line on POSIX, so that mutant is observable only on Windows
MUTANTS: list[tuple[str, list[Edit], list[str], tuple[str, ...] | None]] = [
    ("round 2: a raw value is logged",
     [('return value if NAME.fullmatch(value) else f"<name len={len(value)}>"', "return value")],
     [SHAPE + "test_event_and_tool_names_are_logged_only_when_they_are_names", LOG + "test_no_value_of_any_kind_reaches_the_log_in_any_spelling"], ANY),
    ("round 2: a key that is not an identifier is kept",
     [('out[key if KEY.fullmatch(key) else f"<key {position}>"] = self.shape(item, depth + 1)', "out[key] = self.shape(item, depth + 1)")],
     [SHAPE + "test_a_key_is_kept_only_when_it_is_an_identifier"], ANY),
    ("round 2: a non-ASCII character is written (a name may hold a letter beyond ASCII, JSON keeps it, the file takes UTF-8)",
     [('NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,63}")', 'NAME = re.compile(r"\\w[\\w.:-]{0,63}")'),
      ("return json.dumps(entry, ensure_ascii=True)", "return json.dumps(entry, ensure_ascii=False)"),
      ('data = (line + "\\n").encode("ascii")', 'data = (line + "\\n").encode("utf-8")')],
     [LOG + "test_the_log_is_always_one_ascii_json_line"], ANY),
    ("a name may hold a letter beyond ASCII",
     [('NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,63}")', 'NAME = re.compile(r"\\w[\\w.:-]{0,63}")')],
     [SHAPE + "test_event_and_tool_names_are_logged_only_when_they_are_names"], ANY),
    ("round 3: the key style `both` is replaced",
     [('"both" if camel else "none"', '"hookEventName" if camel else "none"')],
     [SHAPE + "test_when_both_event_keys_exist_both_values_are_logged"], ANY),
    ("round 3: `isascii` is dropped from the drive letter test",
     [("text[0].isascii() and text[0].isalpha()", "text[0].isalpha()")],
     [SHAPE + "test_a_string_is_its_length_whether_it_is_a_path_and_its_separator"], ANY),
    ("the camelCase event value is dropped",
     [('out["payload_event_camel"] = name_or_length(keys["hookEventName"])', 'out["payload_event_camel"] = None')],
     [SHAPE + "test_when_both_event_keys_exist_both_values_are_logged"], ANY),
    ("the stdin deadline is back at 3 s",
     [("STDIN_SECONDS = 1.0", "STDIN_SECONDS = 3.0")],
     [STDIN + "test_an_open_stdin_is_logged_as_incomplete_and_the_hook_exits_0"], ANY),
    ("a huge integer is read as a number",
     [("json.loads(text, parse_int=_int_type, parse_float=_float_type)", "json.loads(text)")],
     [SHAPE + "test_a_valid_json_number_of_any_size_is_json"], ANY),
    ("a plain append, no single locked write",
     [('append_line(options["--log"], line)',
       'open(options["--log"], "a", encoding="ascii", newline="\\n").write(line + "\\n")')],
     [LOG + "test_forty_concurrent_calls_keep_forty_readable_lines"], WINDOWS),
]


def selected(platform: str) -> list[tuple[str, list[Edit], list[str], tuple[str, ...] | None]]:
    """The mutants that must be caught on `platform` (a `sys.platform` value); the others are not run there, not skipped."""
    return [m for m in MUTANTS if m[3] is None or platform in m[3]]


def run_tests(script: Path, tests: list[str]) -> subprocess.CompletedProcess:
    env = dict(os.environ, GROK_PROBE_PATH=str(script))
    return subprocess.run([sys.executable, "-m", "unittest", *tests], cwd=ROOT, env=env, capture_output=True, timeout=300)


class GrokProbeMutantsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.source = SOURCE.read_text(encoding="utf-8")

    def test_every_snippet_occurs_once_in_the_current_probe(self) -> None:
        stale = [(name, old) for name, edits, _tests, _where in MUTANTS for old, _new in edits if self.source.count(old) != 1]
        self.assertEqual(stale, [], "a snippet of MUTANTS no longer occurs exactly once in scripts/grok_probe.py: update the list")
        for name, edits, tests, where in MUTANTS:
            self.assertTrue(edits and tests, name)
            self.assertTrue(all(old != new for old, new in edits), name)

    def test_a_windows_only_mutant_is_not_selected_elsewhere(self) -> None:
        names = {name for name, *_rest in MUTANTS}
        windows_only = {name for name, _e, _t, where in MUTANTS if where == WINDOWS}
        self.assertEqual(windows_only, {"a plain append, no single locked write"})
        for platform in ("linux", "darwin"):
            self.assertEqual({m[0] for m in selected(platform)}, names - windows_only, platform)
        self.assertEqual({m[0] for m in selected("win32")}, names)

    def test_the_named_tests_pass_on_the_unchanged_probe(self) -> None:
        tests = sorted({test for _name, _edits, names, _where in MUTANTS for test in names})
        done = run_tests(SOURCE, tests)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-2000:])

    def test_every_mutant_makes_a_named_test_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jobs = []
            for index, (name, edits, tests, _where) in enumerate(selected(sys.platform)):
                mutated = self.source
                for old, new in edits:
                    mutated = mutated.replace(old, new, 1)
                ast.parse(mutated)  # a mutant that does not compile would be "caught" for the wrong reason
                path = Path(tmp) / f"mutant_{index}.py"
                path.write_text(mutated, encoding="utf-8", newline="\n")
                jobs.append((name, path, tests))
            with ThreadPoolExecutor(max_workers=min(len(jobs), os.cpu_count() or 4)) as pool:
                results = list(pool.map(lambda job: run_tests(job[1], job[2]), jobs))
        survivors = [name for (name, _path, _tests), done in zip(jobs, results) if done.returncode == 0]
        self.assertEqual(survivors, [], "these mutants of scripts/grok_probe.py passed their tests: strengthen the tests")


if __name__ == "__main__":
    unittest.main()
