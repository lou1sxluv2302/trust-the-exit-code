#!/usr/bin/env python3
"""A count that CLAUDE.md states about the code must match the code, and a new count must say how it is computed.

    python scripts/check_claims.py             the fast part (stdlib, reads files, well under a second); exit 0 true, 1 a claim is stale
                                               or a count phrase is not registered, 2 CLAUDE.md or the code cannot be read or
                                               computed (a reason on stderr, never a traceback; 1 is only ever "a count is wrong")
    python scripts/check_claims.py --slow      (`--only TEXT` keeps the claims whose phrase has TEXT; with nothing selected it exits 2)
                                               also rerun every claim that was measured against an old commit (a few minutes);
                                               exit 1 when a rerun gives another number, 2 when one cannot run (named, never counted
                                               as passed, never a "write N"): the module does not import, crashes, runs no test, skips
                                               a test, prints no complete unittest result or outlives its timeout. Local only: not in
                                               the check command and not in CI.
    KIT_CLAIMS_ROOT=<folder>                   read CLAUDE.md, scripts/run_tests.py, tests/ and plugins/ from another tree (a `git archive` of
                                               an old commit with those four): how the check was proven on the commits that recounted by hand

Why (owner, 2026-12-22): reviewers found a stale count in CLAUDE.md again and again, never a check: b5f9a5a, c6afef7 and
9c7a3af each fixed counts the commit before had left stale ("the module (21 tests)", "failures=22", layouts 20/15/9), and on
the grok/build-support branch rounds 4 and 5 found a stale probe count and "all 10 are caught" when 9 mutants run.

Three kinds of number, all in CLAUDE.md prose:
- CLAIMS, fast: a count of something in the files at HEAD (tests in a module, entries of a fixture or a declared dict, a
  constant or a default parameter read with `ast`). Each has a function that computes it; the stated number must equal it.
- CLAIMS, historical: a number measured by running a test module against an old commit's script (`KIT_VULN_SCAN_PATH=...`). The
  default check only requires that it is registered with the command (`Repro`) that reproduces it; `--slow` reruns it. A slot of a
  phrase can be fast while another is historical ("15 of 284 cases fail": 284 is the fixture, 15 is the run).
- NOT_CODE: a number that is not a count of code (a duration, a version, a date, a parameter, a count of the scanner's
  output on one day, a snapshot of a past review), with the reason.
Any number in CLAUDE.md that sits next to a counted noun (`COUNT_RE`) and is in none of the three fails, so a new count cannot
be added without saying how it is checked.

The text is read after `normalise`, so the sibling forms of one count give one verdict: Markdown emphasis and code marks around
a number are removed (`**23** tests`, `` `23` tests ``), HTML entities and every Unicode space (NBSP, U+202F, a tab, a line
break, two spaces) are one space, `23-test` is `23 test`, the noun is read in any case and in the singular, up to two words may
stand between the number and the noun (`23 unit tests`, `12 new tests`), each number of a slash list counts (`21/16/10 layouts`)
and `n=23` or `#23` are numbers. A slot is plain ASCII digits with no leading zero (`4,1` and `041` fill nothing). Each entry says
how many times it matches (`times`, default once), so a phrase that is too generic, or a dead one, fails. Not read: a number
with no counted noun after it ("All 10 are caught"), and numbers written as words.

Also checked here: the "N tests" in the `MEASURED_SECONDS` comments of scripts/run_tests.py (`measured_problems`): every comment
of the entry (from the key to the end of the value, and a comment line directly above the key). A bare count there is the
current count of the module; `N tests then, M now` (or `M tests now`) keeps the older state on purpose and checks M; `at N tests`
is a measurement of the past and is not checked.

CLAUDE.md is Markdown, so it is read with regular expressions; Python is read with `ast` and `tokenize` (never a regex over
code, see tests/test_code_regex.py).
"""
from __future__ import annotations

import argparse
import ast
import html
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tokenize
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from git_env import run_git  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ["KIT_CLAIMS_ROOT"]).resolve() if os.environ.get("KIT_CLAIMS_ROOT") else HERE.parent
REPO = HERE.parent  # where git objects are read from in --slow, whatever KIT_CLAIMS_ROOT says


class NotRead(Exception):
    """CLAUDE.md or the code cannot be read or computed: exit 2, never the "a count is wrong" exit 1."""


def one_line(value: object) -> str:
    return " ".join(str(value).split())


def say(message: str) -> None:
    """A line on stderr; with no stderr (a closed descriptor, pythonw) it goes nowhere: print(file=None) would write it to stdout."""
    if sys.stderr is None:
        with open(os.devnull, "w", encoding="utf-8") as sink:
            print(message, file=sink)
    else:
        print(message, file=sys.stderr)


def show(message: str) -> None:
    if sys.stdout is not None:
        print(message)


SLOT = "{n}"
NOUNS = ("tests?|subtests?|layouts?|spellings?|cases?|mutants?|configs?|failures?|readings?|variants?|findings?|"
         r"vulnerabilit(?:y|ies)|probes?|lines?|days?|rounds?|runs?|commits?|process(?:es)?|cores?|accepted|errors?")
NUMBER = r"\d+(?:,\d{3})*k?"
NUMBER_LIST = NUMBER + "(?:/" + NUMBER + ")*"
WORDS = r"(?:[^\W\d_]+ ){0,2}"  # up to two words between the number and the noun ("23 unit tests", "12 new tests")
COUNT_RE = re.compile(
    r"(?<![\w.^/-])(?:(?P<a>" + NUMBER_LIST + r")(?: of (?P<b>" + NUMBER_LIST + r"))? " + WORDS + "(?:" + NOUNS + r")\b"
    r"|(?P<c>\d+) of (?P<d>\d+)\b)|\bfailures[= ](?P<e>\d+)", re.IGNORECASE)
