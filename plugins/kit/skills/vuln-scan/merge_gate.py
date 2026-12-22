"""merge_gate: decide whether a dependency pull request is safe to merge, and report the verdict. It never merges.

The owner merges by hand after a `mergeable` verdict; no file in the kit runs a merge of any kind (the pull request
command, the API, GraphQL, auto-merge). Usage, from a checkout of the pull request's branch:

    python merge_gate.py <pull request number>

Every condition is read or computed here; none is taken from the caller. `git`, `gh` and `osv-scanner` are found first, on
absolute PATH entries that are neither the current directory nor inside the repository (and on Windows with
NoDefaultCurrentDirectoryInExePath set), so a program planted in the pull request is never started. It reports `refused` with every reason
unless all hold:
  - CLAUDE.md on origin/<default branch> (never the pull request's copy) exists, has no opt-out line (`Dependency PRs:
    no auto-merge`, any case) and has a `Check everything:` line with a backticked command. Both lines are read by one
    reader (`claude_lines`) that drops a byte order mark, any Unicode whitespace, blockquote marks, list markers (`-`,
    `*`, `+`, `1.`, `1)`) and task boxes (`[ ]`, `[x]`) before the text;
  - the local HEAD is the pull request's head commit and the working tree has no uncommitted change to tracked files
    (both checked again after the check command, which is code of the repository and can move HEAD or rewrite files);
  - the pull request comes from a branch of this repository (`isCrossRepository` false, never a fork) and was opened by
    Dependabot or Renovate or sits on a branch that starts with `deps/`; a field that is missing or of another type
    refuses;
  - every path in `git diff --raw -M <base commit> <head commit>` (both paths of a rename), read with submodules never
    ignored, is a dependency manifest or lockfile, matched case-sensitively on the file name in any directory, and none
    is a submodule (mode 160000);
  - only three kinds of file can merge: `package.json` with `package-lock.json`, `pyproject.toml` with `uv.lock`, and
    `requirements*.txt` (`JUDGED_NAMES`). A pull request that touches any other dependency file (`UNJUDGED_NAMES`: Cargo,
    Poetry, Pipfile, Composer, Go modules, Gemfile, yarn, pnpm) refuses naming the file, and so does an added or
    renamed manifest or lockfile. A `[tool.poetry]` table is no declaration, so a Poetry pin never gets a `mergeable` verdict here;
  - default deny: the pull request's only effect is changing version numbers. A manifest is compared as parsed data
    (`package.json`, `pyproject.toml`) or by lines (`requirements*.txt`) and equals its base once every version
    specifier is masked, so adding, removing or renaming a package, any change to extras, markers, aliases, dist-tags,
    a comment of a requirements file, or a source such as `file:`, git, a URL, `path`, `-e`, `--index-url`, refuses. A
    version specifier is what the ecosystem's own tool reads as a registry version: for npm what npm-package-arg types
    as `version` or `range` (`1abc`, `1.2.3.4`, `v1x`, `1e3` and a number part of 16 digits or more are dist-tags), for
    pip and uv a list of comparators over ASCII digits; a name that ends in an archive extension of pip, npm or uv
    (`.tgz`, `.tbz`, `.tar.lz` ...) is a file and never one. A leading UTF-8 byte order mark of a manifest is dropped on
    both sides, as npm, pip and uv do. A lockfile entry is compared whole, field by field, with its base entry
    (the table in the comment above `MASKED_FIELDS` says what may differ, per kind; `MASKED_FIELDS` holds the field names, except npm's
    `version`, `integrity` and `resolved`, which `npm_fields` handles): the project's own entry (`packages[""]`, the
    `editable` or `virtual` package) and every entry whose version did not change equal their base in every field once
    version numbers are masked; an entry whose version changed differs only in the fields that move with the version
    (npm `version`, `integrity`, the version part of `resolved`; uv `version` and the version, hash, size and upload
    time of its files) and its dependency lists may gain names; a field the gate does not know counts as a change, and
    the top-level keys of a lockfile equal their base. A changed entry needs a registry source; an entry new to the
    lockfile uses only its ecosystem's canonical registry URL.
    Known limitation: the gate is offline, so it cannot read the dependency list the registry has for a new version, and
    a lockfile-only pull request that bumps a package and invents a dependency under it (a real package of the canonical
    registry) is not detected. The origin rule above limits who can open such a pull request;
  - the check command, run in the repository root through Git's bash on Windows (found next to git, never the WSL
    bash of System32; else `cmd /c`) or bash (else sh) elsewhere, exits 0. It is code of the repository, so it runs
    last, after every other judgement is made, and only when nothing else refused; its result only adds a reason, and
    HEAD and the tracked files are checked again after it;
  - the version step of every package is patch or minor, from all-packages scans of the base and head commits as committed (below):
    below 1.0 a minor step counts as major, below 0.1 any step, and a version that is not plain numeric
    `MAJOR[.MINOR[.PATCH]]` counts as major. A package is a (lockfile, ecosystem, name) with the name compared as the
    ecosystem does (PyPI by PEP 503, others exactly). A package of a base lockfile that is not in the same head lockfile
    refuses (a swap for another name, a removal, a move to another lockfile). A package new to a lockfile is accepted
    only when some package in it has a base version replaced by another in the same pull request (a copy added beside
    the old one is no step), and then only without a Finding unless it is in another base lockfile of its ecosystem
    (it steps from there). Every head version of a package needs a patch or minor step from a base version of it, every
    base version needs a patch or minor successor in the same lockfile; a pull request that adds or removes a whole
    lockfile is refused (a deleted lockfile compares as empty in the content rules, so this refusal is the one that
    catches it);
  - `gh pr checks` reports at least one check, none failed, was cancelled or is in an unknown state, at least one
    passed (skipped checks alone are not a pass), waiting up to 30 minutes while some are pending (not waited for when
    something else already refused);
  - a changed `package.json` or `pyproject.toml` comes with a change of every lockfile that could govern it: each
    `package-lock.json` (or `uv.lock`) in its folder and in every folder above it up to the repository root, in either
    commit, must have changed in the pull request, whether it lists the manifest or not (a stray lockfile of a workspace
    member does not stand in for the root one); none found refuses. A `yarn.lock` or `pnpm-lock.yaml` (for `package.json`),
    or a `poetry.lock` or `Pipfile.lock` (for `pyproject.toml`), in those folders refuses (kinds the gate does not judge);
    a lockfile of the other ecosystem does not. Exception: a `pyproject.toml` whose only change is in
    `build-system.requires` needs no lockfile (uv.lock does not record build requirements; proven with uv 0.13.13), but
    uv.lock cannot show a major step or a downgrade there, so every changed requirement must keep its name, extras, marker
    and operators and move each version number (compared by position) by a patch or minor step under the version-step rules:
    `==1.21.0` to `==1.22.0` passes, `==9.0.0`, `==0.1.0`, `>=61` to `>=68` (61 and 68 are MAJOR numbers), `1.22.*` and a
    prerelease refuse. The equivalent npm `overrides` change is not proven and still needs the lockfile;
  - the head of the pull request, read again with `gh pr view` after the wait for checks and after the check command, is
    still the judged commit (a push in between refuses: "the pull request head moved while the gate waited");
  - a new `package-lock.json` entry under `node_modules/<name>` names the same package in its `name` field, if it has one.
On success it prints `mergeable: pull request <n> at <head sha>` and the owner merges by hand. Exit 0 mergeable, 1 refused
(every reason is printed; a could-not-run that happens beside a reason is not printed: the reason decides, exit 1), 2 could
not run, when nothing refused (no git, not in a checkout, no gh
outside the checkout, not signed in, not GitHub, no osv-scanner, no shell for the check command, a diff or a scan that
could not be read, a base commit or `origin/<default>` that is not fetched, a wait setting that is not a finite
non-negative number, data from gh or git of a shape this script does not expect).

Environment, for tests: VULN_MERGE_WAIT_S (default 1800) and VULN_MERGE_POLL_S (default 30) set the check wait, in finite non-negative seconds.
Each tree scanned is a temporary detached worktree of the base or the head commit, added with git hooks switched off,
removed afterwards, never the working tree, which the check command may have changed. The scans run the
sibling vuln_scan.py with --all-packages, which takes no lock and never touches the stored scan result; its exit 3
(no Findings, a broken Accepted finding) is a successful scan here.
"""
from __future__ import annotations

