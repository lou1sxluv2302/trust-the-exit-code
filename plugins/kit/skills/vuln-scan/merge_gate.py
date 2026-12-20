"""merge_gate: decide whether a dependency pull request may merge, and merge it only with proof.

This is the only file in the kit allowed to run `gh pr merge`. Usage, from a checkout
of the pull request's branch:

    python merge_gate.py <pull request number>

Every condition is read or computed here; none is taken from the caller. `git`, `gh` and `osv-scanner` are found first, on
absolute PATH entries that are neither the current directory nor inside the repository (and on Windows with
NoDefaultCurrentDirectoryInExePath set), so a program planted in the pull request is never started. It refuses unless
all hold:
  - CLAUDE.md on origin/<default branch> (never the pull request's copy) exists, has no opt-out line (`Dependency PRs:
    no auto-merge`, any case) and has a `Check everything:` line with a backticked command. Both lines are read by one
    reader (`claude_lines`) that drops a byte order mark, any Unicode whitespace, blockquote marks, list markers (`-`,
    `*`, `+`, `1.`, `1)`) and task boxes (`[ ]`, `[x]`) before the text;
  - the local HEAD is the pull request's head commit and the working tree has no uncommitted change to tracked files;
  - every path in `git diff --raw -M <base commit> <head commit>` (both paths of a rename), read with submodules never
    ignored, is a dependency manifest or lockfile, matched case-sensitively on the file name in any directory, and none
    is a submodule (mode 160000);
  - every changed `package.json`, `composer.json`, `pyproject.toml` or `Cargo.toml` equals its base version outside its
    dependency declarations (JSON_DECLARATIONS, TOML_DECLARATIONS), compared as parsed data (a file that does not exist
    is empty; one that does not parse refuses), and no `Gemfile` changed (it is code); `requirements*.txt`, `go.mod`,
    `Pipfile` and lockfiles hold only dependencies;
  - the check command, run in the repository root through Git's bash on Windows (found next to git, never the WSL
    bash of System32; else `cmd /c`) or bash (else sh) elsewhere, exits 0;
  - the version step of every package is patch or minor, from all-packages scans of the base and head trees (below):
    below 1.0 a minor step counts as major, below 0.1 any step, and a version that is not plain numeric
    `MAJOR[.MINOR[.PATCH]]` counts as major. A package is a (lockfile, ecosystem, name) with the name compared as the
    ecosystem does (PyPI by PEP 503, others exactly). Every head version of a package needs a patch or minor step from
    a base version of it (a package new to a lockfile but in another base lockfile of its ecosystem steps from there);
    every base version needs a patch or minor successor in the same lockfile (a package gone from a lockfile is
    accepted); a package new everywhere is accepted only without a Finding; a pull request that adds or removes a
    whole lockfile is refused;
  - `gh pr checks` reports at least one check, none failed, was cancelled or is in an unknown state, at least one
    passed (skipped checks alone are not a pass), waiting up to 30 minutes while some are pending.
It then merges with the first allowed method (squash, merge, rebase), `--match-head-commit <head>` and `--delete-branch`,
never `--admin`. Exit 0 merged, 1 refused (the reason is printed), 2 could not run (no git, not in a checkout, no gh
outside the checkout, not signed in, not GitHub, no osv-scanner, no shell for the check command, a diff or a scan that
could not be read, a base commit or `origin/<default>` that is not fetched).

Environment, for tests: VULN_MERGE_WAIT_S (default 1800) and VULN_MERGE_POLL_S (default 30) set the check wait.
The base tree is a temporary detached worktree of the pull request's base commit, removed afterwards. The scans run the
sibling vuln_scan.py with --all-packages, which takes no lock and never touches the stored scan result; its exit 3
(no Findings, a broken Accepted finding) is a successful scan here.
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
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vuln_scan import REPOSITORY_LOCATING  # noqa: E402  (git is started without these)

SCAN = Path(__file__).resolve().with_name("vuln_scan.py")
OPT_OUT = "Dependency PRs: no auto-merge"
# What may stand before the text of a CLAUDE.md line: a blockquote `>`, a list marker (`-`, `*`, `+`, `1.`, `1)`) or a
# task box (`[ ]`, `[x]`), each followed by whitespace (a `>` need not be).
LINE_PREFIX = re.compile(r"(?:>|(?:[-*+]|\d+[.)]|\[[ xX]\])(?=\s|$))")
WAIT_S, POLL_S = 1800.0, 30.0
ALLOWED_NAMES = (
    "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "requirements*.txt", "pyproject.toml",
    "poetry.lock", "uv.lock", "Pipfile", "Pipfile.lock", "go.mod", "go.sum", "Cargo.toml", "Cargo.lock", "Gemfile",
    "Gemfile.lock", "composer.json", "composer.lock",
)
CHECK_LINE = re.compile(r"^Check everything:[^`\n]*`([^`\n]+)`")
VERSION = re.compile(r"^(\d+)(?:\.(\d+))?(?:\.(\d+))?$")


class Refused(Exception):
    """A condition is not met; the pull request stays open."""


class CouldNotRun(Exception):
    """The gate could not decide."""


def clean_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in REPOSITORY_LOCATING}
    if os.name == "nt":  # Windows looks in the current directory before PATH unless told not to
        env["NoDefaultCurrentDirectoryInExePath"] = "1"
    return env


def run(argv: list[str], cwd: Path | None = None, env: dict | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(argv, cwd=cwd, env={**clean_env(), **(env or {})}, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    except OSError as error:
        raise CouldNotRun(f"could not start {argv[0]}: {error}") from error


# --- programs: found on PATH, never in the checkout ------------------------------------------------------------------

HERE_DIR: list[Path] = []  # [current directory, repository root] once known: nothing found in them is started
TOOLS: dict[str, str] = {}  # name -> absolute path, resolved before any code of the pull request is run


def avoided(folder: Path) -> bool:
    """The current directory itself, or the repository root or anything below it."""
    current, root = (HERE_DIR + [None, None])[:2]
    return folder == current or (root is not None and (folder == root or root in folder.parents))


def found_outside(name: str) -> str | None:
    """The first `name` on an absolute PATH entry that is neither the current directory nor inside the repository root,
    by the real path of the entry and of the file (a relative or empty entry means the current directory). Windows
    tries the PATHEXT extensions."""
    extensions = [""]
    if os.name == "nt":
        listed = [e.lower() for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
        extensions = [""] + listed if Path(name).suffix.lower() in listed else listed
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        entry = entry.strip().strip('"')
        if not entry or not Path(entry).is_absolute() or avoided(Path(os.path.realpath(entry))):
            continue
        for extension in extensions:
            candidate = Path(entry) / (name + extension)
            if candidate.is_file() and (os.name == "nt" or os.access(candidate, os.X_OK)) \
                    and not avoided(Path(os.path.realpath(candidate)).parent):
                return str(candidate)
    return None


def tool(name: str) -> str:
    return TOOLS.get(name, name)


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return run([tool("git"), "-C", str(cwd), *args])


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

        def named(bucket: str) -> str:
            return ", ".join(f"{c.get('name')} ({c.get('state')})" for c in checks if c.get("bucket") == bucket)

        if named("fail"):
            raise Refused("check failed: " + named("fail"))
        if named("cancel"):
            raise Refused("check cancelled: " + named("cancel"))
        unknown = [c for c in checks if c.get("bucket") not in ("pass", "skipping", "pending")]
        if unknown:
            raise Refused("check in an unknown state: " + ", ".join(f"{c.get('name')} ({c.get('bucket')})" for c in unknown))
        pending = [c for c in checks if c.get("bucket") == "pending"]
        if not pending:
            if not any(c.get("bucket") == "pass" for c in checks):
                raise Refused("no check passed: the checks were skipped, so nothing proves the pull request is safe")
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


def claude_lines(text: str) -> list[str]:
    """The lines of CLAUDE.md as both readers see them: a byte order mark, any Unicode whitespace (no-break spaces
    included), blockquote marks, list markers and task boxes in front of the text are dropped, so an opt-out or a check
    line is read the same whatever Markdown shape it is written in."""
    lines = []
    for line in text.splitlines():
        while True:
            line = line.strip().lstrip("\ufeff").strip()
            found = LINE_PREFIX.match(line)
            if not found:
                break
            line = line[found.end():]
        lines.append(line)
    return lines


def check_command(text: str) -> str:
    lines = claude_lines(text)
    if any(line.casefold() == OPT_OUT.casefold() for line in lines):
        raise Refused(f"CLAUDE.md on the default branch says `{OPT_OUT}`: the owner merges this one")
    for line in lines:
        found = CHECK_LINE.match(line)
        if found:
            return found.group(1).strip()
    raise Refused("CLAUDE.md on the default branch has no `Check everything:` line with a backticked command")


def changed_paths(root: Path, base: str, head: str) -> tuple[list[str], list[str], list[tuple[str | None, str | None]]]:
    """(every path, the paths of submodules, (base path, head path) of every entry: None on the side where the file does
    not exist) of `git diff --raw -M base head`: both paths of a rename; a
    submodule is a path with mode 160000 on either side. Submodules are never ignored, whatever `.gitmodules`, the
    repository or the user's git config say."""
    done = git(root, "-c", "diff.ignoreSubmodules=none", "diff", "--raw", "-z", "-M", "--no-abbrev",
               "--ignore-submodules=none", base, head)
    if done.returncode != 0:
        raise CouldNotRun(f"cannot read the pull request's diff: {tail(done.stderr)} (fetch it: `git fetch origin`)")
    parts = done.stdout.split("\0")
    paths, submodules, pairs, i = [], [], [], 0
    while i < len(parts) and parts[i]:
        fields = parts[i].lstrip(":").split(" ")
        if not parts[i].startswith(":") or len(fields) < 5:
            raise CouldNotRun(f"cannot read the pull request's diff: unexpected line {parts[i][:80]!r}")
        these = parts[i + 1:i + 1 + (2 if fields[4][:1] == "R" else 1)]
        paths += these
        if "160000" in fields[:2]:
            submodules += these
        pairs.append((None if fields[4] == "A" else these[0], None if fields[4] == "D" else these[-1]))
        i += 1 + len(these)
    return paths, submodules, pairs


