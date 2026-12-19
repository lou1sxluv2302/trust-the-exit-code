"""Source selection in scripts/sync_upstream.py: only sources with skills to copy are vendored."""
import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time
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
                mock.patch.object(sync_upstream, "resolve_sha", side_effect=lambda repo, ref: head if ref == "HEAD" else ref), \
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


class KitSideFilesTest(unittest.TestCase):
    def repo(self, tmp):
        run_git("init", "-q", cwd=tmp, check=True)
        Path(tmp, ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
        skill = Path(tmp, "a")
        (skill / "__pycache__").mkdir(parents=True)
        (skill / "SKILL.md").write_text("same\n", encoding="utf-8")
        (skill / "__pycache__" / "x.pyc").write_bytes(b"\0")
        return skill

    def test_ignored_files_are_not_kit_side_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = self.repo(tmp)
            run_git("add", "a/SKILL.md", cwd=tmp, check=True)
            self.assertEqual(sorted(sync_upstream.kit_files(skill)), ["SKILL.md"])

    def test_untracked_but_not_ignored_files_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = self.repo(tmp)  # nothing added: SKILL.md is untracked
            (skill / "new.md").write_text("n\n", encoding="utf-8")
            self.assertEqual(sorted(sync_upstream.kit_files(skill)), ["SKILL.md", "new.md"])

    def test_a_freshly_vendored_identical_file_is_no_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = self.repo(tmp)
            (skill / "new.md").write_text("n\n", encoding="utf-8")
            theirs = Path(tmp, "up")
            (theirs / "skills" / "a").mkdir(parents=True)
            for name in ("SKILL.md", "new.md"):
                (theirs / "skills" / "a" / name).write_bytes((skill / name).read_bytes())
            out = _Out()
            cfg = {"sha": "a" * 40, "skills": {"a": "skills/a"}}
            with mock.patch.object(sync_upstream, "SKILLS", Path(tmp)), \
                    mock.patch.object(sync_upstream, "fetch", return_value=theirs), \
                    contextlib.redirect_stdout(out):
                self.assertEqual(sync_upstream.diff("o/r", cfg, "a" * 40, False), 0)

    def test_outside_a_git_repository_every_file_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "SKILL.md").write_text("x", encoding="utf-8")
            self.assertEqual(sorted(sync_upstream.kit_files(Path(tmp))), ["SKILL.md"])


def tarball(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for rel, text in files.items():
            raw = text.encode("utf-8")
            info = tarfile.TarInfo(f"o-r-abc/{rel}")
            info.size = len(raw)
            tar.addfile(info, io.BytesIO(raw))
    return buf.getvalue()


def gh_stub(sha: str, files: dict[str, str]):
    """subprocess.run stand-in for gh: commits/<ref> answers `sha`, tarball/<sha> answers the archive."""
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd[2])
        out = (sha + "\n").encode() if "/commits/" in cmd[2] else tarball(files)
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr=b"")
    run.calls = calls
    return run