NUMBER_RE = re.compile(NUMBER)


@dataclass(frozen=True)
class Repro:
    """How a number measured against an old commit is measured again: the file `path` of `commit` is the script under test
    (named to the test module by `env`; a folder holding it when `folder`), the module runs with `python -m unittest -v` in tests/,
    and `metric` reads the number: "failures" (failures plus errors of the summary line), "test:<name>" (FAIL or ERROR lines of
    that test, one per failing subtest) or "lines:<regex>" (output lines that match)."""
    commit: str
    path: str
    env: str
    module: str
    metric: str = "failures"
    folder: bool = False


@dataclass(frozen=True)
class Claim:
    """`phrase` is the exact CLAUDE.md text, with SLOT where a stated number stands. `fast(root)` gives, per slot, the value
    computed from the files at HEAD or None when only a rerun can tell; `repro` gives, per slot, how to rerun it (None where
    `fast` has the value). `what` says in words how the fast values are computed (it is in the error message). `times` is how
    many times the phrase stands in CLAUDE.md (a phrase that matches another number of times fails). `modules` are the test
    modules whose test count the claim states (the A1 comparison with unittest reads them)."""
    phrase: str
    fast: Callable[[Path], tuple]
    what: str
    repro: tuple = ()
    times: int = 1
    modules: tuple = ()


@dataclass(frozen=True)
class NotCode:
    """`phrase` is exact CLAUDE.md text holding a number next to a counted noun that is not a count of code; `reason` says what
    it is. `times` as in Claim. An entry that covers no such number is dead and fails."""
    phrase: str
    reason: str
    times: int = 1


# ------------------------------------------------------------------------------------------------ computing from files

def read_text(root: Path, relative: str) -> str:
    return (root / relative).read_bytes().decode("utf-8")


