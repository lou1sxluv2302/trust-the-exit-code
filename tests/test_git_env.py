"""Every test and script that starts git does it through scripts/git_env.py (a scrubbed environment); a copy of the helper is caught."""
from __future__ import annotations

# Rule and tripwire (moved from the CLAUDE.md rules table, 2026-12-20):
# | Tests and `scripts/` start git only through `scripts/git_env.py` `run_git`, whose environment drops the
# repository-locating variables (`GIT_DIR`, `GIT_INDEX_FILE`, `GIT_WORK_TREE`, ...), so a polluted session cannot make a
# test write into another repository (a replay once overwrote another checkout's index) | `tests/test_git_env.py` (a
# line-based tripwire: fails on a one-line `subprocess` call with a literal `["git", ...]` list; a multi-line call, a
# list in a variable or a shell string slips past) |

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import git_env  # noqa: E402

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "scripts"
# a subprocess call whose command list starts with the string git: run(["git", ...]), Popen([ 'git', ...])
UNSCRUBBED = re.compile(r"""\b(?:run|Popen|call|check_call|check_output)\(\s*\[\s*["']git["']""")


def unscrubbed_calls(folder: Path) -> list[str]:
    found = []
    for path in sorted(folder.glob("*.py")):
        if path.name == "git_env.py":
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if UNSCRUBBED.search(line) and not line.lstrip().startswith("#"):
                found.append(f"{path.name}:{number}: {line.strip()}")
    return found


class GitEnvTest(unittest.TestCase):
    def test_no_test_starts_git_without_the_helper(self) -> None:
        for folder in (TESTS, SCRIPTS):
            self.assertEqual([], unscrubbed_calls(folder), "start git with git_env.run_git (scrubbed environment), not subprocess")

    def test_the_guard_catches_a_planted_call(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            git = '"git"'  # built from pieces, so this file does not match its own pattern
            (Path(folder) / "test_x.py").write_text("subprocess.run([" + git + ', "status"])\n', encoding="utf-8")
            (Path(folder) / "test_y.py").write_text("subprocess.Popen([ '" + "git', 'log'])\n", encoding="utf-8")
            (Path(folder) / "test_z.py").write_text("from git_env import run_git\nrun_git('status')\n", encoding="utf-8")
            self.assertEqual(2, len(unscrubbed_calls(Path(folder))))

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
