"""A check of this repo that reads Python code uses `ast`, not a regular expression.

Review found the same defect twice. tests/test_exit_contract.py found the scripts that have a `__main__` guard with
`re.search(r'^if __name__ == "__main__":', source, re.MULTILINE)` and missed `'__main__'`, `__name__=="__main__"` and
`"__main__" == __name__` (ccc51ac, fixed with `has_main_guard` in 5443f32); before that an agent dodged a regex frontmatter
rule, which is why check_kit has an AST tripwire. Spacing, quotes, operand order, a call over two lines or through a
variable are all one construct to Python and different strings to a regex.

What this test fails on, in every `*.py` of scripts/ and tests/ (the AST of each file, so a comment or a docstring that
shows an example is never a hit):
- R1 a regex call (`re.search`, `re.match`, `re.fullmatch`, `re.findall`, `re.finditer`, `re.sub`, `re.subn`, `re.split`,
  `re.compile`, or a method of a name compiled at module level) whose pattern holds Python syntax: a keyword plus a
  space (`def `, `class `, `import `, `lambda `), a dunder (`__name__`, `__main__`, `__file__`), or the name of a call
  that a code check looks for (`subprocess`, `Popen`, `check_output`, `check_call`, `read_text`);
- R2 a function (or module body) that names Python files (`"*.py"`, `".py"`) and also calls a regex: it reads code with
  one, whatever the pattern looks like.
Not covered (Inference, nothing here proves it): a pattern held in a variable assigned elsewhere or built by a call, a
regex over a file that is read from a path built without `.py`, and a check that reads code through `str` methods
(`"if __name__" in source`, `line.startswith("def ")`). Those need review, not this tripwire.

A check that reads text on purpose is not a violation of the rule, only of the heuristic: the text of Markdown, YAML, TOML,
JSON, SVG, commit messages, command output and the ledger records of this repo are read with regexes by design (the check
that no plugin file names a pull request merge reads text on purpose; the frontmatter reader has its own AST tripwire
in tests/test_frontmatter_yaml.py). At the commit this test was written no other check read Python code with a regex:
tests/test_git_env.py did (a line pattern for a one-line `subprocess` call with a literal `["git", ...]` list; it missed a
call over two lines, a list in a variable and a tuple) and now reads the AST (`unscrubbed_calls` there).

Exception, on the offending line: `# code-regex-ok: <reason>; until <YYYY-MM-DD>; approved by <name>`. An exception without
all three parts, or past its date, is a failure of its own.

The error names the fix: parse with `ast.parse(source)` and walk the nodes (`ast.If`, `ast.Compare`, `ast.Call`, ...), as
`has_main_guard` in tests/test_exit_contract.py does.

Check another file (for example the version before a fix): put it in a folder and run
    KIT_CODE_REGEX_EXTRA=<folder> python -m unittest tests.test_code_regex
"""
from __future__ import annotations

# Rule (CLAUDE.md rules table): a check that reads Python code uses ast, not a regex; this test is the tripwire.

import ast
import datetime
import os
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
FOLDERS = [HERE, ROOT / "scripts"]
EXTRA = [Path(p) for p in os.environ.get("KIT_CODE_REGEX_EXTRA", "").split(os.pathsep) if p]

REGEX_FUNCTIONS = {"search", "match", "fullmatch", "findall", "finditer", "sub", "subn", "split", "compile"}
# substrings of a pattern that mean it looks for Python syntax; kept as plain strings, so this file has no regex of its own to flag
SYNTAX_TOKENS = ("def ", "class ", "import ", "lambda ", "__name__", "__main__", "__file__", "subprocess", "Popen", "check_output",
                 "check_call", "read_text", "\\bdef", "\\bclass", "\\bimport")
EXCEPTION_MARK = "# code-regex-ok:"
FIX = ("parse the code with `ast.parse(source)` and walk the nodes (ast.If, ast.Compare, ast.Call, ...), as `has_main_guard` in "
       "tests/test_exit_contract.py does; or, if this reads text on purpose, say so on this line: "
       f"`{EXCEPTION_MARK} <reason>; until <YYYY-MM-DD>; approved by <name>`")


