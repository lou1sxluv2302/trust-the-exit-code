"""Growth of kit:behaviour-pin: compare's diff and selftest must not cost the square of the output (tests/growth.py).
Seen: pin-selftest-quadratic (580a26a), pin-diff-quadratic (334d31e: 100k lines took 461 s).
`KIT_PIN_PATH=<pin.py>` swaps the script, as in tests/test_behaviour_pin.py (against 580a26a the selftest test fails,
against 334d31e the diff test fails, at HEAD both pass)."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))
import git_env  # noqa: E402
import growth  # noqa: E402

PIN = Path(os.environ.get("KIT_PIN_PATH") or HERE.parent / "plugins/kit/skills/behaviour-pin/pin.py").resolve()


def load_pin():
    spec = importlib.util.spec_from_file_location("pin_under_test", PIN)
    module = importlib.util.module_from_spec(spec)
    sys.modules["pin_under_test"] = module
    spec.loader.exec_module(module)
    return module


def result(lines: list[bytes]) -> dict:
    return {"exit": 0, "stdout": b"".join(lines), "stderr": b"", "files": {}}


class PinGrowthTest(unittest.TestCase):
    def test_the_diff_of_two_outputs_is_not_quadratic(self) -> None:
        pin = load_pin()

        def make(n: int):
            # 120 distinct lines, none frequent enough for difflib's autojunk (1 percent), but the lines of one side
            # sit at other places in the other: difflib then compares every line with about n / 120 candidates
            old = result([b"l%d\n" % (i % 120) for i in range(n)])
            new = result([b"l%d\n" % ((i * 7 + 1) % 120) for i in range(n)])
            return lambda: pin.differences(old, new, [])

        growth.assert_not_quadratic(make, 1000, "pin.py differences() on two outputs of n lines", calibrate=True)

    def test_selftest_of_a_fully_ignored_output_is_not_quadratic(self) -> None:
        # every byte covered by --ignore: selftest has no byte to flip. At 580a26a it still tried every position, each
        # try copying and comparing the whole output (n tries of n bytes). Now it does no work per byte, so its time is the
        # fixed start-up and the bound is below linear (2.5 at 4 times the size; 580a26a measured 4.3 to 10.7 across runs, 5 ms per byte)
        def make(n: int):
            tmp = tempfile.TemporaryDirectory(prefix="kit-pin-growth-", ignore_cleanup_errors=True)
            self.addCleanup(tmp.cleanup)
            repo = Path(tmp.name)
            git_env.run_git("init", "-q", cwd=repo, check=True, capture_output=True)
            program = f"import sys; sys.stdout.write('x' * {n})"
            run = lambda *args: subprocess.run([sys.executable, str(PIN), *args], cwd=repo, capture_output=True,
                                               encoding="utf-8", errors="replace", timeout=300)
            done = run("record", "g", "--ignore", "(?s).+", "--", sys.executable, "-c", program)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

            def op() -> None:
                done = run("selftest", "g")
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)  # blind: everything is ignored
            return op

        growth.assert_not_quadratic(make, 2000, "pin.py selftest on n ignored bytes", repeats=2, bound=2.5)


if __name__ == "__main__":
    unittest.main()
