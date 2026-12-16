"""Fails when a commit between a base commit and HEAD carries a Claude attribution line.

Owner rule (since 2026-12-10): no commit or PR body here names Claude as author or links its session. A line (any case, leading
spaces allowed) is an attribution when it is `Co-Authored-By:` naming claude or anthropic, `Claude-Session:`, or contains
`Generated with [Claude Code]`. A `Co-Authored-By:` naming a person passes. Merge commits are checked like any other.
Base: `base_to_compare` (scripts/git_base.py, shared with check_version_bump.py) with env KIT_GUARD_BASE. With no base to compare
it prints that and passes; on a CI push event (GITHUB_EVENT_NAME=push) it fails, since a force push or a zero `before` would
otherwise check nothing. Fix: reword the commit (`git rebase -i`, or `git commit --amend` for the last one) before pushing.
Limit: commit messages only, not the PR body (written on GitHub). Exit 0 pass, 1 fail."""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from git_base import base_to_compare  # noqa: E402
from git_env import git_runner  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = (
    # an anthropic.com address, or a name that is "Claude" alone or followed by a model or product word
    # (a human named Claude Dupont passes)
    re.compile(r"^\s*co-authored-by:.*@anthropic\.com", re.IGNORECASE),
    re.compile(r"^\s*co-authored-by:\s*claude(\s+(opus|sonnet|haiku|fable|code)\b|\s*<|\s*$)", re.IGNORECASE),
    re.compile(r"^\s*claude-session:", re.IGNORECASE),
    # at the start of a line (after an optional emoji), so a subject that quotes the phrase passes
    re.compile(r"^\s*(\W\s*)?generated with \[claude code\]", re.IGNORECASE),
)
FIX = "reword the commit (git rebase -i, or git commit --amend for the last one) before pushing"


def offending_lines(message: str) -> list[str]:
    return [line.strip() for line in message.splitlines() if any(p.search(line) for p in PATTERNS)]


def check(repo: Path, environ: dict | None = None) -> tuple[bool, str]:
    """(passed, message)."""
    environ = os.environ if environ is None else environ
    run = git_runner(repo)
    try:
        head = run("rev-parse", "HEAD")
        base, how = base_to_compare(run, head, environ.get("KIT_GUARD_BASE"))
    except RuntimeError as error:
        return False, f"no base to compare with: {error}"
    if base is None:
        if environ.get("GITHUB_EVENT_NAME") == "push":
            return False, f"push event with no base to compare ({how}): cannot tell which commits are new"
        return True, how if how.startswith("nothing to compare") else f"nothing to compare ({how})"
    try:
        raw = run("log", "--format=%h%x1f%s%x1f%B%x1e", f"{base}..{head}")
    except RuntimeError as error:
        return False, str(error)
    entries = [e.strip("\n") for e in raw.split("\x1e") if e.strip()]
    problems = []
    for entry in entries:
        short, subject, body = entry.split("\x1f", 2)
        for line in offending_lines(body):
            problems.append(f"  {short} {subject}\n    {line}")
    if problems:
        return False, f"Claude attribution in commit messages since {base[:7]}:\n" + "\n".join(problems) + f"\nFix: {FIX}"
    return True, f"{len(entries)} commit(s) since {base[:7]} carry no Claude attribution ({how})"


def main() -> int:
    ok, message = check(ROOT)
    print(("ok: " if ok else "FAIL: ") + message, file=sys.stdout if ok else sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
