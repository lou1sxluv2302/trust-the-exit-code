#!/usr/bin/env python3
"""Run every tests/test_*.py module in its own process, several at once, and merge the results into one verdict.

    python scripts/run_tests.py                 modules in parallel (--jobs defaults to min(cpu count, modules))
    python scripts/run_tests.py --jobs 1        serial, same results
    python scripts/run_tests.py --strict        also exit 1 when a skip reason is not in ALLOWED_SKIPS
    KIT_STRICT_SKIPS=1 python scripts/run_tests.py   the same as --strict (CI sets it in check.yml); 0 or unset is off,
                                                     any other value exits 2
    --module-timeout S   kill a module (and every process it started) after S seconds and fail it (default TIMEOUT_FACTOR
                         times the longest entry of MEASURED_SECONDS)
    --dump FILE          write the merged outcomes (id, kind, reason) as JSON, sorted by id
    --tests-dir DIR      run the tests of another folder (the runner's own red-run tests use it)

The module list is what `unittest discover -s DIR` loads, packages with __init__.py included: a child process
(`--list LIST.json`) runs discover and writes the dotted module names (a module that fails to import or skips at import
is listed too, and so is a package that defines tests in its own `__init__.py`; a child that dies or writes no list
fails the whole run) and discover's full set of test ids, so the parent never imports a test module. The run fails
unless the union of the ids the modules loaded equals discover's set exactly (the problem names the first missing or
extra ids), which also catches a stdlib change that makes the lister drop a module.
Each module then runs as `python scripts/run_tests.py --child RESULT.json --tests-dir DIR --module DOTTED.NAME`, which
loads it with `loadTestsFromName` (an import error stays a failing test) and writes RESULT.json: every test id it
loaded, every outcome, and a final "complete" marker. The parent fails a module that has no file or no marker, that
loaded 0 tests, whose outcomes do not cover the loaded tests, that exited non-zero while every test passed, or that
ran past the timeout; it never trusts an exit code alone. A child's stdout and stderr are printed as one block with a
header after it ends, so lines such as "prose gate tool inputs: HEAD against ..." stay in CI logs.

A test package named like a module the runner itself imports (`json`, `unittest`, ...) shadows it in the children and
fails closed (a red run, never a silent pass): rename the package.

CI uses strict mode so a tool that vanished from the runner (uvx, Chrome) fails the run instead of turning its tests
into skips. A reason must match an entry of this platform exactly; a reworded skip fails until the entry is updated.
"""
from __future__ import annotations

# Contract of the strict mode and the runner (moved from the CLAUDE.md rules table, 2026-12-20):
# | With `KIT_STRICT_SKIPS=1` (CI; `0` or unset is off, any other value exits 2) a skipped test whose reason is not in
# `ALLOWED_SKIPS` for this `sys.platform` (linux: the Windows-only skips on ubuntu; win32: the one `//?/` skip; each
# reason exact) fails the run, so a vanished uvx or Chrome cannot turn tests into silent skips; without it the exit code
# is plain unittest's. The runner asks a child process which modules `unittest discover -s tests` loads (packages under
# `tests/` with `__init__.py` included, never importing them itself; a child that dies fails the run) and starts each in
# its own process (up to `--jobs`, longest first, one kill-the-tree `--module-timeout` each, 3x the longest measured
# module by default) and fails on anything but a complete result: a missing result file or marker, outcomes that do not
# cover the loaded tests, 0 tests loaded, a non-zero exit with every test passing, or a timeout; each module's output is
# printed as one block, a leftover temp dir (Windows, a process the module left running) is a one-line note and not a
# failure, and the closing line says `FAILED (unexpected_skips=N, ...)`, never `OK`, whenever the exit code is 1 |
# `scripts/run_tests.py` (`KIT_STRICT_SKIPS=1` in check.yml), `tests/test_run_tests.py` |

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Skips that are normal per platform (sys.platform), each reason exact. linux is the CI runner (ubuntu-latest): tests
# that need Windows. win32 is the owner's machine: the one test that needs a non-Windows //?/ reading. Read from real
# runs 2026-12-16 (uvx, bash and a browser were present on win32). Any other platform allows nothing.
ALLOWED_SKIPS = {
    "linux": {
        "extended-length prefixes only exist on Windows",  # tests/test_guard_hook.py
        "these path spellings only exist on Windows",  # tests/test_guard_hook.py
        "UNC loopback shares only exist on Windows",  # tests/test_guard_hook.py
        "Volume GUID paths only exist on Windows",  # tests/test_guard_hook.py
        "directory junctions are Windows-only",  # tests/test_kickoff_stage.py, test_vuln_scan_layouts.py, test_vuln_scan_variants.py
        "the cmd fallback only exists on Windows",  # tests/test_merge_gate.py
    },
    "win32": {
        "on Windows //?/ is the extended-length prefix",  # tests/test_guard_hook.py
        "symbolic links need a privilege this account lacks",  # tests/test_behaviour_pin.py (junctions are tested without one)
    },
}

