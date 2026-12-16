"""scripts/check_commit_trailers.py on throwaway repos: no commit in base..HEAD carries a Claude attribution line."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_commit_trailers as cct  # noqa: E402
from git_env import run_git  # noqa: E402


class Repo:
    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.git("config", "commit.gpgsign", "false")
        self.n = 0
        self.commit("init")

    def git(self, *args: str) -> str:
        done = run_git("-C", str(self.path), *args, capture_output=True)
        if done.returncode != 0:
            raise RuntimeError(done.stderr.decode())
        return done.stdout.decode().strip()

    def commit(self, message: str, name: str = "f.txt") -> str:
        self.n += 1
        (self.path / name).write_text(f"{self.n}\n", encoding="utf-8", newline="")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def check(self, base: str | None, **env: str) -> tuple[bool, str]:
        environ = dict(env)
        if base is not None:
            environ["KIT_GUARD_BASE"] = base
        return cct.check(self.path, environ)


class TrailersTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repo()
        self.addCleanup(self.repo._tmp.cleanup)
        self.base = self.repo.git("rev-parse", "HEAD")

    def assert_fails(self, line: str) -> str:
        sha = self.repo.commit(f"feat: add thing\n\nBody text.\n\n{line}")
        ok, message = self.repo.check(self.base)
        self.assertFalse(ok, message)
        self.assertIn(sha[:7], message)
        self.assertIn("feat: add thing", message)
        self.assertIn(line.strip(), message)
        self.assertIn("reword the commit", message)
        return message

    def test_clean_range_passes(self) -> None:
        self.repo.commit("feat: a")
        self.repo.commit("fix: b\n\nplain body")
        ok, message = self.repo.check(self.base)
        self.assertTrue(ok, message)

    def test_claude_co_author_fails(self) -> None:
        self.assert_fails("Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>")

    def test_anthropic_co_author_fails_any_case_and_indent(self) -> None:
        self.assert_fails("  co-authored-by: Bot <noreply@ANTHROPIC.com>")

    def test_claude_session_fails(self) -> None:
        self.assert_fails("Claude-Session: https://claude.ai/code/session_01")

    def test_generated_with_claude_code_fails(self) -> None:
        self.assert_fails("🤖 Generated with [Claude Code](https://claude.com/claude-code)")

    def test_human_co_author_passes(self) -> None:
        self.repo.commit("feat: pair\n\nCo-Authored-By: Jane Doe <jane@example.com>")
        ok, message = self.repo.check(self.base)
        self.assertTrue(ok, message)

    def test_human_named_claude_and_quoted_phrase_pass(self) -> None:
        self.repo.commit("feat: pair\n\nCo-Authored-By: Claude Dupont <claude.dupont@example.fr>\nCo-Authored-By: Jane <jane@claudeworks.io>")
        self.repo.commit("fix(trailers): also match `Generated with [Claude Code]` lines")
        ok, message = self.repo.check(self.base)
        self.assertTrue(ok, message)

    def test_bare_claude_and_model_names_fail(self) -> None:
        for line in ("Co-Authored-By: Claude <x@example.com>", "Co-Authored-By: Claude Sonnet 5.5 <a@b.c>", "Co-Authored-By:Claude Code"):
            with self.subTest(line=line):
                self.assertTrue(cct.offending_lines(line), line)

    def test_offending_commit_older_than_head_fails(self) -> None:
        sha = self.repo.commit("feat: old\n\nClaude-Session: x")
        self.repo.commit("feat: newer")
        ok, message = self.repo.check(self.base)
        self.assertFalse(ok)
        self.assertIn(sha[:7], message)
        self.assertNotIn("feat: newer", message)

    def test_merge_commit_is_checked(self) -> None:
        self.repo.git("checkout", "-q", "-b", "side")
        self.repo.commit("feat: side", "side.txt")
        self.repo.git("checkout", "-q", "main")
        self.repo.commit("feat: main")
        self.repo.git("merge", "-q", "--no-ff", "side", "-m", "Merge side\n\nClaude-Session: y")
        ok, message = self.repo.check(self.base)
        self.assertFalse(ok)
        self.assertIn("Merge side", message)

    def test_trailer_before_the_base_is_ignored(self) -> None:
        self.repo.commit("feat: old\n\nClaude-Session: x")
        base = self.repo.git("rev-parse", "HEAD")
        self.repo.commit("feat: new")
        ok, message = self.repo.check(base)
        self.assertTrue(ok, message)

    def test_no_base_on_push_fails_and_otherwise_passes(self) -> None:
        self.repo.commit("feat: a\n\nClaude-Session: x")
        head = self.repo.git("rev-parse", "HEAD")
        # HEAD is the pushed main: KIT_GUARD_BASE equals HEAD, so there is nothing to compare
        ok, message = self.repo.check(head, GITHUB_EVENT_NAME="push")
        self.assertFalse(ok)
        self.assertIn("push event", message)
        ok, message = self.repo.check(head)
        self.assertTrue(ok, message)
        self.assertIn("nothing to compare", message)


if __name__ == "__main__":
    unittest.main()
