"""merge_gate: decide whether a dependency pull request may merge, and merge it only with proof.

This is the only file in the kit allowed to run `gh pr merge` (scripts/check_kit.py enforces it). Usage, from a checkout
of the pull request's branch:

    python merge_gate.py <pull request number>

Every condition is read or computed here; none is taken from the caller. It refuses unless all hold:
  - CLAUDE.md on origin/<default branch> (never the pull request's copy) exists, has no line exactly
    `Dependency PRs: no auto-merge`, and has a `Check everything:` line with a backticked command;
  - the local HEAD is the pull request's head commit and the working tree has no uncommitted change to tracked files;
  - every file the pull request changes is a dependency manifest or lockfile (any directory);
  - the check command, run here through bash (else `cmd /c`), exits 0;
  - the version step of every package is patch or minor, from all-packages scans of the base and head trees (below):
    below 1.0 a minor step counts as major, below 0.1 any step, and a version that is not plain numeric
    `MAJOR[.MINOR[.PATCH]]` counts as major; a new package is accepted only without a Finding; a removed one is accepted;
  - `gh pr checks` reports at least one check and every check passes, waiting up to 30 minutes while some are pending.
It then merges with the first allowed method (squash, merge, rebase), `--match-head-commit <head>` and `--delete-branch`,
never `--admin`. Exit 0 merged, 1 refused (the reason is printed), 2 could not run (no gh, not signed in, not GitHub, no
osv-scanner, a scan that could not run).

Environment, for tests: VULN_MERGE_WAIT_S (default 1800) and VULN_MERGE_POLL_S (default 30) set the check wait.
The base tree is a temporary detached worktree of the pull request's base commit, removed afterwards. The scans run the
sibling vuln_scan.py with --all-packages, which takes no lock and never touches the stored scan result.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCAN = Path(__file__).resolve().with_name("vuln_scan.py")
OPT_OUT = "Dependency PRs: no auto-merge"
WAIT_S, POLL_S = 1800.0, 30.0
REPOSITORY_LOCATING = (  # git is started without these, as scripts/git_env.py does (this file imports nothing from there)
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
)
ALLOWED_NAMES = (
    "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "requirements*.txt", "pyproject.toml",
    "poetry.lock", "uv.lock", "Pipfile", "Pipfile.lock", "go.mod", "go.sum", "Cargo.toml", "Cargo.lock", "Gemfile",
    "Gemfile.lock", "composer.json", "composer.lock",
)
CHECK_LINE = re.compile(r"^\s*(?:[-*+]\s+)?Check everything:[^`\n]*`([^`\n]+)`")
VERSION = re.compile(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?$")


class Refused(Exception):
    """A condition is not met; the pull request stays open."""


class CouldNotRun(Exception):
    """The gate could not decide."""


def clean_env() -> dict:
    return {k: v for k, v in os.environ.items() if k not in REPOSITORY_LOCATING}


def run(argv: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, cwd=cwd, env=clean_env(), capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
    except OSError as error:
        raise CouldNotRun(f"could not start {argv[0]}: {error}") from error


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return run(["git", "-C", str(cwd), *args])


def tail(text: str, n: int = 400) -> str:
    return text.strip()[-n:]


# --- gh ------------------------------------------------------------------------------------------------------------

def gh_json(gh: str, *args: str) -> object:
    done = run([gh, *args])
    if done.returncode != 0:
        raise CouldNotRun(f"`gh {' '.join(args[:2])}` failed: {tail(done.stderr) or tail(done.stdout)}")
    try:
        return json.loads(done.stdout)
    except ValueError as error:
        raise CouldNotRun(f"`gh {' '.join(args[:2])}` printed unreadable output: {error}") from error


def check_buckets(gh: str, number: str) -> list[dict]:
    """The pull request's checks as `gh pr checks --json` lists them; it exits 8 while some are pending, 1 on failure."""
    done = run([gh, "pr", "checks", number, "--json", "name,state,bucket"])
    try:
        data = json.loads(done.stdout)
    except ValueError:
        if "no checks reported" in (done.stderr + done.stdout).lower():
            return []
        raise CouldNotRun(f"`gh pr checks` printed unreadable output (exit {done.returncode}): "
                          f"{tail(done.stderr) or tail(done.stdout)}") from None
    if not isinstance(data, list):
        raise CouldNotRun("`gh pr checks` did not print a list")
    return [c for c in data if isinstance(c, dict)]


