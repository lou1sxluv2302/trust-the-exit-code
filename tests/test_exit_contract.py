"""An unexpected exception must exit with the script's "could not run" code, never with a code that means something.

Seen in kit:behaviour-pin and kit:orchestrate (review_ledger.py), each found by a reviewer after the fact: pin-cp1252
(580a26a: UnicodeEncodeError on a cp1252 pipe, exit 1 instead of 2), pin-timeout-nan (334d31e: `--timeout nan`, ValueError,
exit 1), ledger-round-digit (334d31e: `round: ²`, ValueError, exit 1). In those scripts 1 means "differs" or "cap reached",
so a crash read as a verdict. vuln_scan.py had the same gap (1 means Findings) until this test was written.

scripts/check_claims.py had it again (1 means "a count is wrong": traceback and exit 1 on an unreadable fixture until
8c2363a) because only plugins/kit/skills was walked.

Each script, of the kit (plugins/kit/skills) or of this repo (scripts/), whose exit codes mean something is started as a real process, stdout and stderr on a cp1252 pipe, with one
inner step replaced by a function that prints a character that pipe cannot write (a plain print then raises
UnicodeEncodeError, pin-cp1252) and raises an exception. It must exit with its "could not run" code (2) and print the
reason on stderr, not a traceback. A new script with a `__main__` guard, in either
place, has to be listed in CONTRACT (the step to break, the arguments, the code) or in NO_CONTRACT (with the reason): the second test
fails naming the file otherwise. Forked skills (upstream.json) are not read. Keys of repo scripts start with `scripts/`,
keys of plugin scripts are paths under plugins/kit/skills.

Every run of the first test also asserts that the patched step was reached, so a script that stops earlier cannot pass.

`KIT_SCRIPT_OVERRIDE='{"behaviour-pin/pin.py": "<path>"}'` runs another copy of a script (its CONTRACT key): against 580a26a and 334d31e of pin.py and 334d31e of review_ledger.py the matching case fails, at HEAD all pass.
A repo script reads files beside it, so its old copy needs the whole tree:
`git archive ba74f4f CLAUDE.md scripts tests plugins`, then the key "scripts/check_claims.py"."""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import git_env  # noqa: E402

SKILLS = ROOT / "plugins" / "kit" / "skills"
REPO_SCRIPTS = ROOT / "scripts"
OVERRIDE = json.loads(os.environ.get("KIT_SCRIPT_OVERRIDE") or "{}")

def pinned_source() -> tuple[str, str]:
    """A vendored source and its pinned sha: `sync_upstream.py moved --ref <that sha>` compares nothing and fetches nothing."""
    sources = json.loads((ROOT / "upstream.json").read_text(encoding="utf-8"))["sources"]
    return next((repo, source["sha"]) for repo, source in sources.items() if source.get("skills"))