def check_files(files: list[str], submodules: list[str] = ()) -> None:
    if not files:
        raise Refused("the pull request has no changed files")
    if submodules:
        raise Refused("the pull request changes a submodule: " + ", ".join(submodules) + " (the owner reviews it)")
    off = [f for f in files if not any(fnmatch.fnmatchcase(f.rsplit("/", 1)[-1], p) for p in ALLOWED_NAMES)]
    if off:
        raise Refused("the pull request changes files that are not dependency manifests or lockfiles: "
                      + ", ".join(off) + " (the owner reviews code changes)")


# --- a changed manifest keeps everything outside its dependency declarations --------------------------------------

# Dependency declarations per manifest, as key paths; a `*` stands for any one key (a cfg of `target`, a group name).
JSON_DECLARATIONS = {
    "package.json": [("dependencies",), ("devDependencies",), ("optionalDependencies",), ("peerDependencies",),
                     ("peerDependenciesMeta",), ("bundleDependencies",), ("bundledDependencies",), ("overrides",),
                     ("resolutions",), ("pnpm", "overrides")],
    "composer.json": [("require",), ("require-dev",), ("conflict",), ("replace",), ("provide",)],
}
TOML_DECLARATIONS = {
    "pyproject.toml": [("project", "dependencies"), ("project", "optional-dependencies"), ("dependency-groups",),
                       ("tool", "poetry", "dependencies"), ("tool", "poetry", "dev-dependencies"),
                       ("tool", "poetry", "group", "*", "dependencies"), ("tool", "uv", "constraint-dependencies"),
                       ("tool", "uv", "override-dependencies"), ("tool", "pdm", "dev-dependencies")],
    "Cargo.toml": [("dependencies",), ("dev-dependencies",), ("build-dependencies",),
                   ("target", "*", "dependencies"), ("target", "*", "dev-dependencies"),
                   ("target", "*", "build-dependencies"), ("workspace", "dependencies"), ("patch",)],
}