# Serial seconds per module, measured on the owner's Windows machine 2026-12-16 (median of 3). Used only to start the
# longest modules first and to size the default timeout; a module missing here starts first (assumed long).
MEASURED_SECONDS = {
    "test_prose_gate_differential": 59.6,
    "test_guard_hook": 59.2,
    "test_frontmatter_yaml": 16.8,
    "test_prose_gate_base_replay": 11.0,
    "test_merge_gate": 357.8,  # re-measured 2026-12-21 (Q11 tests): median of 3 runs, 346.6, 359.6, 357.8 s; the first two overlapped light work
    "test_check_svg": 5.8,
    "test_kickoff_stage": 3.8,
    "test_check_kit": 24.5,  # re-measured 2026-12-22, one run, 235 tests (a git repository per one-source test)
    "test_gate_vs_tools": 0.3,
    "test_review_ledger": 19.5,  # measured 2026-12-21, one run, 45 tests (the variant matrix of tests/input_variants.py in two of them)
    "test_merge_gate_variants": 9.4,  # measured 2026-12-22, median of 3 runs (9.1, 9.4, 9.8 s), 11 tests
    "test_vuln_scan_layouts": 2.1,  # measured 2026-12-22, median of 3 runs (2.09, 2.09, 2.11 s), 6 tests then, 7 since the review of 2a607fc (the seventh takes 0.04 s); one test skipped on a Windows account without the symlink privilege
    "test_exit_contract": 10.3,  # measured 2026-12-23, median of 3 runs alone (10.25, 10.35, 10.37 s), 9 tests (plugin and repo scripts; one reads source only)
    "test_pin_growth": 1.4,  # measured 2026-12-21, one run, 2 tests (a quadratic pin.py takes minutes here: 580a26a 165 s)
    "test_vuln_scan_variants": 60.0,  # measured 2026-12-22, one run, 15 tests then, 23 now (45.7 s at 23 tests, 2026-12-22; 53.6 s and 95.2 s in two serial runs on the owner's machine, 20 s against a parent copy)
    "test_grok_probe": 10.1,  # measured 2026-12-22, 3 runs (10.0, 10.1, 9.9 s), 31 tests (a process per payload, 40 concurrent calls, growth timing)
    "test_grok_probe_mutants": 12.4,  # measured 2026-12-22, 5 runs (12.3 to 12.5 s), 4 tests: 10 mutants of grok_probe.py (9 off Windows) in parallel on 16 cores, each against 1 or 2 tests (budget 40 s)
    "test_behaviour_pin": 24.0,  # measured 2026-12-21, one run, 34 tests
    "test_vuln_scan_config_readings": 20.0,  # measured 2026-12-22, 3 runs (19.5, 20.5, 21.1 s), 4 tests (a process per honoured variant)
    "test_line_break_readers": 0.1,  # measured 2026-12-22, median of 3 runs alone (0.109, 0.110, 0.112 s), 10 tests
    "test_code_regex": 0.7,  # measured 2026-12-22, median of 3 runs alone (0.741, 0.742, 0.746 s), 7 tests
    "test_guard_config_variants": 35.0,  # measured 2026-12-22, one run, 8 tests (every file form and every Unicode space around a glob, a process each)
    "test_grok_round_a": 0.5,  # measured 2026-12-22, one run, 6 tests (one PowerShell process on Windows)
    "test_grok_reference": 0.2,  # measured 2026-12-22, one run, 3 tests
    "test_grok_parity": 0.2,  # measured 2026-12-22, one run, 4 tests then, 6 now
    "test_claude_md_shas": 1.4,  # measured 2026-12-22, one run, 3 tests (git runs)
    "test_claude_md_counts": 3.5,  # measured 2026-12-23, median of 3 runs alone (3.45, 3.48, 3.52 s), 81 tests (the processes and reruns it needs start together in setUpModule, so it takes about as long as the slowest; the check itself takes 0.3 s)
}
TIMEOUT_FACTOR = 3