def constant_text(node: ast.AST | None) -> str | None:
    """The text of a string constant, an f-string's constant parts, or a sum of those; None for anything else."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = constant_text(node.left), constant_text(node.right)
        return None if left is None or right is None else left + right
    return None


ALIASES: dict[str, str] = {}  # name in the module being read -> "re" (the module) or the re function it stands for


def re_aliases(tree: ast.Module) -> dict[str, str]:
    """`import re`, `import re as rx`, `from re import search`, `from re import search as s`, at any depth: the names
    that reach re (code-regex-import-alias, review of 31de1fe: an alias of the ccc51ac line passed the tripwire)."""
    out = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update({a.asname or a.name: "re" for a in node.names if a.name == "re"})
        elif isinstance(node, ast.ImportFrom) and node.module == "re":
            out.update({a.asname or a.name: a.name for a in node.names if a.name in REGEX_FUNCTIONS})
    return out


def re_function(node: ast.Call) -> str | None:
    """The re function a call reaches (`re.search(...)`, `rx.search(...)`, `search(...)` after `from re import search`)."""
    f = node.func
    if isinstance(f, ast.Attribute) and f.attr in REGEX_FUNCTIONS and isinstance(f.value, ast.Name) and ALIASES.get(f.value.id) == "re":
        return f.attr
    if isinstance(f, ast.Name) and ALIASES.get(f.id, "re") != "re":
        return ALIASES[f.id]
    return None


def is_re_module_call(node: ast.Call) -> bool:
    return re_function(node) is not None


def compiled_names(tree: ast.Module) -> dict[str, str]:
    """Module-level `NAME = re.compile(pattern, ...)`: name -> pattern text ('' when it is not a constant)."""
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and re_function(node.value) == "compile":
            for target in node.targets:
                if isinstance(target, ast.Name):
                    out[target.id] = constant_text(node.value.args[0] if node.value.args else None) or ""
    return out


def is_regex_call(node: ast.Call, compiled: dict[str, str]) -> bool:
    if is_re_module_call(node):
        return True
    f = node.func
    return isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in compiled and f.attr in REGEX_FUNCTIONS | {"sub"}


def scopes(tree: ast.Module):
    """The module body without its functions, then every function (nested ones with their parent: a regex inside a helper
    of the function that globs counts for the parent too)."""
    yield "<module>", [n for n in tree.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.name, [node]


def names_python_files(nodes: list[ast.AST]) -> bool:
    for root in nodes:
        for n in ast.walk(root):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and (n.value in (".py", "*.py") or n.value.endswith("/*.py")):
                return True
    return False


def exception_problem(line: str) -> str | None:
    """None when the line carries a complete, unexpired exception; else why it is not one (or '' when there is none)."""
    if EXCEPTION_MARK not in line:
        return ""
    parts = [p.strip() for p in line.split(EXCEPTION_MARK, 1)[1].split(";")]
    if len(parts) != 3 or not parts[0] or not parts[1].startswith("until ") or not parts[2].startswith("approved by ") or len(parts[2]) <= 12:
        return "the exception needs `<reason>; until <YYYY-MM-DD>; approved by <name>`"
    try:
        until = datetime.date.fromisoformat(parts[1][len("until "):])
    except ValueError:
        return "the exception's date is not YYYY-MM-DD"
    return f"the exception expired on {until}" if until < datetime.date.today() else None


def findings(path: Path, label: str) -> list[str]:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    lines = source.splitlines()
    ALIASES.clear()
    ALIASES.update(re_aliases(tree))
    compiled = compiled_names(tree)
    hits: dict[int, str] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and is_regex_call(node, compiled)):
            continue
        pattern = constant_text(node.args[0] if node.args else None) if is_re_module_call(node) else compiled[node.func.value.id]
        token = next((t for t in SYNTAX_TOKENS if pattern and t in pattern), None)
        if token and is_re_module_call(node):  # a compiled name is judged where it is compiled
            hits.setdefault(node.lineno, f"a regex whose pattern holds Python syntax ({token!r})")
    for name, nodes in scopes(tree):
        if names_python_files(nodes):
            for root in nodes:
                for n in ast.walk(root):
                    if isinstance(n, ast.Call) and is_regex_call(n, compiled):
                        hits.setdefault(n.lineno, f"a regex in `{name}`, which names Python files (`*.py`)")
    for name, pattern in compiled.items():
        token = next((t for t in SYNTAX_TOKENS if t in pattern), None)
        if token:
            line = next(n.lineno for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in n.targets))
            hits.setdefault(line, f"the regex {name} holds Python syntax ({token!r})")
    out = []
    for number, why in sorted(hits.items()):
        problem = exception_problem(lines[number - 1])
        if problem is None:
            continue
        out.append(f"{label}:{number}: {why}. " + (f"{problem}. " if problem else "") + f"Fix: {FIX}")
    return out


def all_findings(folders: list[Path]) -> list[str]:
    out = []
    for folder in folders:
        for path in sorted(folder.glob("*.py")):
            out += findings(path, f"{folder.name}/{path.name}")
    return out


class CodeRegexTest(unittest.TestCase):
    def test_no_check_reads_python_code_with_a_regex(self) -> None:
        self.assertEqual("", "\n".join(all_findings(FOLDERS + EXTRA)))

    def test_the_old_main_guard_search_is_found(self) -> None:
        guard = '^if __name__ == "__main__":'
        self.assertEqual(1, len(self.planted(f"import re\ndef main_guard(source):\n    return re.search(r'{guard}', source, re.MULTILINE)\n")))

    def test_other_forms_are_found(self) -> None:
        for source in (
            "import re\nPAT = re.compile(r'def \\w+\\(')\n",
            "import re\nPAT = re.compile(r'^class ')\n",
            "import re\nx = re.findall('import (\\\\w+)', text)\n",
            "import re\nx = re.sub(r'subprocess\\.run', '', text)\n",
            "import re\nPAT = re.compile('read_text' + r'\\(')\n",
            "import re\nfrom pathlib import Path\ndef scan(folder):\n    for p in folder.glob('*.py'):\n        if re.search(r'foo', p.read_text()):\n            pass\n",
            "import re\nPAT = re.compile(r'foo')\ndef scan(folder):\n    for p in folder.rglob('*.py'):\n        PAT.search(p.read_text())\n",
        ):
            with self.subTest(source=source):
                self.assertGreaterEqual(len(self.planted(source)), 1, source)

    def test_an_aliased_re_is_found(self) -> None:
        guard = '^if __name__ == "__main__":'
        for source in (f"from re import search\ndef g(s):\n    return search(r'{guard}', s)\n",
                       f"import re as rx\ndef g(s):\n    return rx.search(r'{guard}', s)\n",
                       f"from re import search as find\ndef g(s):\n    return find(r'{guard}', s)\n",
                       "from re import compile as c\nPAT = c(r'def \\w+')\n"):
            with self.subTest(source=source):
                self.assertEqual(1, len(self.planted(source)), source)

    def test_text_checks_and_examples_in_comments_are_not_found(self) -> None:
        for source in (
            "import re\nSEMVER = re.compile(r'\\d+\\.\\d+\\.\\d+')\nx = re.sub(r'\\s+', ' ', text)\n",
            "import re\n# re.search(r'^if __name__ == \"__main__\":', source)\n\"\"\"re.search(r'def ', s)\"\"\"\nx = 1\n",
            "import re\ndef read(path):\n    return re.search(r'tested (\\d+)', path.read_text())\n",  # no .py anywhere
            "import ast\ndef guard(source):\n    return any(isinstance(n, ast.If) for n in ast.parse(source).body)\n",
        ):
            with self.subTest(source=source):
                self.assertEqual([], self.planted(source), source)

    def test_an_exception_needs_a_reason_a_date_and_an_approver_and_expires(self) -> None:
        line = "import re\nx = re.search(r'def ', s)  # code-regex-ok: {}\n"
        tomorrow = datetime.date.today() + datetime.timedelta(days=1)
        yesterday = datetime.date.today() - datetime.timedelta(days=1)
        self.assertEqual([], self.planted(line.format(f"a changelog line, not code; until {tomorrow}; approved by Ada Lovelace")))
        for bad, word in ((f"a changelog line; until {yesterday}; approved by Ada Lovelace", "expired"),
                          ("a changelog line; until 2999-01-01", "needs"), ("until 2999-01-01; approved by Ada Lovelace", "needs"),
                          ("why; until soon; approved by Ada Lovelace", "date")):
            with self.subTest(bad=bad):
                (message,) = self.planted(line.format(bad))
                self.assertIn(word, message)

    def test_the_message_names_the_fix(self) -> None:
        (message,) = self.planted("import re\nx = re.search(r'^def ', source)\n")
        self.assertIn("ast.parse", message)
        self.assertIn("has_main_guard", message)

    def planted(self, source: str) -> list[str]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test_planted.py"
            path.write_text(source, encoding="utf-8")
            return findings(path, "planted")


if __name__ == "__main__":
    unittest.main()