MISSING = object()  # a key that one side does not have (None is a value in JSON)


def drop_declaration(data: object, path: tuple[str, ...]) -> None:
    if not isinstance(data, dict):
        return
    head, rest = path[0], path[1:]
    for key in (list(data) if head == "*" else [head]):
        if key in data:
            if rest:
                filled = bool(data[key])
                drop_declaration(data[key], rest)
                if filled and not data[key]:  # a table that held only declarations is gone, as if never written
                    del data[key]
            else:
                del data[key]


def parse_manifest(name: str, text: str | None) -> object:
    """The manifest as parsed data with its dependency declarations removed; a file that does not exist is empty."""
    if text is None:
        return {}
    json_kind = name in JSON_DECLARATIONS
    data = json.loads(text) if json_kind else tomllib.loads(text)
    for path in (JSON_DECLARATIONS if json_kind else TOML_DECLARATIONS)[name]:
        drop_declaration(data, path)
    return data


def differing_keys(before: object, after: object, prefix: str = "") -> list[str]:
    """Dotted paths of the keys that differ; a table present on one side only is listed by its keys."""
    if isinstance(before, dict) and isinstance(after, dict):
        return [k for key in sorted(set(before) | set(after))
                for k in differing_keys(before.get(key, MISSING), after.get(key, MISSING), f"{prefix}{key}.")]
    for table, other in ((before, after), (after, before)):
        if isinstance(table, dict) and other is MISSING:
            return differing_keys(table, {}, prefix) if table else [prefix.rstrip(".")]
    return [] if before == after else [prefix.rstrip(".")]