def test_classes(tree: ast.Module) -> dict[str, set[str]]:
    """class name -> its `test*` method names, inherited ones included, for every class of the module that is a
    `unittest.TestCase` (directly, or through a base class of the same module)."""
    classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}

    def is_case(node: ast.ClassDef, seen: tuple = ()) -> bool:
        for base in node.bases:
            if isinstance(base, ast.Attribute) and base.attr == "TestCase":
                return True
            if isinstance(base, ast.Name):
                if base.id == "TestCase":
                    return True
                if base.id in classes and base.id not in seen and is_case(classes[base.id], seen + (base.id,)):
                    return True
        return False

    def methods(node: ast.ClassDef, seen: tuple = ()) -> set[str]:
        found = {n.name for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test")}
        for base in node.bases:
            if isinstance(base, ast.Name) and base.id in classes and base.id not in seen:
                found |= methods(classes[base.id], seen + (base.id,))
        return found

    return {name: methods(node) for name, node in classes.items() if is_case(node)}


def test_file(module: str) -> str:
    return f"tests/{module}.py"


def module_path(root: Path, module: str) -> Path:
    return root / test_file(module)


def makes_tests_dynamically(tree: ast.Module) -> bool:
    """A module that makes test methods another way than `def test...` in a class: a module-level `load_tests`, or a call of
    `setattr`, `type`, `globals`, `locals`, `exec` or `exec`-like generation anywhere in it. Its test count is what
    unittest loads, not what the source shows (tests/test_prose_gate_differential.py has 4 `def test` and 129 tests)."""
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "load_tests" and node in tree.body:
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("setattr", "type", "globals", "locals",
                                                                                              "exec"):
            return True
    return False


LOADER_PROGRAM = ("import json, sys, unittest; sys.path.insert(0, '.'); loader = unittest.TestLoader(); "
                  "counts = {name: loader.loadTestsFromName(name).countTestCases() for name in sys.argv[1:]}; "
                  "sys.exit(loader.errors[0] if loader.errors else print(json.dumps(counts)))")  # a module that does not import is a "test" too


def loader_counts(root: Path, modules: list[str]) -> dict[str, int]:
    """What unittest loads for each tests/<module>, asked in one process of its own (the modules are imported there, not here)."""
    try:
        done = subprocess.run([sys.executable, "-c", LOADER_PROGRAM, *modules], cwd=root / "tests", capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as error:
        raise LookupError(f"cannot ask unittest how many tests {modules} load: {error!r}")
    if done.returncode != 0:
        raise LookupError(f"unittest could not load {modules} from tests/ (exit {done.returncode}): "
                          f"{one_line(done.stderr.decode('utf-8', 'replace'))[-300:]}")
    return json.loads(done.stdout.decode("utf-8"))


def loader_count(root: Path, module: str) -> int:
    return loader_counts(root, [module])[module]


def count_tests(root: Path, module: str) -> int:
    """The tests of tests/<module>: the `test*` methods of its TestCase classes by `ast`, or, when the module makes tests another
    way (`makes_tests_dynamically`), what unittest loads."""
    tree = ast.parse(module_path(root, module).read_bytes().decode("utf-8"))
    if makes_tests_dynamically(tree):
        return loader_count(root, module)
    return sum(len(found) for found in test_classes(tree).values())


def assigned_value(root: Path, relative: str, name: str) -> ast.expr:
    tree = ast.parse(read_text(root, relative))
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return node.value
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == name and node.value is not None:
            return node.value
    raise LookupError(f"{relative} assigns no {name}")


def dict_size(root: Path, relative: str, name: str) -> int:
    value = assigned_value(root, relative, name)
    if not isinstance(value, ast.Dict):
        raise LookupError(f"{name} in {relative} is not a dict literal")
    return len(value.keys)


def whole_number(node: ast.AST, what: str) -> int:
    if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
        return node.value
    raise LookupError(f"{what} is not an integer literal")


def int_constant(root: Path, relative: str, name: str) -> int:
    return whole_number(assigned_value(root, relative, name), f"{name} in {relative}")


def parameter_default(root: Path, relative: str, function: str, parameter: str) -> int:
    """The default of `parameter` of the function `function` of the file, an integer literal."""
    for node in ast.walk(ast.parse(read_text(root, relative))):
        if isinstance(node, ast.FunctionDef) and node.name == function:
            args = node.args.posonlyargs + node.args.args
            defaults = [None] * (len(args) - len(node.args.defaults)) + list(node.args.defaults)
            for arg, default in zip(args + node.args.kwonlyargs, defaults + list(node.args.kw_defaults)):
                if arg.arg == parameter and default is not None:
                    return whole_number(default, f"the default of {parameter} in {function}")
            raise LookupError(f"{function} in {relative} has no integer default for {parameter}")
    raise LookupError(f"{relative} defines no function {function}")


def call_keyword(root: Path, relative: str, callee: str, keyword: str, **others: object) -> int:
    """The integer literal given as `keyword=` in the one call of `callee` in the file whose other keywords are the constants in
    `others` (to tell calls of one function apart)."""
    found = []
    for node in ast.walk(ast.parse(read_text(root, relative))):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id if isinstance(node.func, ast.Name) else None
        given = {k.arg: k.value for k in node.keywords if k.arg}
        if name == callee and keyword in given and all(isinstance(given.get(k), ast.Constant) and given[k].value == v
                                                       for k, v in others.items()):
            found.append(whole_number(given[keyword], f"{keyword} of {callee}"))
    if len(found) != 1:
        raise LookupError(f"{relative} has {len(found)} calls of {callee} with {keyword}= and {others}, expected one")
    return found[0]


def fixture(root: Path, name: str) -> dict:
    return json.loads(read_text(root, f"tests/fixtures/{name}"))


def layout_cases(root: Path) -> dict:
    return fixture(root, "osv_layout_readings.json")["cases"]


def config_cases(root: Path) -> dict:
    return fixture(root, "osv_config_readings.json")["cases"]


def honoured(case: dict) -> bool:
    """The rule of `honoured()` in tests/test_vuln_scan_config_readings.py: the scanner hid something with it, or its reading varies."""
    return bool(case["hidden"]) or (bool(case["ambiguous"]) and not case["scanner_error"])


def tests_claim(phrase: str, module: str) -> Claim:
    return Claim(phrase, lambda root: (count_tests(root, module),), f"the test methods of tests/{module}", modules=(module,))


VARIANTS = "test_vuln_scan_variants"
LAYOUTS = "test_vuln_scan_layouts"
GATE = "plugins/kit/skills/vuln-scan/merge_gate.py"
SCAN = "plugins/kit/skills/vuln-scan/vuln_scan.py"
GUARD = "plugins/kit/skills/guardrails-bootstrap/templates/hooks/guard.py"
LEDGER = "plugins/kit/skills/orchestrate/review_ledger.py"
PIN = "plugins/kit/skills/behaviour-pin/pin.py"


def scan_repro(commit: str, module: str) -> Repro:
    return Repro(commit, SCAN, "KIT_VULN_SCAN_PATH", module)


# ----------------------------------------------------------------------------------------------------------- the registry

CLAIMS: tuple[Claim, ...] = (
    # --- fast: counted in the files at HEAD
    tests_claim("the module ({n} tests) gives", VARIANTS),
    Claim("the generator builds {n} layouts", lambda r: (len(layout_cases(r)),), "the cases of tests/fixtures/osv_layout_readings.json"),
    Claim("{n} layouts have readings", lambda r: (sum("exit" in c for c in layout_cases(r).values()),),
          "the cases of osv_layout_readings.json that have an `exit` (the others are `not_run`)"),
    Claim("the {n} symbolic link layouts were `not_run`", lambda r: (sum("not_run" in c for c in layout_cases(r).values()),),
          "the cases of osv_layout_readings.json that are `not_run`"),
    Claim("({n} accepted, all fail-closed", lambda r: (dict_size(r, test_file(LAYOUTS), "OVER_REFUSALS"),),
          f"the entries of OVER_REFUSALS in {test_file(LAYOUTS)}"),
    Claim("the {n} other line breaks", lambda r: (dict_size(r, "tests/input_variants.py", "LINE_BREAKS"),),
          "the entries of LINE_BREAKS in tests/input_variants.py"),
    Claim("holds, for {n} spellings", lambda r: (len(config_cases(r)),), "the cases of tests/fixtures/osv_config_readings.json"),
    Claim("{n} spellings hide vulnerabilities ({n} every time, {n} duplicate-key",
          lambda r: (sum(honoured(c) for c in config_cases(r).values()), sum(bool(c["hidden"]) for c in config_cases(r).values()),
                     sum(honoured(c) and not c["hidden"] for c in config_cases(r).values())),
          "the cases of osv_config_readings.json the scanner hid something with or read differently from run to run, of those the ones "
          "that hid every time, and the rest"),
    Claim("1 at the cap ({n} rounds,", lambda r: (int_constant(r, LEDGER, "DEFAULT_CAP"),), f"DEFAULT_CAP in {LEDGER}"),
    Claim("(minimum of {n} runs) and fails above a ratio", lambda r: (parameter_default(r, "tests/growth.py", "assert_not_quadratic", "repeats"),),
          "the default of `repeats` of assert_not_quadratic in tests/growth.py"),
    Claim("fixed 2000 vs 8000 bytes, minimum of {n} runs, bound", lambda r: (call_keyword(r, "tests/test_pin_growth.py", "assert_not_quadratic",
                                                                                          "repeats", bound=2.5),),
          "the `repeats=` of the assert_not_quadratic call with `bound=2.5` in tests/test_pin_growth.py"),
    Claim("difflib sees only a {n} line window", lambda r: (2 * int_constant(r, PIN, "DIFF_WINDOW"),),
          f"twice DIFF_WINDOW (lines each side of the first difference) in {PIN}"),  # CLAUDE.md writes `100-line`; a hyphen reads as a space
    # --- historical: a slot measured against an old commit, the others read from the files at HEAD
    Claim("against 481f40b {n} of {n} cases fail", lambda r: (None, len(fixture(r, "dependency_readings.json")["cases"])),
          "the cases of tests/fixtures/dependency_readings.json",
          (Repro("481f40b", GATE, "KIT_GATE_PATH", "test_gate_vs_tools", "test:test_accepted_pairs_differ_only_in_versions"), None)),
    Claim("`KIT_GATE_PATH=<merge_gate.py>`: against 5443f32 {n} subtests fail", lambda r: (None,), "",
          (Repro("5443f32", GATE, "KIT_GATE_PATH", "test_merge_gate_variants"),)),
    Claim("failures={n} against 5443f32, {n} against ef5b5ba (the non-ASCII name and bare-CR tests among them), {n} against ce6b0df",
          lambda r: (None, None, None), "",
          (scan_repro("5443f32", VARIANTS), scan_repro("ef5b5ba", VARIANTS), scan_repro("ce6b0df", VARIANTS))),
    Claim("failures={n} against 2dd6a83^, {n} against 7df5763, {n} against 9acca0e", lambda r: (None, None, None), "",
          (scan_repro("2dd6a83^", LAYOUTS), scan_repro("7df5763", LAYOUTS), scan_repro("9acca0e", LAYOUTS))),
    Claim("`GUARD_PATH=<guard.py>`: against 5443f32 {n} subtests fail", lambda r: (None,), "",
          (Repro("5443f32", GUARD, "GUARD_PATH", "test_guard_config_variants"),)),
    Claim("against ef5b5ba {n} of {n} spellings fail", lambda r: (None, sum(honoured(c) for c in config_cases(r).values())),
          "the honoured cases of osv_config_readings.json",
          (Repro("ef5b5ba", SCAN, "KIT_VULN_SCAN_PATH", "test_vuln_scan_config_readings",
                 "test:test_no_variant_the_scanner_honours_hides_a_finding_unreported"), None)),
    Claim("`KIT_CODE_REGEX_EXTRA=<folder holding it>`: {n} finding, line 77", lambda r: (None,), "",
          (Repro("ccc51ac", "tests/test_exit_contract.py", "KIT_CODE_REGEX_EXTRA", "test_code_regex", "lines:^\\+ \\S+:\\d+: ", folder=True),)),
)

OBSERVATION = "the output of osv-scanner 2.8.0 on `urllib3==1.23` on one day (an observation of an external tool)"
HIDDEN_FINDINGS = "the output of the scan script on one tree at one commit (an observation of a past mistake)"

NOT_CODE: tuple[NotCode, ...] = (
    NotCode("failures 0", "the pass criterion of the fuzz run (no failure), not a count of anything in the repo"),
    NotCode("over 90 days", "a policy limit of the scan script's Accepted findings, a rule and not a count of code"),
    NotCode("deadlines 3 and 30 days", "the deadlines of the weekly scan issue, a policy"),
    NotCode("a compare of 100k lines", "the size of an input one test builds"),
    NotCode("24 vulnerabilities with no config", OBSERVATION),
    NotCode("gave 0 of 24 vulnerabilities", OBSERVATION),
    NotCode("hid all 24 vulnerabilities", OBSERVATION),
    NotCode("hid 12 Findings", HIDDEN_FINDINGS),
    NotCode("hid all 12 Findings", HIDDEN_FINDINGS),
    NotCode("63 configs found through one loop", "a count seen once on main 0.9.1 with a junction loop (a past mistake, not reproducible without that tree)"),
    NotCode("the 59 lines with a regex call", "a dated snapshot (\"were read at the time\", 2026-12-22): the lines read in one review, which later tests add to"),
    NotCode("16 cores", "the machine of one timing measurement"),
    NotCode("10 commits behind", "an observation on one machine (the plugin cache of 2026-12-11)"),
    NotCode("exit 0 clean, 1 Findings", "an exit code of the scan script (1 means Findings), not a count"),
    NotCode("3 no Findings but a broken Accepted finding", "an exit code of the scan script (3), not a count"),
    NotCode("2 could not run when nothing else refused", "an exit code of the merge script (2), not a count"),
    NotCode("after round 2 cannot rewrite round 2", "two round numbers of the review ledger's example (round 2), not counts"),
    NotCode("a 5 MB line prints", "the size of an input one test builds"),
    NotCode("60-day note", "GitHub's rule for scheduled workflows (disabled after 60 days without activity), an external policy"),
    NotCode("ratio 51 to 55 across runs", "the ratios measured against 334d31e on one machine (a dated observation)"),
    NotCode("also under 32 busy processes", "the load of one timing measurement"),
    NotCode("2/2 commits", "the result of one dated experiment (2026-12-19), recorded as evidence"),
)


# ---------------------------------------------------------------------------------------------------- reading the text

MARKS = "*`~"  # emphasis and code marks, dropped
UNDERSCORE_MARK = re.compile(r"(?<![^\W_])_+(?=[0-9])|(?<=[0-9])_+(?![^\W_])")  # _23_ and __23__ (emphasis), not test_23_x
ENTITY = re.compile(r"&(?:#[0-9]+|#[xX][0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")


def normalise(text: str) -> tuple[str, list[int]]:
    """(text, origin): Markdown emphasis and code marks removed, HTML entities read, every Unicode space (and a line break) one
    space, a hyphen between a digit and a letter a space (`23-test`). `origin[i]` is where the character i of the result stands in
    the text, so a message can show the original line. Both the detector and the registered phrases are matched on this form."""
    drop: set[int] = set()
    for match in UNDERSCORE_MARK.finditer(text):
        drop.update(range(match.start(), match.end()))
    out: list[str] = []
    origin: list[int] = []

    def emit(char: str, index: int) -> None:
        if char.isspace():
            if out and out[-1] == " ":
                return
            char = " "
        out.append(char)
        origin.append(index)

    i, n = 0, len(text)
    while i < n:
        char = text[i]
        if i in drop or char in MARKS:
            i += 1
            continue
        if char == "&":
            entity = ENTITY.match(text, i)
            if entity:
                for c in html.unescape(entity.group(0)):
                    emit(c, i)
                i = entity.end()
                continue
        if char == "-" and out and "0" <= out[-1] <= "9" and i + 1 < n and text[i + 1].isalpha():
            emit(" ", i)
        else:
            emit(char, i)
        i += 1
    return "".join(out), origin


def noun_pattern(word: str) -> str:
    """The regex of a noun of a phrase that also reads its singular (`tests` is `tests?`, `vulnerabilities` is `vulnerabilit(?:y|ies)`)."""
    word = word.lower()
    if word.endswith("ies"):
        return re.escape(word[:-3]) + "(?:y|ies)"
    if word.endswith("sses"):
        return re.escape(word[:-2]) + "(?:es)?"
    if word.endswith("s"):
        return re.escape(word[:-1]) + "s?"
    return re.escape(word)


SLOT_RE = r"(?<![\w,.])(0|[1-9][0-9]*)(?![0-9])"  # plain ASCII digits, no leading zero, no separator: `4,1` and `041` fill nothing
NOUN_ONLY = re.compile("(?:" + NOUNS + ")", re.IGNORECASE)
AFTER_SLOT = re.compile(r"^ ([^\W\d_]+)")


def phrase_regex(phrase: str) -> re.Pattern[str]:
    """The phrase, read after `normalise`: each SLOT is one number, a noun after a slot is read in the singular and in any case and
    may follow up to two other words, as in the detector."""
    parts = normalise(phrase)[0].split(SLOT)
    pattern = re.escape(parts[0])
    for part in parts[1:]:
        word = AFTER_SLOT.match(part)
        if word and NOUN_ONLY.fullmatch(word.group(1)):
            pattern += SLOT_RE + "(?: [^\\W\\d_]+){0,2} " + noun_pattern(word.group(1)) + re.escape(part[word.end():])
        else:
            pattern += SLOT_RE + re.escape(part)
    return re.compile(pattern, re.IGNORECASE)


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


@dataclass(frozen=True)
class Seen:
    """One place in CLAUDE.md: the span in the normalised text, the line and the original text there, the numbers a phrase read."""
    start: int
    end: int
    line: int
    shown: str
    stated: tuple = ()


def locate(text: str, norm: str, origin: list[int], pattern: re.Pattern[str]) -> list[Seen]:
    found = []
    for match in pattern.finditer(norm):
        first, last = origin[match.start()], origin[match.end() - 1] + 1
        found.append(Seen(match.start(), match.end(), line_of(text, first), text[first:last].replace("\n", " "),
                          tuple(int(g) for g in match.groups())))
    return found


def counts_in(norm: str) -> list[tuple[int, int]]:
    """The span of every number that stands next to a counted noun, each number of a slash list and of `N of M` on its own."""
    spans = set()
    for match in COUNT_RE.finditer(norm):
        for group in ("a", "b", "c", "d", "e"):
            if match.group(group) is not None:
                base = match.start(group)
                for number in NUMBER_RE.finditer(match.group(group)):
                    spans.add((base + number.start(), base + number.end()))
    return sorted(spans)


# --------------------------------------------------------------------------------------------------------- the fast check

FIX_UNKNOWN = ("add a CLAIMS entry to scripts/check_claims.py (the exact phrase with {n} where the number stands, and a function that "
               "computes it from the files; add a `Repro` per slot when it was measured against an old commit), or, when the number "
               "is not a count of the code (a duration, a version, a parameter, one dated observation), a NOT_CODE entry with the reason")
FIX_TIMES = ("make the phrase longer until it names one sentence of CLAUDE.md, or, when the same count is stated again on purpose, "
             "set `times=` of the entry to the number of places")


def claim_problems(text: str, claims=CLAIMS, not_code=NOT_CODE, root: Path = ROOT) -> list[str]:
    """Every stale number, unregistered count phrase, registered phrase that is gone from the text or matches another number of
    times than its entry says, and NOT_CODE entry that covers no count. Raises NotRead (exit 2 in the script) when a value cannot
    be computed or an entry is malformed: that is a fault of the code, not a count that is wrong."""
    norm, origin = normalise(text)
    numbers = counts_in(norm)
    problems: list[str] = []
    covered: list[tuple[int, int]] = []
    for claim in claims:
        found = locate(text, norm, origin, phrase_regex(claim.phrase))
        if not found:
            problems.append(f"registered phrase not in CLAUDE.md: `{claim.phrase}`. The text changed: edit the phrase in CLAIMS in "
                            f"scripts/check_claims.py to the new text (or delete the entry when the claim is gone).")
            continue
        slots = claim.phrase.count(SLOT)
        try:
            computed = claim.fast(root)
        except Exception as error:  # a fixture of another shape, a missing file, a changed function: not a stale count
            raise NotRead(f"`{claim.phrase}` could not be computed ({claim.what}): {type(error).__name__}: {one_line(error)}. "
                          f"Fix: restore the file it reads, or change the CLAIMS entry in scripts/check_claims.py to the new layout")
        if len(computed) != slots or (claim.repro and len(claim.repro) != slots):
            raise NotRead(f"registry error: `{claim.phrase}` has {slots} slot(s), `fast` returns {len(computed)} and `repro` "
                          f"{len(claim.repro)}. Fix: give each slot a value or a Repro in scripts/check_claims.py")
        for index, value in enumerate(computed):
            if value is None and (not claim.repro or claim.repro[index] is None):
                raise NotRead(f"registry error: slot {index + 1} of `{claim.phrase}` has neither a computed value nor a Repro. "
                              f"Fix: give the slot a value or a Repro in scripts/check_claims.py")
        covered += [(seen.start, seen.end) for seen in found]
        if len(found) != claim.times:
            where = ", ".join(str(seen.line) for seen in found)
            problems.append(f"`{claim.phrase}` stands {len(found)} times in CLAUDE.md (lines {where}), its CLAIMS entry says "
                            f"times={claim.times}. Fix: {FIX_TIMES}.")
        for seen in found:
            for index, (said, value) in enumerate(zip(seen.stated, computed)):
                if value is not None and said != value:
                    problems.append(f"CLAUDE.md line {seen.line}: `{seen.shown}` states {said} (slot {index + 1}), the code at HEAD has "
                                    f"{value} ({claim.what}). Fix: write {value} in CLAUDE.md; a count that moved with a code change is "
                                    f"part of that change.")
    for entry in not_code:
        found = locate(text, norm, origin, phrase_regex(entry.phrase))
        if not found:
            problems.append(f"NOT_CODE phrase not in CLAUDE.md: `{entry.phrase}`. The text changed: edit the phrase in NOT_CODE in "
                            f"scripts/check_claims.py to the new text (or delete the entry).")
            continue
        covered += [(seen.start, seen.end) for seen in found]
        if len(found) != entry.times:
            where = ", ".join(str(seen.line) for seen in found)
            problems.append(f"NOT_CODE `{entry.phrase}` stands {len(found)} times in CLAUDE.md (lines {where}), its entry says "
                            f"times={entry.times}. Fix: {FIX_TIMES}.")
        if not any(seen.start <= a and b <= seen.end for seen in found for a, b in numbers):
            problems.append(f"NOT_CODE `{entry.phrase}` covers no number next to a counted noun (line {found[0].line}): the entry "
                            f"exempts nothing. Fix: delete it from NOT_CODE in scripts/check_claims.py, or write the phrase as the "
                            f"text has it.")
    for start, end in numbers:
        if not any(a <= start and end <= b for a, b in covered):
            first, last = origin[start], origin[end - 1] + 1
            context = text[max(0, first - 30):last + 30].replace("\n", " ")
            problems.append(f"CLAUDE.md line {line_of(text, first)}: `{text[first:last]}` is a count no registry entry covers "
                            f"(...{context}...). Fix: {FIX_UNKNOWN}.")
    return problems


# ----------------------------------------------------- the MEASURED_SECONDS comments of scripts/run_tests.py (requirement: N tests)

TESTS_IN_COMMENT = re.compile(r"(?<![\w.])(\d+) (?:[^\W\d_]+ ){0,2}tests?\b(?: then, (\d+)(?: (?:[^\W\d_]+ ){0,2}tests?)? (?:now|since))?",
                              re.IGNORECASE)


def entry_end(tokens: list[tokenize.TokenInfo], value: ast.expr) -> int:
    """The last line of a dict entry: the end of its value, or of the closing brackets and the comma after it (the AST end of
    `(\\n 1.0\\n ),` is the `1.0`); a comment on that line belongs to the entry, one on a line of its own after it does not."""
    end = value.end_lineno
    for tok in tokens:
        if tok.start < (value.end_lineno, value.end_col_offset):
            continue
        if tok.type == tokenize.OP and tok.string in ")],}":
            end = max(end, tok.end[0])
        elif tok.type not in (tokenize.NL, tokenize.COMMENT):
            break
    return end


def measured_comments(root: Path) -> list[tuple[str, int, str]]:
    """(module, line, comment) for each entry of MEASURED_SECONDS that has comments: the comments from the line of the key to
    the end of the value (a value may span lines), and a comment line directly above the key, joined and normalised."""
    source = read_text(root, "scripts/run_tests.py")
    value = assigned_value(root, "scripts/run_tests.py", "MEASURED_SECONDS")
    if not isinstance(value, ast.Dict):
        raise LookupError("MEASURED_SECONDS is not a dict literal")
    tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    comments = [(tok.start[0], tok.string, tok.line.strip().startswith("#")) for tok in tokens if tok.type == tokenize.COMMENT]
    out = []
    for key, item in zip(value.keys, value.values):
        if not (isinstance(key, ast.Constant) and isinstance(key.value, str)):
            continue
        end = entry_end(tokens, item)
        mine = [(line, string.lstrip("#")) for line, string, alone in comments
                if key.lineno <= line <= end or (alone and line == key.lineno - 1)]
        if mine:
            out.append((key.value, mine[0][0], normalise(" ".join(string for _, string in mine))[0]))
    return out


def counted_modules(root: Path = ROOT, claims=CLAIMS) -> set[str]:
    """The modules whose test count CLAUDE.md or a MEASURED_SECONDS comment states: the `modules` of the CLAIMS entries and the
    modules whose comment has an `N tests`."""
    return {m for claim in claims for m in claim.modules} | {
        module for module, _line, comment in measured_comments(root) if TESTS_IN_COMMENT.search(comment)}


def measured_problems(root: Path = ROOT) -> list[str]:
    """The first `N tests` of each comment (not one after `at `) is the module's count; `N tests then, M now` checks M."""
    problems = []
    for module, line, comment in measured_comments(root):
        own = [m for m in TESTS_IN_COMMENT.finditer(comment) if not comment[:m.start()].endswith("at ")]  # "45.7 s at 23 tests": the past
        if not own:
            continue
        match = own[0]  # a later `1 or 2 tests` names other tests (the ones a mutant must fail), not this module's
        stated = int(match.group(2) if match.group(2) is not None else match.group(1))  # "15 tests then, 23 now": the older state is on purpose
        try:
            current = count_tests(root, module)
        except Exception as error:
            raise NotRead(f"scripts/run_tests.py line {line}: the tests of `{module}` cannot be counted: {type(error).__name__}: "
                          f"{one_line(error)}. Fix: restore tests/{module}.py, or delete its entry from MEASURED_SECONDS")
        if stated != current:
            problems.append(f"scripts/run_tests.py line {line}: the MEASURED_SECONDS comment of `{module}` says `{match.group(0)}`, the module has "
                            f"{current} tests. Fix: write `<measured count> tests then, {current} now` when the time was measured at the older count, "
                            f"or `{current} tests` after measuring again.")
    return problems


# -------------------------------------------------------------------------------------------------------------- --slow

def export(commit_path: str, target: Path) -> str | None:
    """Write `commit:path` to target; None, or why it could not."""
    done = run_git("-C", str(REPO), "show", commit_path, capture_output=True)
    if done.returncode != 0:
        return done.stderr.decode("utf-8", "replace").strip() or f"git show {commit_path} failed"
    target.write_bytes(done.stdout)
    return None


RAN = re.compile(r"^Ran (\d+) tests? in [\d.]+s\s*$", re.MULTILINE)
VERDICT = re.compile(r"^(OK|FAILED)\b(?: \((.*)\))?\s*$", re.MULTILINE)
SKIP_LINE = re.compile(r"\.\.\. skipped '(.*)'\s*$", re.MULTILINE)
IMPORT_ERROR = re.compile(r"^\w*(?:Error|Exception)\b.*$", re.MULTILINE)
FIXTURE_ERROR = re.compile(r"^ERROR: (setUpModule|setUpClass|tearDownClass|tearDownModule)\b", re.MULTILINE)


def complete_result(output: str, code: int) -> tuple[bool, str]:
    """(True, "") when unittest printed a complete result a count can be read from: the module imported and its fixtures ran, tests
    ran and none was skipped, a verdict line follows the `Ran N tests` line and the exit code agrees with it. Otherwise (False,
    why): a rerun that is not a measurement is "not run", never a number."""
    output = "\n".join(output.splitlines())  # a Windows pipe gives CRLF
    if "unittest.loader._FailedTest" in output:
        reasons = IMPORT_ERROR.findall(output)  # the last one is the exception itself (the first is unittest's own wrapper)
        return False, f"the module does not import ({one_line(reasons[-1]) if reasons else 'see its output'})"
    ran = None
    for ran in RAN.finditer(output):
        pass
    verdict = VERDICT.search(output, ran.end()) if ran else None
    if ran is None or verdict is None:
        return False, f"no complete unittest result (exit {code}), the module crashed or was cut short: {one_line(output)[-300:]}"
    fixture_error = FIXTURE_ERROR.search(output)
    if fixture_error:
        return False, f"a fixture of the module failed ({fixture_error.group(1)}), so its tests did not all run"
    if int(ran.group(1)) == 0:
        return False, "no tests ran (`Ran 0 tests`)"
    skipped = re.search(r"skipped=(\d+)", verdict.group(2) or "")
    if skipped:
        reasons = sorted(set(SKIP_LINE.findall(output))) or ["no reason printed"]
        return False, f"{skipped.group(1)} test(s) skipped, so the count is not of the whole module ({'; '.join(reasons)})"
    if (verdict.group(1) == "OK") != (code == 0):
        return False, f"the verdict `{verdict.group(1)}` and the exit code {code} disagree"
    return True, ""


def read_metric(metric: str, output: str) -> int:
    kind, _, arg = metric.partition(":")
    output = "\n".join(output.splitlines())
    if kind == "failures":
        verdict = VERDICT.search(output, [m for m in RAN.finditer(output)][-1].end())
        return sum(int(n) for _key, n in re.findall(r"(failures|errors)=(\d+)", verdict.group(2) or ""))
    if kind == "test":
        return len(re.findall(r"^(?:FAIL|ERROR): " + re.escape(arg) + r" ", output, re.MULTILINE))
    if kind == "lines":
        return len(re.findall(arg, output, re.MULTILINE))
    raise ValueError(f"unknown metric {metric!r} (use failures, test:<name> or lines:<regex>)")


def kill_tree(proc: subprocess.Popen, budget: float) -> None:
    """Best-effort stop, at most `budget` seconds in all (as in kit:behaviour-pin's pin.py); says nothing about whether the tree is gone."""
    end = time.monotonic() + budget
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=max(0.1, end - time.monotonic()))
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
        proc.wait(timeout=max(0.1, end - time.monotonic()))
    except (OSError, subprocess.SubprocessError):
        pass


def rerun(repro: Repro, root: Path = ROOT, timeout: float = 900) -> tuple[int | None, str]:
    """(measured number or None, note). None means it did not run as a measurement, and the note says why (never a number)."""
    scratch = Path(tempfile.mkdtemp(prefix="claims-"))
    try:
        if REPO in (scratch, *scratch.parents) or root in (scratch, *scratch.parents):
            return None, f"the temporary folder {str(scratch)!r} is inside the project; set TMPDIR (TEMP on Windows) elsewhere"
        folder = scratch / "old"
        folder.mkdir()
        target = folder / Path(repro.path).name
        problem = export(f"{repro.commit}:{repro.path}", target)
        if problem:
            return None, f"cannot read {repro.commit}:{repro.path} ({problem}); a shallow clone has no old commits"
        env = dict(os.environ)
        env[repro.env] = str(folder if repro.folder else target)
        started = time.monotonic()
        with open(scratch / "stdout", "wb") as out, open(scratch / "stderr", "wb") as err:  # files, not pipes: a grandchild holding them cannot block the wait
            flags = {} if os.name == "nt" else {"start_new_session": True}
            try:
                proc = subprocess.Popen([sys.executable, "-m", "unittest", "-v", repro.module], cwd=str(root / "tests"), env=env,
                                        stdout=out, stderr=err, **flags)
            except OSError as error:
                return None, f"cannot start python: {error}"
            try:
                code = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                kill_tree(proc, 5)
                return None, f"timed out after {timeout:g} s; processes the module started may still be running"
        output = ((scratch / "stdout").read_bytes() + b"\n" + (scratch / "stderr").read_bytes()).decode("utf-8", "replace")
        whole, why = complete_result(output, code)
        if not whole:
            return None, why
        return read_metric(repro.metric, output), f"{time.monotonic() - started:.1f} s"
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
        if scratch.exists():
            say(f"check_claims: could not remove the temporary folder {str(scratch)!r} (a process may still hold a file in it)")


def slow(text: str, claims=CLAIMS, root: Path = ROOT) -> tuple[list[str], list[str], list[str]]:
    """(mismatches, could-not-run notes, lines for the claims that matched). A rerun that did not run is never a mismatch or a pass."""
    mismatches: list[str] = []
    unable: list[str] = []
    report: list[str] = []
    norm, origin = normalise(text)
    for claim in claims:
        for seen in locate(text, norm, origin, phrase_regex(claim.phrase)):
            for index, repro in enumerate(claim.repro or ()):
                if repro is None:
                    continue
                label = f"line {seen.line} `{seen.shown}` slot {index + 1} ({repro.module} against {repro.commit})"
                try:
                    number, note = rerun(repro, root)
                except Exception as error:
                    number, note = None, f"internal error: {type(error).__name__}: {one_line(error)}"
                if number is None:
                    unable.append(f"{label}: not run, {note}. Fix: run it by hand to see why (in tests/: {repro.env}=<{repro.path} of "
                                  f"{repro.commit}> python -m unittest -v {repro.module}), then repair the module or the Repro in "
                                  f"scripts/check_claims.py; a rerun that did not run is not a pass")
                elif number != seen.stated[index]:
                    mismatches.append(f"{label}: CLAUDE.md states {seen.stated[index]}, the rerun gives {number} ({note}). Fix: write "
                                      f"{number}, or check that the Repro in scripts/check_claims.py is the command that measured it.")
                else:
                    report.append(f"{label}: {number} as stated ({note})")
    return mismatches, unable, report


def run(argv: list[str] | None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--slow", action="store_true", help="also rerun the claims measured against old commits (minutes; local only)")
    parser.add_argument("--only", metavar="TEXT", help="with --slow: rerun only the claims whose phrase contains TEXT (for example `2dd6a83`)")
    args = parser.parse_args(argv)
    claims = tuple(c for c in CLAIMS if (args.only is None or args.only in c.phrase) and any(r is not None for r in c.repro))
    if args.only is not None and not args.slow:
        say("check_claims: --only selects claims to rerun and means nothing without --slow. Fix: add --slow, or drop --only")
        return 2
    if args.slow and not claims:
        say(f"check_claims: no historical claim has `{args.only}` in its phrase, nothing was rerun. Fix: name part of the phrase of a "
            f"claim measured against an old commit (the `Repro` entries of CLAIMS), or leave --only out" if args.only is not None
            else "check_claims: the registry has no historical claim, nothing was rerun. Fix: add a Repro to CLAIMS")
        return 2
    try:
        text = read_text(ROOT, "CLAUDE.md")
        problems = claim_problems(text, root=ROOT) + measured_problems(ROOT)
    except NotRead as error:
        say(f"check_claims: not checked: {one_line(error)}")
        return 2
    except (OSError, UnicodeDecodeError, LookupError, SyntaxError, ValueError) as error:
        say(f"check_claims: cannot read the tree under {ROOT}: {type(error).__name__}: {one_line(error)}. Fix: point KIT_CLAIMS_ROOT at "
            f"a folder holding CLAUDE.md, scripts/run_tests.py, tests/ and plugins/ (a `git archive` of a commit), or run it from the repository")
        return 2
    for problem in problems:
        say(problem)
    code = 1 if problems else 0
    if not args.slow:
        if not problems:
            show(f"check_claims: {len(CLAIMS)} claims and {len(NOT_CODE)} NOT_CODE entries match CLAUDE.md and the code")
        return code
    mismatches, unable, report = slow(text, claims, ROOT)
    for line in report:
        show("ok  " + line)
    for line in mismatches:
        say("MISMATCH  " + line)
    for line in unable:
        say("NOT RUN  " + line)
    if mismatches or problems:
        return 1
    return 2 if unable else 0


def main(argv: list[str] | None = None) -> int:
    try:
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        return run(argv)
    except Exception as error:  # 1 means a count is wrong; anything unexpected is "could not run"
        say(f"check_claims: internal error: {type(error).__name__}: {one_line(error)}. Fix: this is a fault of the script, not of "
            f"CLAUDE.md; report it with this line")
        return 2


if __name__ == "__main__":
    sys.exit(main())