# No argument may need a local branch: a pull request checkout (CI) is detached and has no `main`, so a script that reads the
# default ref would stop before the patched step (review of 2bdff4b).
# script -> (module function to replace, arguments given to main, how main is called: "argv" main(args), "argv0" main takes
# the program name first, "sys" main() reads sys.argv)
CONTRACT = {
    "behaviour-pin/pin.py": ("cmd_compare", ["compare", "x", "--", "echo"], "argv"),
    "orchestrate/review_ledger.py": ("load", ["--loop", "a", "record.md"], "argv"),
    "vuln-scan/merge_gate.py": ("gate", ["1"], "argv0"),  # main(argv) takes sys.argv, program name first
    "vuln-scan/vuln_scan.py": ("captured", ["--force"], "argv"),
    "scripts/grok_smoke.py": ("run_checks", [sys.executable], "argv"),  # any existing file passes its binary check
    "scripts/check_claims.py": ("slow", ["--slow"], "argv"),  # 1 a count is stale
    "scripts/check_tags.py": ("states", ["--ref", "HEAD"], "argv"),  # 1 a version is not tagged
    "scripts/gen_config_fixture.py": ("build", ["--check"], "argv"),  # 1 the fixture differs
    "scripts/gen_frontmatter_fixture.py": ("build", ["--check"], "argv"),  # 1 the fixture is stale, or the fuzz failed
    "scripts/gen_layout_fixture.py": ("build", ["--check"], "argv"),  # 1 the fixture differs
    "scripts/gen_reading_fixture.py": ("build", ["--check"], "argv"),  # 1 the fixture differs
    "scripts/release_notes.py": ("notes", ["0.0.0", "--ref", "HEAD"], "argv"),  # 1 unknown version
    "scripts/sync_upstream.py": ("vendored_sources",  # 1 upstream moved (upstream-watch.yml opens an issue on it)
                                 ["moved", "--exit-code", "--source", pinned_source()[0], "--ref", pinned_source()[1]], "sys"),
}
# The missing-stream test runs the script unpatched, so these replace the arguments above where those would take minutes,
# need a tool or end in a verdict. None writes to the repo, fetches or reaches the network (PATH is empty there).
# A gen_* script is never run without --check or --fuzz: any other call rewrites a committed fixture.
UNPATCHED_ARGS = {
    "scripts/check_claims.py": ["--only", "x"],  # refused (exit 2) with a message; a stale count is another test's job
    "scripts/gen_frontmatter_fixture.py": ["--fuzz", "0"],  # no trees; exit 0, or 2 without PyYAML
}
NO_CONTRACT = {
    "kickoff/stage.py": "prints one JSON document; exit 0, or 2 for a path that is not a folder; 1 has no meaning",
    "guardrails-bootstrap/templates/hooks/guard.py": "hook exit codes (0 pass, 2 block, an invalid config reported) are tested "
                                                      "by tests/test_guard_hook.py",
    "guardrails-bootstrap/templates/python/check.py": "template of a check runner: any non-zero code is a failed check, "
                                                       "so a crash fails closed",
    "scripts/check_cc_facts.py": "a local report run by hand: exit 0, 1 with --strict when a fact is stale, 2 for a usage "
                                 "error, and an unreadable --file is a traceback with exit 1; no hook, workflow or script "
                                 "reads the code",
    "scripts/check_commit_trailers.py": "a CI gate, exit 0 pass or 1 fail, with no could-not-run code: a crash is a red step",
    "scripts/check_kit.py": "a CI gate, exit 0 or 1 (an ERROR), with no could-not-run code: a crash is a red step",
    "scripts/check_svg.py": "a CI gate, exit 0 or 1 (an ERROR, or no browser under CI), with no could-not-run code",
    "scripts/check_version_bump.py": "a CI gate, exit 0 pass or 1 fail, with no could-not-run code: a crash is a red step",
    "scripts/fuzz_if_reader_changed.py": "a CI gate, exit 0 pass or skipped, 1 a fuzz failure or a crash, as documented",
    "scripts/grok_probe.py": "a hook that logs (`log` exits 0 always) and `setup` (0, or 2 refused); 1 has no meaning",
    "scripts/run_tests.py": "1 covers failed tests and a run that could not happen (no module found, the lister died), 2 only "
                            "a bad KIT_STRICT_SKIPS value or usage; no caller tells 1 from 2, so a crash is a red run",
}

REACHED = "kit-patched-step-reached"
RUNNER = r'''
import importlib.util, json, sys
path, patched, args, style = sys.argv[1], sys.argv[2], json.loads(sys.argv[3]), sys.argv[4]
spec = importlib.util.spec_from_file_location("script_under_test", path)
module = importlib.util.module_from_spec(spec)
sys.modules["script_under_test"] = module
spec.loader.exec_module(module)
def boom(*a, **k):
    import os
    os.write(2, b"kit-patched-step-reached\n")  # past every wrapper of sys.stderr: proof that the run got to this step
    print("output with \u65e5\u672c")  # a diff of other text, on a cp1252 pipe: strict stdout raises UnicodeEncodeError
    raise ValueError("unexpected \u65e5\u672c \u00b2")
setattr(module, patched, boom)
'''
CALL = r'''
if style == "sys":
    sys.argv = [path] + args
    sys.exit(module.main())
sys.exit(module.main((["script.py"] if style == "argv0" else []) + args))
'''
RUNNER += CALL


def script_path(relative: str) -> Path:
    base = ROOT if relative.startswith("scripts/") else SKILLS
    return Path(OVERRIDE.get(relative) or base / relative).resolve()


def forked_folders() -> set[str]:
    sources = json.loads((ROOT / "upstream.json").read_text(encoding="utf-8"))["sources"]
    return {Path(folder).name for source in sources.values() for folder in source.get("skills", {}).values()}


def scripts_with_a_main_guard() -> set[str]:
    forked = forked_folders()
    found = set()
    for path in sorted(SKILLS.rglob("*.py")):
        relative = path.relative_to(SKILLS)
        if relative.parts[0] in forked or "__pycache__" in relative.parts:
            continue
        if has_main_guard(path.read_text(encoding="utf-8")):
            found.add(relative.as_posix())
    for path in sorted(REPO_SCRIPTS.rglob("*.py")):
        if "__pycache__" not in path.parts and has_main_guard(path.read_text(encoding="utf-8")):
            found.add(path.relative_to(ROOT).as_posix())
    return found