def show_blob(root: Path, sha: str, path: str | None) -> str | None:
    if path is None:
        return None
    shown = git(root, "show", f"{sha}:{path}")
    if shown.returncode != 0:
        raise CouldNotRun(f"cannot read {path} at {sha[:12]}: {tail(shown.stderr)} (fetch it: `git fetch origin`)")
    return shown.stdout


def check_manifests(root: Path, base: str, head: str, pairs: list[tuple[str | None, str | None]]) -> None:
    """Every changed manifest must equal its base version outside the dependency declarations, compared as parsed
    data (key order and whitespace do not count). A Gemfile is code, so a changed one never merges here."""
    problems = []
    for old, new in pairs:
        names = {p.rsplit("/", 1)[-1] for p in (old, new) if p}
        if "Gemfile" in names:
            problems.append(f"{new or old}: Gemfile is code (the owner reviews it)")
            continue
        if not names & (JSON_DECLARATIONS.keys() | TOML_DECLARATIONS.keys()):
            continue
        shown = new or old
        if len(names) != 1:  # a rename from or to another kind of file: nothing to compare key by key
            problems.append(f"{shown}: renamed between kinds of file ({', '.join(sorted(names))})")
            continue
        (name,) = names
        try:
            before, after = parse_manifest(name, show_blob(root, base, old)), parse_manifest(name, show_blob(root, head, new))
        except (ValueError, KeyError) as error:  # JSON and TOML errors, UnicodeDecodeError are ValueErrors
            problems.append(f"{shown}: cannot be read ({tail(str(error), 120)}), so a change outside its "
                            "dependency declarations cannot be ruled out")
            continue
        keys = differing_keys(before, after)
        if keys:
            problems.append(f"{shown}: changes outside the dependency declarations: " + ", ".join(keys[:10])
                            + (" ..." if len(keys) > 10 else ""))
    if problems:
        raise Refused("a manifest changes more than its dependencies:\n  " + "\n  ".join(problems))


