#!/usr/bin/env python3
"""A count that CLAUDE.md states about the code must match the code, and a new count must say how it is computed.

    python scripts/check_claims.py             the fast part (stdlib, reads files, well under a second); exit 0 true, 1 a claim is stale
                                               or a count phrase is not registered, 2 CLAUDE.md or the code cannot be read
    python scripts/check_claims.py --slow      (`--only TEXT` keeps the claims whose phrase has TEXT) also rerun every claim that was measured against an old commit (a few minutes);
                                               exit 1 when a rerun gives another number, 2 when one cannot run (named, never counted
                                               as passed). Local only: not in the check command and not in CI.
    KIT_CLAIMS_ROOT=<folder>                   read CLAUDE.md, scripts/run_tests.py and tests/ from another tree (a `git archive` of
                                               an old commit): how the check was proven on the commits that recounted by hand

Why (owner, 2026-12-22): reviewers found a stale count in CLAUDE.md again and again, never a check: b5f9a5a, c6afef7 and
9c7a3af each fixed counts the commit before had left stale ("the module (21 tests)", "failures=22", layouts 20/15/9), and on
the grok/build-support branch rounds 4 and 5 found a stale probe count and "all 10 are caught" when 9 mutants run.

Three kinds of number, all in CLAUDE.md prose:
- CLAIMS, fast: a count of something in the files at HEAD (tests in a module, entries of a fixture or a declared dict). Each has a
  function that computes it; the stated number must equal it.
- CLAIMS, historical: a number measured by running a test module against an old commit's script (`KIT_VULN_SCAN_PATH=...`). The
  default check only requires that it is registered with the command (`Repro`) that reproduces it; `--slow` reruns it. A slot of a
  phrase can be fast while another is historical ("15 of 284 cases fail": 284 is the fixture, 15 is the run).
- NOT_CODE: a number that is not a count of code (a duration, a version, a date, a parameter, a count of the scanner's
  output on one day, a snapshot of a past review), with the reason.
Any number in CLAUDE.md that sits next to a counted noun (`COUNT_RE`) and is in none of the three fails, so a new count cannot
be added without saying how it is checked. Words are not read ("five junction layouts"): only digits.

Also checked here: the "N tests" in the `MEASURED_SECONDS` comments of scripts/run_tests.py (`measured_problems`). A bare count
there is the current count of the module; `N tests then, M now` keeps the older state on purpose and checks M; `at N tests`
is a measurement of the past and is not checked.

CLAUDE.md is Markdown, so it is read with regular expressions; Python is read with `ast` and `tokenize` (never a regex over
code, see tests/test_code_regex.py).
"""
from __future__ import annotations

import argparse
import ast
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tokenize
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
from git_env import run_git  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ["KIT_CLAIMS_ROOT"]).resolve() if os.environ.get("KIT_CLAIMS_ROOT") else HERE.parent
REPO = HERE.parent  # where git objects are read from in --slow, whatever KIT_CLAIMS_ROOT says

SLOT = "{n}"
NOUNS = ("tests?|subtests?|layouts?|spellings?|cases?|mutants?|configs?|failures?|readings?|variants?|findings?|vulnerabilities|"
         "probes?|lines?|days?|rounds?|runs?|commits?|processes|cores|accepted|errors?")
COUNT_RE = re.compile(
    r"(?<![\w.`=^/#-])(?:\d+(?:,\d{3})*k? (?:of \d+ )?(?:" + NOUNS + r")\b|\d+ of \d+\b)|\bfailures[= ]\d+")


@dataclass(frozen=True)
class Repro:
    """How a number measured against an old commit is measured again: the file `path` of `commit` is the script under test
    (named to the test module by `env`; a folder holding it when `folder`), the module runs with `python -m unittest` in tests/,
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
    `fast` has the value). `what` says in words how the fast values are computed (it is in the error message)."""
    phrase: str
    fast: Callable[[Path], tuple]
    what: str
    repro: tuple = ()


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
    """The path of a test module under the root (an extension built here, so no function below names Python files)."""
    return f"tests/{module}{os.extsep}py"


def module_path(root: Path, module: str) -> Path:
    return root / test_file(module)


def count_tests(root: Path, module: str) -> int:
    """The `test*` methods of the TestCase classes of tests/<module>. A module that makes tests another way (generated
    methods, load_tests) is not counted right: tests/test_claude_md_counts.py compares this with what unittest loads."""
    tree = ast.parse(module_path(root, module).read_bytes().decode("utf-8"))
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
    return Claim(phrase, lambda root: (count_tests(root, module),), f"the test methods of tests/{module}")


