"""scripts/check_tags.py and scripts/release_notes.py on throwaway repos."""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_tags as ct  # noqa: E402
import release_notes as rn  # noqa: E402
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

    def git(self, *args: str) -> str:
        done = run_git("-C", str(self.path), *args, capture_output=True)
        if done.returncode != 0:
            raise RuntimeError(done.stderr.decode())
        return done.stdout.decode().strip()

    def commit(self, message: str, version: str | None = None, rel: str = "plugins/kit/skills/a.md") -> str:
        self.n += 1
        (self.path / rel).parent.mkdir(parents=True, exist_ok=True)
        (self.path / rel).write_text(f"{self.n}\n", encoding="utf-8", newline="")
        if version is not None:
            (self.path / ct.PLUGIN_JSON).parent.mkdir(parents=True, exist_ok=True)
            (self.path / ct.PLUGIN_JSON).write_text(json.dumps({"name": "kit", "version": version}), encoding="utf-8", newline="")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")


def run_main(module, repo: Repo, *args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = module.main([*args, "--repo", str(repo.path)])
    return code, out.getvalue(), err.getvalue()


class CheckTagsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repo()
        self.a = self.repo.commit("feat: first", "0.1.0")
        self.repo.commit("docs: elsewhere", rel="docs/x.md")
        self.b = self.repo.commit("fix: second", "0.1.1")

    def test_untagged_exits_1_and_plan_is_exact(self) -> None:
        code, out, _ = run_main(ct, self.repo, "--plan")
        self.assertEqual(code, 1)
        self.assertEqual(out, (
            f'git tag -a kit--v0.1.0 {self.a} -m "kit 0.1.0"\n'
            "git push origin refs/tags/kit--v0.1.0\n"
            f'git tag -a kit--v0.1.1 {self.b} -m "kit 0.1.1"\n'
            "git push origin refs/tags/kit--v0.1.1\n"))

    def test_correct_tags_exit_0_and_plan_is_empty(self) -> None:
        self.repo.git("tag", "-a", "kit--v0.1.0", self.a, "-m", "kit 0.1.0")
        self.repo.git("tag", "-a", "kit--v0.1.1", self.b, "-m", "kit 0.1.1")
        code, out, _ = run_main(ct, self.repo)
        self.assertEqual(code, 0)
        self.assertEqual(out, f"kit--v0.1.0 {self.a[:7]} ok\nkit--v0.1.1 {self.b[:7]} ok\n")
        self.assertEqual(run_main(ct, self.repo, "--plan")[1].strip(), "")

    def test_tag_on_wrong_commit_exits_1_and_is_not_replanned(self) -> None:
        self.repo.git("tag", "-a", "kit--v0.1.0", self.a, "-m", "x")
        self.repo.git("tag", "kit--v0.1.1", self.a)  # lightweight, wrong commit
        code, out, _ = run_main(ct, self.repo)
        self.assertEqual(code, 1)
        self.assertIn("kit--v0.1.1", out)
        self.assertTrue(out.splitlines()[1].endswith("wrong"))
        self.assertEqual(run_main(ct, self.repo, "--plan")[1].strip(), "")

    def test_version_set_twice_first_commit_wins(self) -> None:
        self.repo.commit("chore: back", "0.1.0")
        self.repo.commit("chore: again", "0.1.1")
        self.assertEqual(ct.versions(__import__("git_env").git_runner(self.repo.path), "main"), [("0.1.0", self.a), ("0.1.1", self.b)])

    def test_unknown_ref_exits_2(self) -> None:
        code, _, err = run_main(ct, self.repo, "--ref", "nope")
        self.assertEqual(code, 2)
        self.assertIn("cannot run", err)


class ReleaseNotesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repo()
        self.repo.commit("feat: first", "0.1.0")
        self.repo.commit("docs: elsewhere", rel="docs/x.md")
        self.repo.commit("feat: add b", rel="plugins/kit/b.md")
        self.repo.commit("fix: second\n\nClaude-Session: https://example.test/x", "0.1.1")

    def test_notes_cover_the_range_subjects_only(self) -> None:
        code, out, _ = run_main(rn, self.repo, "0.1.1")
        sha = lambda s: self.repo.git("log", "--format=%h", "--grep", s, "-1")  # noqa: E731
        self.assertEqual(code, 0)
        self.assertEqual(out, (
            "## kit 0.1.1\n\n"
            f"- fix: second ({sha('fix: second')})\n"
            f"- feat: add b ({sha('feat: add b')})\n\n"
            "Pin this version: `claude plugin marketplace add lou1sxluv2302/trust-the-exit-code#kit--v0.1.1`\n"))
        self.assertNotIn("Claude", out)
        self.assertNotIn("elsewhere", out)

    def test_first_version_lists_everything_up_to_it(self) -> None:
        self.assertIn("- feat: first (", run_main(rn, self.repo, "0.1.0")[1])

    def test_deterministic_and_unknown_version_exits_1(self) -> None:
        self.assertEqual(run_main(rn, self.repo, "0.1.1"), run_main(rn, self.repo, "0.1.1"))
        self.assertEqual(run_main(rn, self.repo, "9.9.9")[0], 1)


if __name__ == "__main__":
    unittest.main()
