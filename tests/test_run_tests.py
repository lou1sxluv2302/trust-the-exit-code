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
        for reasons in run_tests.ALLOWED_SKIPS.values():
            for reason in reasons:
                self.assertNotRegex(reason, r"uvx|Chrome|Edge|bash")


class AllowedSkipsPerPlatformTest(unittest.TestCase):
    def test_each_platform_gets_its_own_reasons(self) -> None:
        self.assertIn("directory junctions are Windows-only", run_tests.allowed_skips("linux"))
        self.assertNotIn("directory junctions are Windows-only", run_tests.allowed_skips("win32"))
        self.assertIn("on Windows //?/ is the extended-length prefix", run_tests.allowed_skips("win32"))
        self.assertNotIn("on Windows //?/ is the extended-length prefix", run_tests.allowed_skips("linux"))

    def test_an_unknown_platform_allows_nothing(self) -> None:
        self.assertEqual(run_tests.allowed_skips("plan9"), set())

    def test_default_is_this_platform(self) -> None:
        self.assertEqual(run_tests.allowed_skips(), run_tests.ALLOWED_SKIPS.get(sys.platform, set()))


class StrictModeTest(unittest.TestCase):
    def test_unset_and_zero_are_off(self) -> None:
        self.assertFalse(run_tests.strict_mode([], {}))
        self.assertFalse(run_tests.strict_mode([], {"KIT_STRICT_SKIPS": "0"}))

    def test_one_and_the_flag_are_on(self) -> None:
        self.assertTrue(run_tests.strict_mode([], {"KIT_STRICT_SKIPS": "1"}))
        self.assertTrue(run_tests.strict_mode(["--strict"], {}))
        self.assertTrue(run_tests.strict_mode(["--strict"], {"KIT_STRICT_SKIPS": "0"}))

    def test_any_other_value_is_an_error_naming_the_accepted_ones(self) -> None:
        for value in ("true", "yes", "", "2", "1 "):
            with self.assertRaisesRegex(ValueError, r"use 0 \(off\) or 1 \(on\)"):
                run_tests.strict_mode([], {"KIT_STRICT_SKIPS": value})


if __name__ == "__main__":
    unittest.main()