def exits_with_a_message(source: str) -> list[int]:
    """Lines of `raise SystemExit("...")` and `sys.exit("...")`, f-strings included: Python prints the message and exits 1."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and node.args:
            name = node.func.id if isinstance(node.func, ast.Name) else (
                node.func.attr if isinstance(node.func, ast.Attribute) else None)
            message = node.args[0]
            if isinstance(message, ast.BinOp):
                message = message.left
            text = isinstance(message, ast.JoinedStr) or (isinstance(message, ast.Constant) and isinstance(message.value, str))
            if name in ("SystemExit", "exit") and text:
                found.append(node.lineno)
    return sorted(found)


def has_main_guard(source: str) -> bool:
    """A module-level `if` comparing `__name__` with "__main__", in any spelling: quotes, spacing and operand order are
    sibling forms of one guard (a line regex for the double-quoted form missed the other three, review of ccc51ac)."""
    def is_name(node: ast.AST) -> bool:
        return isinstance(node, ast.Name) and node.id == "__name__"

    def is_main(node: ast.AST) -> bool:
        return isinstance(node, ast.Constant) and node.value == "__main__"

    for node in ast.parse(source).body:
        test = node.test if isinstance(node, ast.If) else None
        if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq):
            left, right = test.left, test.comparators[0]
            if (is_name(left) and is_main(right)) or (is_main(left) and is_name(right)):
                return True
    return False


class ExitContractTest(unittest.TestCase):
    def test_an_unexpected_exception_exits_2_with_a_reason_on_a_cp1252_pipe(self) -> None:
        for relative, (patched, args, style) in CONTRACT.items():
            with self.subTest(script=relative), tempfile.TemporaryDirectory(prefix="kit-exit-contract-") as tmp:
                git_env.run_git("init", "-q", cwd=tmp, check=True, capture_output=True)
                script = script_path(relative)
                env = {**git_env.scrubbed_env(), "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
                done = subprocess.run([sys.executable, "-c", RUNNER, str(script), patched, json.dumps(args), style], cwd=tmp,
                                      env=env, capture_output=True, timeout=120)
                err = done.stderr.decode("cp1252", "replace")
                self.assertIn(REACHED, err, f"{relative}: the run never reached {patched}(), so it proves nothing about an exception "
                              f"there (exit {done.returncode}). Give CONTRACT arguments that get that far in any checkout.\n{err[-400:]}")
                self.assertEqual(
                    done.returncode, 2,
                    f"{relative}: an exception raised in {patched}() ended with exit {done.returncode}, not 2 (its code for "
                    f"\"could not run\"). Catch Exception in main(), print `<reason>: internal error: <type>: <message>` "
                    f"to stderr (stderr never fails on text a console cannot show; stdout does, so write the reason there only after "
                    f"reconfiguring it with errors=\"backslashreplace\") and return 2.\nstderr: {err[-400:]}")
                self.assertNotIn("Traceback", err, f"{relative}: a traceback is not a reason")
                self.assertRegex(err, r"\w+Error", f"{relative}: stderr names no reason: {err[-300:]!r}")

    def test_vuln_scan_json_mode_prints_the_not_scanned_object_on_an_unexpected_exception(self) -> None:
        # kit:vuln-scan documents that --json always prints one object; the coordinator reads `status` and `reason` from it.
        relative = "vuln-scan/vuln_scan.py"
        with tempfile.TemporaryDirectory(prefix="kit-exit-contract-") as tmp:
            git_env.run_git("init", "-q", cwd=tmp, check=True, capture_output=True)
            script = script_path(relative)
            env = {**git_env.scrubbed_env(), "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
            # the step raises without printing: vuln_scan writes UTF-8 (any text a report holds), so a stray print would
            # be a stray line before the object; the real `captured` buffers what the scan prints, it never reaches stdout
            runner = RUNNER.replace('    print("output with \\u65e5\\u672c")', "    pass")
            assert runner != RUNNER
            done = subprocess.run([sys.executable, "-c", runner, str(script), "captured", json.dumps(["--force", "--json"]), "argv"],
                                  cwd=tmp, env=env, capture_output=True, timeout=120)
            self.assertEqual(2, done.returncode, done.stderr.decode("cp1252", "replace")[-400:])
            out = json.loads(done.stdout.decode("cp1252"))
            self.assertEqual("not_scanned", out["status"])
            self.assertEqual([], out["advisories"])
            self.assertRegex(out["reason"], r"^internal error: \w+Error: ")

    def test_vuln_scan_keeps_its_printed_result_when_a_later_step_raises(self) -> None:
        # vuln-json-double-object (review of ccc51ac): the project notices run after the result is printed; an exception
        # there printed a second, not_scanned object (stdout no longer one JSON document) and turned Findings into exit 2.
        relative = "vuln-scan/vuln_scan.py"
        runner = (RUNNER.split("def boom")[0]
                  + "result = json.dumps({'status': 'findings', 'advisories': [{'id': 'GHSA-x'}]}, indent=2) + '\\n'\n"
                  + "module.captured = lambda rest, all_packages, sources: (1, result, '')\n"
                  + "def boom(*a, **k):\n    raise PermissionError('denied \\u65e5')\n"
                  + "setattr(module, patched, boom)\nsys.exit(module.main(args))\n")
        for mode in (["--json"], []):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(prefix="kit-exit-contract-") as tmp:
                git_env.run_git("init", "-q", cwd=tmp, check=True, capture_output=True)
                script = script_path(relative)
                env = {**git_env.scrubbed_env(), "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
                for run in ("scan", "replay"):
                    done = subprocess.run([sys.executable, "-c", runner, str(script), "project_notices", json.dumps(mode), "argv"],
                                          cwd=tmp, env=env, capture_output=True, timeout=120)
                    err = done.stderr.decode("cp1252", "replace")
                    self.assertEqual(1, done.returncode, f"{run}: the printed result (Findings, exit 1) must stand: {err[-400:]}")
                    self.assertEqual("findings", json.loads(done.stdout.decode("cp1252"))["status"], run)
                    self.assertNotIn("Traceback", err, run)
                    self.assertIn("PermissionError", err, run)

    def test_a_missing_stream_exits_2_not_1(self) -> None:
        # vuln-reconfigure-none-stream (review of 31de1fe): `stream.reconfigure(...)` on a stdout or stderr that is None
        # (a closed descriptor, pythonw) raised AttributeError before the catch-all: traceback, exit 1 ("Findings",
        # "differs", "refused", "cap reached") in vuln_scan.py, merge_gate.py, review_ledger.py and pin.py
        runner = RUNNER.split("def boom")[0] + "setattr(sys, sys.argv[5], None)\n" + CALL
        for relative, (_, args, style) in CONTRACT.items():
            for stream in ("stdout", "stderr"):
                with self.subTest(script=relative, stream=stream), \
                        tempfile.TemporaryDirectory(prefix="kit-exit-contract-") as tmp:
                    git_env.run_git("init", "-q", cwd=tmp, check=True, capture_output=True)
                    script = script_path(relative)
                    args = UNPATCHED_ARGS.get(relative, args)
                    env = {**git_env.scrubbed_env(), "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0", "PATH": ""}
                    env.pop("OSV_SCANNER", None)  # names the scanner outright: the gen_* scripts must find no tool
                    done = subprocess.run([sys.executable, "-c", runner, str(script), "-", json.dumps(args), style, stream],
                                          cwd=tmp, env=env, capture_output=True, timeout=120)
                    self.assertNotEqual(1, done.returncode, f"{relative} with sys.{stream} None: exit 1 (a verdict), "
                                        f"not 2. Reconfigure a stream only when it is not None, inside the catch-all.\n"
                                        f"{done.stderr.decode('cp1252', 'replace')[-400:]}")
                    if stream == "stderr":  # vuln-stderr-none-printed-result (review of 7df5763): print(file=None) writes to
                        # stdout, so the messages meant for stderr landed in the output a caller parses
                        normal = subprocess.run([sys.executable, str(script), *(args)], cwd=tmp, env=env, capture_output=True,
                                                timeout=120)
                        self.assertEqual((normal.returncode, normal.stdout), (done.returncode, done.stdout),
                                         f"{relative}: with no stderr its messages went to stdout; send them nowhere "
                                         "(sys.stderr = open(os.devnull, 'w') when it is None)")

    def test_with_no_stderr_a_failure_message_does_not_land_on_stdout(self) -> None:
        # exit-contract-stderr-vacuous (review of 2bdff4b): the unpatched run of gen_frontmatter_fixture.py and sync_upstream.py
        # writes nothing to stderr, so with their `sys.stderr is None` guard disabled the test above still passed. Here the
        # patched step raises without printing, so every script has a message for stderr.
        quiet = RUNNER.replace('    print("output with \\u65e5\\u672c")', "    pass")
        self.assertNotEqual(quiet, RUNNER)
        silenced = quiet.replace("setattr(module, patched, boom)", "setattr(module, patched, boom)\nif sys.argv[5] == 'none':\n    sys.stderr = None")
        for relative, (patched, args, style) in CONTRACT.items():
            with self.subTest(script=relative), tempfile.TemporaryDirectory(prefix="kit-exit-contract-") as tmp:
                git_env.run_git("init", "-q", cwd=tmp, check=True, capture_output=True)
                env = {**git_env.scrubbed_env(), "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
                runs = {stream: subprocess.run(
                    [sys.executable, "-c", silenced, str(script_path(relative)), patched, json.dumps(args), style, stream],
                    cwd=tmp, env=env, capture_output=True, timeout=120) for stream in ("kept", "none")}
                kept, gone = runs["kept"], runs["none"]
                message = kept.stderr.replace(REACHED.encode(), b"").strip()
                self.assertTrue(message, f"{relative}: the failing run writes nothing to stderr, so this proves nothing")
                self.assertEqual((2, kept.stdout), (gone.returncode, gone.stdout),
                                 f"{relative}: with sys.stderr None the message meant for stderr went to stdout (print(file=None) "
                                 "writes there). Set sys.stderr = open(os.devnull, 'w') when it is None")

    def test_a_tool_that_fails_gives_a_one_line_reason(self) -> None:
        # gen-reading-multiline-reason: a node that cannot start put its whole stack, 24 lines, into "cannot run".
        relative = "scripts/gen_reading_fixture.py"
        runner = (RUNNER.split("def boom")[0]
                  + "def boom(*a, **k):\n    raise module.ToolMissing('node reader failed:\\n  at one\\n  at two')\n"
                  + "setattr(module, patched, boom)\n" + CALL)
        done = subprocess.run([sys.executable, "-c", runner, str(script_path(relative)), "build", json.dumps(["--check"]), "argv"],
                              env=git_env.scrubbed_env(), capture_output=True, timeout=120)
        err = done.stderr.decode("utf-8", "replace").strip()
        self.assertEqual((2, 1), (done.returncode, len(err.splitlines())), err)
        self.assertIn("at two", err)

    def test_no_script_leaves_with_a_message_as_its_exit_code(self) -> None:
        # gen_reading_fixture.py and gen_frontmatter_fixture.py said "could not run" with `raise SystemExit(f"...")`, which is
        # exit 1 (their "fixture differs"), and no `except Exception` catches it.
        self.assertEqual([2, 3, 4], exits_with_a_message("import sys\nraise SystemExit('a')\nsys.exit(f'{1}')\nexit('a' + b)\n"))
        self.assertEqual([], exits_with_a_message("import sys\nraise SystemExit(main())\nsys.exit(2)\nraise SystemExit\n"))
        for relative in CONTRACT:
            with self.subTest(script=relative):
                self.assertEqual(
                    [], exits_with_a_message(script_path(relative).read_text(encoding="utf-8")),
                    f"{relative}: these lines exit 1, a verdict here, with a message. Raise an exception that main() turns into "
                    "exit 2 instead")

    def test_the_main_guard_is_found_in_every_spelling(self) -> None:
        for guard in ('if __name__ == "__main__":', "if __name__ == '__main__':", 'if __name__=="__main__":',
                      'if "__main__" == __name__:', "if (__name__ == '__main__'):"):
            with self.subTest(guard=guard):
                self.assertTrue(has_main_guard(f"import sys\n{guard}\n    sys.exit(0)\n"))
        for other in ('if __name__ != "__main__":\n    pass\n', 'x = "if __name__ == \'__main__\':"\n',
                      'def f():\n    if __name__ == "__main__":\n        pass\n'):
            with self.subTest(other=other):
                self.assertFalse(has_main_guard(other))

    def test_every_script_with_a_main_guard_is_classified(self) -> None:
        found = scripts_with_a_main_guard()
        listed = set(CONTRACT) | set(NO_CONTRACT)
        self.assertEqual(set(UNPATCHED_ARGS) - set(CONTRACT), set(), "UNPATCHED_ARGS names a script that is not in CONTRACT")
        self.assertFalse((SKILLS / "scripts").exists(), "a kit skill named `scripts` would share its keys with the repo's scripts/")
        self.assertEqual(found - listed, set(), "a script with a `__main__` guard is in neither CONTRACT nor NO_CONTRACT "
                         "of tests/test_exit_contract.py: if its exit codes mean something (1 = differs, findings, refused), "
                         "add it to CONTRACT with the step to break; otherwise add it to NO_CONTRACT with the reason")
        self.assertEqual(listed - found, set(), "listed in tests/test_exit_contract.py but gone or without a `__main__` guard")


if __name__ == "__main__":
    unittest.main()
