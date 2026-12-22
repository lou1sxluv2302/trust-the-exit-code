"""A function of the kit scripts that refuses an input by its line-break forms reads bytes, never text with universal newlines.

Review found the same root cause twice. vuln_scan.py `read_config` documented exit 2 for a bare CR in osv-scanner.toml
and read the file with `Path.read_text`, which turns a bare CR into a line feed before the check looks (ef5b5ba, fixed in
ce6b0df by `read_bytes().decode("utf-8-sig")`); merge_gate.py read git blobs through a text-mode subprocess, so the same
refusal never fired (5443f32, fixed in 4cef15d with `binary=True`). The refusal was written, tested on a string and dead on
a file, because the text layer sits below the code that looks.

The rule (an AST check, so spacing, aliases and nesting do not hide a call): inside a function listed in `STRICT` no call
- `read_text(...)` without `newline=""`,
- `open(...)` / `.open(...)` reading text (mode missing, or a constant mode with `r` or `+` and no `b`; a write-only mode
  such as `w`, `a`, `x`, `wt` is not a read) without `newline=""`,
- a `subprocess` call with `text=True`, `universal_newlines=True`, `encoding=` or `errors=`,
- a call of a function of the same module that does any of these (found by following calls), unless it is passed
  `binary=True` and has a parameter of that name.
The fix named in the failure: `path.read_bytes().decode("utf-8-sig")`, `open(path, "rb")`, `newline=""`, or a runner called
with `binary=True`, then decode the bytes yourself.

How a function is marked: by the registry `STRICT` below (path under plugins/kit/skills, function names), not by a comment in
the script. A registry names the function in one place the test can fail on (a listed name that no longer exists fails, so
the check cannot go quiet by a rename) and works on an old copy of a file, which is how it was proved. To stop the registry
lagging behind the code, a function in plugins/kit/skills whose own text (docstring or comment) says "bare CR" or "line break
other than" must be listed too. A new refusal that says neither is not found: that is a judgment the tripwire cannot make.

Check another copy of a script (for example the one before a fix): put it at its relative path in a folder and run
    KIT_LINE_BREAK_SOURCES=<folder> python -m unittest tests.test_line_break_readers
(a file of the folder replaces the file of the plugin).
"""
from __future__ import annotations

# Rule (CLAUDE.md rules table): a function that refuses a line-break form reads bytes; `STRICT` lists them.

import ast
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "plugins" / "kit" / "skills"
OVERRIDE = Path(os.environ["KIT_LINE_BREAK_SOURCES"]).resolve() if os.environ.get("KIT_LINE_BREAK_SOURCES") else None

# path under plugins/kit/skills -> functions that refuse an input by its line-break forms (documented in the script or SKILL.md)
STRICT: dict[str, tuple[str, ...]] = {
    "vuln-scan/vuln_scan.py": ("read_config",),  # a bare CR, VT, FF, NEL, LS, PS in osv-scanner.toml is exit 2
    "vuln-scan/merge_gate.py": ("show_blob",),  # a bare CR in a TOML blob refuses; the blob is read as stored
    "orchestrate/review_ledger.py": ("load", "check_encoding"),  # a line break other than \n or \r\n is exit 2
}
CLAIMS = re.compile(r"bare CR|line break other than")  # prose, on purpose: the text of a function that claims such a refusal
SUBPROCESS_CALLS = {"run", "Popen", "call", "check_call", "check_output"}
TEXT_KEYWORDS = {"text", "universal_newlines", "encoding", "errors"}


def source_of(relative: str) -> str:
    path = (OVERRIDE / relative) if OVERRIDE and (OVERRIDE / relative).is_file() else SKILLS / relative
    return path.read_text(encoding="utf-8")