def wait_for_checks(gh: str, number: str) -> None:
    try:
        wait = float(os.environ.get("VULN_MERGE_WAIT_S", WAIT_S))
        poll = float(os.environ.get("VULN_MERGE_POLL_S", POLL_S))
    except ValueError:
        wait, poll = WAIT_S, POLL_S
    deadline = time.monotonic() + wait
    while True:
        checks = check_buckets(gh, number)
        if not checks:
            raise Refused("no checks reported on the pull request: nothing proves it is safe")
        bad = [c for c in checks if c.get("bucket") in ("fail", "cancel")]
        if bad:
            raise Refused("check failed: " + ", ".join(f"{c.get('name')} ({c.get('state')})" for c in bad))
        pending = [c for c in checks if c.get("bucket") == "pending"]
        unknown = [c for c in checks if c.get("bucket") not in ("pass", "skipping", "pending")]
        if unknown:
            raise Refused("check in an unknown state: " + ", ".join(f"{c.get('name')} ({c.get('bucket')})" for c in unknown))
        if not pending:
            return
        if time.monotonic() >= deadline:
            raise Refused(f"checks still pending after {wait:g} seconds: " + ", ".join(str(c.get("name")) for c in pending))
        time.sleep(max(0.0, min(poll, deadline - time.monotonic())))


# --- CLAUDE.md, files, check command -----------------------------------------------------------------------------

def claude_md(root: Path, default: str) -> str:
    ref = f"origin/{default}"
    if git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode != 0:
        raise CouldNotRun(f"{ref} is not known here: run `git fetch origin {default}` first")
    shown = git(root, "show", f"{ref}:CLAUDE.md")
    if shown.returncode != 0:
        raise Refused("local mode: no auto-merge (no CLAUDE.md on the default branch, so no opt-out line and no "
                      "check command to trust)")
    return shown.stdout


def check_command(text: str) -> str:
    for line in text.splitlines():
        if line.rstrip("\r") == OPT_OUT:
            raise Refused(f"CLAUDE.md on the default branch says `{OPT_OUT}`: the owner merges this one")
    for line in text.splitlines():
        found = CHECK_LINE.match(line)
        if found:
            return found.group(1).strip()
    raise Refused("CLAUDE.md on the default branch has no `Check everything:` line with a backticked command")


def check_files(files: list[str]) -> None:
    if not files:
        raise Refused("the pull request has no changed files")
    off = [f for f in files if not any(fnmatch.fnmatchcase(f.rsplit("/", 1)[-1], p) for p in ALLOWED_NAMES)]
    if off:
        raise Refused("the pull request changes files that are not dependency manifests or lockfiles: "
                      + ", ".join(off) + " (the owner reviews code changes)")


def run_check_command(command: str, root: Path) -> None:
    bash = shutil.which("bash")
    argv = [bash, "-c", command] if bash else ["cmd", "/c", command]
    done = run(argv, cwd=root)
    if done.returncode != 0:
        raise Refused(f"the check command failed (exit {done.returncode}): `{command}`\n"
                      + tail(done.stdout + done.stderr, 800))


# --- version step --------------------------------------------------------------------------------------------------

def parse_version(text: str) -> tuple[int, int, int] | None:
    found = VERSION.match(text)
    return None if not found else tuple(int(p or 0) for p in found.groups())  # type: ignore[return-value]


def step_problem(before: str, after: str) -> str | None:
    """Why the step from `before` to `after` is not patch or minor, or None when it is."""
    if before == after:
        return None
    b, a = parse_version(before), parse_version(after)
    if b is None or a is None:
        return "a version that does not follow numeric MAJOR.MINOR.PATCH counts as a major step"
    if a == b:
        return None
    if a < b:
        return "a downgrade counts as a major step"
    if a[0] != b[0]:
        return "a major step"
    if b[0] == 0 and b[1] == 0:
        return "below 0.1 any step counts as a major step"
    if b[0] == 0 and a[1] != b[1]:
        return "below 1.0 a minor step counts as a major step"
    return None


def scan_tree(tree: Path) -> dict:
    done = run([sys.executable, str(SCAN), "--all-packages", "--json"], cwd=tree)
    if done.returncode not in (0, 1):
        try:  # the scan prints its reason as JSON on stdout (--json) or on stderr
            why = json.loads(done.stdout).get("reason", "")
        except (ValueError, AttributeError):
            why = ""
        raise CouldNotRun(f"not scanned: {why or tail(done.stderr) or tail(done.stdout)} (scan of {tree}, exit {done.returncode})")
    try:
        data = json.loads(done.stdout)
        packages = data["packages"]
        if not isinstance(packages, list):
            raise TypeError("packages is not a list")
    except (ValueError, KeyError, TypeError) as error:
        raise CouldNotRun(f"the scan of {tree} printed unreadable output: {error}") from error
    return data


def versions(data: dict) -> dict[tuple[str, str], set[str]]:
    found: dict[tuple[str, str], set[str]] = {}
    for p in data["packages"]:
        found.setdefault((str(p.get("path")), str(p.get("package"))), set()).add(str(p.get("version", "")))
    return found


def finding_keys(data: dict) -> set[tuple[str, str]]:
    return {(str(f.get("path")), str(f.get("package"))) for a in data.get("advisories") or [] for f in a.get("findings") or []}


