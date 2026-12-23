"""A count CLAUDE.md states about the code matches the code, and a new count cannot be added without saying how it is checked
(scripts/check_claims.py, owner approved 2026-12-22).

Review found a stale count in CLAUDE.md again and again and no check ever did: b5f9a5a, c6afef7 and 9c7a3af each recounted
what the commit before had left stale. This test runs the fast part of the check on the real CLAUDE.md and on edited copies of
it, so it fails on a stale number, on a count phrase nobody registered, on a phrase that moved and on every sibling form of a
count (`**23** tests`, `23&nbsp;tests`, a Unicode space, `23-test`, `21/16/10 layouts`, `23 unit tests`), each with the message
that names the fix. Every input the check cannot read or compute is exit 2 with one line on stderr, never exit 1 (a stale count)
and never a traceback. The slow runner (`--slow`, claims measured against old commits) is tested on a throwaway repository: a
module that does not import, crashes, runs no test, skips a test or outlives its timeout is "not run", never a number.

The numbers these tests compare are read from the registry or computed, so adding a test to a counted module needs no edit here.

Prove it on the past: export the files of a commit before a recount and point the check at them,
    git archive <commit> CLAUDE.md scripts tests plugins | tar -x -C <folder>
    KIT_CLAIMS_ROOT=<folder> python scripts/check_claims.py
(the same override works for this module: `KIT_CLAIMS_ROOT=<folder> python -m unittest test_claude_md_counts`).

The processes and reruns this module needs are started together in `setUpModule`, so the module takes about as long as its slowest one.
"""
from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(HERE))
import check_claims as cc  # noqa: E402
import input_variants  # noqa: E402
from git_env import run_git  # noqa: E402

CHECK = SCRIPTS / "check_claims.py"
REAL_TEXT = cc.read_text(cc.ROOT, "CLAUDE.md")
MODULE = cc.VARIANTS  # the module the first fast claim counts
STATED = cc.count_tests(cc.ROOT, MODULE)
PHRASE = f"the module ({STATED} tests) gives"  # a fast claim at HEAD; the tests below edit the number
FIXTURES = ("osv_layout_readings.json", "osv_config_readings.json", "dependency_readings.json")


def make_tree(base: Path, claude: str = REAL_TEXT) -> Path:
    """A folder with what the fast check reads: CLAUDE.md, the runner's comments, the test modules, three fixtures and the two
    plugin files the registry reads (the files a tree of an old commit may lack are skipped: the check then says so)."""
    (base / "scripts").mkdir(parents=True)
    (base / "tests" / "fixtures").mkdir(parents=True)
    (base / "CLAUDE.md").write_bytes(claude.encode("utf-8"))
    sources = [("scripts/run_tests.py",), *(("tests/" + p.name,) for p in (cc.ROOT / "tests").glob("*.py")),
               *(("tests/fixtures/" + name,) for name in FIXTURES), (cc.LEDGER,), (cc.PIN,)]
    for (relative,) in sources:
        if (cc.ROOT / relative).is_file():
            (base / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(cc.ROOT / relative, base / relative)
    return base


def run_check(root: Path | None, *args: str, runner: str | None = None, extra: tuple = ()) -> subprocess.CompletedProcess:
    """The script as a real process on a cp1252 pipe; `runner` is Python code run instead of the script (it gets the scripts folder
    and `extra` as sys.argv[1:])."""
    env = {k: v for k, v in os.environ.items() if k != "KIT_CLAIMS_ROOT"}
    env.update({"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"})
    if root is not None:
        env["KIT_CLAIMS_ROOT"] = str(root)
    command = [sys.executable, "-c", runner, str(SCRIPTS), *extra] if runner else [sys.executable, str(CHECK), *args]
    return subprocess.run(command, capture_output=True, env=env, timeout=300)


def text_of(done: subprocess.CompletedProcess) -> tuple[str, str]:
    return done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")


def stand_in(value: int | tuple, phrase: str = PHRASE.replace(str(STATED), "{n}"), **kwargs) -> cc.Claim:
    """A claim with a made-up computed value, for tests of the reading of the text that need no real file."""
    values = value if isinstance(value, tuple) else (value,)
    return cc.Claim(phrase, lambda root: values, "a stand-in", **kwargs)


def problems_of(text: str, claims: tuple = (), not_code: tuple = ()) -> list[str]:
    return cc.claim_problems(text, claims=claims, not_code=not_code, root=cc.ROOT)


# ------------------------------------------------------------------------------ what is started once for the whole module

BASE: Path
POOL: ThreadPoolExecutor
RESULTS: dict[str, Future] = {}
SLOW_REPO: Path
COMMITS: dict[str, str] = {}
ENV_KEYS = ("HEARTBEAT_PATH",)
SAVED_REPO = cc.REPO
SAVED_ENV: dict[str, str | None] = {}
HANG_TIMEOUT = 1.0  # seconds a module may run in the timeout test: long enough to start the grandchild, short enough for the module's time

SLOW_MODULES = {
    "test_probe": ("import os, unittest\nclass T(unittest.TestCase):\n    def test_many(self):\n"
                   "        for i in range(int(open(os.environ['PROBE_PATH']).read())):\n"
                   "            with self.subTest(i=i):\n                self.fail('x')\n"),
    "test_noimport": "import a_module_that_does_not_exist_anywhere\n",
    "test_crash": "import os, unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        os._exit(3)\n",
    "test_none": "import unittest\nclass T(unittest.TestCase):\n    pass\n",
    "test_skip": ("import unittest\nclass T(unittest.TestCase):\n    @unittest.skip('needs a tool that is missing')\n"
                  "    def test_a(self): pass\n    def test_b(self): self.fail('x')\n"),
    "test_setup": ("import unittest\nclass T(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls): raise RuntimeError('no fixture')\n"
                   "    def test_a(self): pass\n"),
    "test_hang": ("import os, subprocess, sys, time, unittest\nBEAT = 'import sys, time\\nwhile True:\\n"
                  "    open(sys.argv[1], \"a\").write(\"x\")\\n    time.sleep(0.05)'\n"
                  "class T(unittest.TestCase):\n    def test_hang(self):\n"
                  "        subprocess.Popen([sys.executable, '-c', BEAT, os.environ['HEARTBEAT_PATH']])\n        time.sleep(60)\n"),
}


def timed(function, *args, **kwargs):
    started = time.monotonic()
    result = function(*args, **kwargs)
    return result, time.monotonic() - started


def make_slow_repo(repo: Path) -> None:
    (repo / "tests").mkdir(parents=True)
    for name, body in SLOW_MODULES.items():
        (repo / "tests" / f"{name}.py").write_text(body, encoding="utf-8")
    (repo / "probe3.txt").write_text("3", encoding="utf-8")
    (repo / "probe0.txt").write_text("0", encoding="utf-8")
    for args in (("init", "-q"), ("add", "."), ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "probes"),
                 ("rev-parse", "HEAD")):
        done = run_git("-C", str(repo), *args, capture_output=True, text=True, encoding="utf-8")
        if done.returncode != 0:
            raise RuntimeError(done.stderr)
    COMMITS["head"] = done.stdout.strip()


