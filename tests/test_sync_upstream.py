"""Source selection in scripts/sync_upstream.py: only sources with skills to copy are vendored."""
import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from git_env import run_git  # noqa: E402

spec = importlib.util.spec_from_file_location("sync_upstream", ROOT / "scripts" / "sync_upstream.py")
sync_upstream = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync_upstream)


class VendoredSourcesTest(unittest.TestCase):
    def test_only_sources_with_a_non_empty_skills_map(self):
        sources = json.loads((ROOT / "upstream.json").read_text(encoding="utf-8"))["sources"]
        expected = {repo for repo, cfg in sources.items() if cfg.get("skills")}
        self.assertEqual(set(sync_upstream.vendored_sources()), expected)

    def test_adapted_only_source_is_skipped(self):
        # cursor/plugins has "skills": {} and an "adapted" map: nothing to download or diff.
        self.assertNotIn("cursor/plugins", sync_upstream.vendored_sources())

    def test_every_vendored_skill_exists_in_the_kit(self):
        for repo, cfg in sync_upstream.vendored_sources().items():
            for name in cfg["skills"]:
                self.assertTrue((sync_upstream.SKILLS / name / "SKILL.md").is_file(), f"{repo}: {name}")


class _Out(io.StringIO):
    def reconfigure(self, **kwargs):  # main() asks stdout for UTF-8
        pass


class ExitCodeTest(unittest.TestCase):
    """`diff --exit-code` on a fake upstream tree and kit skills folder (no network, no git)."""

    def run_diff(self, kit_text: str | None, fetch_error: bool | BaseException = False, exit_code: bool = True) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            upstream, skills = Path(tmp, "upstream"), Path(tmp, "skills")
            (upstream / "skills" / "a").mkdir(parents=True)
            (upstream / "skills" / "a" / "SKILL.md").write_text("same\n", encoding="utf-8")
            if kit_text is not None:
                (skills / "a").mkdir(parents=True)
                (skills / "a" / "SKILL.md").write_text(kit_text, encoding="utf-8")
            cfg = {"o/r": {"sha": "0" * 40, "skills": {"a": "skills/a"}}}
            error = fetch_error if isinstance(fetch_error, BaseException) else subprocess.CalledProcessError(1, "gh", stderr=b"boom")
            argv = ["sync_upstream.py", "diff"] + (["--exit-code"] if exit_code else [])
            out, err = _Out(), _Out()
            with mock.patch.object(sync_upstream, "vendored_sources", return_value=cfg), \
                    mock.patch.object(sync_upstream, "SKILLS", skills), \
                    mock.patch.object(sync_upstream, "fetch", side_effect=error if fetch_error else None, return_value=upstream), \
                    mock.patch("sys.argv", argv), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = sync_upstream.main()
                except subprocess.CalledProcessError:
                    code = -1
            return code, out.getvalue() + err.getvalue()

    def test_exit_0_when_nothing_differs(self):
        code, out = self.run_diff("same\n")
        self.assertEqual(code, 0)
        self.assertIn("0 file(s) differ", out)

    def test_exit_1_when_a_file_differs(self):
        code, out = self.run_diff("edited\n")
        self.assertEqual(code, 1)
        self.assertIn("differs: a/SKILL.md", out)

    def test_exit_1_when_a_file_is_missing_from_the_kit(self):
        self.assertEqual(self.run_diff(None)[0], 1)

    def test_without_the_flag_a_difference_still_exits_0(self):
        self.assertEqual(self.run_diff("edited\n", exit_code=False)[0], 0)

    def test_fetch_failure_is_exit_2_with_the_flag_and_raises_without(self):
        code, out = self.run_diff("same\n", fetch_error=True)
        self.assertEqual(code, 2)
        self.assertIn("boom", out)
        self.assertEqual(self.run_diff("same\n", fetch_error=True, exit_code=False)[0], -1)

    def test_every_fetch_failure_is_exit_2_with_one_stderr_line(self):
        for error in (subprocess.CalledProcessError(1, "gh", stderr=b"boom\nmore"), FileNotFoundError("gh"),
                      tarfile.ReadError("not a gzip file"), OSError("disk"), ValueError("odd")):
            for mode in ("diff", "moved"):
                with self.subTest(error=type(error).__name__, mode=mode):
                    code, out = run_mode(mode, fetch_error=error)
                    self.assertEqual(code, 2)
                    self.assertEqual(len([line for line in out.splitlines() if line]), 1, out)
                    self.assertIn(type(error).__name__, out)


