"""Runs the frontmatter fuzz (`gen_frontmatter_fixture.py --fuzz 3000 --seed 7`, and a second seed taken from HEAD) when the
reader may have changed, and says why when it skips.

Why: CLAUDE.md asks for the fuzz before any change to the frontmatter reader (a reader that accepted what YAML rejects came back
four times in one review). CI could not run it by hand; this runs it there, only when `scripts/check_kit.py` or
`scripts/gen_frontmatter_fixture.py` differ between the base and HEAD, or when there is no base (run rather than skip).
Base: `base_to_compare` (scripts/git_base.py) with env KIT_GUARD_BASE. Needs PyYAML (CI pins `pyyaml==6.0.3`); about a minute per
3000 trees. Local use: `python scripts/fuzz_if_reader_changed.py` (compares with main; `--force` runs without comparing).
Exit 0 pass or skipped, 1 a fuzz failure or crash."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from git_base import base_to_compare  # noqa: E402
from git_env import git_runner, run_git  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
READER_FILES = ("scripts/check_kit.py", "scripts/gen_frontmatter_fixture.py")
COUNT = 3000
FIXED_SEED = 7


def head_seed(head: str) -> int:
    """A deterministic second seed from HEAD: the first 7 hex digits as a number (a new commit, a new seed)."""
    return int(head[:7], 16)


def decide(repo: Path, environ: dict | None = None) -> tuple[bool, str]:
    """(run the fuzz, why). No base, or a git failure, runs it."""
    environ = os.environ if environ is None else environ
    run = git_runner(repo)
    try:
        head = run("rev-parse", "HEAD")
        base, how = base_to_compare(run, head, environ.get("KIT_GUARD_BASE"))
    except RuntimeError as error:
        return True, f"running: no base to compare with ({error})"
    if base is None:
        return True, f"running: no base to compare with ({how})"
    done = run_git("-C", str(repo), "diff", "--quiet", base, "HEAD", "--", *READER_FILES, capture_output=True)
    if done.returncode == 0:
        return False, f"skipping: {', '.join(READER_FILES)} unchanged since {base[:7]} ({how})"
    if done.returncode != 1:
        return True, f"running: git diff {base[:7]} HEAD failed (exit {done.returncode})"
    return True, f"running: the reader changed since {base[:7]} ({how})"


def fuzz(seed: int) -> tuple[bool, str]:
    start = time.time()
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "gen_frontmatter_fixture.py"), "--fuzz", str(COUNT), "--seed", str(seed)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = (done.stdout + done.stderr).strip()
    print(f"seed {seed}: exit {done.returncode}, {time.time() - start:.0f}s\n{out}")
    match = re.search(r"\bfailures (\d+)", done.stdout)
    if done.returncode != 0 or not match or match.group(1) != "0":
        return False, f"seed {seed}: the fuzz failed (exit {done.returncode}, failures {match.group(1) if match else 'not printed'})"
    return True, ""


def main(argv: list[str]) -> int:
    if "--force" in argv:
        go, why = True, "running: --force"
    else:
        go, why = decide(ROOT)
    print(why)
    if not go:
        return 0
    try:
        head = git_runner(ROOT)("rev-parse", "HEAD")
        seeds = [FIXED_SEED, head_seed(head)]
    except RuntimeError:
        seeds = [FIXED_SEED]
    for seed in dict.fromkeys(seeds):
        ok, message = fuzz(seed)
        if not ok:
            print("FAIL: " + message, file=sys.stderr)
            return 1
    print("ok: fuzz failures 0 for seeds " + ", ".join(map(str, dict.fromkeys(seeds))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
