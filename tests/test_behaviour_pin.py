"""kit:behaviour-pin: pin.py run as a real process in a throwaway git repository, with small Python programs as the
program under test. Contract: the module docstring of plugins/kit/skills/behaviour-pin/pin.py (exit 0 same, 1 differs,
2 could not run; nothing is ignored unless declared at record time; selftest plants a one-byte change)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import git_env  # noqa: E402

PIN = Path(os.environ.get("KIT_PIN_PATH") or HERE.parent / "plugins/kit/skills/behaviour-pin/pin.py")

# program under test: prints argv[1], the clock-like TOKEN env value, writes out.txt; behaviour set by its arguments
PROGRAM = '''\
import os, random, sys
mode = os.environ["MODE"]; arg = os.environ.get("ARG", "")
if mode == "stable":
    print("hello"); sys.stderr.write("warn\\n")
elif mode == "changed":
    print("hello world")
elif mode == "random":
    print("stamp", random.random())
elif mode == "stamp":
    print("run at", os.environ.get("STAMP", "t0"), "done")
elif mode == "crlf":
    sys.stdout.buffer.write(b"a\\r\\nb\\r\\n")
elif mode == "lf":
    sys.stdout.buffer.write(b"a\\nb\\n")
elif mode == "fail":
    print("bad"); sys.exit(3)
elif mode == "long":  # one 5 MB line; ARG makes the last character differ
    sys.stdout.write("a" * 5000000 + arg + "\\n")
elif mode == "silent":
    pass
elif mode == "viet":
    sys.stdout.buffer.write("ti\\u1ebfng Vi\\u1ec7t ".encode() + arg.encode() + b"\\n")
elif mode == "viet-random":
    sys.stdout.buffer.write("ti\\u1ebfng Vi\\u1ec7t ".encode() + str(random.random()).encode() + b"\\n")
elif mode == "binary":
    sys.stdout.buffer.write(b"\\xff\\xfe\\x80" + arg.encode())
elif mode == "big":
    sys.stdout.buffer.write(b"x" * 100000)
elif mode == "many":  # 100k lines; with ARG set every other line differs
    sys.stdout.write("".join(f"line {i}{'x' if arg and i % 2 else ''}\\n" for i in range(100000)))
elif mode == "sleep":
    import time; time.sleep(30)
elif mode == "ls":  # the work tree as the command sees it while pin.py runs, plus a file the command itself writes
    open("made-by-command.txt", "w").write("x")
    for base, dirs, files in os.walk("."):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in sorted(dirs + files):
            print(os.path.join(base, name))
    os.remove("made-by-command.txt")
elif mode == "orphan":  # exits at once; a grandchild keeps the inherited stdout and stderr open for 30 s
    import subprocess, time
    subprocess.Popen([sys.executable, "-c",
        "import os,time; open(os.environ['PIDFILE'],'w').write(str(os.getpid())); time.sleep(30)"])
    while not os.path.exists(os.environ["PIDFILE"]) or not open(os.environ["PIDFILE"]).read():
        time.sleep(0.05)
    print("ok")
elif mode == "tree":  # a grandchild that records its pid, then sleeps; so does this process
    import subprocess, time
    child = subprocess.Popen([sys.executable, "-c",
        "import os,time; open(os.environ['PIDFILE'],'w').write(str(os.getpid())); time.sleep(60)"])
    while not os.path.exists(os.environ["PIDFILE"]) or not open(os.environ["PIDFILE"]).read():
        time.sleep(0.05)
    time.sleep(60)
'''


def pid_alive(pid: int) -> bool:
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out.split()
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # a zombie still answers signal 0
        return Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0] != "Z"
    except OSError:
        return True


class PinTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="kit-pin-test-", ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.outer = Path(tmp.name)
        self.repo = self.outer / "repo"
        self.repo.mkdir()
        self.tmp = self.outer / "tmp"  # pin.py's temp folder goes here, so a leftover shows
        self.tmp.mkdir()
        git_env.run_git("init", "-q", cwd=self.repo, check=True)
        (self.repo / "prog.py").write_text(PROGRAM, encoding="utf-8", newline="\n")

    def pin(self, *args: str, env: dict | None = None, mode: str = "stable", arg: str = "",
            timeout: float | None = None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(PIN), *args], cwd=self.repo, capture_output=True, encoding="utf-8",
                              errors="replace", timeout=timeout, env={**os.environ, "MODE": mode, "ARG": arg, "TMPDIR": str(self.tmp),
                                                           "TEMP": str(self.tmp), "TMP": str(self.tmp), **(env or {})})

    def prog(self) -> list[str]:
        return ["--", sys.executable, "prog.py"]

    def test_same_output_exits_0(self) -> None:
        self.assertEqual(self.pin("record", "a", *self.prog(), mode="stable").returncode, 0)
        done = self.pin("compare", "a", *self.prog(), mode="stable")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("same as pin", done.stdout)

    def test_changed_output_exits_1_with_a_diff(self) -> None:
        self.pin("record", "a", *self.prog(), mode="stable")
        done = self.pin("compare", "a", *self.prog(), mode="changed")
        self.assertEqual(done.returncode, 1)
        self.assertIn("-hello", done.stdout)
        self.assertIn("+hello world", done.stdout)
        self.assertIn("stderr differs", done.stdout)

    def test_changed_exit_code_exits_1(self) -> None:
        self.pin("record", "a", *self.prog(), mode="stable")
        done = self.pin("compare", "a", *self.prog(), mode="fail")
        self.assertEqual(done.returncode, 1)
        self.assertIn("exit code differs", done.stdout)

    def test_unstable_output_is_not_recorded(self) -> None:
        done = self.pin("record", "a", *self.prog(), mode="random")
        self.assertEqual(done.returncode, 2)
        self.assertIn("unstable", done.stdout)
        self.assertEqual(self.pin("compare", "a", *self.prog(), mode="random").returncode, 2)  # nothing was stored

    def test_undeclared_difference_is_1_declared_is_0(self) -> None:
        self.assertEqual(self.pin("record", "plain", *self.prog(), mode="stamp").returncode, 0)
        self.assertEqual(self.pin("compare", "plain", *self.prog(), mode="stamp", env={"STAMP": "t1"}).returncode, 1)
        self.assertEqual(self.pin("record", "ign", "--ignore", r"t\d", *self.prog(), mode="stamp").returncode, 0)
        done = self.pin("compare", "ign", *self.prog(), mode="stamp", env={"STAMP": "t9"})
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_declared_ignore_makes_unstable_record_possible(self) -> None:
        done = self.pin("record", "a", "--ignore", r"0\.\d+", *self.prog(), mode="random")
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_crlf_is_not_normalised(self) -> None:
        self.pin("record", "a", *self.prog(), mode="crlf")
        self.assertEqual(self.pin("compare", "a", *self.prog(), mode="lf").returncode, 1)

    def test_could_not_run_is_exit_2_never_same(self) -> None:
        no_pin = self.pin("compare", "nope", *self.prog(), mode="stable")
        self.assertEqual(no_pin.returncode, 2)
        self.assertIn("not compared", no_pin.stderr)
        self.pin("record", "a", *self.prog(), mode="stable")
        missing = self.pin("compare", "a", "--", "no-such-command-kit-pin")
        self.assertEqual(missing.returncode, 2)
        self.assertNotIn("same", missing.stdout)
        self.assertEqual(self.pin("record", "b", "--", "no-such-command-kit-pin").returncode, 2)
        self.assertEqual(self.pin("compare", "a").returncode, 2)  # no command
        self.assertEqual(self.pin("record", "../x", *self.prog(), mode="stable").returncode, 2)  # bad name

    def test_unreadable_pin_is_exit_2(self) -> None:
        self.pin("record", "a", *self.prog(), mode="stable")
        common = git_env.run_git("-C", str(self.repo), "rev-parse", "--path-format=absolute", "--git-common-dir",
                                 capture_output=True, text=True).stdout.strip()
        (Path(common) / "kit-pins/a/pin.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(self.pin("compare", "a", *self.prog(), mode="stable").returncode, 2)
        self.assertEqual(self.pin("selftest", "a").returncode, 2)

    def test_pin_is_stored_outside_the_working_tree(self) -> None:
        self.pin("record", "a", *self.prog(), mode="stable")
        status = git_env.run_git("-C", str(self.repo), "status", "--porcelain", "--ignored", capture_output=True, text=True)
        self.assertNotIn("kit-pins", status.stdout)
        self.assertTrue((self.repo / ".git/kit-pins/a/pin.json").is_file())

    def test_selftest_catches_a_planted_change(self) -> None:
        self.pin("record", "a", *self.prog(), mode="stable")
        done = self.pin("selftest", "a")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.pin("compare", "a", *self.prog(), mode="stable").returncode, 0)  # the stored pin is untouched

    def test_selftest_on_silent_command_changes_the_exit_code(self) -> None:
        self.pin("record", "s", *self.prog(), mode="silent")
        self.assertEqual(self.pin("selftest", "s").returncode, 0)

    def test_selftest_fails_when_compare_would_be_blind(self) -> None:
        self.pin("record", "blind", "--ignore", "(?s).+", *self.prog(), mode="stable")
        done = self.pin("selftest", "blind")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("blind", done.stdout)

    # --- review findings ---

    def test_non_ascii_and_binary_output_on_a_cp1252_pipe(self) -> None:
        cp = {"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
        unstable = self.pin("record", "v", *self.prog(), mode="viet-random", env=cp)
        self.assertEqual(unstable.returncode, 2, unstable.stdout + unstable.stderr)
        self.assertIn("unstable", unstable.stdout)
        self.assertEqual(self.pin("record", "v", *self.prog(), mode="viet", arg="a", env=cp).returncode, 0)
        done = self.pin("compare", "v", *self.prog(), mode="viet", arg="b", env=cp)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("Vi\u1ec7t b", done.stdout)
        self.assertEqual(self.pin("record", "b", *self.prog(), mode="binary", arg="a", env=cp).returncode, 0)
        done = self.pin("compare", "b", *self.prog(), mode="binary", arg="b", env=cp)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("differs", done.stdout)

    def test_selftest_on_a_fully_ignored_big_output_is_fast(self) -> None:
        self.assertEqual(self.pin("record", "big", "--ignore", "(?s).*", *self.prog(), mode="big").returncode, 0)
        started = time.monotonic()
        try:
            done = self.pin("selftest", "big", timeout=60)
        except subprocess.TimeoutExpired:
            self.fail("selftest did not finish in 60 s")
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("blind", done.stdout)

    def test_selftest_finds_the_one_byte_no_pattern_covers(self) -> None:
        self.assertEqual(self.pin("record", "p", "--ignore", "x+", *self.prog(), mode="viet", arg="xxxx").returncode, 0)
        self.assertEqual(self.pin("selftest", "p").returncode, 0)

    def test_timeout_is_exit_2_and_stores_nothing(self) -> None:
        done = self.pin("record", "t", "--timeout", "1", *self.prog(), mode="sleep")
        self.assertEqual(done.returncode, 2)
        self.assertIn("timed out after 1 s", done.stderr)
        self.assertEqual(self.pin("compare", "t", *self.prog(), mode="stable").returncode, 2)
        self.assertIn("no pin", self.pin("compare", "t", *self.prog(), mode="stable").stderr)
        self.pin("record", "t", *self.prog(), mode="stable")
        done = self.pin("compare", "t", "--timeout", "1", *self.prog(), mode="sleep")
        self.assertEqual(done.returncode, 2)
        self.assertIn("timed out", done.stderr)

    # --- the design after review round 3: no --file, no writes in the work tree, files instead of pipes ---

    def test_file_option_is_gone(self) -> None:
        done = self.pin("record", "f", "--file", "out.txt", *self.prog(), mode="stable")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertEqual(self.pin("compare", "f", *self.prog(), mode="stable").returncode, 2)  # nothing was stored

    def test_work_tree_is_not_touched_and_temp_folder_is_removed(self) -> None:
        def tree() -> list[str]:
            return sorted(str(p.relative_to(self.repo)) for p in self.repo.rglob("*") if ".git" not in p.relative_to(self.repo).parts)

        def status() -> str:
            return git_env.run_git("-C", str(self.repo), "status", "--porcelain", "--ignored", capture_output=True, text=True).stdout
        before = (tree(), status())
        self.assertEqual(self.pin("record", "l", *self.prog(), mode="ls").returncode, 0)  # the command lists the tree while it runs
        listing = self.pin("compare", "l", *self.prog(), mode="ls")
        self.assertEqual(listing.returncode, 0, listing.stdout + listing.stderr)
        self.assertEqual(self.pin("selftest", "l").returncode, 0)
        self.assertEqual((tree(), status()), before)
        self.assertEqual(list(self.tmp.iterdir()), [], "pin.py left its temp folder behind")

    def test_command_outputs_are_read_from_files_not_pipes(self) -> None:
        pidfile = self.outer / "orphan.pid"
        self.addCleanup(lambda: self._kill(pidfile))
        started = time.monotonic()
        try:
            done = self.pin("record", "o", *self.prog(), mode="orphan", env={"PIDFILE": str(pidfile)}, timeout=60)
        except subprocess.TimeoutExpired:
            self.fail("pin.py waited for a grandchild that holds the inherited stdout and stderr")
        self.assertLess(time.monotonic() - started, 15, done.stdout + done.stderr)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("recorded", done.stdout)
        if os.name == "nt":  # the grandchild's open handles stop the folder from being removed: said, not hidden
            self.assertIn("temporary folder", done.stderr)

    def _kill(self, pidfile: Path) -> None:
        try:
            pid = int(pidfile.read_text())
        except (OSError, ValueError):
            return
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
        else:
            try:
                os.kill(pid, 9)
            except OSError:
                pass

    def test_timeout_says_what_it_knows_and_returns_in_time(self) -> None:
        for mode, extra in (("sleep", {}), ("tree", {"PIDFILE": str(self.outer / "tree.pid")})):
            self.addCleanup(lambda: self._kill(self.outer / "tree.pid"))
            started = time.monotonic()
            done = self.pin("record", "t", "--timeout", "2", *self.prog(), mode=mode, env=extra, timeout=60)
            self.assertLess(time.monotonic() - started, 10, done.stdout + done.stderr)
            self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
            self.assertIn("not compared: timed out after 2 s; processes the command started may still be running",
                          done.stderr)
            self.assertNotIn("was killed", done.stderr)

    def test_compare_refuses_a_different_command(self) -> None:
        self.pin("record", "a", *self.prog(), mode="stable")
        done = self.pin("compare", "a", "--", sys.executable, "prog.py", "extra", mode="stable")
        self.assertEqual(done.returncode, 2)
        self.assertIn("differs from the pinned one", done.stderr)
        self.assertIn("extra", done.stderr)
        self.assertIn("prog.py", done.stderr)

    def test_record_over_an_existing_pin_needs_replace(self) -> None:
        self.assertEqual(self.pin("record", "a", *self.prog(), mode="stable").returncode, 0)
        done = self.pin("record", "a", *self.prog(), mode="changed")
        self.assertEqual(done.returncode, 2)
        self.assertIn("--replace", done.stderr)
        self.assertEqual(self.pin("compare", "a", *self.prog(), mode="stable").returncode, 0)  # still the old pin
        self.assertEqual(self.pin("record", "a", "--replace", *self.prog(), mode="changed").returncode, 0)
        self.assertEqual(self.pin("compare", "a", *self.prog(), mode="changed").returncode, 0)

    def test_names_that_collide_on_windows_are_refused(self) -> None:
        for name in ("a.", "a..", "CON", "nul", "Com1", "lpt9.txt", "aux.x"):
            done = self.pin("record", name, *self.prog(), mode="stable")
            self.assertEqual(done.returncode, 2, name)
        self.assertEqual(self.pin("record", "a.b", *self.prog(), mode="stable").returncode, 0)
        self.assertEqual(self.pin("record", "console", *self.prog(), mode="stable").returncode, 0)

    # --- round 4 ---

    def pin_dir(self) -> Path:
        common = git_env.run_git("-C", str(self.repo), "rev-parse", "--path-format=absolute", "--git-common-dir",
                                 capture_output=True, text=True).stdout.strip()
        return Path(common) / "kit-pins"

    def test_compare_of_a_huge_output_is_linear_and_the_diff_is_capped(self) -> None:
        self.assertEqual(self.pin("record", "big", *self.prog(), mode="many").returncode, 0)
        start = time.monotonic()
        done = self.pin("compare", "big", *self.prog(), mode="many", arg="x", timeout=120)
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("stdout differs", done.stdout)
        self.assertIn("50000 lines differ", done.stdout)
        self.assertLess(len(done.stdout.splitlines()), 80)

    def test_timeout_must_be_finite_positive_and_at_most_a_day(self) -> None:
        for bad in ("nan", "inf", "-inf", "0", "-1", "86401"):
            for action in ("record", "compare"):
                done = self.pin(action, "t", "--timeout", bad, *self.prog(), mode="stable")
                self.assertEqual(done.returncode, 2, (action, bad, done.stdout, done.stderr))
                self.assertIn("timeout", done.stderr.lower() + done.stdout.lower())
        self.assertEqual([p for p in self.tmp.iterdir()], [])
        self.assertEqual(self.pin("record", "t", "--timeout", "86400", *self.prog(), mode="stable").returncode, 0)

    def test_an_unexpected_exception_is_exit_2_not_1(self) -> None:
        self.pin("record", "a", *self.prog(), mode="stable")
        meta = self.pin_dir() / "a" / "pin.json"
        meta.write_text(meta.read_text(encoding="utf-8").replace('"ignores": []', '"ignores": ["("]'), encoding="utf-8")
        done = self.pin("compare", "a", *self.prog(), mode="stable")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("not compared: internal error: ", done.stderr)
        self.assertEqual([p for p in self.tmp.iterdir()], [])

    def test_a_pin_with_a_key_this_version_does_not_know_is_unreadable(self) -> None:
        self.pin("record", "a", *self.prog(), mode="stable")
        meta = self.pin_dir() / "a" / "pin.json"
        meta.write_text(meta.read_text(encoding="utf-8").replace('"exit"', '"files": [], "exit"'), encoding="utf-8")
        for action in ("compare", "selftest"):
            args = ("compare", "a", *self.prog()) if action == "compare" else ("selftest", "a")
            done = self.pin(*args, mode="stable")
            self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
            self.assertIn("pin 'a' was written by another version; record it again with --replace", done.stderr)


    # --- round 5 ---

    def test_ignore_patterns_never_normalise_the_exit_code(self) -> None:
        for pattern in ("[0-9]+", "(?s).*", "(?s).+"):
            with self.subTest(pattern=pattern):
                self.assertEqual(self.pin("record", "a", "--replace", "--ignore", pattern, *self.prog(), mode="stable").returncode, 0)
                done = self.pin("compare", "a", *self.prog(), mode="fail")  # exits 3 now, 0 in the pin
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("exit code differs", done.stdout)
                self.assertIn("0 in the pin, 3 now", done.stdout)
                self.assertEqual(self.pin("record", "b", "--replace", "--ignore", pattern, *self.prog(), mode="fail").returncode, 0)
                done = self.pin("compare", "b", *self.prog(), mode="stable")  # and the other way round
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("3 in the pin, 0 now", done.stdout)

    def test_selftest_plants_an_exit_code_change_whatever_the_patterns_are(self) -> None:
        self.pin("record", "s", "--ignore", "[0-9]+", *self.prog(), mode="silent")  # no output: the exit code is the whole pin
        done = self.pin("selftest", "s")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("exit code", done.stdout)
        self.pin("record", "blind", "--ignore", "(?s).*", *self.prog(), mode="stable")
        self.assertEqual(self.pin("selftest", "blind").returncode, 1)  # output fully ignored: still blind to it

    def test_a_five_megabyte_line_is_printed_cut(self) -> None:
        self.assertEqual(self.pin("record", "l", *self.prog(), mode="long").returncode, 0)
        done = self.pin("compare", "l", *self.prog(), mode="long", arg="b", timeout=120)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertLess(len(done.stdout), 3000, len(done.stdout))
        self.assertRegex(done.stdout, r"\.\.\. \(49998\d\d more characters\)")

    def test_a_difference_that_is_only_line_endings_says_so(self) -> None:
        self.pin("record", "c", *self.prog(), mode="crlf")
        done = self.pin("compare", "c", *self.prog(), mode="lf")
        self.assertEqual(done.returncode, 1)
        self.assertIn("only line endings differ: CRLF in the pin, LF now", done.stdout)
        self.pin("record", "l", *self.prog(), mode="lf")
        done = self.pin("compare", "l", *self.prog(), mode="crlf")
        self.assertEqual(done.returncode, 1)
        self.assertIn("only line endings differ: LF in the pin, CRLF now", done.stdout)

    def link(self, path: Path, target: Path) -> None:
        """A directory junction on Windows, a symlink elsewhere; skips when the account may not make one."""
        if os.name == "nt":
            made = subprocess.run(["cmd", "/c", "mklink", "/J", str(path), str(target)], capture_output=True)
            if made.returncode != 0:
                self.fail(f"mklink /J failed: {made.stdout!r} {made.stderr!r}")
        else:
            os.symlink(target, path, target_is_directory=True)

        self.addCleanup(self.unlink_link, path)  # runs before the temporary folder is removed: nothing is deleted through it

    @staticmethod
    def unlink_link(path: Path) -> None:
        try:
            os.rmdir(path)  # a junction or a directory symlink on Windows
        except FileNotFoundError:
            pass
        except OSError:
            os.unlink(path)  # a symlink on POSIX

    def victim(self) -> tuple[Path, dict[str, bytes]]:
        """A folder outside the repository with a pin-like file and a nested one; its contents must never change."""
        victim = self.outer / "victim"
        (victim / "sub").mkdir(parents=True)
        files = {"pin.json": b"{}", "stdout.bin": b"keep", "other.txt": b"keep too", "sub/inner.txt": b"inner"}
        for name, data in files.items():
            (victim / name).write_bytes(data)
        return victim, files

    def assert_untouched(self, victim: Path, files: dict[str, bytes]) -> None:
        found = {p.relative_to(victim).as_posix(): p.read_bytes() for p in victim.rglob("*") if p.is_file()}
        self.assertEqual(files, found)

    def test_a_link_at_the_pin_folder_or_the_store_is_refused_and_nothing_outside_is_touched(self) -> None:
        for where in ("pin folder", "store"):
            for replace in ([], ["--replace"]):
                with self.subTest(where=where, replace=replace):
                    victim, files = self.victim()
                    store = self.pin_dir()
                    shutil.rmtree(store, ignore_errors=True)
                    if where == "pin folder":
                        store.mkdir(exist_ok=True)
                        self.link(store / "a", victim)
                    else:
                        (victim / "a").mkdir()
                        (victim / "a" / "pin.json").write_bytes(b"{}")
                        files["a/pin.json"] = b"{}"
                        self.link(store, victim)
                    done = self.pin("record", "a", *replace, *self.prog(), mode="stable")
                    self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
                    self.assertIn("link", done.stderr)
                    self.assert_untouched(victim, files)
                    self.assertEqual([p for p in self.tmp.iterdir()], [])
                    # tear down for the next subtest: the link first, then the victim
                    link = store / "a" if where == "pin folder" else store
                    self.unlink_link(link)
                    shutil.rmtree(victim)

    def test_a_symlink_to_a_pin_file_is_refused_and_replace_removes_only_the_pins_own_files(self) -> None:
        self.assertEqual(self.pin("record", "a", *self.prog(), mode="stable").returncode, 0)
        folder = self.pin_dir() / "a"
        (folder / "notes.txt").write_text("mine", encoding="utf-8")
        (folder / "dir").mkdir()
        (folder / "dir" / "x.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self.pin("record", "a", "--replace", *self.prog(), mode="changed").returncode, 0)
        self.assertEqual((folder / "notes.txt").read_text(encoding="utf-8"), "mine")
        self.assertEqual((folder / "dir" / "x.txt").read_text(encoding="utf-8"), "x")
        self.assertEqual(self.pin("compare", "a", *self.prog(), mode="changed").returncode, 0)
        outside = self.outer / "outside.txt"
        outside.write_bytes(b"outside")
        (folder / "stdout.bin").unlink()
        try:
            os.symlink(outside, folder / "stdout.bin")
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links need a privilege this account lacks")
        done = self.pin("record", "a", "--replace", *self.prog(), mode="stable")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertEqual(outside.read_bytes(), b"outside")


if __name__ == "__main__":
    unittest.main()
