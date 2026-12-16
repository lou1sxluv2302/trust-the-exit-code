#!/usr/bin/env python3
"""Run `unittest discover -s tests`, list every skip with its reason, and in strict mode fail on a skip nobody expected.

    python scripts/run_tests.py            same exit code as `python -m unittest discover -s tests`
    python scripts/run_tests.py --strict   also exit 1 when a skip reason is not in ALLOWED_SKIPS
    KIT_STRICT_SKIPS=1 python scripts/run_tests.py   the same as --strict (CI sets it in check.yml)

CI uses strict mode so a tool that vanished from the runner (uvx, Chrome) fails the run instead of turning its tests
into skips. A reason must match an entry exactly; a reworded skip fails until the entry is updated.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Skips that are normal on the CI runner (ubuntu-latest): the test needs Windows. Read from the tests 2026-12-16.
ALLOWED_SKIPS = {
    "extended-length prefixes only exist on Windows",  # tests/test_guard_hook.py
    "these path spellings only exist on Windows",  # tests/test_guard_hook.py
    "UNC loopback shares only exist on Windows",  # tests/test_guard_hook.py
    "Volume GUID paths only exist on Windows",  # tests/test_guard_hook.py
    "directory junctions are Windows-only",  # tests/test_kickoff_stage.py
}


def unexpected_skips(skipped: list[tuple[object, str]], allowed: set[str] | dict[str, str] = ALLOWED_SKIPS) -> list[tuple[str, str]]:
    """The (test, reason) pairs whose reason is not allowed, by exact match."""
    return [(str(test), reason) for test, reason in skipped if reason not in allowed]


def main(argv: list[str]) -> int:
    strict = "--strict" in argv or os.environ.get("KIT_STRICT_SKIPS") == "1"
    suite = unittest.TestLoader().discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    code = 0 if result.wasSuccessful() else 1
    for test, reason in result.skipped:
        print(f"SKIPPED {test}: {reason}", file=sys.stderr)
    if strict:
        bad = unexpected_skips(result.skipped)
        for test, reason in bad:
            print(f"UNEXPECTED SKIP {test}: {reason}", file=sys.stderr)
        if bad:
            print(f"{len(bad)} skip(s) not in ALLOWED_SKIPS (scripts/run_tests.py): CI must not skip these", file=sys.stderr)
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
