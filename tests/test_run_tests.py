"""The strict-skip decision of scripts/run_tests.py: an allowed reason passes, anything else fails."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_tests  # noqa: E402

ALLOWED = {"needs Windows"}


class UnexpectedSkipsTest(unittest.TestCase):
    def test_allowed_reason_passes(self) -> None:
        self.assertEqual(run_tests.unexpected_skips([("t", "needs Windows")], ALLOWED), [])

    def test_unknown_reason_fails(self) -> None:
        self.assertEqual(run_tests.unexpected_skips([("t", "uvx is not installed")], ALLOWED), [("t", "uvx is not installed")])

    def test_typo_in_an_allowed_reason_fails(self) -> None:
        self.assertEqual(len(run_tests.unexpected_skips([("t", "needs Windows.")], ALLOWED)), 1)
        self.assertEqual(len(run_tests.unexpected_skips([("t", "needs windows")], ALLOWED)), 1)

    def test_a_prefix_of_an_allowed_reason_fails(self) -> None:
        self.assertEqual(len(run_tests.unexpected_skips([("t", "needs")], ALLOWED)), 1)

    def test_only_the_unknown_ones_are_returned(self) -> None:
        got = run_tests.unexpected_skips([("a", "needs Windows"), ("b", "no Chrome/Edge found")], ALLOWED)
        self.assertEqual(got, [("b", "no Chrome/Edge found")])

    def test_the_real_allowlist_has_no_tool_skips(self) -> None:
        for reason in run_tests.ALLOWED_SKIPS:
            self.assertNotRegex(reason, r"uvx|Chrome|Edge|bash")


if __name__ == "__main__":
    unittest.main()