VARIANTS = "test_vuln_scan_variants"
LAYOUTS = "test_vuln_scan_layouts"
GATE = "plugins/kit/skills/vuln-scan/merge_gate.py"
SCAN = "plugins/kit/skills/vuln-scan/vuln_scan.py"
GUARD = "plugins/kit/skills/guardrails-bootstrap/templates/hooks/guard.py"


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
    # --- historical: a slot measured against an old commit, the others read from the files at HEAD
    Claim("against 481f40b {n} of {n} cases fail", lambda r: (None, len(fixture(r, "dependency_readings.json")["cases"])),
          "the cases of tests/fixtures/dependency_readings.json",
          (Repro("481f40b", GATE, "KIT_GATE_PATH", "test_gate_vs_tools", "test:test_accepted_pairs_differ_only_in_versions"), None)),
    Claim("`KIT_GATE_PATH=<merge_gate.py>`: against 5443f32 {n} subtests fail", lambda r: (None,), "",
          (Repro("5443f32", GATE, "KIT_GATE_PATH", "test_merge_gate_variants"),)),
    Claim("failures={n} against 5443f32, {n} against ef5b5ba", lambda r: (None, None), "",
          (scan_repro("5443f32", VARIANTS), scan_repro("ef5b5ba", VARIANTS))),
    Claim("{n} against ce6b0df", lambda r: (None,), "", (scan_repro("ce6b0df", VARIANTS),)),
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

NOT_CODE: dict[str, str] = {
    "failures 0": "the pass criterion of the fuzz run (no failure), not a count of anything in the repo",
    "exit 1 when not": "an exit code",
    "over 90 days": "a policy limit of the scan script's Accepted findings, a rule and not a count of code",
    "5 rounds": "the cap of the review ledger (a parameter, `--cap`), stated as its value",
    "deadlines 3 and 30 days": "the deadlines of the weekly scan issue, a policy",
    "a compare of 100k lines": "the size of an input one test builds",
    "24 vulnerabilities with no config": "the output of osv-scanner 2.8.0 on `urllib3==1.23` on one day (an observation of an external tool)",
    "gave 0 of 24 vulnerabilities": "the output of osv-scanner 2.8.0 on one day (an observation of an external tool)",
    "hid all 24 vulnerabilities": "the output of osv-scanner 2.8.0 on one day (an observation of an external tool)",
    "hid 12 Findings": "the output of the scan script on one tree at one commit (an observation of a past mistake)",
    "hid all 12 Findings": "the output of the scan script on one tree at one commit (an observation of a past mistake)",
    "63 configs found through one loop": "a count seen once on main 0.9.1 with a junction loop (a past mistake, not reproducible without that tree)",
    "minimum of 3 runs": "a parameter of tests/growth.py (`repeats`), a value and not a count of things",
    "minimum of 2 runs": "a parameter of the selftest growth test, a value and not a count of things",
    "the 59 lines with a regex call": "a dated snapshot (\"were read at the time\", 2026-12-22): the lines read in one review, which later tests add to",
    "16 cores": "the machine of one timing measurement",
    "10 commits behind": "an observation on one machine (the plugin cache of 2026-12-11)",
    "2/2 commits": "the result of one dated experiment (2026-12-19), recorded as evidence",
}


# --------------------------------------------------------------------------------------------------------- the fast check

def phrase_regex(phrase: str) -> re.Pattern[str]:
    return re.compile(r"(\d[\d,]*)".join(re.escape(part) for part in phrase.split(SLOT)))


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def spans_of(text: str, phrase: str) -> list[tuple[int, int, re.Match[str]]]:
    return [(m.start(), m.end(), m) for m in phrase_regex(phrase).finditer(text)]


FIX_UNKNOWN = ("add a CLAIMS entry to scripts/check_claims.py (the exact phrase with {n} where the number stands, and a function that "
               "computes it from the files; add a `Repro` per slot when it was measured against an old commit), or, when the number "
               "is not a count of the code (a duration, a version, a parameter, one dated observation), a NOT_CODE entry with the reason")