def probe(module: str, path: str = "probe3.txt", metric: str = "failures", commit: str | None = None) -> cc.Repro:
    return cc.Repro(commit or COMMITS["head"], path, "PROBE_PATH", module, metric)


def setUpModule() -> None:
    global BASE, POOL, SLOW_REPO
    BASE = Path(tempfile.mkdtemp(prefix="claims-test-"))
    POOL = ThreadPoolExecutor(max_workers=12)
    SLOW_REPO = BASE / "slowrepo"
    make_slow_repo(SLOW_REPO)
    cc.REPO = SLOW_REPO
    for key in ENV_KEYS:
        SAVED_ENV[key] = os.environ.get(key)
    os.environ["HEARTBEAT_PATH"] = str(BASE / "beat")
    stale = REAL_TEXT.replace(PHRASE, f"the module ({STATED + 1} tests) gives")
    stale_runner = ("import sys; sys.path.insert(0, sys.argv[1]); import check_claims as cc\n"
                    "setattr(sys, sys.argv[2], None)\nsys.exit(cc.main([]))\n")

    def tree_run(name: str, claude: str = REAL_TEXT, edit=None, **kwargs) -> subprocess.CompletedProcess:
        root = make_tree(BASE / name, claude)
        if edit:
            edit(root)
        return run_check(root, **kwargs)

    def write(relative: str, data: str):
        return lambda root: (root / relative).write_bytes(data.encode("utf-8"))

    def delete(relative: str):
        return lambda root: (root / relative).unlink()

    def not_a_dict(root: Path) -> None:
        path = root / "tests" / "input_variants.py"
        path.write_text(path.read_text(encoding="utf-8").replace("LINE_BREAKS = {", "LINE_BREAKS = dict(a=1)\n_OLD = {", 1), encoding="utf-8")

    boom = ("import sys; sys.path.insert(0, sys.argv[1]); import check_claims as cc\n"
            "def boom(*a, **k):\n    raise RuntimeError('boom \\u65e5')\ncc.claim_problems = boom\nsys.exit(cc.main([]))\n")
    jobs = {
        "real claims": lambda: cc.claim_problems(REAL_TEXT, root=cc.ROOT),
        "real measured": lambda: cc.measured_problems(cc.ROOT),
        "real": lambda: run_check(None),
        "stale": lambda: tree_run("stale", stale),
        "empty": lambda: run_check(BASE / "nothing here"),
        "shape": lambda: tree_run("shape", edit=write("tests/fixtures/osv_layout_readings.json", '{"cases": []}')),
        "not json": lambda: tree_run("notjson", edit=write("tests/fixtures/osv_layout_readings.json", "not json at all")),
        "no key": lambda: tree_run("nokey", edit=write("tests/fixtures/osv_config_readings.json", "{}")),
        "no file": lambda: tree_run("nofile", edit=delete("tests/fixtures/osv_config_readings.json")),
        "line breaks": lambda: tree_run("linebreaks", edit=not_a_dict),
        "boom": lambda: run_check(None, runner=boom),
        "no stderr, stale": lambda: run_check(make_tree(BASE / "nostderr", stale), runner=stale_runner, extra=("stderr",)),
        "no stdout, stale": lambda: run_check(make_tree(BASE / "nostdout", stale), runner=stale_runner, extra=("stdout",)),
        "no stderr, unreadable": lambda: run_check(BASE / "nothing here", runner=stale_runner, extra=("stderr",)),
        "rerun many": lambda: cc.rerun(probe("test_probe"), SLOW_REPO),
        "rerun none": lambda: cc.rerun(probe("test_probe", "probe0.txt"), SLOW_REPO),
        "rerun test metric": lambda: cc.rerun(probe("test_probe", metric="test:test_many"), SLOW_REPO),
        "rerun not a commit": lambda: cc.rerun(probe("test_probe", commit="0" * 40), SLOW_REPO),
        "rerun hang": lambda: timed(cc.rerun, probe("test_hang"), SLOW_REPO, timeout=HANG_TIMEOUT),
        "slow differs": lambda: cc.slow("probe gave 5 failures\n", (stand_in(None, "probe gave {n} failures", repro=(probe("test_probe"),)),), SLOW_REPO),
        "slow matches": lambda: cc.slow("probe gave 3 failures\n", (stand_in(None, "probe gave {n} failures", repro=(probe("test_probe"),)),), SLOW_REPO),
        "slow crash": lambda: cc.slow("probe gave 3 failures\n", (stand_in(None, "probe gave {n} failures", repro=(probe("test_crash"),)),), SLOW_REPO),
    }
    generated = BASE / "generated"
    (generated / "tests").mkdir(parents=True)
    (generated / "tests" / "test_generated.py").write_text(
        "import unittest\nclass G(unittest.TestCase):\n    def test_one(self): pass\n"
        "for i in range(4):\n    setattr(G, f'test_case_{i}', lambda self: None)\n", encoding="utf-8")
    (generated / "tests" / "test_broken.py").write_text(
        "import unittest\nimport nothing_like_this\nfor i in range(2):\n    setattr(unittest.TestCase, f'test_{i}', 1)\n", encoding="utf-8")
    jobs["generated count"] = lambda: cc.count_tests(generated, "test_generated")
    jobs["generated claim"] = lambda: cc.claim_problems(
        "the generated module (1 tests)\n", claims=(cc.tests_claim("the generated module ({n} tests)", "test_generated"),), not_code=(),
        root=generated)
    jobs["broken"] = lambda: cc.count_tests(generated, "test_broken")
    jobs["loader counts"] = lambda: cc.loader_counts(cc.ROOT, sorted(cc.counted_modules(cc.ROOT)))
    for name in ("test_noimport", "test_crash", "test_none", "test_skip", "test_setup"):
        jobs["rerun " + name] = (lambda module=name: cc.rerun(probe(module), SLOW_REPO))
    for name, job in jobs.items():
        RESULTS[name] = POOL.submit(job)


