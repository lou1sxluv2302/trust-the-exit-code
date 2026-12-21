"""kit:behaviour-pin: pin.py run as a real process in a throwaway git repository, with small Python programs as the
program under test. Contract: the module docstring of plugins/kit/skills/behaviour-pin/pin.py (exit 0 same, 1 differs,
2 could not run; nothing is ignored unless declared at record time; selftest plants a one-byte change)."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import git_env  # noqa: E402

PIN = HERE.parent / "plugins/kit/skills/behaviour-pin/pin.py"

# program under test: prints argv[1], the clock-like TOKEN env value, writes out.txt; behaviour set by its arguments
PROGRAM = '''\
import os, random, sys
mode = sys.argv[1]
if mode == "stable":
    print("hello"); sys.stderr.write("warn\\n")
elif mode == "changed":
    print("hello world")
elif mode == "random":
    print("stamp", random.random())
elif mode == "stamp":
    print("run at", os.environ.get("STAMP", "t0"), "done")
elif mode == "file":
    open("out.txt", "wb").write(sys.argv[2].encode())
    print("ok")
elif mode == "crlf":
    sys.stdout.buffer.write(b"a\\r\\nb\\r\\n")
elif mode == "lf":
    sys.stdout.buffer.write(b"a\\nb\\n")
elif mode == "fail":
    print("bad"); sys.exit(3)
elif mode == "silent":
    pass
'''


class PinTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="kit-pin-test-", ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        git_env.run_git("init", "-q", cwd=self.repo, check=True)
        (self.repo / "prog.py").write_text(PROGRAM, encoding="utf-8", newline="\n")

    def pin(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        import os
        return subprocess.run([sys.executable, str(PIN), *args], cwd=self.repo, capture_output=True, text=True,
                              env={**os.environ, **(env or {})})

    def prog(self, *args: str) -> list[str]:
        return ["--", sys.executable, "prog.py", *args]

    def test_same_output_exits_0(self) -> None:
        self.assertEqual(self.pin("record", "a", *self.prog("stable")).returncode, 0)
        done = self.pin("compare", "a", *self.prog("stable"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("same as pin", done.stdout)

    def test_changed_output_exits_1_with_a_diff(self) -> None:
        self.pin("record", "a", *self.prog("stable"))
        done = self.pin("compare", "a", *self.prog("changed"))
        self.assertEqual(done.returncode, 1)
        self.assertIn("-hello", done.stdout)
        self.assertIn("+hello world", done.stdout)
        self.assertIn("stderr differs", done.stdout)

    def test_changed_exit_code_exits_1(self) -> None:
        self.pin("record", "a", *self.prog("stable"))
        done = self.pin("compare", "a", *self.prog("fail"))
        self.assertEqual(done.returncode, 1)
        self.assertIn("exit code differs", done.stdout)

    def test_unstable_output_is_not_recorded(self) -> None:
        done = self.pin("record", "a", *self.prog("random"))
        self.assertEqual(done.returncode, 2)
        self.assertIn("unstable", done.stdout)
        self.assertEqual(self.pin("compare", "a", *self.prog("random")).returncode, 2)  # nothing was stored

    def test_undeclared_difference_is_1_declared_is_0(self) -> None:
        self.assertEqual(self.pin("record", "plain", *self.prog("stamp")).returncode, 0)
        self.assertEqual(self.pin("compare", "plain", *self.prog("stamp"), env={"STAMP": "t1"}).returncode, 1)
        self.assertEqual(self.pin("record", "ign", "--ignore", r"t\d", *self.prog("stamp")).returncode, 0)
        done = self.pin("compare", "ign", *self.prog("stamp"), env={"STAMP": "t9"})
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_declared_ignore_makes_unstable_record_possible(self) -> None:
        done = self.pin("record", "a", "--ignore", r"0\.\d+", *self.prog("random"))
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_output_file(self) -> None:
        self.assertEqual(self.pin("record", "f", "--file", "out.txt", *self.prog("file", "one")).returncode, 0)
        self.assertEqual(self.pin("compare", "f", *self.prog("file", "one")).returncode, 0)
        done = self.pin("compare", "f", *self.prog("file", "two"))
        self.assertEqual(done.returncode, 1)
        self.assertIn("file out.txt differs", done.stdout)

    def test_missing_output_file_is_a_difference(self) -> None:
        self.pin("record", "f", "--file", "out.txt", *self.prog("file", "one"))
        done = self.pin("compare", "f", *self.prog("stable"))
        self.assertEqual(done.returncode, 1)
        self.assertIn("missing", done.stdout)

    def test_crlf_is_not_normalised(self) -> None:
        self.pin("record", "a", *self.prog("crlf"))
        self.assertEqual(self.pin("compare", "a", *self.prog("lf")).returncode, 1)

    def test_could_not_run_is_exit_2_never_same(self) -> None:
        no_pin = self.pin("compare", "nope", *self.prog("stable"))
        self.assertEqual(no_pin.returncode, 2)
        self.assertIn("not compared", no_pin.stderr)
        self.pin("record", "a", *self.prog("stable"))
        missing = self.pin("compare", "a", "--", "no-such-command-kit-pin")
        self.assertEqual(missing.returncode, 2)
        self.assertNotIn("same", missing.stdout)
        self.assertEqual(self.pin("record", "b", "--", "no-such-command-kit-pin").returncode, 2)
        self.assertEqual(self.pin("compare", "a").returncode, 2)  # no command
        self.assertEqual(self.pin("record", "../x", *self.prog("stable")).returncode, 2)  # bad name

    def test_unreadable_pin_is_exit_2(self) -> None:
        self.pin("record", "a", *self.prog("stable"))
        common = git_env.run_git("-C", str(self.repo), "rev-parse", "--path-format=absolute", "--git-common-dir",
                                 capture_output=True, text=True).stdout.strip()
        (Path(common) / "kit-pins/a/pin.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(self.pin("compare", "a", *self.prog("stable")).returncode, 2)
        self.assertEqual(self.pin("selftest", "a").returncode, 2)

    def test_pin_is_stored_outside_the_working_tree(self) -> None:
        self.pin("record", "a", *self.prog("stable"))
        status = git_env.run_git("-C", str(self.repo), "status", "--porcelain", "--ignored", capture_output=True, text=True)
        self.assertNotIn("kit-pins", status.stdout)
        self.assertTrue((self.repo / ".git/kit-pins/a/pin.json").is_file())

    def test_selftest_catches_a_planted_change(self) -> None:
        self.pin("record", "a", *self.prog("stable"))
        done = self.pin("selftest", "a")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.pin("compare", "a", *self.prog("stable")).returncode, 0)  # the stored pin is untouched

    def test_selftest_on_silent_command_changes_the_exit_code(self) -> None:
        self.pin("record", "s", *self.prog("silent"))
        self.assertEqual(self.pin("selftest", "s").returncode, 0)

    def test_selftest_fails_when_compare_would_be_blind(self) -> None:
        self.pin("record", "blind", "--ignore", "(?s).+", *self.prog("stable"))
        done = self.pin("selftest", "blind")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("blind", done.stdout)


if __name__ == "__main__":
    unittest.main()
