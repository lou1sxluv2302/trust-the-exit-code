"""Behaviour of kit:kickoff's stage.py, driven through its CLI on throwaway repos."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

STAGE = Path(__file__).resolve().parents[1] / "plugins/kit/skills/kickoff/stage.py"


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True)


class StageTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name) / "repo"
        self.repo.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, rel: str, text: str) -> None:
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def lines(self, n: int) -> str:
        return "".join(f"x{i} = {i}\n" for i in range(n))

    def init_git(self, commit: bool = True) -> None:
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "t")
        git(self.repo, "config", "commit.gpgsign", "false")
        if commit:
            git(self.repo, "add", "-A")
            git(self.repo, "commit", "-q", "--allow-empty", "-m", "init")

    def stage(self, *extra: str) -> dict:
        result = subprocess.run([sys.executable, str(STAGE), str(self.repo), *extra], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_empty_folder_is_empty(self) -> None:
        report = self.stage()
        self.assertEqual(report["stage"], "empty")
        self.assertFalse(report["git"])
        self.assertIsNone(report["commits"])

    def test_docs_and_config_only_is_empty(self) -> None:
        self.write("README.md", "# idea\n" * 50)
        self.write("package.json", "{}\n")
        self.write(".github/workflows/ci.yml", "name: ci\n")
        self.init_git()
        report = self.stage()
        self.assertEqual(report["stage"], "empty")
        self.assertEqual(report["source_lines"], 0)
        self.assertTrue(report["has"]["ci"])
        self.assertEqual(report["commits"], 1)

    def test_small_code_is_early(self) -> None:
        self.write("src/app.py", self.lines(120))
        report = self.stage()
        self.assertEqual(report["stage"], "early")
        self.assertEqual(report["source_files"], 1)
        self.assertEqual(report["source_lines"], 120)

    def test_large_code_is_established(self) -> None:
        self.write("src/app.py", self.lines(1500))
        self.write("src/ui.ts", self.lines(600))
        self.assertEqual(self.stage()["stage"], "established")

    def test_threshold_is_adjustable(self) -> None:
        self.write("src/app.py", self.lines(120))
        self.assertEqual(self.stage("--threshold", "100")["stage"], "established")

    def test_blank_lines_do_not_count(self) -> None:
        self.write("src/app.py", "x = 1\n\n\n   \ny = 2\n")
        self.assertEqual(self.stage()["source_lines"], 2)

    def test_dependencies_and_build_output_do_not_count(self) -> None:
        self.write("node_modules/lib/index.js", self.lines(5000))
        self.write(".venv/lib/site.py", self.lines(5000))
        self.write("dist/bundle.js", self.lines(5000))
        self.write("web/app.min.js", self.lines(5000))
        self.assertEqual(self.stage()["stage"], "empty")

    def test_gitignored_files_do_not_count(self) -> None:
        self.write(".gitignore", "generated/\n")
        self.write("generated/big.py", self.lines(5000))
        self.write("src/app.py", self.lines(10))
        self.init_git()
        report = self.stage()
        self.assertEqual(report["stage"], "early")
        self.assertEqual(report["source_lines"], 10)

    def test_untracked_source_counts(self) -> None:
        self.init_git()
        self.write("src/app.py", self.lines(10))
        self.assertEqual(self.stage()["stage"], "early")

    def test_repo_without_commits(self) -> None:
        self.init_git(commit=False)
        report = self.stage()
        self.assertTrue(report["git"])
        self.assertEqual(report["commits"], 0)

    def test_config_dsl_counts_as_source(self) -> None:
        self.write("views/orders.view.lkml", self.lines(30))
        self.write("infra/main.tf", self.lines(30))
        self.assertEqual(self.stage()["source_lines"], 60)

    def test_reports_what_exists(self) -> None:
        self.write("src/app.py", self.lines(10))
        self.write("tests/test_app.py", self.lines(5))
        self.write("CLAUDE.md", "# app\n")
        self.write("pyproject.toml", "[tool.ruff]\nline-length = 100\n")
        has = self.stage()["has"]
        self.assertTrue(has["tests"])
        self.assertTrue(has["claude_md"])
        self.assertTrue(has["lint_config"])
        self.assertFalse(has["ci"])

    def test_nothing_reported_when_missing(self) -> None:
        self.write("src/app.py", self.lines(10))
        self.assertEqual(self.stage()["has"], {"tests": False, "ci": False, "lint_config": False, "claude_md": False})

    def test_js_test_naming_is_recognised(self) -> None:
        self.write("src/app.ts", self.lines(10))
        self.write("src/app.test.ts", self.lines(5))
        self.assertTrue(self.stage()["has"]["tests"])

    def test_missing_path_is_an_error(self) -> None:
        result = subprocess.run([sys.executable, str(STAGE), str(self.repo / "nope")], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("not a directory", result.stderr)


if __name__ == "__main__":
    unittest.main()