class ShaCacheTest(unittest.TestCase):
    SHA = "c" * 40

    def test_a_branch_is_resolved_to_a_sha_and_the_cache_dir_is_that_sha(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sync_upstream, "CACHE", Path(tmp)), \
                mock.patch("subprocess.run", gh_stub(self.SHA, {"skills/a/SKILL.md": "x\n"})) as run:
            sha = sync_upstream.resolve_sha("o/r", "main")
            root = sync_upstream.fetch("o/r", sha)
            self.assertEqual((sha, root.name), (self.SHA, self.SHA))
            self.assertEqual(sorted(p.name for p in root.parent.iterdir()), [self.SHA, f"{self.SHA}.lock"])
            self.assertIn("repos/o/r/commits/main", run.calls)

    def test_a_full_sha_is_not_looked_up(self):
        with mock.patch("subprocess.run", side_effect=AssertionError("gh called")):
            self.assertEqual(sync_upstream.resolve_sha("o/r", self.SHA), self.SHA)

    def test_fetch_refuses_a_branch_name(self):
        with self.assertRaises(ValueError):
            sync_upstream.fetch("o/r", "main")

    def test_an_unresolvable_ref_is_exit_2_with_one_stderr_line(self):
        out, err = _Out(), _Out()
        bad = subprocess.CalledProcessError(1, "gh", stderr=b"Not Found")
        with mock.patch("subprocess.run", side_effect=bad), \
                mock.patch.object(sync_upstream, "vendored_sources", return_value={"o/r": {"sha": "a" * 40, "skills": {"a": "skills/a"}}}), \
                mock.patch("sys.argv", ["sync_upstream.py", "moved", "--source", "o/r", "--ref", "nope", "--exit-code"]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sync_upstream.main()
        self.assertEqual(code, 2)
        self.assertEqual(len([l for l in err.getvalue().splitlines() if l]), 1)
        self.assertIn("Not Found", err.getvalue())

    def test_moved_prints_the_sha_and_the_ref_given(self):
        files = {self.SHA: {"SKILL.md": "y\n"}, "a" * 40: {"SKILL.md": "x\n"}}
        out = _Out()
        cfg = {"sha": "a" * 40, "skills": {"a": "skills/a"}}
        with tempfile.TemporaryDirectory() as tmp:
            for sha, f in files.items():
                (Path(tmp, sha[:4], "skills", "a")).mkdir(parents=True)
                Path(tmp, sha[:4], "skills", "a", "SKILL.md").write_text(f["SKILL.md"], encoding="utf-8")
            with mock.patch.object(sync_upstream, "fetch", side_effect=lambda r, s: Path(tmp, s[:4])), \
                    contextlib.redirect_stdout(out):
                sync_upstream.moved("o/r", cfg, self.SHA, "main")
        self.assertIn(f"head: {self.SHA} (ref main)", out.getvalue())

    def test_a_partial_dir_without_the_marker_and_a_leftover_temp_dir_are_not_served(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sync_upstream, "CACHE", Path(tmp)), \
                mock.patch("subprocess.run", gh_stub(self.SHA, {"skills/a/SKILL.md": "x\n", "skills/a/b.md": "y\n"})):
            parent = Path(tmp, "o__r")
            (parent / self.SHA / "skills" / "a").mkdir(parents=True)
            (parent / self.SHA / "skills" / "a" / "SKILL.md").write_text("x\n", encoding="utf-8")  # killed after one member
            (parent / f"{self.SHA}.tmp-dead").mkdir()
            root = sync_upstream.fetch("o/r", self.SHA)
            self.assertTrue((root / "skills" / "a" / "b.md").is_file())
            self.assertEqual(sorted(p.name for p in parent.iterdir()), [self.SHA, f"{self.SHA}.lock"])

    def test_a_kill_during_extraction_leaves_no_trusted_dir(self):
        class Killed(BaseException):
            pass
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sync_upstream, "CACHE", Path(tmp)), \
                mock.patch("subprocess.run", gh_stub(self.SHA, {"skills/a/SKILL.md": "x\n", "skills/a/b.md": "y\n"})):
            with mock.patch.object(sync_upstream.shutil, "rmtree"), \
                    mock.patch.object(tarfile.TarFile, "extract", side_effect=Killed):  # cleanup skipped, as in a hard kill
                with self.assertRaises(Killed):
                    sync_upstream.fetch("o/r", self.SHA)
            root = sync_upstream.fetch("o/r", self.SHA)
            self.assertTrue((root / "skills" / "a" / "b.md").is_file())
            self.assertTrue((root / sync_upstream.MARKER).is_file())

    def test_vendor_writes_the_skill_from_the_new_cache_layout(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sync_upstream, "CACHE", Path(tmp, "c")), \
                mock.patch.object(sync_upstream, "SKILLS", Path(tmp, "skills")), \
                mock.patch("subprocess.run", gh_stub(self.SHA, {"skills/a/SKILL.md": "x\n"})), \
                contextlib.redirect_stdout(_Out()):
            sync_upstream.vendor("o/r", {"skills": {"a": "skills/a"}}, "main")
            self.assertEqual(Path(tmp, "skills", "a", "SKILL.md").read_text(encoding="utf-8"), "x\n")


