"""Behaviour of kit:kickoff's stage.py, driven through its CLI on throwaway repos."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from git_env import run_git, scrub_process_environment  # noqa: E402

scrub_process_environment()  # the hook and the script under test run git themselves

STAGE = Path(__file__).resolve().parents[1] / "plugins/kit/skills/kickoff/stage.py"


def git(cwd: Path, *args: str) -> None:
    run_git(*args, cwd=cwd, capture_output=True, text=True, check=True)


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

    def test_an_agents_md_alone_is_not_a_claude_md(self) -> None:
        """agents-md-overwrite: kickoff step 1 is skipped when claude_md is true, so a project with only an AGENTS.md
        (read by Grok Build, not by Claude Code) must still get its CLAUDE.md written."""
        self.write("src/app.py", self.lines(10))
        self.write("AGENTS.md", "# app\n")
        self.assertFalse(self.stage()["has"]["claude_md"])
        self.write("CLAUDE.md", "# app\n")
        self.assertTrue(self.stage()["has"]["claude_md"])

    def test_js_test_naming_is_recognised(self) -> None:
        self.write("src/app.ts", self.lines(10))
        self.write("src/app.test.ts", self.lines(5))
        self.assertTrue(self.stage()["has"]["tests"])

    def test_web_pipeline_and_build_files_count(self) -> None:
        self.write("site/index.html", self.lines(10))
        self.write("site/app.css", self.lines(10))
        self.write("pipelines/load.yaml", self.lines(10))
        self.write("build.gradle", self.lines(10))
        self.write("tools/report.pl", self.lines(10))
        self.assertEqual(self.stage()["source_lines"], 50)

    def test_ci_files_and_lockfiles_do_not_count(self) -> None:
        self.write(".github/workflows/ci.yml", self.lines(500))
        self.write("pnpm-lock.yaml", self.lines(5000))
        self.write(".pre-commit-config.yaml", self.lines(50))
        self.assertEqual(self.stage()["stage"], "empty")

    def test_notebook_counts_only_cell_source(self) -> None:
        cells = [{"cell_type": "code", "source": ["import x\n", "\n", "x.run()\n"], "outputs": [{"text": ["a\n"] * 500}]},
                 {"cell_type": "markdown", "source": ["# title\n"]}]
        self.write("analysis.ipynb", json.dumps({"cells": cells}))
        self.assertEqual(self.stage()["source_lines"], 2)

    def test_binary_file_with_source_extension_does_not_count(self) -> None:
        (self.repo / "media").mkdir()
        (self.repo / "media/clip.ts").write_bytes(bytes(range(256)) * 400)
        self.write("a.py", "x = 1\n")
        report = self.stage()
        self.assertEqual(report["source_lines"], 1)
        self.assertEqual(report["source_files"], 1)

    def test_tracked_code_in_generic_folder_names_counts(self) -> None:
        for name in ("build", "env", "target", "out"):
            self.write(f"src/{name}/core.py", self.lines(10))
        self.init_git()
        self.assertEqual(self.stage()["source_lines"], 40)

    def test_dependency_folders_skipped_even_when_tracked(self) -> None:
        self.write("packages/web/node_modules/lib/index.js", self.lines(5000))
        self.write("a.py", "x = 1\n")
        self.init_git()
        self.assertEqual(self.stage()["source_lines"], 1)

    def test_without_git_on_path_it_warns(self) -> None:
        self.write(".gitignore", "gen/\n")
        self.write("gen/big.py", self.lines(50))
        self.write("a.py", "x = 1\n")
        self.init_git()
        env = dict(os.environ, PATH=str(Path(sys.executable).parent))
        result = subprocess.run([sys.executable, str(STAGE), str(self.repo)], capture_output=True, text=True, env=env)
        report = json.loads(result.stdout)
        self.assertEqual(report["listed_by"], "walk")
        self.assertIsNone(report["git"])
        self.assertTrue(report["warnings"])

    def test_clean_run_has_no_warnings(self) -> None:
        self.write("a.py", "x = 1\n")
        self.init_git()
        self.assertEqual(self.stage()["warnings"], [])

    def test_subdirectory_reports_the_repo_root(self) -> None:
        self.write("CLAUDE.md", "# app\n")
        self.write(".github/workflows/ci.yml", "name: ci\n")
        self.write("sub/a.py", "x = 1\n")
        self.write("b.py", "y = 2\n")
        self.init_git()
        result = subprocess.run([sys.executable, str(STAGE), str(self.repo / "sub")], capture_output=True, text=True)
        report = json.loads(result.stdout)
        self.assertTrue(report["has"]["claude_md"])
        self.assertTrue(report["has"]["ci"])
        self.assertEqual(report["source_lines"], 2)

    def test_dotnet_and_capitalised_test_names_are_recognised(self) -> None:
        self.write("src/App.cs", self.lines(10))
        self.write("MyApp.Tests/UnitTest1.cs", self.lines(5))
        self.assertTrue(self.stage()["has"]["tests"])
        (self.repo / "MyApp.Tests/UnitTest1.cs").unlink()
        self.write("src/Foo.Test.ts", self.lines(5))
        self.assertTrue(self.stage()["has"]["tests"])

    @unittest.skipUnless(sys.platform == "win32", "directory junctions are Windows-only")
    def test_junction_back_into_the_repo_is_not_counted_twice(self) -> None:
        self.write("src/a.py", self.lines(40))
        subprocess.run(["cmd", "/c", "mklink", "/J", str(self.repo / "src" / "loop"), str(self.repo)], capture_output=True, check=True)
        try:
            self.assertEqual(self.stage()["source_lines"], 40)
        finally:
            os.rmdir(self.repo / "src" / "loop")

    def test_missing_path_is_an_error(self) -> None:
        result = subprocess.run([sys.executable, str(STAGE), str(self.repo / "nope")], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("not a directory", result.stderr)


if __name__ == "__main__":
    unittest.main()