def git_bash() -> str | None:
    """Git for Windows' bash, found from `git --exec-path` (<git>/mingw64/libexec/git-core): <git>/usr/bin/bash.exe or
    <git>/bin/bash.exe. Never the `bash.exe` of System32, which starts WSL."""
    out = run([tool("git"), "--exec-path"]).stdout.strip()
    if not out:
        return None
    for parent in Path(out).parents[:4]:
        for relative in ("usr/bin/bash.exe", "bin/bash.exe"):
            if (parent / relative).is_file():
                return str(parent / relative)
    return None


def shell_argv(command: str) -> list[str]:
    if os.name == "nt":
        bash = git_bash()
        cmd = found_outside("cmd")
        if not bash and not cmd:
            raise CouldNotRun("neither Git's bash nor cmd is on PATH, so the check command cannot run")
        return [bash, "-c", command] if bash else [cmd, "/c", command]
    shell = found_outside("bash") or found_outside("sh")
    if not shell:
        raise CouldNotRun("neither bash nor sh is on PATH, so the check command cannot run")
    return [shell, "-c", command]


def run_check_command(command: str, root: Path) -> None:
    done = run(shell_argv(command), cwd=root)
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
    done = run([sys.executable, str(SCAN), "--all-packages", "--json"], cwd=tree,
               env={"VULN_SCAN_OSV_SCANNER": tool("osv-scanner")})
    if done.returncode not in (0, 1, 3):  # 3: no Findings, only a broken Accepted finding; the packages are read as usual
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


Key = tuple[str, str, str]  # (lockfile, ecosystem, name as the ecosystem compares it)


def package_key(entry: dict) -> tuple[str, str]:
    """(ecosystem, name) of a scanned package or finding. PyPI names compare by PEP 503 (lower case, runs of `-_.` are
    one `-`); every other ecosystem compares names exactly."""
    ecosystem, name = str(entry.get("ecosystem", "")).lower(), str(entry.get("package"))
    return ecosystem, re.sub(r"[-_.]+", "-", name).lower() if ecosystem == "pypi" else name


def versions(data: dict) -> dict[Key, set[str]]:
    found: dict[Key, set[str]] = {}
    for p in data["packages"]:
        found.setdefault((str(p.get("path")), *package_key(p)), set()).add(str(p.get("version", "")))
    return found


def finding_keys(data: dict) -> set[Key]:
    return {(str(f.get("path")), *package_key(f)) for a in data.get("advisories") or [] for f in a.get("findings") or []}


def version_problems(base: dict, head: dict) -> list[str]:
    before, after, vulnerable = versions(base), versions(head), finding_keys(head)
    old_paths, new_paths = {k[0] for k in before}, {k[0] for k in after}
    elsewhere: dict[tuple[str, str], set[str]] = {}  # every base version of a package, in any lockfile of its ecosystem
    for (_, ecosystem, name), found in before.items():
        elsewhere.setdefault((ecosystem, name), set()).update(found)
    out = [f"{path}: the pull request adds this lockfile (a version step cannot be judged; the owner reviews it)"
           for path in sorted(new_paths - old_paths)]
    out += [f"{path}: the pull request removes this lockfile (a version step cannot be judged; the owner reviews it)"
            for path in sorted(old_paths - new_paths)]
    for key in sorted(after):
        path, ecosystem, name = key
        if path not in old_paths:
            continue
        if "" in after[key]:
            out.append(f"{name} in {path}: its version in the pull request cannot be determined")
            continue
        if key not in before:
            moved_from = elsewhere.get((ecosystem, name))
            if moved_from:  # not new: it was in another lockfile of the base, and its step is judged from there
                for version in sorted(after[key]):
                    reasons = [step_problem(old, version) for old in sorted(moved_from)]
                    if all(reasons):
                        out.append(f"{name} in {path}: moved here from another lockfile, {', '.join(sorted(moved_from))} "
                                   f"to {version}: {reasons[0]}")
            elif key in vulnerable:
                out.append(f"{name} in {path}: a new package that has a vulnerability finding")
            continue
        reported = len(out)
        for version in sorted(after[key] - before[key]):
            reasons = [step_problem(old, version) for old in sorted(before[key])]
            if all(reasons):
                out.append(f"{name} in {path}: {', '.join(sorted(before[key]))} to {version}: {reasons[0]}")
        for old in sorted(before[key]) if len(out) == reported else ():
            if all(step_problem(old, new) for new in after[key]):
                out.append(f"{name} in {path}: {old} has no patch or minor successor in the pull request "
                           f"(head has {', '.join(sorted(after[key]))})")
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


