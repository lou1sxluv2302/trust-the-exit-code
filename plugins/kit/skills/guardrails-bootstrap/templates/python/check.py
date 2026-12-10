"""One command that runs every deterministic check. Save as tools/check.py; run `python -m tools.check`.

CI runs the same command, so local green means CI green. Add a step here, not in CI only.
"""
from __future__ import annotations

import subprocess
import sys

STEPS = [
    ("lint", ["ruff", "check", "."]),
    ("format", ["ruff", "format", "--check", "."]),
    ("types", ["pyright"]),
    ("imports", ["lint-imports"]),
    ("dead code", ["vulture", "app", "--min-confidence", "80"]),
]
SLOW_STEPS = [
    ("tests", [sys.executable, "-m", "pytest"]),
]


def main() -> int:
    steps = STEPS + ([] if "--fast" in sys.argv else SLOW_STEPS)
    failed = []
    for name, cmd in steps:
        print(f"== {name}: {' '.join(cmd)}", flush=True)
        if subprocess.run(cmd).returncode != 0:
            failed.append(name)
    print("check: OK" if not failed else f"check: FAILED {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