def tearDownModule() -> None:
    POOL.shutdown(wait=True)
    cc.REPO = SAVED_REPO
    for key, value in SAVED_ENV.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    shutil.rmtree(BASE, ignore_errors=True)


def outcome(name: str):
    return RESULTS[name].result(timeout=300)


# ----------------------------------------------------------------------------------------------------------------- the real text

class RealTextTest(unittest.TestCase):
    def test_every_count_in_claude_md_matches_the_code(self) -> None:
        self.assertEqual([], outcome("real claims"))

    def test_the_measured_seconds_comments_name_the_current_count(self) -> None:
        self.assertEqual([], outcome("real measured"))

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
                self.assertTrue((cc.ROOT / cc.test_file(repro.module)).is_file(), repro.module)
        self.assertGreater(historical, 5)

    def test_a_stale_count_names_the_line_the_phrase_the_stated_and_the_computed_value(self) -> None:
        text = REAL_TEXT.replace(PHRASE, f"the module ({STATED + 1} tests) gives")
        self.assertNotEqual(text, REAL_TEXT)
        problems = cc.claim_problems(text, root=cc.ROOT)
        self.assertEqual(1, len(problems), problems)
        line = REAL_TEXT.count("\n", 0, REAL_TEXT.index(PHRASE)) + 1
        for part in (f"CLAUDE.md line {line}", f"the module ({STATED + 1} tests) gives", f"states {STATED + 1}", f"has {STATED}", "Fix:"):
            self.assertIn(part, problems[0])

    def test_the_other_historical_numbers_of_a_phrase_are_not_compared_with_the_files(self) -> None:
        """A slot measured against an old commit is not a count of HEAD: changing it is for `--slow` to find."""
        said = re.search(r"failures=(\d+) against 5443f32", REAL_TEXT)
        self.assertIsNotNone(said)
        text = REAL_TEXT.replace(said.group(0), f"failures={int(said.group(1)) + 1} against 5443f32")
        self.assertNotEqual(text, REAL_TEXT)
        self.assertEqual([], cc.claim_problems(text, root=cc.ROOT))

    def test_the_constants_the_registry_reads_with_ast_are_checked_too(self) -> None:
        """`5 rounds`, `minimum of 3 runs`, `minimum of 2 runs` and the 100-line window were NOT_CODE (exempt for any text): now each is the
        value of a constant, a default parameter or a keyword, read with ast."""
        cap = cc.int_constant(cc.ROOT, cc.LEDGER, "DEFAULT_CAP")
        repeats = cc.parameter_default(cc.ROOT, "tests/growth.py", "assert_not_quadratic", "repeats")
        selftest = cc.call_keyword(cc.ROOT, "tests/test_pin_growth.py", "assert_not_quadratic", "repeats", bound=2.5)
        window = 2 * cc.int_constant(cc.ROOT, cc.PIN, "DIFF_WINDOW")
        edits = ((f"({cap} rounds,", f"({cap + 1} rounds,"), (f"(minimum of {repeats} runs)", f"(minimum of {repeats + 1} runs)"),
                 (f"minimum of {selftest} runs, bound", f"minimum of {selftest + 1} runs, bound"),
                 (f"a {window}-line window", f"a {window + 1}-line window"))
        text = REAL_TEXT
        for stated, was in edits:
            self.assertIn(stated, REAL_TEXT)
            text = text.replace(stated, was)
        problems = cc.claim_problems(text, root=cc.ROOT)
        self.assertEqual(len(edits), len(problems), problems)
        for (stated, was), problem in zip(edits, problems):
            self.assertIn(was.strip("("), problem)
            self.assertIn("Fix: write", problem)

    def test_a_count_in_a_not_code_phrase_cannot_hide_a_new_one(self) -> None:
        """A NOT_CODE phrase, and a historical one such as `{n} against ce6b0df`, exempted every occurrence anywhere (review of ba74f4f):
        a second sentence that reuses the words now fails the match count of the entry, and a historical phrase names its sentence."""
        for entry in cc.NOT_CODE:
            with self.subTest(phrase=entry.phrase):
                problems = problems_of(entry.phrase + "\n" + entry.phrase + "\n", not_code=(entry,))
                self.assertTrue(any("stands 2 times" in p and f"times={entry.times}" in p for p in problems), problems)
        claim = next(c for c in cc.CLAIMS if "ce6b0df" in c.phrase)
        self.assertGreater(len(claim.phrase), 60, "a historical phrase names one sentence, not a tail others can reuse")
        problems = cc.claim_problems(REAL_TEXT + "\nIt gave failures=7 against ce6b0df again.\n", root=cc.ROOT)
        self.assertTrue(any("`7`" in p and "no registry entry covers" in p for p in problems), problems)