CHILD = textwrap.dedent("""
    import io, json, os, subprocess, sys, tarfile, time
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import sync_upstream
    cache, log, sha = sys.argv[2:5]
    sync_upstream.CACHE = Path(cache)
    def note(what):
        with open(log, "a", encoding="utf-8") as f:
            f.write(what + "\\n")
    def run(cmd, **kwargs):
        note("gh")
        time.sleep(1.5)  # a slow tarball
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for i in range(30):
                raw = b"x\\n"
                info = tarfile.TarInfo(f"o-r-abc/skills/a/f{i}.md")
                info.size = len(raw)
                tar.addfile(info, io.BytesIO(raw))
        return subprocess.CompletedProcess(cmd, 0, stdout=buf.getvalue(), stderr=b"")
    sync_upstream.subprocess.run = run
    real_replace = os.replace
    def replace(src, dst):
        note("replace")
        real_replace(src, dst)
    sync_upstream.os.replace = replace
    root = sync_upstream.fetch("o/r", sha)
    print(sum(len(f) for _, _, f in os.walk(root)))
""")


class ConcurrentFetchTest(unittest.TestCase):
    SHA = "d" * 40

    def test_two_processes_fetch_one_sha_one_downloads_and_the_tree_is_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "log.txt")
            cmd = [sys.executable, "-c", CHILD, str(ROOT / "scripts"), str(Path(tmp, "cache")), str(log), self.SHA]
            first = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            time.sleep(0.5)  # the first is mid-download, holding the lock
            second = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            results = [p.communicate(timeout=60) + (p.returncode,) for p in (first, second)]
            for out, err, code in results:
                self.assertEqual((code, out.decode().strip()), (0, "31"), err.decode())  # 30 files + the marker
            self.assertEqual(sorted(log.read_text(encoding="utf-8").split()), ["gh", "replace"])
            parent = Path(tmp, "cache", "o__r")
            self.assertEqual(sorted(p.name for p in parent.iterdir()), [self.SHA, f"{self.SHA}.lock"])

    def test_a_lock_that_stays_taken_times_out_with_a_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sync_upstream, "CACHE", Path(tmp)), \
                mock.patch.object(sync_upstream, "LOCK_TIMEOUT_S", 0.2), \
                mock.patch("subprocess.run", side_effect=AssertionError("gh called")):
            parent = Path(tmp, "o__r")
            parent.mkdir()
            with sync_upstream.sha_lock(parent / f"{self.SHA}.lock"):
                with self.assertRaisesRegex(TimeoutError, "another run"):
                    sync_upstream.sha_lock(parent / f"{self.SHA}.lock", 0.2).__enter__()

    def test_a_replace_that_loses_to_a_complete_target_uses_the_target(self):
        real = sync_upstream.os.replace

        def lose(src, dst):
            Path(dst).mkdir()
            Path(dst, sync_upstream.MARKER).write_text("x", encoding="utf-8")
            Path(dst, "theirs").write_text("x", encoding="utf-8")
            raise PermissionError("target exists")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sync_upstream, "CACHE", Path(tmp)), \
                mock.patch("subprocess.run", gh_stub(self.SHA, {"skills/a/SKILL.md": "x\n"})), \
                mock.patch.object(sync_upstream.os, "replace", lose):
            root = sync_upstream.fetch("o/r", self.SHA)
            self.assertTrue((root / "theirs").is_file())
            self.assertEqual(sorted(p.name for p in root.parent.iterdir()), [self.SHA, f"{self.SHA}.lock"])

    def test_vendor_refuses_a_cache_dir_without_the_marker(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sync_upstream, "SKILLS", Path(tmp, "skills")), \
                mock.patch.object(sync_upstream, "fetch", return_value=Path(tmp, "bare")):
            Path(tmp, "bare").mkdir()
            Path(tmp, "skills", "a").mkdir(parents=True)
            Path(tmp, "skills", "a", "SKILL.md").write_text("keep\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "marker"):
                sync_upstream.vendor("o/r", {"skills": {"a": "skills/a"}}, self.SHA)
            self.assertTrue(Path(tmp, "skills", "a", "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
