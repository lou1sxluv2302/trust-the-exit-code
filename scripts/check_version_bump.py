"""Fails when `plugins/kit` differs between a base commit and HEAD and plugin.json `version` did not go up.

Why: `claude plugin update` compares versions only, so a change to the kit without a bump leaves installs on their old copy.
Base: `choose_base` (scripts/git_base.py, shared with the tool-inputs test) with env KIT_GUARD_BASE (CI sets it: the push's
`event.before`, the pull request's base sha), else the merge-base with main. With no base to compare (HEAD is the pushed main
on a local run) it prints that and passes; on a CI push event (GITHUB_EVENT_NAME=push) it fails, since a force push or a zero
`before` would otherwise let anything through.
Limits: compares commits, not uncommitted edits; two branches that bump to the same version and merge one after the other turn
the second red (bump again). Exit 0 pass, 1 fail."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from git_base import choose_base  # noqa: E402
from git_env import run_git  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_JSON = "plugins/kit/.claude-plugin/plugin.json"
SEMVER = re.compile(r"\d+\.\d+\.\d+")
FIX = f"bump `version` in {PLUGIN_JSON}"


def git_runner(repo: Path):
    def run(*args: str) -> str:
        done = run_git("-C", str(repo), *args, capture_output=True)
        if done.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} failed: {done.stderr.decode('utf-8', 'replace').strip()}")
        return done.stdout.decode("utf-8", "replace").strip()
    return run


def version_at(run, ref: str) -> tuple[int, int, int]:
    import json
    try:
        text = run("show", f"{ref}:{PLUGIN_JSON}")
        version = json.loads(text)["version"]
    except (RuntimeError, ValueError, KeyError, TypeError) as error:
        raise RuntimeError(f"cannot read the `version` of {PLUGIN_JSON} at {ref[:12]}: {error}") from error
    if not isinstance(version, str) or not SEMVER.fullmatch(version):
        raise RuntimeError(f"`version` of {PLUGIN_JSON} at {ref[:12]} is {version!r}, not MAJOR.MINOR.PATCH")
    return tuple(int(part) for part in version.split("."))  # type: ignore[return-value]


def check(repo: Path, environ: dict | None = None) -> tuple[bool, str]:
    """(passed, message)."""
    environ = os.environ if environ is None else environ
    run = git_runner(repo)
    try:
        head = run("rev-parse", "HEAD")
        base, how = choose_base(run, head, environ.get("KIT_GUARD_BASE"))
    except RuntimeError as error:
        return False, f"no base to compare with: {error}"
    if base is None:
        if environ.get("GITHUB_EVENT_NAME") == "push":
            return False, f"push event with no base to compare ({how}): cannot tell whether plugins/kit changed"
        return True, f"nothing to compare ({how})"
    done = run_git("-C", str(repo), "diff", "--quiet", base, "HEAD", "--", "plugins/kit", capture_output=True)
    if done.returncode == 0:
        return True, f"plugins/kit unchanged since {base[:7]} ({how})"
    if done.returncode != 1:
        return False, f"git diff {base[:7]} HEAD failed (exit {done.returncode}): {done.stderr.decode('utf-8', 'replace').strip()}"
    try:
        paths = run("diff", "--name-only", base, "HEAD", "--", "plugins/kit").splitlines()
        old, new = version_at(run, base), version_at(run, head)
    except RuntimeError as error:
        return False, str(error)
    shown = ", ".join(paths[:5]) + (f" and {len(paths) - 5} more" if len(paths) > 5 else "")
    fmt = lambda v: ".".join(map(str, v))  # noqa: E731
    if new > old:
        return True, f"plugins/kit changed since {base[:7]} and version went {fmt(old)} -> {fmt(new)} ({how})"
    return False, (f"plugins/kit changed since {base[:7]} ({shown}) but version is {fmt(new)}, not above {fmt(old)}: {FIX}")


def main() -> int:
    ok, message = check(ROOT)
    print(("ok: " if ok else "FAIL: ") + message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