def resolve_tools() -> tuple[str, str, Path]:
    """Find git, gh and osv-scanner on PATH, outside the checkout, before any code of the pull request can run; return
    (gh, osv-scanner, repository root)."""
    if os.name == "nt":
        os.environ["NoDefaultCurrentDirectoryInExePath"] = "1"  # for the programs this process starts itself
    cwd = Path.cwd().resolve()
    # the root is not known before git runs: take the nearest folder above the current directory that has a `.git`
    guess = next((d for d in (cwd, *cwd.parents) if (d / ".git").exists()), None)
    HERE_DIR[:] = [cwd, guess] if guess else [cwd]
    first = found_outside("git")
    if not first:
        raise CouldNotRun("git is not installed")
    TOOLS["git"] = first
    top = git(Path.cwd(), "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        raise CouldNotRun("not inside a git checkout")
    root = Path(top.stdout.strip()).resolve()
    HERE_DIR[:] = [cwd, root]
    for name in ("git", "gh", "osv-scanner"):
        TOOLS.pop(name, None)
        found = found_outside(name)
        if not found:
            raise CouldNotRun({"git": "git is not installed outside the checkout",
                               "gh": "gh is not installed (https://cli.github.com)",
                               "osv-scanner": "osv-scanner is not installed (the scan script prints how to install it)"}[name])
        TOOLS[name] = found
    return TOOLS["gh"], TOOLS["osv-scanner"], root


def gate(number: str) -> str:
    gh, _, root = resolve_tools()
    if run([gh, "auth", "status"]).returncode != 0:
        raise CouldNotRun("gh is not authenticated: run `gh auth login`")
    repo = gh_json(gh, "repo", "view", "--json", "defaultBranchRef,squashMergeAllowed,mergeCommitAllowed,rebaseMergeAllowed")
    if not isinstance(repo, dict) or not (repo.get("defaultBranchRef") or {}).get("name"):
        raise CouldNotRun("`gh repo view` did not name the default branch")
    default = repo["defaultBranchRef"]["name"]
    command = check_command(claude_md(root, default))
    method = merge_method(repo)

    pr = gh_json(gh, "pr", "view", number, "--json", "headRefOid,baseRefOid")
    if not isinstance(pr, dict) or not pr.get("headRefOid") or not pr.get("baseRefOid"):
        raise CouldNotRun("`gh pr view` did not give the head and base commits")
    head_sha, base_sha = str(pr["headRefOid"]), str(pr["baseRefOid"])
    local = git(root, "rev-parse", "HEAD").stdout.strip()
    if local != head_sha:
        raise Refused(f"local HEAD {local[:12]} is not the pull request head {head_sha[:12]}: check out the pull request")
    if git(root, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        raise Refused("the working tree has uncommitted changes to tracked files, so the check would not test the pull request")
    paths, submodules, pairs = changed_paths(root, base_sha, head_sha)
    check_files(paths, submodules)
    check_manifests(root, base_sha, head_sha, pairs)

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