import fnmatch
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vuln_scan import REPOSITORY_LOCATING  # noqa: E402  (git is started without these)

SCAN = Path(__file__).resolve().with_name("vuln_scan.py")
OPT_OUT = "Dependency PRs: no auto-merge"
# What may stand before the text of a CLAUDE.md line: a blockquote `>`, a list marker (`-`, `*`, `+`, `1.`, `1)`) or a
# task box (`[ ]`, `[x]`), each followed by whitespace (a `>` need not be).
LINE_PREFIX = re.compile(r"(?:>|(?:[-*+]|\d+[.)]|\[[ xX]\])(?=\s|$))")
WAIT_S, POLL_S = 1800.0, 30.0
CHECK_LINE = re.compile(r"^Check everything:[^`\n]*`([^`\n]+)`")
VERSION = re.compile(r"^([0-9]+)(?:\.([0-9]+))?(?:\.([0-9]+))?$", re.ASCII)  # ASCII only: `int()` and `\d` take other scripts' digits


class Refused(Exception):
    """A condition is not met; the pull request stays open."""


class CouldNotRun(Exception):
    """The gate could not decide."""


def clean_env() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in REPOSITORY_LOCATING}
    if os.name == "nt":  # Windows looks in the current directory before PATH unless told not to
        env["NoDefaultCurrentDirectoryInExePath"] = "1"
    return env


def run(argv: list[str], cwd: Path | None = None, env: dict | None = None, binary: bool = False) -> subprocess.CompletedProcess:
    """The process's output as text (UTF-8, bad bytes replaced, line ends translated), or as bytes when `binary`."""
    try:
        if binary:
            return subprocess.run(argv, cwd=cwd, env={**clean_env(), **(env or {})}, capture_output=True)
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