# -------------------------------------------------------------------------------------------- the sibling forms of one count

NOUN_FORMS = {
    "bold number": "**{n}** tests", "bold phrase": "**{n} tests**", "code span": "`{n}` tests", "underscore": "_{n}_ tests",
    "double underscore": "__{n}__ tests", "named entity": "{n}&nbsp;tests", "decimal entity": "{n}&#160;tests", "hex entity": "{n}&#xA0;tests",
    "two spaces": "{n}  tests", "tab": "{n}\ttests", "line break": "{n}\ntests", "CRLF": "{n}\r\ntests", "hyphen": "{n}-test",
    "title case": "{n} Tests", "upper case": "{n} TESTS", "singular": "{n} test", "unit": "{n} unit tests", "new": "{n} new tests",
    "title case with a word": "{n} Unit Tests", "emphasis and entity": "**{n}**&nbsp;**tests**",
}
STANDALONE_FORMS = {"equals": "n={n} tests", "hash": "#{n} tests", "cases": "{n} Cases", "TESTS": "{n} TESTS", "mutants": "{n} mutants",
                    "probe": "`{n}` probes", "vulnerabilities": "{n} vulnerabilities"}


class SiblingFormTest(unittest.TestCase):
    """The canonical form of a count is `23 tests`. Every form below says the same, so its verdict is the canonical one."""

    N = 23

    def forms(self):
        for label, form in {**NOUN_FORMS, **STANDALONE_FORMS}.items():
            yield label, form.format(n=self.N)
        for space in input_variants.SPACES:
            yield f"U+{ord(space):04X} between", f"{self.N}{space}tests"
        for name, brk in input_variants.LINE_BREAKS.items():
            yield f"{name} between", f"{self.N}{brk}tests"
        yield "no-break and thin spaces", f"{self.N}\u00a0\u202f tests"

    def test_an_unregistered_count_in_every_form_fails_and_names_the_fix(self) -> None:
        for label, form in self.forms():
            with self.subTest(form=label):
                problems = problems_of(f"The new module has {form} today.\n")
                self.assertEqual(1, len(problems), problems)
                self.assertIn("no registry entry covers", problems[0])
                self.assertIn("CLAIMS entry", problems[0])
                self.assertIn("NOT_CODE", problems[0])
                self.assertIn("scripts/check_claims.py", problems[0])
                self.assertIn("line 1", problems[0])

    def test_a_registered_correct_count_passes_in_every_form(self) -> None:
        for label, form in self.forms():
            if label in STANDALONE_FORMS or label == "no-break and thin spaces":
                continue
            with self.subTest(form=label):
                self.assertEqual([], problems_of(f"the module ({form}) gives\n", (stand_in(self.N),)))

    def test_a_registered_stale_count_fails_in_every_form_naming_both_values(self) -> None:
        for label, form in self.forms():
            if label in STANDALONE_FORMS or label == "no-break and thin spaces":
                continue
            with self.subTest(form=label):
                problems = problems_of(f"the module ({form}) gives\n", (stand_in(self.N + 1),))
                self.assertEqual(1, len(problems), problems)
                self.assertIn(f"states {self.N}", problems[0])
                self.assertIn(f"has {self.N + 1}", problems[0])
                self.assertIn("line 1", problems[0])

    def test_a_space_inside_the_registered_phrase_is_read_like_one_space(self) -> None:
        text = "the\u00a0module  (23\ttests)\u202fgives\n"
        self.assertEqual([], problems_of(text, (stand_in(23),)))
        self.assertEqual(1, len(problems_of(text, (stand_in(24),))))

    def test_every_number_of_a_slash_list_counts(self) -> None:
        text = "The generator builds 21/16/10 layouts.\n"
        self.assertEqual(3, len(problems_of(text)))
        claim = stand_in((21, 16, 10), "builds {n}/{n}/{n} layouts")
        self.assertEqual([], problems_of(text, (claim,)))
        problems = problems_of(text, (stand_in((21, 17, 10), "builds {n}/{n}/{n} layouts"),))
        self.assertEqual(1, len(problems), problems)
        self.assertIn("slot 2", problems[0])

    def test_a_number_with_a_thousands_separator_or_a_k_is_one_number(self) -> None:
        self.assertEqual(1, len(problems_of("It builds 1,200 lines and 100k lines more.\n", not_code=(cc.NotCode("100k lines", "an input"),))))
        self.assertEqual([], problems_of("a compare of 100k lines\n", not_code=(cc.NotCode("a compare of 100k lines", "an input"),)))

    def test_a_number_not_next_to_a_counted_noun_is_not_a_count(self) -> None:
        text = "Version 2.1.353 of 2026-12-22, port 8080, 3 files, PR #16, commit 60f3895, 1.5 days of work, 7df5763-12 and a1b2c3d4 tests.\n"
        self.assertEqual([], problems_of(text))

    def test_up_to_two_words_may_stand_between_the_number_and_the_noun_not_three(self) -> None:
        self.assertEqual(1, len(problems_of("It has 23 big new tests.\n")))
        self.assertEqual([], problems_of("It has 23 big new old tests.\n"))  # a limit of the reading, named in CLAUDE.md

    def test_a_slot_is_plain_ascii_digits_without_a_leading_zero(self) -> None:
        for said in ("4,1", "041", "1,000", "0023", "\u0662\u0663", "2 3", "23.0"):
            with self.subTest(said=said):
                problems = problems_of(f"the module ({said} tests) gives\n", (stand_in(41),))
                self.assertTrue(any("registered phrase not in CLAUDE.md" in p for p in problems), problems)
        self.assertEqual([], problems_of("the module (0 tests) gives\n", (stand_in(0),)))
        self.assertEqual([], problems_of("the module (41 tests) gives\n", (stand_in(41),)))

    def test_a_registered_phrase_that_moved_is_reported(self) -> None:
        problems = problems_of("the module (23 tests) now gives\n", (stand_in(23),))
        self.assertTrue(any("registered phrase not in CLAUDE.md" in p and "the module ({n} tests) gives" in p and "edit the phrase" in p
                            for p in problems), problems)

    def test_a_not_code_phrase_that_moved_is_reported(self) -> None:
        entry = cc.NotCode("over 90 days", "a policy")
        problems = problems_of("It stays over 91 days.\n", not_code=(entry,))
        self.assertTrue(any("NOT_CODE phrase not in CLAUDE.md" in p and "over 90 days" in p for p in problems), problems)
        self.assertTrue(any("91 days" in p and "no registry entry covers" in p for p in problems), problems)