def claim_problems(text: str, claims=CLAIMS, not_code=NOT_CODE, root: Path = ROOT) -> list[str]:
    """Every stale number, unregistered count phrase and registered phrase that is gone from the text."""
    problems: list[str] = []
    covered: list[tuple[int, int]] = []
    for claim in claims:
        found = spans_of(text, claim.phrase)
        if not found:
            problems.append(f"registered phrase not in CLAUDE.md: `{claim.phrase}`. The text changed: edit the phrase in CLAIMS in "
                            f"scripts/check_claims.py to the new text (or delete the entry when the claim is gone).")
            continue
        slots = claim.phrase.count(SLOT)
        for start, end, match in found:
            covered.append((start, end))
            stated = tuple(int(g.replace(",", "")) for g in match.groups())
            try:
                computed = claim.fast(root)
            except (OSError, LookupError, SyntaxError, ValueError, KeyError) as error:
                problems.append(f"CLAUDE.md line {line_of(text, start)}: `{match.group(0)}` could not be computed ({claim.what}): {error!r}")
                continue
            if len(computed) != slots or (claim.repro and len(claim.repro) != slots):
                problems.append(f"registry error: `{claim.phrase}` has {slots} slot(s), `fast` returns {len(computed)} and `repro` {len(claim.repro)}: "
                                f"give each slot a value or a Repro")
                continue
            for index, (said, value) in enumerate(zip(stated, computed)):
                if value is None:
                    if not claim.repro or claim.repro[index] is None:
                        problems.append(f"registry error: slot {index + 1} of `{claim.phrase}` has neither a computed value nor a Repro")
                elif said != value:
                    problems.append(f"CLAUDE.md line {line_of(text, start)}: `{match.group(0)}` states {said} (slot {index + 1}), the code at HEAD has "
                                    f"{value} ({claim.what}). Fix: write {value} in CLAUDE.md; a count that moved with a code change is part of "
                                    f"that change.")
    for phrase in not_code:
        found = spans_of(text, phrase)
        if not found:
            problems.append(f"NOT_CODE phrase not in CLAUDE.md: `{phrase}`. The text changed: edit or delete the entry in scripts/check_claims.py.")
        covered += [(start, end) for start, end, _ in found]
    for match in COUNT_RE.finditer(text):
        if not any(start <= match.start() and match.end() <= end for start, end in covered):
            context = text[max(0, match.start() - 30):match.end() + 30].replace("\n", " ")
            problems.append(f"CLAUDE.md line {line_of(text, match.start())}: `{match.group(0)}` is a count no registry entry covers "
                            f"(...{context}...). Fix: {FIX_UNKNOWN}.")
    return problems


# ----------------------------------------------------- the MEASURED_SECONDS comments of scripts/run_tests.py (requirement: N tests)

TESTS_IN_COMMENT = re.compile(r"(?<![\w.])(\d+) tests?\b(?: then, (\d+) (?:now|since))?")


def measured_comments(root: Path) -> list[tuple[str, int, str]]:
    """(module, line, comment) for each entry of MEASURED_SECONDS that has a comment on its last line."""
    source = read_text(root, "scripts/run_tests.py")
    value = assigned_value(root, "scripts/run_tests.py", "MEASURED_SECONDS")
    if not isinstance(value, ast.Dict):
        raise LookupError("MEASURED_SECONDS is not a dict literal")
    comments = {tok.start[0]: tok.string for tok in tokenize.generate_tokens(io.StringIO(source).readline) if tok.type == tokenize.COMMENT}
    out = []
    for key, item in zip(value.keys, value.values):
        if isinstance(key, ast.Constant) and isinstance(key.value, str) and item.end_lineno in comments:
            out.append((key.value, item.end_lineno, comments[item.end_lineno]))
    return out


def counted_modules(root: Path = ROOT) -> set[str]:
    """The modules whose MEASURED_SECONDS comment states a count, and the modules a CLAIMS entry counts tests of."""
    return {module for module, _line, comment in measured_comments(root) if TESTS_IN_COMMENT.search(comment)} | {VARIANTS, LAYOUTS}


def measured_problems(root: Path = ROOT) -> list[str]:
    """The first `N tests` of each comment (not one after `at `) is the module's count; `N tests then, M now` checks M."""
    problems = []
    for module, line, comment in measured_comments(root):
        own = [m for m in TESTS_IN_COMMENT.finditer(comment) if not comment[:m.start()].endswith("at ")]  # "45.7 s at 23 tests": the past
        if not own:
            continue
        match = own[0]  # a later `1 or 2 tests` names other tests (the ones a mutant must fail), not this module's
        stated = int(match.group(2) if match.group(2) is not None else match.group(1))  # "15 tests then, 23 now": the older state is on purpose
        current = count_tests(root, module)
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


