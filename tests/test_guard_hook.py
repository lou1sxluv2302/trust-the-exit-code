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


if __name__ == "__main__":
    unittest.main()