def seconds(name: str, default: float) -> float:
    """The environment variable `name` as a finite, non-negative number of seconds; anything else is no wait the gate can
    keep (`nan` and `inf` never end, a negative number is no time), so the gate could not run."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value < 0:
        raise CouldNotRun(f"{name} must be a finite, non-negative number of seconds, not {raw!r}")
    return value


def wait_for_checks(gh: str, number: str, wait: float, poll: float) -> None:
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

def claude_md_or_reason(root: Path, default: str) -> str | Refused:
    """CLAUDE.md of the default branch, or the Refused that says why there is none to read."""
    try:
        return claude_md(root, default)
    except Refused as why:
        return why


def claude_md(root: Path, default: str) -> str:
    ref = f"origin/{default}"
    if git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").returncode != 0:
        raise CouldNotRun(f"{ref} is not known here: run `git fetch origin {default}` first")
    shown = git(root, "show", f"{ref}:CLAUDE.md")
    if shown.returncode != 0:
        raise Refused("local mode: no auto-merge verdict (no CLAUDE.md on the default branch, so no opt-out line and no "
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
        raise Refused(f"CLAUDE.md on the default branch says `{OPT_OUT}`: the gate gives no `mergeable` verdict here")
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


# --- content rules: a changed file may only change version numbers -----------------------------------------------------
# Default deny. A manifest with every version specifier masked equals its base; a lockfile entry's download URL with its
# version masked equals its base entry's, an entry new to a lockfile uses only its ecosystem's canonical registry URL
# and a hash changes only together with its version. The kinds with a rule are the keys of DECLARATIONS and LOCKFILES
# plus the line-based ones below; every other kind on the allowlist never gets a `mergeable` verdict here.

NO = "more than version numbers"


class VersionMask:
    """Stands for a version specifier in a parsed file, so two files that differ only there compare equal."""

    def __repr__(self) -> str:
        return "<version>"


MASK = VersionMask()

# tools read a name that ends so as a file: every extension of pip 24.0 `ARCHIVE_EXTENSIONS` (zip, whl, tar.bz2, tbz, tar.xz, txz,
# tlz, tar.lz, tar.lzma, tar, tar.gz, tgz) and the ones npm and uv add (gz, bz2, xz, egg), by their last part
ARCHIVE = re.compile(r"(?i)\.(?:tgz|tar|gz|bz2|xz|zip|whl|egg|tbz|txz|tlz|lz|lzma)$")
NAME = r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
_PCMP = r"(?:===|==|!=|~=|<=|>=|<|>)\s*v?[0-9][A-Za-z0-9.*+!_-]*"
_PSPEC = rf"{_PCMP}(?:\s*,\s*{_PCMP})*"
REQUIREMENT = re.compile(rf"(?P<name>{NAME})\s*(?P<extras>\[[A-Za-z0-9._, -]*\])?\s*"
                         rf"(?:\(\s*(?P<paren>{_PSPEC})\s*\)|(?P<spec>{_PSPEC}))?\s*(?:;(?P<marker>[^@]*))?", re.ASCII)


ASCII_SPACE = " \t\n\r\f\v"  # what pip's requirement parser, npm's range parser and uv's read as white space inside a specifier


def words(text: str) -> list[str]:
    """`text.split()` for ASCII white space only: a no-break space, U+0085, U+001F and the other Unicode spaces are not
    white space to the tools (they are an error there), so they stay in the word and the line is refused."""
    return re.findall(r"[^ \t\n\r\f\v]+", text)


def collapse(text: str) -> str:
    return " ".join(words(text))


def has_archive_name(text: str) -> bool:
    return any(ARCHIVE.search(token) for token in re.split(r"[\s,|]+", text))


# What npm-package-arg types as `version` or `range` for a spec in package.json (node-semver, loose): comparators (`^`, `~`,
# `~>`, `<`, `>=`, `=` ...) over `1`, `1.2`, `1.2.3-pre+build` (a prerelease may follow without a dash) and wildcards (`1.x`, `*`; nothing
# but wildcards after one), joined by space or `||`, or a hyphen range. Anything else is a dist-tag, a file, a URL or an error: `1abc`, `1.2.3.4`, `v1x`, `1!2`,
# `*.evil`. Stricter than npm: an empty spec, an empty or unreadable part of a range, and a prerelease after a wildcard refuse.
_W = r"[xX*]"
_PRE = r"(?:[0-9]*[A-Za-z-][A-Za-z0-9-]*|[0-9]+)"
_N = r"[0-9]{1,15}"  # a number part of 16 digits or more can pass 2**53 - 1, and then npm reads the whole spec as a dist-tag
NPM_PLAIN = (rf"[v=\s]*(?:{_W}(?:\.{_W}(?:\.{_W})?)?|{_N}(?:\.{_W}(?:\.{_W})?)?"
             rf"|{_N}\.{_N}(?:\.{_W}|\.{_N}(?:(?:-|(?![0-9])){_PRE}(?:\.{_PRE})*)?(?:\+[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*)?)?)")
NPM_COMPARATOR = re.compile(rf"(?:\^|~>?|[<>]?=?)\s*{NPM_PLAIN}", re.ASCII)
NPM_HYPHEN = re.compile(rf"{NPM_PLAIN}\s+-\s+{NPM_PLAIN}", re.ASCII)
NPM_OPERATOR = re.compile(r"(\^|~>?|[<>]=?|=)\s+", re.ASCII)


def is_npm_spec(value: object) -> bool:
    """A string that npm-package-arg reads as a registry version or range (see NPM_COMPARATOR), and not as a file name."""
    if not isinstance(value, str) or not value.strip(ASCII_SPACE) or len(value) > 200 or has_archive_name(value):
        return False
    for part in value.split("||"):
        part = part.strip(ASCII_SPACE)
        if not part or not (NPM_HYPHEN.fullmatch(part)
                            or all(NPM_COMPARATOR.fullmatch(token) for token in words(NPM_OPERATOR.sub(r"\1", part)))):
            return False
    return True


def registry_requirement(text: str) -> re.Match | None:
    """The parts of a PEP 508 requirement that names a package of the registry (name, extras, version specifiers,
    marker); None for a URL, a path, an option, a file name or anything else."""
    found = REQUIREMENT.fullmatch(text.strip(ASCII_SPACE))
    if not found or ARCHIVE.search(found["name"]) or has_archive_name(found["paren"] or found["spec"] or ""):
        return None
    return found


def mask_requirement(text: object) -> object:
    """A requirement string with its version specifiers masked; a string that is not a registry requirement as it is."""
    found = registry_requirement(collapse(text)) if isinstance(text, str) else None
    if not found:
        return text
    return ("requirement", found["name"], re.sub(r"\s+", "", found["extras"] or ""),
            MASK if (found["paren"] or found["spec"]) else "", collapse(found["marker"] or ""))


def map_masker(mask_value):
    """Dependencies written as {name: specifier}; `mask_value` also sees a nested table (npm overrides)."""
    def mask(value: object) -> object:
        return {k: mask_value(v) for k, v in value.items()} if isinstance(value, dict) else value
    return mask


def npm_value(value: object) -> object:
    return {k: npm_value(v) for k, v in value.items()} if isinstance(value, dict) else MASK if is_npm_spec(value) else value


def requirement_list(value: object) -> object:
    return [mask_requirement(item) for item in value] if isinstance(value, list) else value


def requirement_groups(value: object) -> object:
    return {k: requirement_list(v) for k, v in value.items()} if isinstance(value, dict) else value


npm_map = map_masker(npm_value)

# Where the version specifiers of each manifest are: (key path, `*` for any one key (a group name); how to mask what is
# there). Everything else, a section that names no version included, is compared as it is. A `[tool.poetry]` table is not
# a declaration: poetry.lock never gets a `mergeable` verdict, so a pyproject.toml of a Poetry project changing alone refuses.
DECLARATIONS = {
    "package.json": [(("dependencies",), npm_map), (("devDependencies",), npm_map), (("optionalDependencies",), npm_map),
                     (("peerDependencies",), npm_map), (("overrides",), npm_map), (("resolutions",), npm_map),
                     (("pnpm", "overrides"), npm_map)],
    "pyproject.toml": [(("project", "dependencies"), requirement_list),
                       (("project", "optional-dependencies"), requirement_groups),
                       (("dependency-groups",), requirement_groups), (("build-system", "requires"), requirement_list),
                       (("tool", "uv", "constraint-dependencies"), requirement_list),
                       (("tool", "uv", "override-dependencies"), requirement_list)],
}
JSON_MANIFESTS = {"package.json"}
MISSING = object()  # a key that one side does not have (None is a value in JSON)


def mask_at(data: object, path: tuple[str, ...], masker) -> None:
    if not isinstance(data, dict):
        return
    head, rest = path[0], path[1:]
    for key in (list(data) if head == "*" else [head]):
        if key in data:
            if rest:
                mask_at(data[key], rest, masker)
            else:
                data[key] = masker(data[key])


def load_manifest(name: str, text: str | None) -> object:
    """The manifest as parsed data; a file that does not exist is empty."""
    if text is None:
        return {}
    return json.loads(text) if name in JSON_MANIFESTS else tomllib.loads(text)


def parse_manifest(name: str, text: str | None) -> object:
    """The manifest as parsed data with every version specifier masked."""
    data = load_manifest(name, text)
    for path, masker in DECLARATIONS[name]:
        mask_at(data, path, masker)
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


def manifest_problems(name: str, before: str | None, after: str | None) -> list[str]:
    keys = differing_keys(parse_manifest(name, before), parse_manifest(name, after))
    return [f"changes {NO}: " + ", ".join(keys[:10]) + (" ..." if len(keys) > 10 else "")] if keys else []


# --- requirements*.txt: line by line -----------------------------------------------------------------------

COMMENT = re.compile(r"(^|\s+)#.*$")  # pip's COMMENT_RE: a `#` that starts the line or follows whitespace
HASH_OPTION = re.compile(r"\s--hash=([A-Za-z0-9_]+:[0-9A-Fa-f]+)")


def logical_lines(text: str) -> list[str]:
    """The lines of a pip file as pip joins them (`join_lines`): a line that ends in a backslash continues on the next,
    except a line that is only a comment, and a backslash followed by a space continues nothing."""
    out, parts = [], []
    for line in text.splitlines():
        if not line.endswith("\\") or COMMENT.match(line):
            if COMMENT.match(line):
                line = " " + line
            if parts:
                out.append("".join(parts + [line]))
                parts = []
            else:
                out.append(line)
        else:
            parts.append(line.strip("\\"))
    return out + (["".join(parts)] if parts else [])


def requirement_items(text: str) -> list[tuple[str, str]]:
    """(requirement, comment) of every line of a pip file that has either, whitespace collapsed."""
    items = []
    for line in logical_lines(text):
        found = COMMENT.search(line)
        content, comment = (line[:found.start()], line[found.start():]) if found else (line, "")
        content, comment = collapse(content), collapse(comment)
        if content or comment:
            items.append((content, comment))
    return items


def requirement_lines(text: str) -> list[str]:
    return [content for content, _ in requirement_items(text) if content]


def requirement_problem(line: str) -> str | None:
    if line.startswith("-"):
        return "an option or an editable install can fetch from another source"
    rest = HASH_OPTION.sub("", " " + line).strip(ASCII_SPACE)
    if re.search(r"(^|\s)-{1,2}[A-Za-z]", rest):
        return "an option on a requirement line can fetch from another source"
    return None if registry_requirement(rest) else "not a registry requirement (name, version specifiers, hashes, markers)"


def requirement_shape(line: str) -> tuple[object, str | None, tuple[str, ...]]:
    """(the line with its version and its hashes masked, the version specifiers, the hashes); the line as it is, with
    no version, for anything that is not a registry requirement."""
    if requirement_problem(line):
        return line, None, ()
    found = registry_requirement(HASH_OPTION.sub("", " " + line))
    hashes = tuple(sorted(HASH_OPTION.findall(" " + line)))
    version = "".join((found["paren"] or found["spec"] or "").split())
    return ("requirement", found["name"], re.sub(r"\s+", "", found["extras"] or ""), bool(version),
            collapse(found["marker"] or ""), bool(hashes)), version, hashes


def requirements_problems(before: str, after: str) -> list[str]:
    old, new = requirement_items(before), requirement_items(after)

    def shaped(item: tuple[str, str]) -> tuple[object, str]:
        return requirement_shape(item[0])[0], item[1]

    if [shaped(i) for i in old] == [shaped(i) for i in new]:  # the hashes of a requirement change only with its version
        out = []
        for (was, _), (now, _) in zip(old, new):
            (_, v_was, h_was), (_, v_now, h_now) = requirement_shape(was), requirement_shape(now)
            if v_was is not None and v_was == v_now and h_was != h_now:
                out.append(f"{now}: its hashes change without a version change")
        return out
    out = [f"{content or comment}: changes {NO}" + (f" ({why})" if (why := requirement_problem(content)) and content else "")
           for content, comment in new if shaped((content, comment)) not in [shaped(i) for i in old]]
    out += [f"{content or comment}: removed, which changes {NO}" for content, comment in old
            if shaped((content, comment)) not in [shaped(i) for i in new]]
    return out or [f"the lines are in another order, which changes {NO}"]


# --- lockfiles: the project entry and every entry whose version did not change equal their base entries ---------------------
# A lockfile entry is compared whole, field by field, against its base entry. Default deny: a field this table does not
# name counts as a change, so an unknown field refuses. What may differ is what moves with a version number:
#
#   kind              entry                      may differ from the base entry
#   package-lock.json project (`packages[""]`)   the specifiers inside its dependency lists (`dependencies`,
#                                                `devDependencies`, `optionalDependencies`, `peerDependencies`, `requires`)
#                     version did not change     the same specifiers (a spec that is a registry version or range)
#                     version changed            `version`; `integrity` (kept when the base has it); `resolved` with the
#                                                version blanked; the dependency lists, which may also gain names
#   uv.lock           project (source `editable` the `specifier` and `version` values inside `dependencies`,
#                     or `virtual`)              `optional-dependencies`, `dev-dependencies` and `metadata`
#                     version did not change     the same `version` values (they name other packages' versions)
#                     version changed            `version`; `sdist` and `wheels` (url with the version blanked, `hash`,
#                                                `size`, `upload-time`; a wheel for another platform may come or go);
#                                                `dependencies` and `optional-dependencies`, which may also gain items
#   both              the keys outside the       equal, but the `specifier` values of uv's `manifest`
#                     entries
#
# A dependency list that gains names: the gate runs offline and cannot read which dependencies the registry lists
# for the new version, so a name invented there is a known limitation (the origin rule limits who can open such a pull request). An
# entry new to the lockfile uses only its ecosystem's canonical registry URL and (uv) only the fields a registry package has.
MASKED_FIELDS = {
    "package-lock.json": {"lists": ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies", "requires")},
    "uv.lock": {"changed": ("version", "sdist", "wheels"), "lists": ("dependencies", "optional-dependencies", "dev-dependencies", "metadata"),
                "grow": ("dependencies", "optional-dependencies"), "new": ("name", "version", "source", "sdist", "wheels", "dependencies",
                                                                           "optional-dependencies", "resolution-markers"),
                "file": ("url", "hash", "size", "upload-time")},
}
NPM_LISTS = MASKED_FIELDS["package-lock.json"]["lists"]
UV_LISTS, UV_GROW = MASKED_FIELDS["uv.lock"]["lists"], MASKED_FIELDS["uv.lock"]["grow"]

VERSION_TEXT = re.compile(r"v?\d[A-Za-z0-9.+!_-]*", re.ASCII)
PYPI_FILE = re.compile(r"https://files\.pythonhosted\.org/packages/(?:[0-9a-f]{2}/[0-9a-f]{2}/[0-9a-f]{60,}|"
                       r"[A-Za-z0-9._]+/[A-Za-z0-9]/[A-Za-z0-9._-]+)/(?P<file>[^/?#]+)")
NPM_REGISTRY = "https://registry.npmjs.org"
PYPI_INDEXES = ("https://pypi.org/simple", "https://pypi.org/simple/")


def pep503(name: object) -> str:
    return re.sub(r"[-_.]+", "-", str(name)).lower()


def canon(value: object, masked: frozenset = frozenset(), mask=None) -> str:
    """A parsed value as one string that does not depend on key or list order, with the version numbers masked: the value of
    a key in `masked`, and every string `mask` turns into MASK."""
    def walk(item: object, key: str = "") -> object:
        if isinstance(item, dict):
            return {k: walk(v, k) for k, v in item.items()}
        if isinstance(item, list):
            return sorted((walk(v) for v in item), key=lambda v: json.dumps(v, sort_keys=True, default=repr))
        if isinstance(item, str) and (key in masked or (mask and mask(item) is MASK)):
            return MASK
        return item
    return json.dumps(walk(value), sort_keys=True, default=repr)


def same(old: object, new: object, masked: frozenset = frozenset(), mask=None) -> bool:
    """Two parsed values (MISSING: the key is absent) that canon() reads as one."""
    if old is MISSING or new is MISSING:
        return old is new
    return canon(old, masked, mask) == canon(new, masked, mask)


def is_version(text: str) -> bool:
    return bool(VERSION_TEXT.fullmatch(text)) and not ARCHIVE.search(text)


def blanked(text: object, version: object) -> object:
    """`text` with the version blanked, for an entry whose version is one."""
    return text.replace(version, "<v>") if isinstance(text, str) and isinstance(version, str) and is_version(version) else text


def outside_entries(data: dict, entries: tuple[str, ...], specifiers: tuple[str, ...] = ()) -> object:
    """The keys of a lockfile that are not entries, with the value of every key in `specifiers` masked."""
    def walk(item: object) -> object:
        if isinstance(item, dict):
            return {k: MASK if k in specifiers else walk(v) for k, v in item.items()}
        return [walk(v) for v in item] if isinstance(item, list) else item
    return walk({k: v for k, v in data.items() if k not in entries})


def difference(prefix: str, fields: list[str]) -> str:
    return f"{prefix}changes {NO}: " + ", ".join(fields)


# --- package-lock.json ---

def spec_mask(value: str) -> object:
    return MASK if is_npm_spec(value) else value


def npm_entries(data: dict) -> dict[tuple, dict]:
    """(`packages`, path) of every entry of `packages`, (`dependencies`, name, ...) of every nested entry of the older
    `dependencies` tree (lockfile v1, and the copy v2 keeps); the nested entries are taken out of their parent."""
    out = {("packages", key): e for key, e in (data.get("packages") or {}).items()}

    def walk(dependencies: dict, path: tuple[str, ...]) -> None:
        for name, e in dependencies.items():
            out[("dependencies", *path, name)] = {k: v for k, v in e.items() if k != "dependencies"}
            walk(e.get("dependencies") or {}, (*path, name))

    walk(data.get("dependencies") or {}, ())
    return out


def npm_name(where: tuple, e: dict) -> str:
    return str(e.get("name") or where[-1].rsplit("node_modules/", 1)[-1])


def npm_grows(old: object, new: object) -> bool:
    """A dependency list of an entry whose version changed: every name of the base is still there (its specifier may move)
    and a name that is new has a registry version or range for a specifier."""
    base = {} if old is MISSING else old
    if not isinstance(base, dict) or not isinstance(new, dict):
        return False
    return (all(n in new and canon(base[n], mask=spec_mask) == canon(new[n], mask=spec_mask) for n in base)
            and all(is_npm_spec(new[n]) for n in new if n not in base))


def npm_fields(old: dict, new: dict, kind: str) -> list[str]:
    """The fields of `new` that differ from `old` beyond what MASKED_FIELDS lets move; kind is project, same or changed."""
    out = []
    for key in sorted(set(old) | set(new)):
        a, b = old.get(key, MISSING), new.get(key, MISSING)
        if kind == "changed" and key == "version":
            continue
        if kind == "changed" and key == "integrity":
            ok = (a is MISSING) == (b is MISSING)
        elif kind == "changed" and key == "resolved":
            ok = same(blanked(a, old.get("version")), blanked(b, new.get("version")))
        elif key in NPM_LISTS:
            ok = npm_grows(a, b) if kind == "changed" else same(a, b, mask=spec_mask)
        else:
            ok = same(a, b)
        if not ok:
            out.append(key)
    return out


def npm_problems(old_data: dict, new_data: dict) -> list[str]:
    old, new, out = npm_entries(old_data), npm_entries(new_data), []
    keys = differing_keys(outside_entries(old_data, ("packages", "dependencies")), outside_entries(new_data, ("packages", "dependencies")))
    if keys:
        out.append(difference("the lockfile's own keys: ", keys))
    if ("packages", "") in old and ("packages", "") not in new:
        out.append("the project's own entry is gone from the lockfile, so its dependency lists cannot be compared")
    for where, e in new.items():
        label = f"{npm_name(where, e)} {e.get('version', '')}".strip()
        base = old.get(where)
        if where == ("packages", ""):
            if base is None:
                out.append(f"{label}: the project's own entry is new in the lockfile")
            elif fields := npm_fields(base, e, "project"):
                out.append(difference(f"{label}: the project's own entry ", fields))
            continue
        version = str(e.get("version", ""))
        if base is not None and base.get("version") == e.get("version"):
            if fields := npm_fields(base, e, "same"):
                out.append(difference(f"{label}: an entry that keeps its version ", fields))
            continue
        if not is_version(version):
            out.append(f"{label}: not a version")
        if base is None:
            name = npm_name(where, e)
            if where[0] == "packages" and "name" in e and e["name"] != where[1].rsplit("node_modules/", 1)[-1]:
                out.append(f"{label}: a new entry whose name differs from the package its path names ({where[1]})")
            if e.get("resolved") != f"{NPM_REGISTRY}/{name}/-/{name.rsplit('/', 1)[-1]}-{version}.tgz":
                out.append(f"{label}: a new package that does not come from its ecosystem's canonical registry URL ({e.get('resolved')})")
            continue
        parts = urlsplit(base["resolved"]) if isinstance(base.get("resolved"), str) else None
        if not parts or parts.scheme not in ("http", "https") or not parts.hostname:
            out.append(f"{label}: its version changes, but the base entry does not come from a registry")
        elif fields := npm_fields(base, e, "changed"):
            out.append(difference(f"{label}: an entry whose version changed ", fields))
    return out


# --- uv.lock ---

def uv_is_project(package: dict) -> bool:
    return isinstance(package.get("source"), dict) and bool({"editable", "virtual"} & set(package["source"]))


def uv_files(package: dict) -> list:
    return [*([package["sdist"]] if package.get("sdist") else []), *(package.get("wheels") or [])]


def masked_urls(version: object, files: list) -> frozenset:
    """The download URLs of an entry's files with the version blanked. A file of the Python index is told only by its
    project: the folder holds a hash of the file, and a new release can add a wheel for another platform."""
    out = set()
    for f in files:
        url = f.get("url") if isinstance(f, dict) else None
        found = PYPI_FILE.fullmatch(url) if isinstance(url, str) else None
        file_name = blanked(found["file"], version) if found else ""
        out.add(("pypi", pep503(file_name.split("-<v>", 1)[0])) if "-<v>" in file_name else blanked(url, version))
    return frozenset(out)


def uv_files_are_shaped(files: list) -> bool:
    """Every file has a URL and a hash and no field but the ones a registry file has."""
    return all(isinstance(f, dict) and set(f) <= set(MASKED_FIELDS["uv.lock"]["file"]) and isinstance(f.get("url"), str) and f.get("hash")
               for f in files)


def uv_file_problem(old: dict, new: dict) -> str | None:
    files = uv_files(new)
    if not uv_files_are_shaped(files):
        return "a file with a field a registry file does not have, no URL or no hash"
    if masked_urls(old.get("version"), uv_files(old)) != masked_urls(new.get("version"), files):
        return "download URL changed beyond its version"
    return None


def uv_grows(old: object, new: object) -> bool:
    """`dependencies` (a list of tables with a name) or `optional-dependencies` (such lists by extra) of an entry whose
    version changed: everything the base lists is still there (a `version` of another package may move), and what is new
    is a table with a name."""
    freeze = lambda item: canon(item, masked=frozenset({"version", "specifier"}))  # noqa: E731
    if isinstance(new, dict) and (old is MISSING or isinstance(old, dict)):
        base = {} if old is MISSING else old
        return all(k in new and uv_grows(base[k], new[k]) for k in base) and all(uv_grows(MISSING, new[k]) for k in new if k not in base)
    base = [] if old is MISSING else old
    if not isinstance(new, list) or not isinstance(base, list) or not all(isinstance(i, dict) and isinstance(i.get("name"), str) for i in new):
        return False
    return {freeze(i) for i in base} <= {freeze(i) for i in new}


def uv_fields(old: dict, new: dict, kind: str) -> list[str]:
    out = []
    for key in sorted(set(old) | set(new)):
        a, b = old.get(key, MISSING), new.get(key, MISSING)
        if kind == "changed" and key in MASKED_FIELDS["uv.lock"]["changed"]:
            continue
        if key in UV_LISTS:
            ok = uv_grows(a, b) if kind == "changed" and key in UV_GROW else same(a, b, masked=frozenset({"version", "specifier"}))
        else:
            ok = same(a, b)
        if not ok:
            out.append(key)
    if kind == "changed":
        if not isinstance(new.get("source"), dict) or set(new["source"]) != {"registry"}:
            out.append("source (only a registry package changes its version)")
        if why := uv_file_problem(old, new):
            out.append(why)
    return out


def uv_problems(old_data: dict, new_data: dict) -> list[str]:
    old_packages, new_packages, out = old_data.get("package") or [], new_data.get("package") or [], []
    by_name: dict[str, list[dict]] = {}
    for p in old_packages:
        by_name.setdefault(pep503(p["name"]), []).append(p)
    keys = differing_keys(outside_entries(old_data, ("package",), ("specifier",)), outside_entries(new_data, ("package",), ("specifier",)))
    if keys:
        out.append(difference("the lockfile's own keys: ", keys))
    projects = {pep503(p["name"]) for p in new_packages if uv_is_project(p)}
    out += [f"{name}: the project's own entry is gone from the lockfile, so its dependency lists cannot be compared"
            for name in sorted({pep503(p["name"]) for p in old_packages if uv_is_project(p)} - projects)]
    for p in new_packages:
        name, version = pep503(p["name"]), str(p.get("version", ""))
        label = f"{name} {version}".strip()
        known = [o for o in by_name.get(name, []) if uv_is_project(o) == uv_is_project(p)]
        if uv_is_project(p):
            if not known:
                out.append(f"{label}: the project's own entry is new in the lockfile")
            elif (fields := min((uv_fields(o, p, "project") for o in known), key=len)):
                out.append(difference(f"{label}: the project's own entry ", fields))
            continue
        kept = [o for o in known if o.get("version") == p.get("version")]
        if kept:
            if fields := min((uv_fields(o, p, "same") for o in kept), key=len):
                out.append(difference(f"{label}: an entry that keeps its version ", fields))
            continue
        if not is_version(version):
            out.append(f"{label}: not a version")
        if known:
            if fields := min((uv_fields(o, p, "changed") for o in known), key=len):
                out.append(difference(f"{label}: an entry whose version changed ", fields))
            continue
        source, files = p.get("source"), uv_files(p)
        canonical = (set(p) <= set(MASKED_FIELDS["uv.lock"]["new"]) and isinstance(source, dict) and set(source) == {"registry"}
                     and source["registry"] in PYPI_INDEXES and uv_files_are_shaped(files)
                     and masked_urls(p.get("version"), files) <= {("pypi", name)})
        if not canonical:
            out.append(f"{label}: a new package that does not come from its ecosystem's canonical registry URL ({source})")
    return out


LOCKFILES = {"package-lock.json": (json.loads, npm_problems), "uv.lock": (tomllib.loads, uv_problems)}
JUDGED_NAMES = ("package.json", "pyproject.toml", "requirements*.txt", *LOCKFILES)
# every other dependency file: on the allowlist (so the refusal names the file), never given a `mergeable` verdict
UNJUDGED_NAMES = ("Cargo.toml", "Cargo.lock", "poetry.lock", "Pipfile", "Pipfile.lock", "composer.json", "composer.lock", "go.mod",
                "go.sum", "Gemfile", "Gemfile.lock", "yarn.lock", "pnpm-lock.yaml")
ALLOWED_NAMES = (*JUDGED_NAMES, *UNJUDGED_NAMES)


# --- one entry point per file ------------------------------------------------------------------------------------------

def content_problems(name: str, before: str | None, after: str | None) -> list[str]:
    """Why the change of the file `name` (its text before and after, None where it does not exist) is not only a change
    of version numbers; an empty list when it is."""
    manifest = name in DECLARATIONS or fnmatch.fnmatchcase(name, "requirements*.txt")
    if manifest:  # npm, pip and uv read a file that starts with a UTF-8 byte order mark as if it had none
        before, after = (t.removeprefix("\ufeff") if t is not None else None for t in (before, after))
    if not manifest and name not in LOCKFILES:
        return ["no content rule for this kind of file, so the gate gives no `mergeable` verdict for it (the owner reviews it)"]
    if before is None:
        return [f"{'a manifest' if manifest else 'a lockfile'} the pull request adds never gets a `mergeable` verdict "
                "(the owner reviews it)"]
    try:
        if name in DECLARATIONS:
            return manifest_problems(name, before, after)
        if manifest:
            return requirements_problems(before, after or "")
        load, problems = LOCKFILES[name]
        return problems(load(before), load(after) if after is not None else {})
    except (ValueError, KeyError, TypeError, AttributeError) as error:  # JSON and TOML errors are ValueErrors
        return [f"cannot be read ({tail(str(error), 120)}), so a change outside the versions cannot be ruled out"]


def show_blob(root: Path, sha: str, path: str | None) -> str | None:
    """The file as the tools read it: the bytes of the blob decoded as UTF-8 with no line end translated (a bare CR is no
    newline in TOML, and pip, uv and npm refuse bytes that are not UTF-8). Raises UnicodeDecodeError (a ValueError)
    for bytes that are not UTF-8, and CouldNotRun when git cannot show it."""
    if path is None:
        return None
    shown = run([tool("git"), "-C", str(root), "show", f"{sha}:{path}"], binary=True)
    if shown.returncode != 0:
        raise CouldNotRun(f"cannot read {path} at {sha[:12]}: {tail(shown.stderr.decode('utf-8', 'replace'))} "
                          "(fetch it: `git fetch origin`)")
    return shown.stdout.decode("utf-8")


def check_contents(root: Path, base: str, head: str, pairs: list[tuple[str | None, str | None]]) -> None:
    """Every changed file must pass its content rule (`content_problems`); a file that moves counts as added."""
    problems = []
    for old, new in pairs:
        if old and new and old != new:
            problems.append(f"{new}: renamed, so it counts as an added file (it was {old}; the owner reviews it)")
            continue
        (path,) = {old or new}
        try:
            problems += [f"{path}: {why}" for why in content_problems(path.rsplit("/", 1)[-1], show_blob(root, base, old), show_blob(root, head, new))]
        except UnicodeDecodeError:
            problems.append(f"{path}: not valid UTF-8, so what the tools read cannot be ruled out (the owner reviews it)")
    if problems:
        raise Refused("the pull request changes more than version numbers:\n  " + "\n  ".join(problems))


# per manifest: the lockfile the tool installs from, and the lockfiles of the other tools of its ecosystem, which the gate has no
# content rule for (one beside or above the manifest leaves what is installed unjudged; one of another ecosystem is no concern)
LOCKFILE_OF = {"package.json": ("package-lock.json", ("yarn.lock", "pnpm-lock.yaml")),
               "pyproject.toml": ("uv.lock", ("poetry.lock", "Pipfile.lock"))}


SPECIFIER_PART = re.compile(r"(===|==|!=|~=|<=|>=|<|>)\s*v?([0-9][A-Za-z0-9.*+!_-]*)", re.ASCII)


def requirement_step_problem(old: object, new: object) -> str | None:
    """Why `new` is not a patch or minor step from the requirement `old` (same name, extras, marker and the same operators in the
    same order; each version number compared by position with `step_problem`), or None when it is."""
    if old == new:
        return None
    if not isinstance(old, str) or not isinstance(new, str) or mask_requirement(old) == old or mask_requirement(new) == new:
        return "is not a plain registry requirement on both sides"
    if mask_requirement(old) != mask_requirement(new):
        return "changes more than its version numbers"
    olds, news = ([part for key in ("paren", "spec") for part in SPECIFIER_PART.findall(found[key] or "")]
                  for found in (registry_requirement(collapse(old)), registry_requirement(collapse(new))))
    if [o for o, _ in olds] != [o for o, _ in news]:
        return "changes the shape of its version specifier"
    for (_, before), (_, after) in zip(olds, news):
        if (why := step_problem(before, after)) is not None:
            return why
    return None


def build_requires_verdict(root: Path, base: str, head: str, path: str) -> list[str] | None:
    """None unless `path` is a pyproject.toml whose only difference is in `build-system.requires` (uv.lock does not record build
    requirements, real uv 0.13.13: `uv lock` after such a bump leaves uv.lock byte for byte, so it need not change). Then the
    problems of that change: uv.lock cannot show a major step or a downgrade there, so every changed requirement must be a
    patch or minor step by the same rules as the version step; an empty list is a change that passes."""
    if path.rsplit("/", 1)[-1] != "pyproject.toml":
        return None
    try:
        both, requires = [], []
        for sha in (base, head):
            text = show_blob(root, sha, path) if git(root, "cat-file", "-e", f"{sha}:{path}").returncode == 0 else None
            data = load_manifest("pyproject.toml", text.removeprefix("\ufeff") if text is not None else None)
            section = data.get("build-system")
            requires.append(section.pop("requires", None) if isinstance(section, dict) else None)
            both.append(data)
    except ValueError:
        return None
    if both[0] != both[1]:
        return None
    old, new = requires
    if old == new:
        return []
    if not isinstance(old, list) or not isinstance(new, list) or len(old) != len(new):
        return ["build-system.requires: adds, removes or reshapes a requirement"]
    return [f"build-system.requires: {old_item if isinstance(old_item, str) else '?'} to {new_item if isinstance(new_item, str) else '?'}: "
            f"{why}" for old_item, new_item in zip(old, new) if (why := requirement_step_problem(old_item, new_item))]


def check_lockfiles_move_with_manifests(root: Path, base: str, head: str, paths: list[str]) -> None:
    """A changed `package.json` or `pyproject.toml` comes with a change of every lockfile that could govern it: the manifest
    rules judge the specifiers, the lockfile rules and the version step judge what is installed. Every `package-lock.json`
    (or `uv.lock`) in its folder and in each folder above it up to the repository root, in either commit, must have changed
    in the pull request, whether it lists the manifest or not (a stray lockfile of a workspace member must not stand in for
    the root one). None found refuses. A lockfile of a kind the gate does not judge of the same ecosystem
    (`yarn.lock`, `pnpm-lock.yaml` for npm; `poetry.lock`, `Pipfile.lock` for Python) in those folders refuses; one of the
    other ecosystem does not. The one exception is `build-system.requires` alone, which must be a patch or minor step."""
    def exists(sha: str, rel: str) -> bool:
        return git(root, "cat-file", "-e", f"{sha}:{rel}").returncode == 0

    changed, problems = set(paths), []
    for path in paths:
        name = path.rsplit("/", 1)[-1]
        if name not in LOCKFILE_OF:
            continue
        if (verdict := build_requires_verdict(root, base, head, path)) is not None:
            problems += [f"{path}: {why}" for why in verdict]
            continue
        lock_name, unjudged_names = LOCKFILE_OF[name]
        folder = path[:len(path) - len(name)].rstrip("/")
        parts = folder.split("/") if folder else []
        above = ["/".join(parts[:n]) for n in range(len(parts), -1, -1)]  # the folder itself, then each one above it
        join = lambda directory, file: f"{directory}/{file}" if directory else file  # noqa: E731
        present = lambda file: [join(d, file) for d in above if exists(base, join(d, file)) or exists(head, join(d, file))]  # noqa: E731
        unjudged = [lock for file in unjudged_names for lock in present(file)]
        if unjudged:
            problems.append(f"{path}: {unjudged[0]} sits beside or above it, a kind of lockfile this gate does not judge, "
                            "so what is installed is not judged")
            continue
        governing = present(lock_name)
        if not governing:
            problems.append(f"{path}: changes without a lockfile that governs it ({lock_name} in its folder or one above it), "
                            "so what is installed is not judged")
        problems += [f"{path}: changes without {lock}, which governs it, so what is installed is not judged"
                     for lock in governing if lock not in changed]
    if problems:
        raise Refused("a manifest changed alone:\n  " + "\n  ".join(problems))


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
    for key in sorted(before):  # a package of a base lockfile must still be in the same lockfile of the head
        if key not in after and key[0] in new_paths:
            out.append(f"{key[2]} in {key[0]}: in the base lockfile but not in the pull request (a removed or renamed "
                       "package is not a version step; the owner reviews it)")
    # lockfiles where a version of the base is replaced by another (a copy added beside the old one is no step)
    stepping = {key[0] for key in after if key in before and before[key] - after[key] and after[key] - before[key]}
    for key in sorted(after):
        path, ecosystem, name = key
        if path not in old_paths:
            continue
        if key not in before and path not in stepping and "" not in after[key]:
            out.append(f"{name} in {path}: new to this lockfile while no package in it changes version "
                       "(an add-only change is not a version step; the owner reviews it)")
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


def with_worktree(root: Path, sha: str, work) -> object:
    """Run `work(tree)` on a temporary detached worktree of the commit `sha`, removed afterwards: the committed tree, never
    the working tree, which a check command can change."""
    parent = Path(tempfile.mkdtemp(prefix="merge-gate-"))
    tree, no_hooks = parent / "tree", parent / "no-hooks"
    no_hooks.mkdir()  # defence in depth: a hook (post-checkout) of this repository must not run while the tree is made
    try:
        added = git(root, "-c", f"core.hooksPath={no_hooks}", "worktree", "add", "--detach", str(tree), sha)
        if added.returncode != 0:
            raise CouldNotRun(f"cannot check out the commit {sha[:12]}: {tail(added.stderr)} (fetch it: `git fetch origin`)")
        try:
            return work(tree)
        finally:
            if git(root, "worktree", "remove", str(tree)).returncode != 0:
                git(root, "worktree", "remove", "--force", str(tree))
            git(root, "worktree", "prune")
    finally:
        shutil.rmtree(parent, ignore_errors=True)


# --- the gate ------------------------------------------------------------------------------------------------------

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


# `gh pr view --json author` names a bot as `app/<name>` (gh 2.102.0: `app/dependabot`, `app/renovate`); the REST login
# form `<name>[bot]` is accepted too.
BOT_LOGINS = frozenset({"app/dependabot", "app/renovate", "dependabot[bot]", "renovate[bot]"})
BRANCH_PREFIX = "deps/"


def check_origin(pr: dict) -> None:
    """Only a pull request from a branch of this repository, opened by Dependabot or Renovate or on a `deps/` branch;
    a field that is missing or of another type refuses."""
    cross, author, branch = pr.get("isCrossRepository"), pr.get("author"), pr.get("headRefName")
    login = author.get("login") if isinstance(author, dict) else None
    if not isinstance(cross, bool) or not isinstance(login, str) or not isinstance(branch, str):
        raise Refused("`gh pr view` did not give a readable isCrossRepository, author and headRefName, so the origin of "
                      "the pull request is unknown")
    if cross:
        raise Refused("the pull request comes from a fork (isCrossRepository is true); the owner reviews it")
    if login not in BOT_LOGINS and not branch.startswith(BRANCH_PREFIX):
        raise Refused(f"the pull request was opened by {login} from branch {branch}: not Dependabot, not Renovate and not "
                      f"a `{BRANCH_PREFIX}` branch; the owner reviews it")


def require_checkout(root: Path, head_sha: str, after_check: bool = False) -> None:
    """HEAD is the pull request's head commit and no tracked file differs from it. Run before the check command and again
    after it, since the check command is code of the pull request's repository and can move HEAD or rewrite files."""
    who = "the check command " if after_check else ""
    local = git(root, "rev-parse", "HEAD").stdout.strip()
    if local != head_sha:
        raise Refused(f"{who}left local HEAD at {local[:12]}, not at the pull request head {head_sha[:12]}"
                      + ("" if after_check else ": check out the pull request"))
    if git(root, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        raise Refused(f"{who}left changes to tracked files, so the check "
                      + ("tested another tree than the one judged" if after_check else "would not test the pull request")
                      + " (the uncommitted changes to tracked files)")


def require_same_head(gh: str, number: str, head_sha: str) -> None:
    """GitHub still names `head_sha` as the pull request's head. Read again after the wait for checks and after the check
    command: a push in between would leave a verdict that names a head the checks did not belong to."""
    pr = gh_json(gh, "pr", "view", number, "--json", "headRefOid")
    now = pr.get("headRefOid") if isinstance(pr, dict) else None
    if not isinstance(now, str) or not now:
        raise CouldNotRun("`gh pr view` did not give the head commit again")
    if now != head_sha:
        raise Refused(f"the pull request head moved while the gate waited: judged {head_sha[:12]}, now {now[:12]}")


def judged(reasons: list[str], unknown: list[CouldNotRun], work, *args) -> bool:
    """Run one judgement; a refusal is one more reason, a failure to read what it needs is kept for the end (it only
    matters when nothing else refused). True when it found no reason."""
    try:
        work(*args)
        return True
    except Refused as why:
        reasons.append(str(why))
    except CouldNotRun as why:
        unknown.append(why)
    return False


def gate(number: str) -> str:
    """The verdict line when the pull request is mergeable; Refused with every reason otherwise."""
    wait, poll = seconds("VULN_MERGE_WAIT_S", WAIT_S), seconds("VULN_MERGE_POLL_S", POLL_S)
    gh, _, root = resolve_tools()
    if run([gh, "auth", "status"]).returncode != 0:
        raise CouldNotRun("gh is not authenticated: run `gh auth login`")
    repo = gh_json(gh, "repo", "view", "--json", "defaultBranchRef")
    if not isinstance(repo, dict) or not (repo.get("defaultBranchRef") or {}).get("name"):
        raise CouldNotRun("`gh repo view` did not name the default branch")
    default = repo["defaultBranchRef"]["name"]
    pr = gh_json(gh, "pr", "view", number, "--json", "headRefOid,baseRefOid,isCrossRepository,author,headRefName")
    if not isinstance(pr, dict) or not pr.get("headRefOid") or not pr.get("baseRefOid"):
        raise CouldNotRun("`gh pr view` did not give the head and base commits")
    head_sha, base_sha = str(pr["headRefOid"]), str(pr["baseRefOid"])
    text = claude_md_or_reason(root, default)

    # Every judgement first, none of it running code of the pull request: the diff, the content rules, both scans of the
    # committed trees (git hooks off) and the version step. Then the checks of the pull request, then the check command.
    reasons: list[str] = []
    unknown: list[CouldNotRun] = []
    command: list[str] = []
    if isinstance(text, Refused):
        reasons.append(str(text))
    else:
        judged(reasons, unknown, lambda: command.append(check_command(text)))
    judged(reasons, unknown, check_origin, pr)
    judged(reasons, unknown, require_checkout, root, head_sha)

    def contents() -> None:
        paths, submodules, pairs = changed_paths(root, base_sha, head_sha)
        judged(reasons, unknown, check_files, paths, submodules)
        judged(reasons, unknown, check_contents, root, base_sha, head_sha, pairs)
        judged(reasons, unknown, check_lockfiles_move_with_manifests, root, base_sha, head_sha, paths)

    judged(reasons, unknown, contents)

    def versions_step() -> None:
        head_scan = with_worktree(root, head_sha, scan_tree)
        base_scan = with_worktree(root, base_sha, scan_tree)
        problems = version_problems(base_scan, head_scan)  # type: ignore[arg-type]
        if problems:
            raise Refused("the version step is not patch or minor:\n  " + "\n  ".join(problems))

    judged(reasons, unknown, versions_step)
    if not reasons:  # a refused pull request is not waited for
        if judged(reasons, unknown, wait_for_checks, gh, number, wait, poll):
            judged(reasons, unknown, require_same_head, gh, number, head_sha)
    if not reasons and unknown:
        raise unknown[0]
    if not reasons:  # last: this is code of the repository; it can only add a reason
        judged(reasons, unknown, run_check_command, command[0], root)
        judged(reasons, unknown, require_checkout, root, head_sha, True)
        judged(reasons, unknown, require_same_head, gh, number, head_sha)
        if not reasons and unknown:
            raise unknown[0]
    if reasons:
        raise Refused(reasons[0] if len(reasons) == 1 else f"{len(reasons)} reasons:\n- " + "\n- ".join(reasons))
    return f"mergeable: pull request {number} at {head_sha}"


def main(argv: list[str]) -> int:
    if sys.stderr is None:  # a closed descriptor, pythonw: print(file=sys.stderr) would fall back to stdout
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    for stream in (s for s in (sys.stdout, sys.stderr) if s is not None):  # None: a closed descriptor, pythonw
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
    except Exception as why:  # noqa: BLE001  data of gh or git of a type or shape this script did not expect: no merge, no traceback
        print(f"merge_gate: could not run: unexpected {type(why).__name__}: {tail(str(why), 300)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