def version_problems(base: dict, head: dict) -> list[str]:
    before, after, vulnerable = versions(base), versions(head), finding_keys(head)
    out = []
    for key in sorted(after):
        path, name = key
        if "" in after[key]:
            out.append(f"{name} in {path}: its version in the pull request cannot be determined")
            continue
        if key not in before:
            if key in vulnerable:
                out.append(f"{name} in {path}: a new package that has a vulnerability finding")
            continue
        for version in sorted(after[key] - before[key]):
            reasons = [step_problem(old, version) for old in sorted(before[key])]
            if all(reasons):
                out.append(f"{name} in {path}: {', '.join(sorted(before[key]))} to {version}: {reasons[0]}")
    return out


def with_base_worktree(root: Path, base_sha: str, work) -> object:
    parent = Path(tempfile.mkdtemp(prefix="merge-gate-"))
    tree = parent / "base"
    try:
        added = git(root, "worktree", "add", "--detach", str(tree), base_sha)
        if added.returncode != 0:
            raise CouldNotRun(f"cannot check out the base commit {base_sha[:12]}: {tail(added.stderr)} "
                              "(fetch it: `git fetch origin`)")
        try:
            return work(tree)
        finally:
            if git(root, "worktree", "remove", str(tree)).returncode != 0:
                git(root, "worktree", "remove", "--force", str(tree))
            git(root, "worktree", "prune")
    finally:
        shutil.rmtree(parent, ignore_errors=True)


# --- the gate ------------------------------------------------------------------------------------------------------

def merge_method(repo: dict) -> str:
    for key, flag in (("squashMergeAllowed", "--squash"), ("mergeCommitAllowed", "--merge"),
                      ("rebaseMergeAllowed", "--rebase")):
        if repo.get(key):
            return flag
    raise Refused("the repository allows no merge method (squash, merge commit or rebase)")


def gate(number: str) -> str:
    gh, scanner = shutil.which("gh"), shutil.which("osv-scanner")
    if not gh:
        raise CouldNotRun("gh is not installed (https://cli.github.com)")
    if run([gh, "auth", "status"]).returncode != 0:
        raise CouldNotRun("gh is not authenticated: run `gh auth login`")
    if not scanner:
        raise CouldNotRun("osv-scanner is not installed (the scan script prints how to install it)")
    top = git(Path.cwd(), "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        raise CouldNotRun("not inside a git checkout")
    root = Path(top.stdout.strip())
    repo = gh_json(gh, "repo", "view", "--json", "defaultBranchRef,squashMergeAllowed,mergeCommitAllowed,rebaseMergeAllowed")
    if not isinstance(repo, dict) or not (repo.get("defaultBranchRef") or {}).get("name"):
        raise CouldNotRun("`gh repo view` did not name the default branch")
    default = repo["defaultBranchRef"]["name"]
    command = check_command(claude_md(root, default))
    method = merge_method(repo)

    pr = gh_json(gh, "pr", "view", number, "--json", "headRefOid,baseRefOid,files")
    if not isinstance(pr, dict) or not pr.get("headRefOid") or not pr.get("baseRefOid"):
        raise CouldNotRun("`gh pr view` did not give the head and base commits")
    head_sha, base_sha = str(pr["headRefOid"]), str(pr["baseRefOid"])
    local = git(root, "rev-parse", "HEAD").stdout.strip()
    if local != head_sha:
        raise Refused(f"local HEAD {local[:12]} is not the pull request head {head_sha[:12]}: check out the pull request")
    if git(root, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        raise Refused("the working tree has uncommitted changes to tracked files, so the check would not test the pull request")
    check_files([str(f.get("path", "")) for f in pr.get("files") or [] if isinstance(f, dict)])

    run_check_command(command, root)

    head_scan = scan_tree(root)
    base_scan = with_base_worktree(root, base_sha, scan_tree)
    problems = version_problems(base_scan, head_scan)  # type: ignore[arg-type]
    if problems:
        raise Refused("the version step is not patch or minor:\n  " + "\n  ".join(problems))

    wait_for_checks(gh, number)

    merged = run([gh, "pr", "merge", number, method, "--match-head-commit", head_sha, "--delete-branch"])
    if merged.returncode != 0:
        raise Refused(f"the merge call failed: {tail(merged.stderr) or tail(merged.stdout)}")
    return f"merged pull request {number} ({method.lstrip('-')}) at {head_sha[:12]}"


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) != 2 or not argv[1].isdigit():
        print("usage: merge_gate.py <pull request number>", file=sys.stderr)
        return 2
    try:
        print("merge_gate: " + gate(argv[1]))
        return 0
    except Refused as why:
        print(f"merge_gate: refused: {why}")
        return 1
    except CouldNotRun as why:
        print(f"merge_gate: could not run: {why}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