PASS, FAIL, ERROR, SKIP, XFAIL, XPASS = "pass", "fail", "error", "skip", "expected_failure", "unexpected_success"
BAD_KINDS = {FAIL, ERROR, XPASS}


def allowed_skips(platform: str = sys.platform) -> set[str]:
    return ALLOWED_SKIPS.get(platform, set())


def unexpected_skips(skipped: list[tuple[object, str]], allowed: set[str]) -> list[tuple[str, str]]:
    """The (test, reason) pairs whose reason is not allowed, by exact match."""
    return [(str(test), reason) for test, reason in skipped if reason not in allowed]


def strict_mode(argv: list[str], environ: dict[str, str]) -> bool:
    """--strict or KIT_STRICT_SKIPS=1 is on; unset or "0" is off. Any other value raises ValueError."""
    value = environ.get("KIT_STRICT_SKIPS")
    if value not in (None, "0", "1"):
        raise ValueError(f"KIT_STRICT_SKIPS={value!r} is not understood: use 0 (off) or 1 (on), or leave it unset")
    return "--strict" in argv or value == "1"


# ---------------------------------------------------------------- the child: run one module, write its result

class RecordingResult(unittest.TextTestResult):
    """TextTestResult that also remembers one outcome per test id (the worst one, when subtests disagree)."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.records: dict[str, dict] = {}

    def _record(self, test, kind: str, reason: str = "") -> None:
        key = test.id() if hasattr(test, "id") else str(test)
        old = self.records.get(key)
        if old is None or (old["kind"] not in BAD_KINDS and kind in BAD_KINDS):
            self.records[key] = {"id": key, "kind": kind, "reason": reason}

    def addSuccess(self, test) -> None:
        super().addSuccess(test)
        self._record(test, PASS)

    def addFailure(self, test, err) -> None:
        super().addFailure(test, err)
        self._record(test, FAIL)

    def addError(self, test, err) -> None:
        super().addError(test, err)
        self._record(test, ERROR)

    def addSkip(self, test, reason) -> None:
        super().addSkip(test, reason)
        self._record(test, SKIP, reason)

    def addExpectedFailure(self, test, err) -> None:
        super().addExpectedFailure(test, err)
        self._record(test, XFAIL)

    def addUnexpectedSuccess(self, test) -> None:
        super().addUnexpectedSuccess(test)
        self._record(test, XPASS)

    def addSubTest(self, test, subtest, err) -> None:
        super().addSubTest(test, subtest, err)
        if err is not None:
            self._record(test, FAIL if issubclass(err[0], test.failureException) else ERROR)


def flatten(suite) -> list:
    out = []
    for item in suite:
        out.extend(flatten(item) if isinstance(item, unittest.TestSuite) else [item])
    return out


class ModuleLister(unittest.TestLoader):
    """A loader that remembers every test module discover reaches, even one with no tests, and every package that
    defines tests in its own `__init__.py` (a package with none is not a module to run)."""

    def __init__(self) -> None:
        super().__init__()
        self.modules: list[str] = []

    def loadTestsFromModule(self, module, *args, **kwargs):
        suite = super().loadTestsFromModule(module, *args, **kwargs)
        if not hasattr(module, "__path__") or suite.countTestCases():
            self.modules.append(module.__name__)
        return suite


def list_modules(list_path: Path, tests_dir: Path) -> int:
    """Child: write what `unittest discover -s tests_dir` loads to list_path: {"modules": dotted names, "ids": every test id}."""
    loader = ModuleLister()
    suite = loader.discover(str(tests_dir))
    names = set(loader.modules)
    tests = flatten(suite)
    for test in tests:  # an import error or a skip at import yields a stand-in test named after the module
        if type(test).__module__ == "unittest.loader":
            names.add(test._testMethodName)
    list_path.write_text(json.dumps({"modules": sorted(names), "ids": sorted({t.id() for t in tests})}), encoding="utf-8")
    return 0


def load_module(tests_dir: Path, name: str) -> unittest.TestSuite:
    loader = unittest.TestLoader()
    sys.path.insert(0, str(tests_dir))
    try:
        return loader.loadTestsFromName(name)
    except unittest.SkipTest as error:
        return unittest.loader._make_skipped_test(name, error, loader.suiteClass)
    except BaseException:  # sys.exit at import and the like: discover reports these as a failing test too
        return unittest.loader._make_failed_import_test(name, loader.suiteClass)[0]


def run_child(result_path: Path, tests_dir: Path, module: str) -> int:
    suite = load_module(tests_dir, module)
    loaded = [test.id() for test in flatten(suite)]
    runner = unittest.TextTestRunner(verbosity=1, resultclass=RecordingResult)
    result = runner.run(suite)
    payload = {"module": module, "loaded": suite.countTestCases(), "loaded_ids": loaded,
               "outcomes": list(result.records.values()), "complete": True}
    result_path.write_text(json.dumps(payload), encoding="utf-8")
    return 0 if result.wasSuccessful() else 1


# ---------------------------------------------------------------- the parent: decide from what the children wrote

CLASS_LEVEL = re.compile(r"^(?:setUpClass|setUpModule|tearDownClass|tearDownModule) \((.+)\)$")


def class_level_prefixes(outcomes: list[dict]) -> list[str]:
    """Names (class or module) of outcomes recorded for setUpClass / setUpModule, which stand for every test they cover."""
    return [m.group(1) + "." for o in outcomes if (m := CLASS_LEVEL.match(o["id"]))]


def evaluate(module: str, payload: dict | None, returncode: int | None, timeout: float | None = None) -> tuple[list[dict], list[str]]:
    """(outcomes, problems) for one module. `payload` is its parsed result file (None: missing or unreadable);
    `returncode` None means it was killed after `timeout` seconds."""
    problems: list[str] = []
    if returncode is None:
        problems.append(f"{module}: timed out after {timeout:g} s, killed with its child processes")
    if payload is None or payload.get("complete") is not True:
        if returncode is not None:
            problems.append(f"{module}: no complete result file (exit code {returncode}): the process ended before it reported")
        return (payload or {}).get("outcomes", []) if isinstance(payload, dict) else [], problems
    outcomes = payload["outcomes"]
    if payload["loaded"] == 0:
        problems.append(f"{module}: loaded 0 tests")
    seen = {o["id"] for o in outcomes}
    prefixes = class_level_prefixes(outcomes)
    missing = [i for i in payload["loaded_ids"] if i not in seen and not any(i.startswith(p) for p in prefixes)]
    if missing:
        problems.append(f"{module}: {len(missing)} of {payload['loaded']} loaded tests have no outcome (first: {missing[0]})")
    if returncode not in (0, None) and not any(o["kind"] in BAD_KINDS for o in outcomes):
        problems.append(f"{module}: exit code {returncode} although every test passed")
    return outcomes, problems


def id_set_problems(expected: list[str], loaded: list[list[str]]) -> list[str]:
    """Problems when the union of what the modules loaded (`loaded`, one list of test ids per module) is not exactly the
    ids `unittest discover` gave (`expected`): a test the runner dropped or one that discover never had."""
    got = {i for ids in loaded for i in ids}
    want = set(expected)
    problems = []
    for what, ids in (("missing", sorted(want - got)), ("extra", sorted(got - want))):
        if ids:
            first = ", ".join(ids[:3]) + (", ..." if len(ids) > 3 else "")
            problems.append(f"test id set differs from unittest discover: {len(ids)} {what} (first: {first})")
    return problems


def order_modules(modules: list[str]) -> list[str]:
    """Longest first by MEASURED_SECONDS; a module not in the table counts as longest."""
    return sorted(modules, key=lambda m: -MEASURED_SECONDS.get(m, float("inf")))


def find_modules(tests_dir: Path, timeout: float) -> tuple[list[str], list[str]]:
    """(the dotted module names, every test id) `unittest discover -s tests_dir` loads, asked of a child process. Raises
    RuntimeError when the child fails, times out or writes no list."""
    with tempfile.TemporaryDirectory(prefix="kit-run-tests-", ignore_cleanup_errors=True) as folder:
        list_path = Path(folder) / "modules.json"
        command = [sys.executable, str(Path(__file__).resolve()), "--list", str(list_path), "--tests-dir", str(tests_dir)]
        try:
            done = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout,
                                  env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        except subprocess.TimeoutExpired as error:
            raise RuntimeError(f"listing the test modules timed out after {timeout:g} s") from error
        text = (done.stdout + done.stderr).decode("utf-8", errors="replace").strip()
        try:
            listing = json.loads(list_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise RuntimeError(f"listing the test modules gave no list (exit code {done.returncode}): {text}") from error
        if done.returncode != 0 or not isinstance(listing, dict) or not {"modules", "ids"} <= listing.keys():
            raise RuntimeError(f"listing the test modules failed (exit code {done.returncode}): {text}")
        return listing["modules"], listing["ids"]


def module_label(name: str) -> str:
    """How a module is named in output and problems: its file path under the tests folder, `sub/test_x.py`."""
    return name.replace(".", "/") + ".py"


def default_jobs(modules: int) -> int:
    return max(1, min(os.cpu_count() or 1, modules))


def default_timeout() -> float:
    return TIMEOUT_FACTOR * max(MEASURED_SECONDS.values())


def tally(all_outcomes: list[dict]) -> dict[str, int]:
    counts = {k: 0 for k in (PASS, FAIL, ERROR, SKIP, XFAIL, XPASS)}
    for outcome in all_outcomes:
        counts[outcome["kind"]] += 1
    return counts


def summary_line(ran: int, seconds: float, counts: dict[str, int], module_problems: int, bad_skips: int = 0) -> str:
    """`Ran N tests in Xs`, a blank line, then OK or FAILED in unittest's wording (module_problems and bad_skips, the
    skips strict mode refuses, are ours): the verdict is FAILED whenever the run exits non-zero."""
    parts = []
    if counts[FAIL] + counts[XPASS] + counts[ERROR] + module_problems + bad_skips:
        verdict = "FAILED"
        if counts[FAIL]:
            parts.append(f"failures={counts[FAIL]}")
        if counts[ERROR]:
            parts.append(f"errors={counts[ERROR]}")
        if module_problems:
            parts.append(f"module_problems={module_problems}")
        if bad_skips:
            parts.append(f"unexpected_skips={bad_skips}")
    else:
        verdict = "OK"
    if counts[SKIP]:
        parts.append(f"skipped={counts[SKIP]}")
    if counts[XFAIL]:
        parts.append(f"expected failures={counts[XFAIL]}")
    if counts[XPASS]:
        parts.append(f"unexpected successes={counts[XPASS]}")
    tail = f" ({', '.join(parts)})" if parts else ""
    return f"Ran {ran} test{'' if ran == 1 else 's'} in {seconds:.3f}s\n\n{verdict}{tail}"


# ---------------------------------------------------------------- processes

def kill_tree(process: subprocess.Popen) -> None:
    """Stop the process and everything it started."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, timeout=10)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        process.kill()
    except OSError:
        pass