class MatchCountTest(unittest.TestCase):
    def test_a_phrase_that_stands_twice_fails_unless_its_entry_says_so(self) -> None:
        text = "the module (23 tests) gives a\nthe module (23 tests) gives b\n"
        problems = problems_of(text, (stand_in(23),))
        self.assertEqual(1, len(problems), problems)
        for part in ("`the module ({n} tests) gives`", "stands 2 times", "lines 1, 2", "times=1", "times=", "longer"):
            self.assertIn(part, problems[0])
        self.assertEqual([], problems_of(text, (stand_in(23, times=2),)))

    def test_every_copy_of_a_repeated_phrase_is_checked_for_its_value(self) -> None:
        problems = problems_of("the module (23 tests) gives a\nthe module (24 tests) gives b\n", (stand_in(23, times=2),))
        self.assertEqual(1, len(problems), problems)
        self.assertIn("line 2", problems[0])

    def test_a_not_code_entry_that_covers_no_count_is_dead(self) -> None:
        problems = problems_of("exit 1 when not clean\n", not_code=(cc.NotCode("exit 1 when not", "an exit code"),))
        self.assertEqual(1, len(problems), problems)
        self.assertIn("covers no number", problems[0])
        self.assertIn("delete it from NOT_CODE", problems[0])

    def test_a_not_code_phrase_that_stands_twice_fails_unless_its_entry_says_so(self) -> None:
        text = "hid 12 Findings once and hid 12 Findings again\n"
        self.assertEqual(1, len(problems_of(text, not_code=(cc.NotCode("hid 12 Findings", "a past mistake"),))))
        self.assertEqual([], problems_of(text, not_code=(cc.NotCode("hid 12 Findings", "a past mistake", times=2),)))

    def test_a_registry_that_covers_a_number_only_by_a_phrase_that_stands_elsewhere_still_fails_a_new_count(self) -> None:
        text = "hid 12 Findings; and it also hid 12 Findings\n"
        problems = problems_of(text, not_code=(cc.NotCode("hid 12 Findings", "a past mistake"),))
        self.assertTrue(any("stands 2 times" in p for p in problems), problems)


# ----------------------------------------------------------------------------------------------------- the MEASURED_SECONDS comments