def read_metric(metric: str, output: str) -> int | None:
    kind, _, arg = metric.partition(":")
    output = "\n".join(output.splitlines())  # a Windows pipe gives CRLF
    if kind == "failures":
        summary = re.search(r"^FAILED \((.*)\)$", output, re.MULTILINE)
        if summary is None:
            return 0 if re.search(r"^OK\b", output, re.MULTILINE) else None
        return sum(int(n) for key, n in re.findall(r"(failures|errors)=(\d+)", summary.group(1)))
    if kind == "test":
        return len(re.findall(r"^(?:FAIL|ERROR): " + re.escape(arg) + r" ", output, re.MULTILINE))
    if kind == "lines":
        return len(re.findall(arg, output, re.MULTILINE))
    raise ValueError(f"unknown metric {metric!r}")


def rerun(repro: Repro, root: Path = ROOT, timeout: int = 900) -> tuple[int | None, str]:
    """(measured number or None, note). None means it could not run, and the note says why."""
    with tempfile.TemporaryDirectory(prefix="claims-") as temp:
        folder = Path(temp) / "old"
        folder.mkdir()
        target = folder / Path(repro.path).name
        problem = export(f"{repro.commit}:{repro.path}", target)
        if problem:
            return None, f"cannot read {repro.commit}:{repro.path} ({problem}); a shallow clone has no old commits"
        env = dict(os.environ)
        env[repro.env] = str(folder if repro.folder else target)
        started = time.monotonic()
        try:
            done = subprocess.run([sys.executable, "-m", "unittest", repro.module], cwd=root / "tests", env=env, capture_output=True,
                                  timeout=timeout)
        except subprocess.TimeoutExpired:
            return None, f"timed out after {timeout} s"
        output = done.stdout.decode("utf-8", "replace") + done.stderr.decode("utf-8", "replace")
        number = read_metric(repro.metric, output)
        if number is None:
            return None, f"unittest printed neither OK nor FAILED (exit {done.returncode}): {output.strip()[-300:]}"
        return number, f"{time.monotonic() - started:.1f} s"


def slow(text: str, claims=CLAIMS, root: Path = ROOT) -> tuple[list[str], list[str]]:
    """(mismatches, could-not-run notes, lines for the claims that matched)."""
    mismatches: list[str] = []
    unable: list[str] = []
    report: list[str] = []
    for claim in claims:
        for start, end, match in spans_of(text, claim.phrase):
            stated = tuple(int(g.replace(",", "")) for g in match.groups())
            for index, repro in enumerate(claim.repro or ()):
                if repro is None:
                    continue
                label = f"line {line_of(text, start)} `{match.group(0)}` slot {index + 1} ({repro.module} against {repro.commit})"
                number, note = rerun(repro, root)
                if number is None:
                    unable.append(f"{label}: not run, {note}")
                elif number != stated[index]:
                    mismatches.append(f"{label}: CLAUDE.md states {stated[index]}, the rerun gives {number} ({note}). Fix: write {number}, or check "
                                      f"that the Repro in scripts/check_claims.py is the command that measured it.")
                else:
                    report.append(f"{label}: {number} as stated ({note})")
    return mismatches, unable, report


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None:
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--slow", action="store_true", help="also rerun the claims measured against old commits (minutes; local only)")
    parser.add_argument("--only", metavar="TEXT", help="with --slow: rerun only the claims whose phrase contains TEXT (for example `2dd6a83`)")
    args = parser.parse_args(argv)
    try:
        text = read_text(ROOT, "CLAUDE.md")
        problems = claim_problems(text) + measured_problems()
    except (OSError, UnicodeDecodeError, LookupError, SyntaxError) as error:
        print(f"check_claims: cannot read the tree under {ROOT}: {error!r}", file=sys.stderr)
        return 2
    for problem in problems:
        print(problem, file=sys.stderr)
    code = 1 if problems else 0
    if not args.slow:
        if not problems:
            print(f"check_claims: {len(CLAIMS)} claims and {len(NOT_CODE)} NOT_CODE entries match CLAUDE.md and the code")
        return code
    claims = tuple(c for c in CLAIMS if args.only is None or args.only in c.phrase)
    if not claims:
        print(f"check_claims: no claim has `{args.only}` in its phrase", file=sys.stderr)
        return 2
    mismatches, unable, report = slow(text, claims)
    for line in report:
        print("ok  " + line)
    for line in mismatches:
        print("MISMATCH  " + line, file=sys.stderr)
    for line in unable:
        print("NOT RUN  " + line, file=sys.stderr)
    if mismatches or problems:
        return 1
    return 2 if unable else 0


if __name__ == "__main__":
    sys.exit(main())
