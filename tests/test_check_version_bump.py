"""scripts/check_version_bump.py on throwaway repos: a change under plugins/kit needs a higher plugin.json version."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_version_bump as cvb  # noqa: E402
from git_env import run_git  # noqa: E402


class Repo:
    def __init__(self, version: str | None = "0.3.9") -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "t")
        self.git("config", "commit.gpgsign", "false")
        self.write("README.md", "x\n")
        if version is not None:
            self.set_version(version)
        self.commit("init")

    def git(self, *args: str) -> str:
        done = run_git("-C", str(self.path), *args, capture_output=True)
        if done.returncode != 0:
            raise RuntimeError(done.stderr.decode())
        return done.stdout.decode().strip()

    def write(self, rel: str, text: str) -> None:
        path = self.path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")

    def set_version(self, version) -> None:
        self.write(cvb.PLUGIN_JSON, json.dumps({"name": "kit", "version": version}))

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def check(self, base: str | None, **env: str) -> tuple[bool, str]:
        environ = {k: v for k, v in env.items()}
        if base is not None:
            environ["KIT_GUARD_BASE"] = base
        return cvb.check(self.path, environ)


class VersionBumpTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repo()
        self.base = self.repo.git("rev-parse", "HEAD")

    def test_change_without_bump_fails_naming_paths_and_fix(self) -> None:
        self.repo.write("plugins/kit/skills/a/SKILL.md", "a\n")
        self.repo.commit("change")
        ok, message = self.repo.check(self.base)
        self.assertFalse(ok)
        self.assertIn("plugins/kit/skills/a/SKILL.md", message)
        self.assertIn("bump `version` in plugins/kit/.claude-plugin/plugin.json", message)

    def test_change_with_bump_passes(self) -> None:
        self.repo.write("plugins/kit/skills/a/SKILL.md", "a\n")
        self.repo.set_version("0.3.10")
        self.repo.commit("change")
        self.assertTrue(self.repo.check(self.base)[0])

    def test_change_only_outside_plugin_passes(self) -> None:
        self.repo.write("scripts/x.py", "x\n")
        self.repo.commit("change")
        ok, message = self.repo.check(self.base)
        self.assertTrue(ok, message)

    def test_version_decreased_fails(self) -> None:
        self.repo.set_version("0.3.8")
        self.repo.commit("down")
        self.assertFalse(self.repo.check(self.base)[0])

    def test_head_behind_the_base_has_nothing_to_compare(self) -> None:
        self.repo.write("plugins/kit/skills/a/SKILL.md", "a\n")
        ahead = self.repo.commit("change on the base's side, no bump")
        self.repo.git("checkout", "-q", "--detach", self.base)
        ok, message = self.repo.check(ahead)
        self.assertTrue(ok, message)
        self.assertIn(f"HEAD is behind {ahead[:7]}", message)

    def test_a_diverged_base_is_compared_from_the_fork_point(self) -> None:
        self.repo.git("checkout", "-q", "-b", "other")
        self.repo.write("plugins/kit/skills/other/SKILL.md", "o\n")
        other = self.repo.commit("other side changes the kit without a bump")
        self.repo.git("checkout", "-q", "main")
        self.repo.write("scripts/x.py", "x\n")
        self.repo.commit("our side: outside the kit")
        ok, message = self.repo.check(other)
        self.assertTrue(ok, message)  # the other side's kit change is not ours
        self.assertIn(f"fork point {self.base[:7]}", message)

    def test_a_diverged_base_still_fails_for_our_own_unbumped_change(self) -> None:
        self.repo.git("checkout", "-q", "-b", "other")
        self.repo.write("plugins/kit/skills/other/SKILL.md", "o\n")
        self.repo.set_version("0.3.10")
        other = self.repo.commit("other side bumps")
        self.repo.git("checkout", "-q", "main")
        self.repo.write("plugins/kit/skills/mine/SKILL.md", "m\n")
        self.repo.commit("ours, no bump")
        ok, message = self.repo.check(other)
        self.assertFalse(ok)
        self.assertIn("plugins/kit/skills/mine/SKILL.md", message)
        self.assertNotIn("other/SKILL.md", message)

    def test_numeric_not_textual_compare(self) -> None:
        self.repo.set_version("0.3.10")
        self.repo.commit("up")
        self.assertTrue(self.repo.check(self.base)[0])  # "0.3.10" < "0.3.9" as text

    def test_bump_in_a_separate_commit_of_the_range_passes(self) -> None:
        self.repo.write("plugins/kit/skills/a/SKILL.md", "a\n")
        self.repo.commit("change")
        self.repo.set_version("0.4.0")
        self.repo.commit("bump")
        self.assertTrue(self.repo.check(self.base)[0])

    def test_change_then_revert_passes(self) -> None:
        self.repo.write("plugins/kit/skills/a/SKILL.md", "a\n")
        self.repo.commit("change")
        self.repo.git("revert", "--no-edit", "HEAD")
        ok, message = self.repo.check(self.base)
        self.assertTrue(ok, message)

    def test_malformed_version_fails(self) -> None:
        for bad in ("0.3", "v0.4.0", "0.4.0-rc1", 5, None):
            with self.subTest(bad=bad):
                self.repo.write("plugins/kit/skills/a/SKILL.md", f"{bad}\n")
                self.repo.set_version(bad)
                self.repo.commit(f"bad {bad}")
                ok, message = self.repo.check(self.base)
                self.assertFalse(ok)
                self.assertIn("MAJOR.MINOR.PATCH", message)

    def test_unparsable_plugin_json_fails(self) -> None:
        self.repo.write(cvb.PLUGIN_JSON, "{not json")
        self.repo.commit("broken")
        ok, message = self.repo.check(self.base)
        self.assertFalse(ok)
        self.assertIn("cannot read", message)

    def test_base_without_plugin_json_fails(self) -> None:
        other = Repo(version=None)
        base = other.git("rev-parse", "HEAD")
        other.write("plugins/kit/skills/a/SKILL.md", "a\n")
        other.set_version("0.1.0")
        other.commit("add")
        ok, message = other.check(base)
        self.assertFalse(ok)
        self.assertIn("cannot read", message)

    def test_no_base_on_a_ci_push_fails_closed_and_locally_passes(self) -> None:
        head = self.repo.git("rev-parse", "HEAD")
        self.repo.git("update-ref", "refs/remotes/origin/main", head)  # HEAD is the pushed main: nothing to compare
        ok, message = self.repo.check(None, GITHUB_EVENT_NAME="push")
        self.assertFalse(ok)
        self.assertIn("push event with no base", message)
        ok, message = self.repo.check(None)
        self.assertTrue(ok, message)
        self.assertIn("nothing to compare", message)

    def test_a_base_that_cannot_be_chosen_fails(self) -> None:
        lone = Repo()
        lone.git("branch", "-m", "trunk")  # no main, no origin/main
        ok, message = lone.check(None)
        self.assertFalse(ok)
        self.assertIn("no base to compare with", message)

    def test_a_git_diff_error_fails(self) -> None:
        # a base that resolves but whose tree vanished: diff exits 128, which is neither 0 nor 1
        self.repo.write("plugins/kit/skills/a/SKILL.md", "a\n")
        self.repo.commit("change")
        tree = self.repo.git("rev-parse", "HEAD^{tree}")
        blob = self.repo.git("rev-parse", "HEAD:plugins/kit/skills/a/SKILL.md")
        obj = self.repo.path / ".git" / "objects" / blob[:2] / blob[2:]
        obj.chmod(0o666)
        obj.unlink()
        self.assertTrue(tree)
        ok, message = self.repo.check(self.base)
        self.assertFalse(ok)
        self.assertIn("failed", message)


if __name__ == "__main__":
    unittest.main()
