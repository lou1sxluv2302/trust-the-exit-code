"""scripts/fuzz_if_reader_changed.py `decide` on throwaway repos: run when the reader changed or there is no base."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fuzz_if_reader_changed as fz  # noqa: E402
from git_env import run_git  # noqa: E402


class DecideTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        for args in (("init", "-q", "-b", "main"), ("config", "user.email", "t@example.com"), ("config", "user.name", "t"),
                     ("config", "commit.gpgsign", "false")):
            self.git(*args)
        self.commit("init", {"README.md": "x\n", "scripts/check_kit.py": "a\n", "scripts/gen_frontmatter_fixture.py": "a\n"})
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args: str) -> str:
        done = run_git("-C", str(self.path), *args, capture_output=True)
        if done.returncode != 0:
            raise RuntimeError(done.stderr.decode())
        return done.stdout.decode().strip()

    def commit(self, message: str, files: dict) -> None:
        for rel, text in files.items():
            path = self.path / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def decide(self, base: str | None, **env: str) -> tuple[bool, str]:
        environ = dict(env)
        if base is not None:
            environ["KIT_GUARD_BASE"] = base
        return fz.decide(self.path, environ)

    def test_reader_changed_runs(self) -> None:
        self.commit("c", {"scripts/check_kit.py": "b\n"})
        go, why = self.decide(self.base)
        self.assertTrue(go, why)
        self.assertIn("reader changed", why)

    def test_generator_changed_runs(self) -> None:
        self.commit("c", {"scripts/gen_frontmatter_fixture.py": "b\n"})
        self.assertTrue(self.decide(self.base)[0])

    def test_unrelated_change_skips_and_says_why(self) -> None:
        self.commit("c", {"README.md": "y\n", "scripts/other.py": "z\n"})
        go, why = self.decide(self.base)
        self.assertFalse(go)
        self.assertIn("skipping", why)
        self.assertIn("unchanged", why)

    def test_no_base_runs(self) -> None:
        self.commit("c", {"README.md": "y\n"})
        head = self.git("rev-parse", "HEAD")
        go, why = self.decide(head)  # KIT_GUARD_BASE is HEAD: nothing to compare
        self.assertTrue(go, why)
        self.assertIn("no base", why)

    def test_unusable_repo_runs(self) -> None:
        go, why = fz.decide(self.path / "missing", {})
        self.assertTrue(go, why)

    def test_head_seed_is_deterministic_and_differs_per_commit(self) -> None:
        self.assertEqual(0xABCDEF1, fz.head_seed("abcdef1" + "0" * 33))
        self.assertNotEqual(fz.head_seed("1" * 40), fz.head_seed("2" * 40))


if __name__ == "__main__":
    unittest.main()