class MeasuredCommentTest(unittest.TestCase):
    def tree(self, entry: str, tests: int = 3) -> Path:
        base = Path(tempfile.mkdtemp(dir=BASE))
        (base / "scripts").mkdir()
        (base / "tests").mkdir()
        (base / "scripts" / "run_tests.py").write_text(f"MEASURED_SECONDS = {{\n{entry}\n}}\n", encoding="utf-8")
        body = "import unittest\nclass A(unittest.TestCase):\n" + "".join(f"    def test_{i}(self): pass\n" for i in range(tests))
        for name in ("test_x", "test_y"):
            (base / "tests" / f"{name}.py").write_text(body, encoding="utf-8")
        return base

    def inline(self, comment: str) -> Path:
        return self.tree(f'    "test_x": 1.0,  # {comment}')

    def test_a_bare_count_is_the_current_count(self) -> None:
        self.assertEqual([], cc.measured_problems(self.inline("one run, 3 tests")))
        problems = cc.measured_problems(self.inline("one run, 2 tests"))
        self.assertEqual(1, len(problems), problems)
        self.assertIn("`test_x`", problems[0])
        self.assertIn("2 tests", problems[0])
        self.assertIn("the module has 3 tests", problems[0])
        self.assertIn("then, 3 now", problems[0])

    def test_the_older_state_on_purpose_checks_only_its_current_part(self) -> None:
        self.assertEqual([], cc.measured_problems(self.inline("2 tests then, 3 now")))
        self.assertEqual([], cc.measured_problems(self.inline("2 tests then, 3 since the review")))
        self.assertEqual(1, len(cc.measured_problems(self.inline("2 tests then, 4 now"))))

    def test_the_older_state_may_name_the_noun_twice(self) -> None:
        """`15 tests then, 23 tests now` failed saying the comment states `15 tests` (nit of the review of ba74f4f)."""
        self.assertEqual([], cc.measured_problems(self.inline("2 tests then, 3 tests now")))
        self.assertEqual([], cc.measured_problems(self.inline("2 unit tests then, 3 new tests since the review")))
        problems = cc.measured_problems(self.inline("2 tests then, 4 tests now"))
        self.assertEqual(1, len(problems), problems)
        self.assertIn("2 tests then, 4 tests now", problems[0])

    def test_only_the_first_count_of_a_comment_is_the_modules(self) -> None:
        self.assertEqual([], cc.measured_problems(self.inline("3 tests: 10 mutants, each against 1 or 2 tests")))
        self.assertEqual(1, len(cc.measured_problems(self.inline("4 tests: 10 mutants, each against 1 or 3 tests"))))

    def test_a_measurement_at_an_older_count_is_history(self) -> None:
        self.assertEqual([], cc.measured_problems(self.inline("3 tests (45.7 s at 2 tests)")))

    def test_a_stale_count_in_every_sibling_form_is_found(self) -> None:
        """The first reading missed `22 unit tests`, a no-break space, two spaces and `**22** tests` (review of ba74f4f)."""
        for label, form in (("unit", "2 unit tests"), ("no-break space", "2\u00a0tests"), ("two spaces", "2  tests"), ("bold", "**2** tests"),
                            ("code", "`2` tests"), ("entity", "2&nbsp;tests"), ("title case", "2 Tests"), ("hyphen", "2-test"),
                            ("thin space", "2\u202ftests"), ("tab", "2\ttests")):
            with self.subTest(form=label):
                problems = cc.measured_problems(self.inline(f"one run, {form}"))
                self.assertEqual(1, len(problems), problems)
                self.assertIn("the module has 3 tests", problems[0])
                self.assertEqual([], cc.measured_problems(self.inline(f"one run, {form.replace('2', '3')}")))

    def test_the_comment_above_the_key_and_on_any_line_of_the_value_is_read(self) -> None:
        for label, entry in (("above", '    # measured, 2 tests\n    "test_x": 1.0,'),
                             ("on the last line of a value that spans lines", '    "test_x": (\n        1.0\n    ),  # 2 tests'),
                             ("inside a value that spans lines", '    "test_x": (  # 2 tests\n        1.0\n    ),'),
                             ("two comments", '    # measured on one machine\n    "test_x": 1.0,  # 2 tests'),
                             ("on the line of a key whose value is on the next", '    "test_x":  # 2 tests\n        1.0,')):
            with self.subTest(where=label):
                problems = cc.measured_problems(self.tree(entry))
                self.assertEqual(1, len(problems), problems)
                self.assertIn("the module has 3 tests", problems[0])
        self.assertEqual([], cc.measured_problems(self.tree('    # measured, 3 tests\n    "test_x": 1.0,')))

    def test_a_comment_line_above_a_key_belongs_to_that_key_and_not_to_the_entry_before(self) -> None:
        problems = cc.measured_problems(self.tree('    "test_x": 1.0,\n    # 9 tests\n    "test_y": 2.0,'))
        self.assertEqual(1, len(problems), problems)
        self.assertIn("`test_y`", problems[0])
        self.assertNotIn("`test_x`", problems[0])
        self.assertEqual([], cc.measured_problems(self.tree('    "test_x": 1.0,  # 3 tests\n\n    # unrelated\n    "test_y": 2.0,')))

    def test_inherited_and_mixin_methods_are_counted_once_per_test_case(self) -> None:
        base = Path(tempfile.mkdtemp(dir=BASE))
        (base / "tests").mkdir()
        (base / "tests" / "test_y.py").write_text(
            "import unittest\nclass Mixin:\n    def test_shared(self): pass\nclass Base(unittest.TestCase):\n    def test_a(self): pass\n"
            "class Child(Base, Mixin):\n    def test_b(self): pass\nclass Helper:\n    def test_not_a_case(self): pass\n", encoding="utf-8")
        # Base: a; Child: a, b, shared (Mixin is a plain class of the module, found through the base list)
        self.assertEqual(4, cc.count_tests(base, "test_y"))


