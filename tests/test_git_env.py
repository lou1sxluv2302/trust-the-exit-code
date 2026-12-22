"""Every test and script that starts git does it through scripts/git_env.py (a scrubbed environment); a copy of the helper is caught."""
from __future__ import annotations

# Rule and tripwire (moved from the CLAUDE.md rules table, 2026-12-20; read as an AST since 2026-12-22):
# | Tests and `scripts/` start git only through `scripts/git_env.py` `run_git`, whose environment drops the
# repository-locating variables (`GIT_DIR`, `GIT_INDEX_FILE`, `GIT_WORK_TREE`, ...), so a polluted session cannot make a
# test write into another repository (a replay once overwrote another checkout's index) | `tests/test_git_env.py` (an
# AST tripwire: fails on a `run`, `Popen`, `call`, `check_call` or `check_output` call whose command is a list or tuple
# starting with the string git, written in the call, in a variable of the same file, over any number of lines, or a shell
# string starting with `git `; a command built by a function or from several parts slips past) |

import ast
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import git_env  # noqa: E402

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "scripts"
SUBPROCESS_CALLS = {"run", "Popen", "call", "check_call", "check_output"}


def starts_with_git(node: ast.AST | None, assigned: dict[str, list[ast.AST]]) -> bool:
    """A list or tuple whose first item is the string git (or git.exe), or a string that starts with `git `, written there or
    assigned to the name used there anywhere in the file."""
    if isinstance(node, ast.Name):
        return any(starts_with_git(value, {}) for value in assigned.get(node.id, []))
    if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
        first = node.elts[0]
        return isinstance(first, ast.Constant) and first.value in ("git", "git.exe")
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):  # ["git"] + args
        return starts_with_git(node.left, assigned)
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.split(None, 1)[:1] == ["git"]


def unscrubbed_calls(folder: Path) -> list[str]:
    """`file:line` of every subprocess call that starts git, as the AST sees it (spacing, quotes, line breaks and a command
    list kept in a variable do not matter). Fix: use `git_env.run_git`."""
    found = []
    for path in sorted(folder.glob("*.py")):
        if path.name == "git_env.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assigned: dict[str, list[ast.AST]] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        assigned.setdefault(target.id, []).append(node.value)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr if isinstance(node.func, ast.Attribute) else None
            command = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "args"), None)
            if name in SUBPROCESS_CALLS and starts_with_git(command, assigned):
                found.append(f"{path.name}:{node.lineno}: {name}(... git ...)")
    return found


class GitEnvTest(unittest.TestCase):
    def test_no_test_starts_git_without_the_helper(self) -> None:
        for folder in (TESTS, SCRIPTS):
            self.assertEqual([], unscrubbed_calls(folder), "start git with git_env.run_git (scrubbed environment), not subprocess")

    def test_the_guard_catches_a_planted_call(self) -> None:
        planted = {
            "test_a.py": 'import subprocess\nsubprocess.run(["git", "status"])\n',
            "test_b.py": "import subprocess\nsubprocess.Popen([ 'git', 'log'])\n",
            "test_c.py": 'import subprocess\nsubprocess.run(\n    [\n        "git",\n        "status",\n    ],\n    check=True,\n)\n',  # over lines
            "test_d.py": 'import subprocess\ncmd = ["git", "log"]\nsubprocess.check_output(cmd)\n',  # a list in a variable
            "test_e.py": 'from subprocess import run\nrun(("git.exe", "log"))\n',  # a tuple, an imported name
            "test_f.py": 'import subprocess\nsubprocess.run("git log", shell=True)\n',  # a shell string
            "test_g.py": 'import subprocess\nsubprocess.call(args=["git", "log"])\n',  # a keyword
            "test_h.py": 'import subprocess\nsubprocess.run(["git"] + rest)\n',
        }
        clean = {
            "test_x.py": "from git_env import run_git\nrun_git('status')\n",
            "test_y.py": 'import subprocess\nsubprocess.run(["python", "x.py"])\n# subprocess.run(["git", "x"])\n"""subprocess.run(["git"])"""\n',
            "test_z.py": 'import subprocess\nsubprocess.run(["gitk"])\nmessage = "git log"\n',
        }
        with tempfile.TemporaryDirectory() as folder:
            for name, text in (planted | clean).items():
                (Path(folder) / name).write_text(text, encoding="utf-8")
            hits = unscrubbed_calls(Path(folder))
            self.assertEqual(sorted(planted), sorted({h.split(":")[0] for h in hits}), hits)

    def test_the_environment_drops_the_repository_locating_variables_and_keeps_the_rest(self) -> None:
        polluted = {name: "x" for name in git_env.REPOSITORY_LOCATING} | {"PATH": os.environ.get("PATH", ""), "KEEP": "1"}
        self.assertEqual({"PATH": polluted["PATH"], "KEEP": "1"}, git_env.scrubbed_env(polluted))
        self.assertEqual(8, len(git_env.REPOSITORY_LOCATING))

    def test_run_git_ignores_a_polluted_environment(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            polluted = {**os.environ, "GIT_DIR": str(Path(folder) / "elsewhere"), "GIT_INDEX_FILE": str(Path(folder) / "idx")}
            git_env.run_git("init", "-q", cwd=folder, env=polluted, check=True, capture_output=True)
            self.assertTrue((Path(folder) / ".git").is_dir())
            self.assertFalse((Path(folder) / "elsewhere").exists())


if __name__ == "__main__":
    unittest.main()
