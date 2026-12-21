"""kit:behaviour-pin: pin.py run as a real process in a throwaway git repository, with small Python programs as the
program under test. Contract: the module docstring of plugins/kit/skills/behaviour-pin/pin.py (exit 0 same, 1 differs,
2 could not run; nothing is ignored unless declared at record time; selftest plants a one-byte change)."""
from __future__ import annotations

import os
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
elif mode == "file":
    open("out.txt", "wb").write(arg.encode())
    print("ok")
elif mode == "crlf":
    sys.stdout.buffer.write(b"a\\r\\nb\\r\\n")
elif mode == "lf":
    sys.stdout.buffer.write(b"a\\nb\\n")
elif mode == "fail":
    print("bad"); sys.exit(3)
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
elif mode == "sleep":
    import time; time.sleep(30)
elif mode == "ifchanged":  # write-if-changed generator: leaves identical bytes alone
    data = arg.encode()
    if not os.path.exists("out.txt") or open("out.txt", "rb").read() != data:
        open("out.txt", "wb").write(data)
    print("ok")
elif mode == "copy2":  # copy2-style writer: identical content, mtime kept
    import shutil
    open("src.tmp", "wb").write(arg.encode())
    os.utime("src.tmp", ns=(10**18, 10**18))
    if os.path.exists("out.txt") and open("out.txt", "rb").read() == arg.encode():
        pass
    else:
        shutil.copy2("src.tmp", "out.txt")
    os.remove("src.tmp")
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
        git_env.run_git("init", "-q", cwd=self.repo, check=True)
        (self.repo / "prog.py").write_text(PROGRAM, encoding="utf-8", newline="\n")

    def pin(self, *args: str, env: dict | None = None, mode: str = "stable", arg: str = "",
            timeout: float | None = None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(PIN), *args], cwd=self.repo, capture_output=True, encoding="utf-8",
                              errors="replace", timeout=timeout, env={**os.environ, "MODE": mode, "ARG": arg, **(env or {})})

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

    def test_output_file(self) -> None:
        self.assertEqual(self.pin("record", "f", "--file", "out.txt", *self.prog(), mode="file", arg="one").returncode, 0)
        self.assertEqual(self.pin("compare", "f", *self.prog(), mode="file", arg="one").returncode, 0)
        done = self.pin("compare", "f", *self.prog(), mode="file", arg="two")
        self.assertEqual(done.returncode, 1)
        self.assertIn("file out.txt differs", done.stdout)

    def test_missing_output_file_is_a_difference(self) -> None:
        self.pin("record", "f", "--file", "out.txt", *self.prog(), mode="file", arg="one")
        done = self.pin("compare", "f", *self.prog(), mode="stable")
        self.assertEqual(done.returncode, 1)  # the command no longer creates out.txt
        self.assertIn("file out.txt: present in the pin, missing now", done.stdout)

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

    def test_preexisting_output_file_is_exit_2_and_untouched(self) -> None:
        target = self.repo / "input.txt"
        target.write_text("tracked input", encoding="utf-8", newline="\n")
        os.utime(target, ns=(10**18, 10**18))
        before = (target.read_bytes(), target.stat().st_mtime_ns)
        done = self.pin("record", "i", "--file", "input.txt", *self.prog(), mode="stable")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("exists before the run", done.stderr)
        self.assertEqual((target.read_bytes(), target.stat().st_mtime_ns), before)
        self.assertEqual(self.pin("record", "k", "--file", "out.txt", *self.prog(), mode="file", arg="x").returncode, 0)
        target = self.repo / "out.txt"
        target.write_text("stale", encoding="utf-8")
        before = (target.read_bytes(), target.stat().st_mtime_ns)
        done = self.pin("compare", "k", *self.prog(), mode="file", arg="x")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("exists before the run", done.stderr)
        self.assertEqual((target.read_bytes(), target.stat().st_mtime_ns), before)

    def test_outputs_the_command_created_are_removed_after_record_and_compare(self) -> None:
        self.assertEqual(self.pin("record", "f", "--file", "out.txt", *self.prog(), mode="file", arg="one").returncode, 0)
        self.assertFalse((self.repo / "out.txt").exists())
        self.assertEqual(self.pin("compare", "f", *self.prog(), mode="file", arg="one").returncode, 0)
        self.assertFalse((self.repo / "out.txt").exists())
        self.assertEqual(self.pin("compare", "f", *self.prog(), mode="file", arg="two").returncode, 1)
        self.assertFalse((self.repo / "out.txt").exists())

    def _replaced_generator_differs(self, mode: str) -> None:
        done = self.pin("record", "g", "--file", "out.txt", *self.prog(), mode=mode, arg="data")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)  # recordable from a clean state
        self.assertEqual(self.pin("compare", "g", *self.prog(), mode=mode, arg="data").returncode, 0)
        done = self.pin("compare", "g", *self.prog(), mode="silent")  # the generator was replaced by `pass`
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)

    def test_write_if_changed_generator_is_pinned_and_a_replacement_differs(self) -> None:
        self._replaced_generator_differs("ifchanged")

    def test_copy2_style_writer_is_pinned_and_a_replacement_differs(self) -> None:
        self._replaced_generator_differs("copy2")

    def test_file_outside_the_project_root_is_exit_2_and_survives(self) -> None:
        outside = self.outer / "outside.txt"
        outside.write_text("keep", encoding="utf-8")
        for path in ("../outside.txt", str(outside)):
            done = self.pin("record", "o", "--file", path, *self.prog(), mode="stable")
            self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
            self.assertIn("not inside the project root", done.stderr)
            self.assertEqual(outside.read_text(encoding="utf-8"), "keep")

    def test_link_out_of_the_root_is_exit_2(self) -> None:
        outside = self.outer / "linked"
        outside.mkdir()
        (outside / "target.txt").write_text("keep", encoding="utf-8")
        link = self.repo / "dirlink"
        if os.name == "nt":  # a junction needs no privilege, a symlink does
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True)
        else:
            link.symlink_to(outside, target_is_directory=True)
        done = self.pin("record", "o", "--file", "dirlink/target.txt", *self.prog(), mode="stable")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertEqual((outside / "target.txt").read_text(encoding="utf-8"), "keep")

    def test_command_that_stops_writing_its_file_differs(self) -> None:
        self.pin("record", "f", "--file", "out.txt", *self.prog(), mode="file", arg="one")
        done = self.pin("compare", "f", *self.prog(), mode="silent")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("file out.txt", done.stdout)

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

    def test_timeout_kills_the_whole_process_tree(self) -> None:
        pidfile = self.outer / "grandchild.pid"
        started = time.monotonic()
        done = self.pin("record", "t", "--timeout", "2", *self.prog(), mode="tree", env={"PIDFILE": str(pidfile)},
                        timeout=60)
        self.assertLess(time.monotonic() - started, 10, done.stdout + done.stderr)
        self.assertEqual(done.returncode, 2)
        self.assertIn("timed out after 2 s", done.stderr)
        self.assertIn("process tree was killed", done.stderr)
        pid = int(pidfile.read_text())
        for _ in range(50):
            if not pid_alive(pid):
                break
            time.sleep(0.1)
        self.assertFalse(pid_alive(pid), "the grandchild is still running")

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

    def test_directory_as_file_is_exit_2(self) -> None:
        (self.repo / "outdir").mkdir()
        done = self.pin("record", "d", "--file", "outdir", *self.prog(), mode="stable")
        self.assertEqual(done.returncode, 2)
        self.assertIn("not a file", done.stderr)


if __name__ == "__main__":
    unittest.main()
