"""Behaviour of the guard.py hook template, driven through its CLI like Claude Code does."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

GUARD = Path(__file__).resolve().parents[1] / "plugins/kit/skills/guardrails-bootstrap/templates/hooks/guard.py"


class GuardHookTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)
        (self.project / ".claude").mkdir()
        lint_fail = f'"{sys.executable}" -c "import sys; sys.exit(1)"'
        lint_ok = f'"{sys.executable}" -c "pass"'
        (self.project / ".claude/guardrails.json").write_text(json.dumps({
            "protected": ["data/raw/**", ".env"],
            "lint": {"*.bad": lint_fail, "*.py": lint_ok},
        }), encoding="utf-8")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def run_hook(self, mode: str, file_path: str) -> subprocess.CompletedProcess:
        event = {"cwd": str(self.project), "tool_name": "Edit", "tool_input": {"file_path": str(self.project / file_path)}}
        return subprocess.run([sys.executable, str(GUARD), mode], input=json.dumps(event), capture_output=True, text=True)

    def test_pre_blocks_protected_path(self) -> None:
        result = self.run_hook("pre", "data/raw/file.csv")
        self.assertEqual(result.returncode, 2)
        self.assertIn("protected", result.stderr)

    def test_pre_blocks_protected_basename(self) -> None:
        self.assertEqual(self.run_hook("pre", ".env").returncode, 2)

    def test_pre_allows_other_paths(self) -> None:
        self.assertEqual(self.run_hook("pre", "src/app.py").returncode, 0)

    def test_post_reports_lint_failure(self) -> None:
        result = self.run_hook("post", "src/x.bad")
        self.assertEqual(result.returncode, 2)
        self.assertIn("Lint failed", result.stderr)

    def test_post_passes_clean_lint(self) -> None:
        self.assertEqual(self.run_hook("post", "src/x.py").returncode, 0)

    def test_file_name_cannot_inject_a_command(self) -> None:
        marker = self.project / "pwned.txt"
        (self.project / ".claude/guardrails.json").write_text(json.dumps({"lint": {"*.py": f'"{sys.executable}" -c "pass" {{file}}'}}), encoding="utf-8")
        self.run_hook("post", f"src/a.py & echo x > {marker.name} & .py")
        self.assertFalse(marker.exists())

    def test_missing_lint_tool_is_reported(self) -> None:
        (self.project / ".claude/guardrails.json").write_text(json.dumps({"lint": {"*.py": "no-such-linter-xyz {file}"}}), encoding="utf-8")
        result = self.run_hook("post", "src/a.py")
        self.assertEqual(result.returncode, 2)
        self.assertIn("not found", result.stderr)

    def test_no_config_is_a_no_op(self) -> None:
        (self.project / ".claude/guardrails.json").unlink()
        self.assertEqual(self.run_hook("pre", "data/raw/file.csv").returncode, 0)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


class ReviewGateTest(unittest.TestCase):
    """`guard.py stop` blocks ending a turn while the branch has commits with no review record."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name) / "repo"
        self.project.mkdir()
        git(self.project, "init", "-q", "-b", "main")
        git(self.project, "config", "user.email", "t@example.com")
        git(self.project, "config", "user.name", "t")
        git(self.project, "config", "commit.gpgsign", "false")
        (self.project / ".claude").mkdir()
        self.write_config({"review_gate": {"base": "main"}})
        git(self.project, "add", ".claude/guardrails.json")
        self.commit("a.txt", "base")
        git(self.project, "checkout", "-q", "-b", "feature")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write_config(self, config: dict) -> None:
        (self.project / ".claude/guardrails.json").write_text(json.dumps(config), encoding="utf-8")

    def commit(self, name: str, text: str) -> str:
        (self.project / name).write_text(text, encoding="utf-8")
        git(self.project, "add", name)
        git(self.project, "commit", "-q", "-m", text)
        return git(self.project, "rev-parse", "HEAD")

    def record(self, sha: str, cwd: Path | None = None) -> None:
        common = Path(git(cwd or self.project, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        (common / "kit-reviews").mkdir(exist_ok=True)
        (common / "kit-reviews" / f"{sha}.md").write_text("reviewer: kit:adversarial-reviewer\nverdict: approve\n", encoding="utf-8")

    def stop(self, cwd: Path | None = None, active: bool = False) -> subprocess.CompletedProcess:
        event = {"cwd": str(cwd or self.project), "hook_event_name": "Stop", "stop_hook_active": active}
        return subprocess.run([sys.executable, str(GUARD), "stop"], input=json.dumps(event), capture_output=True, text=True)

    def test_blocks_unreviewed_commit(self) -> None:
        sha = self.commit("b.txt", "feature work")
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn(sha, result.stderr)
        self.assertIn("kit:adversarial-reviewer", result.stderr)

    def test_allows_reviewed_head(self) -> None:
        self.record(self.commit("b.txt", "feature work"))
        self.assertEqual(self.stop().returncode, 0)

    def test_new_commit_after_review_blocks_again(self) -> None:
        self.record(self.commit("b.txt", "feature work"))
        self.commit("c.txt", "more work")
        self.assertEqual(self.stop().returncode, 2)

    def test_empty_record_does_not_count(self) -> None:
        sha = self.commit("b.txt", "feature work")
        self.record(sha)
        common = Path(git(self.project, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        (common / "kit-reviews" / f"{sha}.md").write_text("", encoding="utf-8")
        self.assertEqual(self.stop().returncode, 2)

    def test_no_commits_ahead_of_base_is_a_no_op(self) -> None:
        self.assertEqual(self.stop().returncode, 0)

    def test_second_stop_in_a_row_is_let_through(self) -> None:
        self.commit("b.txt", "feature work")
        self.assertEqual(self.stop(active=True).returncode, 0)

    def test_without_review_gate_config_is_a_no_op(self) -> None:
        self.write_config({"protected": [".env"]})
        self.commit("b.txt", "feature work")
        self.assertEqual(self.stop().returncode, 0)

    def test_missing_base_ref_is_reported(self) -> None:
        self.write_config({"review_gate": {"base": "no-such-branch"}})
        self.commit("b.txt", "feature work")
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn("no-such-branch", result.stderr)

    def test_empty_review_gate_defaults_to_main(self) -> None:
        self.write_config({"review_gate": {}})
        self.commit("b.txt", "feature work")
        self.assertEqual(self.stop().returncode, 2)

    def test_malformed_review_gate_is_reported_not_crashed(self) -> None:
        self.commit("b.txt", "feature work")
        for gate in (True, "main", ["main"], {"base": ""}, {"base": None}):
            with self.subTest(gate=gate):
                self.write_config({"review_gate": gate})
                result = self.stop()
                self.assertEqual(result.returncode, 2)
                self.assertIn("review_gate", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_invalid_config_json_is_reported_not_crashed(self) -> None:
        (self.project / ".claude/guardrails.json").write_text("{not json", encoding="utf-8")
        result = self.stop()
        self.assertEqual(result.returncode, 2)
        self.assertIn("guardrails.json", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_non_utf8_record_counts_as_written(self) -> None:
        sha = self.commit("b.txt", "feature work")
        self.record(sha)
        common = Path(git(self.project, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        target = common / "kit-reviews" / f"{sha}.md"
        for data in ("révisé".encode("latin-1"), "reviewed".encode("utf-16")):
            with self.subTest(data=data):
                target.write_bytes(data)
                result = self.stop()
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_bom_or_nul_only_record_does_not_count(self) -> None:
        sha = self.commit("b.txt", "feature work")
        self.record(sha)
        common = Path(git(self.project, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        for data in (b"\xef\xbb\xbf", b"\x00\x00", b"\xff\xfe", b"\xff\xfe\n\x00"):
            with self.subTest(data=data):
                (common / "kit-reviews" / f"{sha}.md").write_bytes(data)
                self.assertEqual(self.stop().returncode, 2)

    def test_gate_holds_from_a_subdirectory(self) -> None:
        self.commit("b.txt", "feature work")
        sub = self.project / "src"
        sub.mkdir()
        self.assertEqual(self.stop(cwd=sub).returncode, 2)

    def test_outside_a_git_repo_is_a_no_op(self) -> None:
        plain = Path(self._tmp.name) / "plain"
        (plain / ".claude").mkdir(parents=True)
        (plain / ".claude/guardrails.json").write_text(json.dumps({"review_gate": {"base": "main"}}), encoding="utf-8")
        self.assertEqual(self.stop(cwd=plain).returncode, 0)

    def test_record_is_shared_with_worktrees(self) -> None:
        sha = self.commit("b.txt", "feature work")
        tree = Path(self._tmp.name) / "tree"
        git(self.project, "worktree", "add", "-q", "--detach", str(tree), sha)
        self.assertEqual(self.stop(cwd=tree).returncode, 2)
        self.record(sha, cwd=tree)
        self.assertEqual(self.stop(cwd=self.project).returncode, 0)
        self.assertEqual(self.stop(cwd=tree).returncode, 0)


if __name__ == "__main__":
    unittest.main()