def call_name(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    return node.func.attr if isinstance(node.func, ast.Attribute) else None


def keyword(node: ast.Call, name: str) -> ast.expr | None:
    return next((k.value for k in node.keywords if k.arg == name), None)


def is_constant(node: ast.expr | None, value: object) -> bool:
    return isinstance(node, ast.Constant) and node.value == value and type(node.value) is type(value)


def text_subprocess(node: ast.Call) -> bool:
    """A subprocess call that decodes its output (and with it translates line ends)."""
    if call_name(node) not in SUBPROCESS_CALLS:
        return False
    return any(k.arg in TEXT_KEYWORDS and not is_constant(k.value, False) and not is_constant(k.value, None) for k in node.keywords)


def text_open(node: ast.Call) -> bool:
    """`open(path, mode)` or `path.open(mode)` that reads text and leaves newline translation on."""
    if call_name(node) != "open" or is_constant(keyword(node, "newline"), ""):
        return False
    mode = keyword(node, "mode")
    index = 1 if isinstance(node.func, ast.Name) else 0
    if mode is None and len(node.args) > index:
        mode = node.args[index]
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        # bytes, or a mode that only writes (linebreak-check-write-helper-fp, review of 7df5763), reads no text
        return "b" not in mode.value and ("r" in mode.value or "+" in mode.value)
    return True  # no mode (read) or one the check cannot see: counted, fail closed


def text_read(node: ast.Call) -> bool:
    return call_name(node) == "read_text" and not is_constant(keyword(node, "newline"), "")


def text_runners(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    """Functions of the module that read text with its line ends translated (a text-mode subprocess, `read_text` or
    `open` in text mode), directly or through another such function (a helper holding the read is followed too)."""
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    runners: dict[str, ast.FunctionDef] = {}
    changed = True
    while changed:
        changed = False
        for name, function in functions.items():
            if name in runners:
                continue
            for call in (n for n in ast.walk(function) if isinstance(n, ast.Call)):
                if text_subprocess(call) or text_read(call) or text_open(call) or leaks_text(call, runners, functions):
                    runners[name] = function
                    changed = True
                    break
    return runners


def leaks_text(call: ast.Call, runners: dict[str, ast.FunctionDef], functions: dict[str, ast.FunctionDef]) -> bool:
    """A call of a text runner of this module that is not switched to bytes with `binary=True`."""
    name = call_name(call)
    if name not in runners or not isinstance(call.func, ast.Name):
        return False
    has_binary = any(a.arg == "binary" for a in functions[name].args.args + functions[name].args.kwonlyargs)
    return not (has_binary and is_constant(keyword(call, "binary"), True))


def problems(relative: str, source: str, names: tuple[str, ...]) -> list[str]:
    tree = ast.parse(source)
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    runners = text_runners(tree)
    found = []
    for name in names:
        function = functions.get(name)
        if function is None:
            found.append(f"{relative}: `{name}` is listed in STRICT but is not a module-level function of the file "
                         "(renamed or moved? update STRICT, do not drop it)")
            continue
        for call in (n for n in ast.walk(function) if isinstance(n, ast.Call)):
            what = None
            if text_read(call):
                what = "`read_text` translates a bare CR into a line feed before your check sees it"
            elif text_open(call):
                what = "`open` in text mode translates line ends"
            elif text_subprocess(call):
                what = "a text-mode `subprocess` call translates line ends"
            elif leaks_text(call, runners, functions):
                what = f"`{call_name(call)}` returns text with its line ends translated (it reads in text mode or runs a text-mode subprocess)"
            if what:
                found.append(f"{relative}:{call.lineno}: {name}() refuses an input by its line-break forms but {what}. Read the bytes "
                             "(`path.read_bytes().decode(\"utf-8-sig\")`, `open(path, \"rb\")`, a runner called with `binary=True`) or pass "
                             "`newline=\"\"`, then decode them yourself.")
    return found


def claiming_functions(relative: str, source: str) -> set[str]:
    """Module-level functions whose own text says they refuse a line-break form."""
    lines = source.splitlines()
    out = set()
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef) and CLAIMS.search("\n".join(lines[node.lineno - 1:node.end_lineno])):
            out.add(node.name)
    return out


class LineBreakReadersTest(unittest.TestCase):
    def test_every_listed_function_reads_bytes(self) -> None:
        for relative, names in STRICT.items():
            with self.subTest(file=relative):
                self.assertEqual("", "\n".join(problems(relative, source_of(relative), names)))

    def test_a_function_that_claims_the_refusal_is_listed(self) -> None:
        for path in sorted(SKILLS.rglob("*.py")):
            relative = path.relative_to(SKILLS).as_posix()
            if "__pycache__" in path.parts or relative.startswith("viet-nhu-nguoi/"):  # forked: not ours to mark
                continue
            with self.subTest(file=relative):
                unlisted = claiming_functions(relative, source_of(relative)) - set(STRICT.get(relative, ()))
                self.assertEqual(set(), unlisted, f"{relative}: a function says it refuses a bare CR or another line break: add it to "
                                 "STRICT in tests/test_line_break_readers.py so a text-mode read in it fails the build")


class DetectorTest(unittest.TestCase):
    """The check finds every spelling of a text read, and leaves the byte reads alone."""

    def found(self, body: str, helpers: str = "") -> list[str]:
        return problems("x.py", f"import subprocess\n{helpers}\ndef f(path):\n" + "".join(f"    {line}\n" for line in body.splitlines()), ("f",))

    def test_text_reads_are_found(self) -> None:
        for body in ("return path.read_text()", "return path.read_text(encoding='utf-8-sig')", "return Path(p).read_text(newline='\\n')",
                     "return open(path).read()", "return open(path, 'r').read()", "return open(path, mode='r', encoding='utf-8').read()",
                     "return path.open().read()", "return path.open('r').read()", "return open(path, mode=m).read()",
                     "return subprocess.run(['x'], text=True).stdout", "return subprocess.run(['x'], encoding='utf-8').stdout",
                     "return subprocess.check_output(['x'], universal_newlines=True)", "return subprocess.Popen(['x'], errors='replace')",
                     "def inner():\n    return path.read_text()\nreturn inner()"):
            with self.subTest(body=body):
                self.assertEqual(1, len(self.found(body)), body)

    def test_a_wrapper_around_a_text_subprocess_is_found_through_calls(self) -> None:
        helpers = ("def run(argv, binary=False):\n    if binary:\n        return subprocess.run(argv, capture_output=True)\n"
                   "    return subprocess.run(argv, capture_output=True, text=True)\n"
                   "def git(*a):\n    return run(['git', *a])\n")
        self.assertEqual(1, len(self.found("return git('show', 'x').stdout", helpers)))
        self.assertEqual(1, len(self.found("return run(['git']).stdout", helpers)))
        self.assertEqual(1, len(self.found("return run(['git'], binary=False).stdout", helpers)))
        self.assertEqual([], self.found("return run(['git'], binary=True).stdout", helpers))

    def test_a_helper_that_reads_text_is_found_through_calls(self) -> None:
        # linebreak-check-helper-indirection (review of 31de1fe): ef5b5ba's `read_config` with its `read_text` moved into
        # a helper passed the check and still read a bare CR as a line end
        for helper in ("def read_file(path):\n    return path.read_text(encoding='utf-8-sig')\n",
                       "def read_file(path):\n    with open(path, encoding='utf-8') as f:\n        return f.read()\n",
                       "def raw(path):\n    return path.read_text()\ndef read_file(path):\n    return raw(path)\n"):
            with self.subTest(helper=helper):
                self.assertEqual(1, len(self.found("return read_file(path)", helper)))
        self.assertEqual([], self.found("return read_file(path)", "def read_file(path):\n    return path.read_bytes().decode()\n"))

    def test_a_helper_that_only_writes_text_is_not_a_reader(self) -> None:
        # linebreak-check-write-helper-fp (review of 7df5763)
        for mode in ("'w'", "'a'", "'x'", "mode='w'"):
            helper = f"def save(p, s):\n    with open(p, {mode}, encoding='utf-8') as fh:\n        fh.write(s)\n"
            with self.subTest(mode=mode):
                self.assertEqual([], self.found("save(path, 'x')\nreturn path.read_bytes()", helper))

    def test_byte_reads_and_newline_empty_are_not_found(self) -> None:
        for body in ("return path.read_bytes().decode('utf-8-sig')", "return open(path, 'rb').read()", "return path.open('rb').read()",
                     "return open(path, mode='rb').read()", "return path.open(mode='r+b').read()", "return open(path, newline='').read()",
                     "return path.read_text(newline='')", "return subprocess.run(['x'], capture_output=True).stdout",
                     "return subprocess.run(['x'], text=False)"):
            with self.subTest(body=body):
                self.assertEqual([], self.found(body), body)

    def test_a_listed_name_that_does_not_exist_fails(self) -> None:
        self.assertEqual(1, len(problems("x.py", "def g():\n    pass\n", ("f",))))

    def test_the_message_names_the_fix(self) -> None:
        (message,) = self.found("return path.read_text()")
        self.assertIn("read_bytes().decode", message)
        self.assertIn("newline=", message)

    def test_a_claiming_function_is_found_by_its_docstring_or_comment(self) -> None:
        source = 'def a():\n    """bare CR is refused"""\ndef b():\n    return 1  # a line break other than LF\ndef c():\n    return 1\n'
        self.assertEqual({"a", "b"}, claiming_functions("x.py", source))


if __name__ == "__main__":
    unittest.main()