def run_mode(mode, *, trees=None, fetch_error=None, head="b" * 40, exit_code=True, kit_files=None) -> tuple[int, str]:
    """main() on `moved`/`diff`; `trees` maps sha -> {relative path: text} for the one skill `a` at skills/a."""
    pinned = "a" * 40
    with tempfile.TemporaryDirectory() as tmp:
        roots = {}
        for sha, files in (trees or {}).items():
            for rel, text in files.items():
                path = Path(tmp, sha[:4], "skills", "a", rel)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            roots[sha] = Path(tmp, sha[:4])
        cfg = {"o/r": {"sha": pinned, "skills": {"a": "skills/a"}}}

        def fetch(repo, ref):
            if fetch_error:
                raise fetch_error
            return roots[ref]

        out, err = _Out(), _Out()
        with mock.patch.object(sync_upstream, "vendored_sources", return_value=cfg), \
                mock.patch.object(sync_upstream, "SKILLS", Path(tmp, "kit")), \
                mock.patch.object(sync_upstream, "fetch", side_effect=fetch), \
                mock.patch.object(sync_upstream, "resolve_head", return_value=head), \
                mock.patch("sys.argv", ["sync_upstream.py", mode] + (["--exit-code"] if exit_code else [])), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sync_upstream.main()
        return code, out.getvalue() + err.getvalue()


class MovedTest(unittest.TestCase):
    """`moved`: pinned sha against head, upstream against upstream, on fake trees."""
    A, B = "a" * 40, "b" * 40

    def test_exit_0_when_head_equals_pinned_without_fetching(self):
        self.assertEqual(run_mode("moved", head=self.A)[0], 0)  # roots empty: a fetch would KeyError

    def test_exit_0_when_the_trees_are_identical(self):
        files = {"SKILL.md": "x\n"}
        self.assertEqual(run_mode("moved", trees={self.A: files, self.B: files})[0], 0)

    def test_exit_1_when_a_file_changed_and_it_names_source_shas_and_command(self):
        code, out = run_mode("moved", trees={self.A: {"SKILL.md": "x\n"}, self.B: {"SKILL.md": "y\n"}})
        self.assertEqual(code, 1)
        for text in ("source: o/r", f"pinned: {self.A}", f"head: {self.B}", "changed: a/SKILL.md",
                     f"sync_upstream.py diff --source o/r --ref {self.B} --show"):
            self.assertIn(text, out)

    def test_exit_1_when_a_file_is_added_upstream(self):
        code, out = run_mode("moved", trees={self.A: {"SKILL.md": "x\n"}, self.B: {"SKILL.md": "x\n", "new.md": "n\n"}})
        self.assertEqual((code, "only-head: a/new.md" in out), (1, True))

    def test_exit_1_when_a_file_is_removed_upstream(self):
        code, out = run_mode("moved", trees={self.A: {"SKILL.md": "x\n", "old.md": "o\n"}, self.B: {"SKILL.md": "x\n"}})
        self.assertEqual((code, "only-pinned: a/old.md" in out), (1, True))

    def test_a_local_addition_in_the_kit_never_matters(self):
        # The kit folder is not read at all: only the two upstream trees are compared.
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp, "a")
            kit.mkdir()
            (kit / "SKILL.md").write_text("x\n<!-- kit: local addition -->\nmine\n", encoding="utf-8")
            files = {"SKILL.md": "x\n"}
            with mock.patch.object(sync_upstream, "kit_files", side_effect=AssertionError("kit read")):
                self.assertEqual(run_mode("moved", trees={self.A: files, self.B: files})[0], 0)

    def test_without_the_flag_it_exits_0_even_when_moved(self):
        self.assertEqual(run_mode("moved", trees={self.A: {"s": "x"}, self.B: {"s": "y"}}, exit_code=False)[0], 0)


class UntrackedFilesTest(unittest.TestCase):
    def test_untracked_files_are_not_kit_side_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_git("init", "-q", cwd=tmp, check=True)
            skill = Path(tmp, "a")
            (skill / "__pycache__").mkdir(parents=True)
            (skill / "SKILL.md").write_text("same\n", encoding="utf-8")
            (skill / "__pycache__" / "x.pyc").write_bytes(b"\0")
            run_git("add", "a/SKILL.md", cwd=tmp, check=True)
            self.assertEqual(sorted(sync_upstream.kit_files(skill)), ["SKILL.md"])

    def test_outside_a_git_repository_every_file_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "SKILL.md").write_text("x", encoding="utf-8")
            self.assertEqual(sorted(sync_upstream.kit_files(Path(tmp))), ["SKILL.md"])


if __name__ == "__main__":
    unittest.main()