class CountedModuleTest(unittest.TestCase):
    """The modules whose count is compared with unittest come from the registry and the comments (a fixed set missed `test_merge_gate`
    194 against 207 and `test_prose_gate_differential` 4 against 129, review of ba74f4f)."""

    def test_the_counted_modules_are_derived_from_the_registry_and_the_comments(self) -> None:
        modules = cc.counted_modules(cc.ROOT)
        self.assertTrue({m for claim in cc.CLAIMS for m in claim.modules} <= modules)
        commented = {m for m, _line, comment in cc.measured_comments(cc.ROOT) if cc.TESTS_IN_COMMENT.search(comment)}
        self.assertTrue(commented <= modules)
        self.assertGreater(len(commented), 5)
        extra = cc.tests_claim("generated ({n} tests)", "test_prose_gate_differential")
        self.assertIn("test_prose_gate_differential", cc.counted_modules(cc.ROOT, cc.CLAIMS + (extra,)))
        self.assertNotIn("test_prose_gate_differential", modules)

    def test_the_static_count_is_what_unittest_loads_or_the_module_is_counted_with_the_loader(self) -> None:
        """A1: for each counted module either the count by ast equals what unittest loads, or the module makes tests another way
        and `count_tests` asks unittest. Otherwise the failure names the module: make `makes_tests_dynamically` see how it makes them."""
        loaded = outcome("loader counts")
        self.assertEqual(sorted(cc.counted_modules(cc.ROOT)), sorted(loaded))
        for name in sorted(loaded):
            with self.subTest(module=name):
                tree = ast.parse(cc.module_path(cc.ROOT, name).read_bytes().decode("utf-8"))
                by_ast = sum(len(found) for found in cc.test_classes(tree).values())
                if by_ast != loaded[name]:
                    self.assertTrue(cc.makes_tests_dynamically(tree),
                                    f"{name}: unittest loads {loaded[name]} tests, the ast count is {by_ast}, and the module is not "
                                    "recognised as one that makes tests dynamically. Fix: teach makes_tests_dynamically in "
                                    "scripts/check_claims.py the way it makes them, so count_tests asks unittest")
                else:
                    self.assertEqual(by_ast, cc.count_tests(cc.ROOT, name), name)

    def test_a_module_that_makes_its_tests_with_setattr_is_counted_with_the_loader(self) -> None:
        source = (BASE / "generated" / "tests" / "test_generated.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        self.assertEqual(1, sum(len(found) for found in cc.test_classes(tree).values()), "the source shows one `def test`")
        self.assertTrue(cc.makes_tests_dynamically(tree))
        self.assertEqual(5, outcome("generated count"))
        problems = outcome("generated claim")
        self.assertEqual(1, len(problems), problems)
        self.assertIn("has 5", problems[0])

    def test_a_module_unittest_cannot_load_is_not_read_as_a_count(self) -> None:
        with self.assertRaises(LookupError) as raised:
            outcome("broken")
        self.assertIn("test_broken", str(raised.exception))


# ----------------------------------------------------------------------------------------------------------- the process

class ProcessTest(unittest.TestCase):
    def check_not_read(self, name: str, *words: str) -> None:
        done = outcome(name)
        out, err = text_of(done)
        self.assertEqual(2, done.returncode, f"{name}: {out}{err}")
        self.assertNotIn("Traceback", err, name)
        self.assertEqual("", out, name)
        self.assertEqual(1, len(err.strip().splitlines()), f"{name}: one line on stderr, got {err!r}")
        for word in words:
            self.assertIn(word, err, name)

    def test_the_check_exits_0_on_the_real_tree(self) -> None:
        done = outcome("real")
        out, err = text_of(done)
        self.assertEqual(0, done.returncode, err)
        self.assertIn("match CLAUDE.md and the code", out)

    def test_a_stale_count_is_exit_1_with_the_fix_on_stderr(self) -> None:
        done = outcome("stale")
        out, err = text_of(done)
        self.assertEqual(1, done.returncode, out + err)
        self.assertIn(f"states {STATED + 1}", err)
        self.assertIn(f"has {STATED}", err)
        self.assertIn("Fix: write", err)

    def test_a_tree_that_cannot_be_read_is_exit_2_never_1_or_a_traceback(self) -> None:
        self.check_not_read("empty", "cannot read", "KIT_CLAIMS_ROOT")

    def test_a_fixture_of_another_shape_is_exit_2_not_the_stale_count_code(self) -> None:
        """The coordinator's reproduction of the review of ba74f4f: `{"cases": []}` raised AttributeError and exited 1."""
        self.check_not_read("shape", "could not be computed", "osv_layout_readings.json")

    def test_a_fixture_that_is_not_json_is_exit_2(self) -> None:
        self.check_not_read("not json", "could not be computed", "JSONDecodeError")

    def test_a_fixture_with_a_missing_key_is_exit_2(self) -> None:
        self.check_not_read("no key", "could not be computed", "KeyError")

    def test_a_missing_input_file_is_exit_2(self) -> None:
        self.check_not_read("no file", "could not be computed", "osv_config_readings.json")

    def test_a_declared_list_of_another_type_is_exit_2(self) -> None:
        self.check_not_read("line breaks", "could not be computed", "LINE_BREAKS")

    def test_an_unexpected_exception_is_exit_2_with_a_reason_on_a_cp1252_pipe(self) -> None:
        self.check_not_read("boom", "internal error", "RuntimeError")
        self.assertIn("boom \u65e5", text_of(outcome("boom"))[1], "output is UTF-8: text a cp1252 pipe cannot write arrives whole")

    def test_with_no_stderr_the_messages_go_nowhere_not_to_stdout(self) -> None:
        """print(file=None) writes to stdout (a closed descriptor, pythonw): the kit scripts' exit-contract row says never."""
        done = outcome("no stderr, stale")
        out, err = text_of(done)
        self.assertEqual((1, "", ""), (done.returncode, out, err), "a stale count with no stderr: exit 1, nothing on stdout")
        done = outcome("no stderr, unreadable")
        out, err = text_of(done)
        self.assertEqual((2, "", ""), (done.returncode, out, err))

    def test_with_no_stdout_a_stale_count_is_still_exit_1(self) -> None:
        done = outcome("no stdout, stale")
        out, err = text_of(done)
        self.assertEqual(1, done.returncode, out + err)
        self.assertNotIn("Traceback", err)
        self.assertIn(f"states {STATED + 1}", err)

    def test_the_fast_part_takes_well_under_the_budget(self) -> None:
        """Requirement: the default part adds under 2 s to the test run (this module's own wall time is what run_tests prints)."""
        times = []
        for _ in range(3):  # the fastest of 3: one wall time took 2.33 s beside the other modules of run_tests (2026-12-23)
            started = time.monotonic()
            cc.claim_problems(REAL_TEXT, root=cc.ROOT)
            cc.measured_problems(cc.ROOT)
            times.append(time.monotonic() - started)
            if times[-1] < 1.5:
                break
        self.assertLess(min(times), 1.5)


class OptionTest(unittest.TestCase):
    def run_in_process(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cc.run(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_only_that_selects_nothing_is_exit_2_not_the_success_line(self) -> None:
        for argv in (("--only", "NOPE"), ("--slow", "--only", "NOPE"), ("--slow", "--only", "layouts")):
            with self.subTest(argv=argv):
                code, out, err = self.run_in_process(*argv)
                self.assertEqual(2, code, out + err)
                self.assertEqual("", out)
                self.assertEqual(1, len(err.strip().splitlines()), err)
                self.assertIn("Fix:", err)
        self.assertIn("no historical claim has `layouts`", self.run_in_process("--slow", "--only", "layouts")[2])
        self.assertIn("means nothing without --slow", self.run_in_process("--only", "NOPE")[2])


# ------------------------------------------------------------------------------------------------------------------- --slow

class SlowRunnerTest(unittest.TestCase):
    """The rerun on a throwaway repository: `probe3.txt` holds how many subtests fail at the commit, `probe0.txt` none."""

    def test_the_rerun_reads_the_number_of_the_old_commit(self) -> None:
        self.assertEqual(3, outcome("rerun many")[0])
        self.assertEqual(3, outcome("rerun test metric")[0])
        self.assertEqual(0, outcome("rerun none")[0])

    def test_a_stated_number_that_differs_is_a_mismatch_and_one_that_matches_is_reported(self) -> None:
        mismatches, unable, report = outcome("slow differs")
        self.assertEqual([], unable)
        self.assertEqual([], report)
        self.assertEqual(1, len(mismatches))
        self.assertIn("states 5", mismatches[0])
        self.assertIn("rerun gives 3", mismatches[0])
        mismatches, unable, report = outcome("slow matches")
        self.assertEqual(([], []), (mismatches, unable))
        self.assertEqual(1, len(report))

    def test_a_commit_that_is_not_there_is_not_run_and_never_counted_as_passed(self) -> None:
        number, note = outcome("rerun not a commit")
        self.assertIsNone(number)
        self.assertIn("0" * 40, note)

    def assert_not_run(self, name: str, *words: str) -> None:
        number, note = outcome(name)
        self.assertIsNone(number, f"{name} was read as the measured count {number}: {note}")
        for word in words:
            self.assertIn(word, note, name)
        self.assertNotIn("write", note, f"{name}: a not-run note must not tell anyone to write a number")

    def test_a_module_that_does_not_import_is_not_run(self) -> None:
        """`write 0` after the module `test_gate_vs_tools` raised on import (review of ba74f4f)."""
        self.assert_not_run("rerun test_noimport", "does not import", "a_module_that_does_not_exist_anywhere")

    def test_a_module_that_crashes_is_not_run(self) -> None:
        self.assert_not_run("rerun test_crash", "no complete unittest result", "crashed")

    def test_a_module_that_runs_no_test_is_not_run(self) -> None:
        self.assert_not_run("rerun test_none", "no tests ran")

    def test_a_module_that_skips_a_test_is_not_run_and_names_the_reason(self) -> None:
        self.assert_not_run("rerun test_skip", "1 test(s) skipped", "needs a tool that is missing")

    def test_a_module_whose_fixture_fails_is_not_run(self) -> None:
        self.assert_not_run("rerun test_setup", "setUpClass")

    def test_a_crashed_module_is_in_the_not_run_list_and_nowhere_else(self) -> None:
        mismatches, unable, report = outcome("slow crash")
        self.assertEqual(([], []), (mismatches, report))
        self.assertEqual(1, len(unable))
        self.assertTrue(unable[0].startswith("line 1"), unable[0])
        self.assertIn("not run", unable[0])
        self.assertIn("Fix:", unable[0])
        self.assertNotIn("Fix: write", unable[0])

    def test_a_grandchild_that_keeps_running_does_not_hold_the_rerun_past_its_timeout(self) -> None:
        """`--slow` took 15.2 s for a timeout of 2 s because a process the module started kept the pipes open (review of ba74f4f).
        The streams are files and the tree is killed: the rerun ends within 5 s of the deadline, as "not run"."""
        (number, note), seconds = outcome("rerun hang")
        self.assertIsNone(number)
        self.assertIn(f"timed out after {HANG_TIMEOUT:g} s", note)
        self.assertIn("may still be running", note)
        self.assertLess(seconds, HANG_TIMEOUT + 5 + 3, "the rerun outlived its deadline by more than the 5 s the kill may take (+3 s of slack)")
        beat = BASE / "beat"
        if beat.is_file():  # the grandchild wrote once; after the kill it must stop (killing the tree is best effort, but here it works)
            size = beat.stat().st_size
            time.sleep(0.2)
            self.assertEqual(size, beat.stat().st_size, "the grandchild of the module is still writing after the rerun returned")


class MetricTest(unittest.TestCase):
    def test_a_verdict_is_read_from_the_summary_of_unittest(self) -> None:
        output = "test_a (m.T.test_a) ... ok\n\n----------------------------------------------------------------------\nRan 3 tests in 0.1s\n\nFAILED (failures=2, errors=1)\n"
        self.assertEqual((True, ""), cc.complete_result(output, 1))
        self.assertEqual(3, cc.read_metric("failures", output))
        self.assertEqual(2, cc.read_metric("test:test_a", "FAIL: test_a (m.T.test_a) (i=0)\nFAIL: test_a (m.T.test_a) (i=1)\n"))

    def test_an_exit_code_that_disagrees_with_the_verdict_is_not_a_result(self) -> None:
        output = "Ran 1 test in 0.1s\n\nOK\n"
        self.assertEqual((True, ""), cc.complete_result(output, 0))
        self.assertFalse(cc.complete_result(output, 1)[0])
        self.assertFalse(cc.complete_result("", 0)[0])
        self.assertFalse(cc.complete_result("Ran 0 tests in 0.0s\n\nOK\n", 0)[0])
        self.assertFalse(cc.complete_result("Ran 2 tests in 0.0s\n\nOK (skipped=1)\n", 0)[0])


if __name__ == "__main__":
    unittest.main()