class Runner:
    def __init__(self, tests_dir: Path, timeout: float) -> None:
        self.tests_dir, self.timeout = tests_dir, timeout
        self.print_lock = threading.Lock()
        self.live: set[subprocess.Popen] = set()

    def run_module(self, module: str) -> tuple[str, list[dict], list[str], str, float, int | None, list[str] | None]:
        label = module_label(module)
        with tempfile.TemporaryDirectory(prefix="kit-run-tests-", ignore_cleanup_errors=True) as folder:
            result_path, log_path = Path(folder) / "result.json", Path(folder) / "output.txt"
            command = [sys.executable, str(Path(__file__).resolve()), "--child", str(result_path),
                       "--tests-dir", str(self.tests_dir), "--module", module]
            env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
            started = time.monotonic()
            with open(log_path, "wb") as log:  # a file, not a pipe: a surviving grandchild cannot keep us waiting
                process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                           env=env, start_new_session=(os.name != "nt"))
                self.live.add(process)
                try:
                    returncode: int | None = process.wait(timeout=self.timeout)
                except subprocess.TimeoutExpired:
                    kill_tree(process)
                    process.wait()
                    returncode = None
                finally:
                    self.live.discard(process)
            seconds = time.monotonic() - started
            try:
                payload = json.loads(result_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                payload = None
            if not isinstance(payload, dict) or not {"loaded", "loaded_ids", "outcomes"} <= payload.keys():
                payload = None
            outcomes, problems = evaluate(label, payload, returncode, self.timeout)
            loaded_ids = payload["loaded_ids"] if payload is not None and payload.get("complete") is True else None
            output = log_path.read_bytes().decode("utf-8", errors="replace")
        leaked = Path(folder).exists()
        with self.print_lock:
            if leaked:  # on Windows a process the module left running keeps its files open; the results above stand
                print(f"note: {label}: could not delete {folder} (a process the module started is still running?)", file=sys.stderr, flush=True)
            status = "timed out" if returncode is None else f"exit {returncode}"
            print(f"\n===== {label} ({seconds:.1f} s, {status}) =====", flush=True)
            sys.stdout.write(output if output.endswith("\n") or not output else output + "\n")
            sys.stdout.flush()
        return label, outcomes, problems, output, seconds, returncode, loaded_ids

    def kill_all(self) -> None:
        for process in list(self.live):
            kill_tree(process)


def main(argv: list[str]) -> int:
    try:
        strict = strict_mode(argv, dict(os.environ))
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    parser = argparse.ArgumentParser(description="Run test modules in parallel processes and merge the results.")
    parser.add_argument("--strict", action="store_true", help="fail on a skip not in ALLOWED_SKIPS")
    parser.add_argument("--jobs", type=int, help="modules at once (default min(cpu count, modules); 1 = serial)")
    parser.add_argument("--module-timeout", type=float, help=f"seconds before a module is killed (default {default_timeout():g})")
    parser.add_argument("--dump", type=Path, help="write the merged outcomes (id, kind, reason) to this JSON file")
    parser.add_argument("--tests-dir", type=Path, default=ROOT / "tests")
    parser.add_argument("--child", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--list", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--module", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    tests_dir = args.tests_dir.resolve()
    if args.list:
        return list_modules(args.list, tests_dir)
    if args.child:
        return run_child(args.child, tests_dir, args.module)
    if args.jobs is not None and args.jobs < 1:
        parser.error("--jobs must be at least 1")
    timeout = args.module_timeout or default_timeout()
    try:
        found, expected_ids = find_modules(tests_dir, timeout)
        modules = order_modules(found)
    except RuntimeError as error:
        print(error, file=sys.stderr)
        return 1
    if not modules:
        print(f"No test modules (test*.py) in {tests_dir}", file=sys.stderr)
        return 1
    jobs = args.jobs or default_jobs(len(modules))
    runner = Runner(tests_dir, timeout)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    started = time.monotonic()
    results = []
    print(f"Running {len(modules)} test modules, {min(jobs, len(modules))} at once, timeout {timeout:g} s each", flush=True)
    try:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(runner.run_module, modules))
    except KeyboardInterrupt:
        runner.kill_all()
        raise
    seconds = time.monotonic() - started
    outcomes = [o for _, outs, *_ in results for o in outs]
    problems = [p for _, _, probs, *_ in results for p in probs]
    loaded = [r[6] for r in results]
    if not problems and None not in loaded:  # a module that already failed would only add noise: its ids are missing
        problems += id_set_problems(expected_ids, loaded)
    if args.dump:
        args.dump.write_text(json.dumps(sorted(outcomes, key=lambda o: o["id"]), indent=0), encoding="utf-8")
    counts = tally(outcomes)
    ran = len(outcomes)
    code = 1 if (counts[FAIL] or counts[ERROR] or counts[XPASS] or problems) else 0
    print("\n" + "=" * 70)
    for problem in problems:
        print(f"MODULE PROBLEM {problem}", file=sys.stderr)
    for outcome in outcomes:
        if outcome["kind"] == SKIP:
            print(f"SKIPPED {outcome['id']}: {outcome['reason']}", file=sys.stderr)
        elif outcome["kind"] in BAD_KINDS:
            print(f"{outcome['kind'].upper().replace('_', ' ')} {outcome['id']}", file=sys.stderr)
    bad_skips = 0
    if strict:
        skipped = [(o["id"], o["reason"]) for o in outcomes if o["kind"] == SKIP]
        bad = unexpected_skips(skipped, allowed_skips())
        bad_skips = len(bad)
        for test, reason in bad:
            print(f"UNEXPECTED SKIP {test}: {reason}", file=sys.stderr)
        if bad:
            print(f"{len(bad)} skip(s) not in ALLOWED_SKIPS[{sys.platform!r}] (scripts/run_tests.py): CI must not skip these", file=sys.stderr)
            code = 1
    print(summary_line(ran, seconds, counts, len(problems), bad_skips), file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
