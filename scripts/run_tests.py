#!/usr/bin/env python3
"""Run `unittest discover -s tests`, list every skip with its reason, and in strict mode fail on a skip nobody expected.

    python scripts/run_tests.py            same exit code as `python -m unittest discover -s tests`
    python scripts/run_tests.py --strict   also exit 1 when a skip reason is not in ALLOWED_SKIPS
    KIT_STRICT_SKIPS=1 python scripts/run_tests.py   the same as --strict (CI sets it in check.yml); 0 or unset is off,
                                                     any other value exits 2

CI uses strict mode so a tool that vanished from the runner (uvx, Chrome) fails the run instead of turning its tests
into skips. A reason must match an entry of this platform exactly; a reworded skip fails until the entry is updated.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Skips that are normal per platform (sys.platform), each reason exact. linux is the CI runner (ubuntu-latest): tests
# that need Windows. win32 is the owner's machine: the one test that needs a non-Windows //?/ reading. Read from real
# runs 2026-12-16 (uvx, bash and a browser were present on win32). Any other platform allows nothing.
ALLOWED_SKIPS = {
    "linux": {
        "extended-length prefixes only exist on Windows",  # tests/test_guard_hook.py
        "these path spellings only exist on Windows",  # tests/test_guard_hook.py
        "UNC loopback shares only exist on Windows",  # tests/test_guard_hook.py
        "Volume GUID paths only exist on Windows",  # tests/test_guard_hook.py
        "directory junctions are Windows-only",  # tests/test_kickoff_stage.py
    },
    "win32": {
        "on Windows //?/ is the extended-length prefix",  # tests/test_guard_hook.py
    },
}


def allowed_skips(platform: str = sys.platform) -> set[str]:
    return ALLOWED_SKIPS.get(platform, set())


def unexpected_skips(skipped: list[tuple[object, str]], allowed: set[str]) -> list[tuple[str, str]]:
    """The (test, reason) pairs whose reason is not allowed, by exact match."""
    return [(str(test), reason) for test, reason in skipped if reason not in allowed]


def strict_mode(argv: list[str], environ: dict[str, str]) -> bool:
    """--strict or KIT_STRICT_SKIPS=1 is on; unset or "0" is off. Any other value raises ValueError."""
    value = environ.get("KIT_STRICT_SKIPS")
    if value not in (None, "0", "1"):
        raise ValueError(f"KIT_STRICT_SKIPS={value!r} is not understood: use 0 (off) or 1 (on), or leave it unset")
    return "--strict" in argv or value == "1"


def main(argv: list[str]) -> int:
    try:
        strict = strict_mode(argv, dict(os.environ))
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    suite = unittest.TestLoader().discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    code = 0 if result.wasSuccessful() else 1
    for test, reason in result.skipped:
        print(f"SKIPPED {test}: {reason}", file=sys.stderr)
    if strict:
        bad = unexpected_skips(result.skipped, allowed_skips())
        for test, reason in bad:
            print(f"UNEXPECTED SKIP {test}: {reason}", file=sys.stderr)
        if bad:
            print(f"{len(bad)} skip(s) not in ALLOWED_SKIPS[{sys.platform!r}] (scripts/run_tests.py): CI must not skip these", file=sys.stderr)
            code = 1
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
