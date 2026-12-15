"""Claude Code hook for guardrails. Stdlib only, works on Windows, macOS and Linux.

Wire it in .claude/settings.json (see settings.json next to this file). The path goes through
$CLAUDE_PROJECT_DIR because hooks run in the session's current directory, which moves with `cd`:
  PreToolUse  (Edit|Write|MultiEdit|NotebookEdit): python "$CLAUDE_PROJECT_DIR"/.claude/hooks/guard.py pre
  PostToolUse (Edit|Write|MultiEdit):              python "$CLAUDE_PROJECT_DIR"/.claude/hooks/guard.py post
  Stop:                                            python "$CLAUDE_PROJECT_DIR"/.claude/hooks/guard.py stop

Config: <project root>/.claude/guardrails.json
  {"protected": ["data/**", ".env*"],                 # list of globs; edits here are blocked
   "lint": {"*.py": "ruff check {file}", "*.ts": "npx eslint {file}"},  # run after each edit
   "review_gate": {"base": "main"}}                    # opt-in: no stopping with unreviewed commits
Keys starting with "_" (for example "_comment") are ignored; any other unknown key is an error.

Project context: the project root is `git rev-parse --show-toplevel` run from the event's cwd (so a
session that cd'd into a subfolder, or works in a worktree, is judged by its own tree); outside git it
is $CLAUDE_PROJECT_DIR, then the cwd. If the root is a linked worktree with no config of its own, the
config of the main working tree (the first entry of `git worktree list`, when it is a real checkout
with a .git inside; never a bare repo, never a folder beside or inside a git dir) is used; when both
exist the worktree's wins. No config anywhere means the hook does nothing, except that a pre or post
event naming no file is still blocked (see below); so wire pre and post only to the file-editing tools
above (Claude Code reads a matcher of only letters and `|` as exact names). post and stop use only the
session's root. `pre` also checks every project that encloses the edited file, so a file in another
checkout or repo, or in a submodule or nested repo of the session's project, is judged by the config of each
one, and any one may block: a nested .git can add rules, and remove one only by a forged linked worktree (see below). The enclosing projects are the git
toplevel of the target's nearest existing folder (`git rev-parse --show-toplevel`) plus every folder above it
holding a real .git (a directory with a HEAD file, or a file starting `gitdir:`; a stray empty .git folder
does not count), up to the filesystem root. Both the target as resolved and as written (a link out of the
repo does not hide it) are walked. An enclosing project's config applies to every edit below it, however far
above: a repo in the home folder with a config protects everything under home. A project with no config adds
nothing. The one project left out is the same repository as a linked worktree nearer the target: Claude Code keeps
worktrees under <main>/.claude/worktrees/, and the main checkout's patterns must not be matched against that
path. The worktree's own context, with its fallback to the main checkout's config, covers it. A .git file
counts as a linked worktree only if its admin dir is <common git dir>/worktrees/<name> (the common dir named
by file identity, holding a HEAD) and that admin dir names the .git file back (by file identity). Forging one
needs a write inside a .git dir or a hard link to a real worktree's .git file (a shell command); neither is
guarded by this hook, which covers Claude's file-editing tools only. A submodule,
a nested repo or a .git file that cannot be verified is a distinct repository and keeps both configs.
A config that cannot be read or fails validation (invalid JSON, wrong types, unknown key) is reported
with its path and exit code 2 in every mode, never silently ignored. The one exception: `pre` still
allows an edit of that config file itself, so it can be fixed. A hook event with fields of the wrong
type, a pre or post event that names no file (no tool_input.file_path or tool_input.notebook_path: another
tool such as Codex or Grok Build running this hook with its own event format, or a changed Claude Code
format), or a target path that cannot be resolved, is reported the same way (exit 2), because exit 1
would not block anything. A target is placed under a root by file
identity (os.stat on its existing ancestors), never by comparing spellings, so every Windows name of one
file (drive, subst, extended-length, admin share, UNC loopback, volume GUID) is judged alike.

Exit code 2 = block (pre), send the lint output back to Claude (post), or keep Claude working
(stop). Exit 0 = fine.

Review gate: while HEAD has commits that `base` lacks, Claude may not end its turn until
<git common dir>/kit-reviews/<HEAD sha>.md exists and is not empty (written after a review, see
kit:orchestrate). It lives inside .git, so it is never committed and worktrees share it. The
second Stop in a row (stop_hook_active) is let through, so a refusal cannot loop forever. A base that
is not a commit is reported, never silently ignored.

Scope: "protected" stops Claude's file-editing tools only. A shell command (Bash/PowerShell) can
still write there; deny those with permission rules or keep the data outside the repo.
"""
from __future__ import annotations

import fnmatch
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

KNOWN_KEYS = {"protected", "lint", "review_gate"}


class ConfigError(Exception):
    """The guardrails config exists but cannot be used; the message says why."""


class EventError(Exception):
    """The hook event has a field of the wrong type."""


class Context:
    """A project root, the config file in use (or None) and its parsed content."""

    def __init__(self, root: Path, path: Path | None, absolute: bool = False) -> None:
        self.root = root
        self.path = path
        self.absolute = absolute  # name the file by its full path (a project other than the session's)
        self.config: dict = {}

    @property
    def shown(self) -> str:
        """The config file as people should read it: relative to the root when inside it, else absolute."""
        path = self.path or self.root / ".claude" / "guardrails.json"
        if self.absolute:
            return path.as_posix()
        try:
            return path.resolve().relative_to(self.root.resolve()).as_posix()
        except (OSError, ValueError, RuntimeError):
            return path.as_posix()

    def load(self) -> None:
        if self.path is None:
            return
        try:
            self.config = validate(json.loads(self.path.read_text(encoding="utf-8-sig")))
        except (ValueError, OSError, RecursionError) as error:
            raise ConfigError(str(error)) from error


def git(cwd: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    except OSError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def find_root(cwd: Path) -> Path:
    top = git(cwd, "rev-parse", "--show-toplevel")
    if top:
        return Path(top)
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or cwd)


def main_checkout(root: Path) -> Path | None:
    """The main working tree of root's repo, or None (bare repo, separate git dir, not a worktree)."""
    listing = git(root, "worktree", "list", "--porcelain")
    if not listing:
        return None
    first = listing.split("\n\n")[0].splitlines()
    if not first or not first[0].startswith("worktree ") or "bare" in first[1:]:
        return None
    main = Path(first[0][len("worktree "):])
    if not (main / ".git").exists():
        return None
    return main


def find_config(root: Path) -> Path | None:
    own = root / ".claude" / "guardrails.json"
    if own.is_file():
        return own
    if (root / ".git").is_dir():  # a .git directory means this is the main checkout: no other to fall back to
        return None
    main = main_checkout(root)
    if main and not same_dir(main, root):
        fallback = main / ".claude" / "guardrails.json"
        if fallback.is_file():
            return fallback
    return None


def validate(config: object) -> dict:
    if not isinstance(config, dict):
        raise ConfigError(f"the top level must be an object, got {type(config).__name__}")
    unknown = sorted(key for key in config if key not in KNOWN_KEYS and not key.startswith("_"))
    if unknown:
        raise ConfigError(f"unknown key(s) {unknown}; allowed: {sorted(KNOWN_KEYS)} (keys starting with _ are ignored)")
    protected = config.get("protected", [])
    if not isinstance(protected, list) or not all(isinstance(item, str) for item in protected):
        raise ConfigError(f"'protected' must be a list of glob strings, got {protected!r}")
    lint = config.get("lint", {})
    if not isinstance(lint, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in lint.items()):
        raise ConfigError(f"'lint' must be an object of glob -> command strings, got {lint!r}")
    if "review_gate" in config:
        gate = config["review_gate"]
        base = gate.get("base", "main") if isinstance(gate, dict) else None
        if not isinstance(base, str) or not base.strip():
            raise ConfigError(f'review_gate must look like {{"base": "main"}}, got {gate!r}. '
                              "Remove the key to turn the gate off")
    return config


def resolved(path: Path) -> Path:
    """Path.resolve(), with the errors a hostile or absurd path can raise reported as a malformed event."""
    try:
        return path.resolve()
    except (OSError, ValueError, RuntimeError) as error:
        raise EventError(f"cannot resolve the path {str(path)[:80]!r}... ({error})") from error


def same_file(a: os.stat_result, b: os.stat_result, a_path: Path | None = None, b_path: Path | None = None) -> bool:
    """Same file by identity. An inode of 0 means unknown (FAT, exFAT, some SMB shares), not "equal": then
    the real paths are compared, if the caller gave them."""
    if a.st_ino == 0 or b.st_ino == 0:
        if a_path is None or b_path is None:
            return False
        try:
            return os.path.normcase(os.path.realpath(a_path)) == os.path.normcase(os.path.realpath(b_path))
        except (OSError, ValueError):
            return False
    return os.path.samestat(a, b)


def same_dir(a: Path, b: Path) -> bool:
    try:
        return same_file(os.stat(a), os.stat(b), a, b)
    except OSError:
        return False


def as_written(file_path: str) -> Path:
    """The target as the event wrote it, made absolute but with no link followed."""
    try:
        return Path(os.path.abspath(file_path))
    except (OSError, ValueError) as error:
        raise EventError(f"cannot place the path {file_path[:80]!r}... ({error})") from error


def locate(file_path: str, folder: Path, lexical: bool) -> list[str] | None:
    """Where the target sits under `folder`, by file identity, not by spelling: the components below it, or None.

    One file has many names on Windows (drive, subst drive, \\\\?\\, \\\\localhost\\C$, \\\\[::1]\\C$, a volume
    GUID ...), so strings are never compared. Walk up from the target through its existing ancestors (the
    target itself may not exist yet; the missing tail is kept) and ask whether one of them is `folder`.
    `lexical` walks the path as written (a link such as data -> elsewhere is not followed), otherwise the
    resolved path: a file can sit under the folder by either name, and both must be judged."""
    try:
        wanted = os.stat(folder)
    except OSError:
        return None
    current, tail, existed = (as_written(file_path) if lexical else resolved(Path(file_path))), [], False
    while True:
        try:
            here = os.stat(current)
        except OSError:
            pass
        else:
            existed = True
            if same_file(here, wanted, current, folder):
                return tail[::-1]
        if current.parent == current:
            if not existed:
                raise EventError(f"no part of {file_path[:80]!r} exists, so it cannot be placed")
            return None
        tail.append(current.name)
        current = current.parent


def placements(file_path: str, folder: Path) -> list[list[str]]:
    found = (locate(file_path, folder, lexical) for lexical in (False, True))
    return [inside for inside in found if inside is not None]


def relatives(file_path: str, project: Path) -> list[str]:
    """The target's names to match patterns against: for each view (resolved, as written), its path relative to
    the project when that view sits under it, else its full path. A link from inside the project to a folder
    outside it is judged by both names."""
    names: list[str] = []
    for view in (resolved(Path(file_path)), as_written(file_path)):
        inside = ["/".join(parts) for parts in placements(str(view), project)]
        names.extend(inside or [view.as_posix()])
    return list(dict.fromkeys(names))


def matches(rel: str, pattern: str) -> bool:
    return fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(Path(rel).name, pattern)


def target_of(event: dict, *keys: str) -> str | None:
    tool_input = event.get("tool_input")
    if tool_input is None:
        return None
    if not isinstance(tool_input, dict):
        raise EventError(f"tool_input must be an object, got {tool_input!r}")
    for key in keys:
        value = tool_input.get(key)
        if value is not None and not isinstance(value, str):
            raise EventError(f"tool_input.{key} must be a string, got {value!r}")
        if value and "\x00" in value:
            raise EventError(f"tool_input.{key} contains a NUL byte")
    found = next((tool_input[key] for key in keys if tool_input.get(key)), None)
    return found or None


def blocked_by(file_path: str, ctx: Context) -> str | None:
    for rel in relatives(file_path, ctx.root):
        for pattern in ctx.config.get("protected", []):
            if matches(rel, pattern):
                return (f"Blocked: '{rel}' matches protected pattern '{pattern}' in {ctx.shown}. "
                        "Ask the user before changing it, or change the config if the rule is wrong.")
    return None


def is_repo(folder: Path) -> bool:
    """True when `folder` holds a real .git: a directory with a HEAD file, or a file starting `gitdir:` (a linked
    worktree or submodule). An empty or stray .git is skipped, as git skips it."""
    entry = folder / ".git"
    try:
        if entry.is_dir():
            return (entry / "HEAD").is_file()
        return entry.is_file() and read_head(entry, 7) == b"gitdir:"
    except OSError:
        return False


def read_head(path: Path, size: int) -> bytes:
    """The first `size` bytes of a file, never the whole of a hostile one."""
    with open(path, "rb") as handle:
        return handle.read(size)


def linked_common_dir(folder: Path) -> Path | None:
    """The common git dir of `folder` when its .git file is a verified linked worktree, else None.

    Verified, as `git worktree add` writes it: `gitdir: X` where X is `<common>/worktrees/<name>`, X/commondir
    names that common dir (compared by file identity), the common dir holds a HEAD, and X/gitdir names this very
    .git file back. Anything else (a submodule's absorbed git dir, an admin dir outside a git dir, a missing
    target) gives None, and None means a distinct repository."""
    entry = folder / ".git"
    try:
        if not entry.is_file():
            return None
        line = read_head(entry, 4096).decode("utf-8", errors="replace").splitlines()[0]
        if not line.startswith("gitdir:"):
            return None
        admin = Path(os.path.abspath(folder / line[len("gitdir:"):].strip()))
        common = admin / read_head(admin / "commondir", 4096).decode("utf-8", errors="replace").strip()
        back = admin / read_head(admin / "gitdir", 4096).decode("utf-8", errors="replace").strip()
        if admin.parent.name != "worktrees" or not same_dir(admin.parent.parent, common):
            return None
        if not (common / "HEAD").is_file() or not same_dir(back, entry):
            return None
        return common
    except (OSError, IndexError, ValueError):
        return None


def common_dir_of(folder: Path) -> Path | None:
    """The common git dir of a repo folder: its .git directory, or that of a verified linked worktree."""
    entry = folder / ".git"
    try:
        return entry if entry.is_dir() else linked_common_dir(folder)
    except OSError:
        return None


def drop_same_repository(chain: list[Path]) -> list[Path]:
    """From repos nearest first, drop one that is the same repository (same common git dir, compared by identity)
    as a verified linked worktree nearer the target: the worktree's own context already covers it, and judging
    the target against the main checkout's patterns at its path below it (<main>/.claude/worktrees/<name>/...)
    would be wrong. Submodules, nested repos, superprojects and anything unverifiable stay."""
    kept: list[Path] = []
    linked: list[Path] = []  # common dirs of the linked worktrees kept so far
    for repo in chain:
        common = common_dir_of(repo)
        if common is not None and any(same_dir(common, known) for known in linked):
            continue
        kept.append(repo)
        if linked_common_dir(repo) is not None:
            linked.append(common)
    return kept


def repos_above(start: Path) -> list[Path]:
    """Every folder at or above `start` that is a repo, nearest first."""
    found, current = [], start
    while True:
        if is_repo(current):
            found.append(current)
        if current.parent == current:
            return found
        current = current.parent


def nearest_folder(path: Path) -> Path:
    current = path.parent
    while not current.is_dir() and current.parent != current:
        current = current.parent
    return current


def enclosing_repos(file_path: str) -> list[Path]:
    """Every repo that encloses the target, as resolved and as written (see the module docstring)."""
    resolved_start = nearest_folder(resolved(Path(file_path)))
    top = git(resolved_start, "rev-parse", "--show-toplevel")
    found: list[Path] = []
    for start in (resolved_start, nearest_folder(as_written(file_path))):
        chain = ([Path(top)] if top and start is resolved_start else []) + repos_above(start)
        found.extend(drop_same_repository(chain))
    return found


def is_config_file(file_path: str, ctx: Context) -> bool:
    """True when the target is this context's guardrails config (the root's own path or the one in use)."""
    if any(inside == [".claude", "guardrails.json"] for inside in placements(file_path, ctx.root)):
        return True
    return bool(ctx.path) and any(inside == [ctx.path.name] for inside in placements(file_path, ctx.path.parent))


def report(ctx: Context, error: ConfigError) -> int:
    print(f"Guardrails: cannot use {ctx.shown}: {error}. Fix the file (editing it is always allowed), "
          "or tell the owner the guardrails are off.", file=sys.stderr)
    return 2


def pre(event: dict, session: Context) -> int:
    file_path = target_of(event, "file_path", "notebook_path")
    if not file_path:
        return 0
    contexts = [session]
    for root in enclosing_repos(file_path):
        if not any(same_dir(root, known.root) for known in contexts):
            contexts.append(Context(root, find_config(root), absolute=True))
    for ctx in contexts:
        try:
            if ctx is not session:
                ctx.load()
        except ConfigError as error:
            if is_config_file(file_path, ctx):
                continue
            return report(ctx, error)
        message = blocked_by(file_path, ctx)
        if message:
            print(message, file=sys.stderr)
            return 2
    return 0


def post(event: dict, ctx: Context) -> int:
    file_path = target_of(event, "file_path")
    if not file_path:
        return 0
    project = ctx.root
    rel = relatives(file_path, project)[0]
    for pattern, command in ctx.config.get("lint", {}).items():
        if not matches(rel, pattern):
            continue
        try:
            parts = shlex.split(command)
        except ValueError as error:
            parts, problem = [], str(error)
        else:
            problem = "it is empty"
        if not parts:
            print(f"Lint command for {pattern!r} cannot be run ({problem}): {command!r}", file=sys.stderr)
            return 2
        args = [part.replace("{file}", rel) for part in parts]
        # No shell: a file name can never inject a command. which() finds npx.cmd etc. on Windows.
        args[0] = shutil.which(args[0]) or args[0]
        try:
            result = subprocess.run(args, cwd=project, capture_output=True, text=True)
        except FileNotFoundError:
            print(f"Lint command not found for {rel}: {command}", file=sys.stderr)
            return 2
        except OSError as error:
            print(f"Lint command could not run for {rel} ({error}): {command}", file=sys.stderr)
            return 2
        if result.returncode != 0:
            print(f"Lint failed for {rel} ({command}):\n{result.stdout}{result.stderr}".strip(), file=sys.stderr)
            return 2
    return 0


def record_written(record: Path) -> bool:
    """True when the record holds some text. Tolerates any encoding (PowerShell writes ANSI or UTF-16)."""
    try:
        text = record.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return False
    return bool("".join(ch for ch in text if ch not in "\ufeff\ufffd\x00").strip())


def stop(ctx: Context) -> int:
    config, root = ctx.config, ctx.root
    if "review_gate" not in config:
        return 0
    base = config["review_gate"].get("base", "main")  # validated: an object, base a non-empty string
    head = git(root, "rev-parse", "HEAD")
    if not head:
        return 0
    if git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}") is None:
        print(f"Review gate: base '{base}' is not a commit here. Set review_gate.base in {ctx.shown} "
              "to the default branch (for example main, master or origin/main).", file=sys.stderr)
        return 2
    ahead = git(root, "rev-list", "--count", f"{base}..HEAD")
    common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not ahead or ahead == "0" or not common:
        return 0
    record = Path(common) / "kit-reviews" / f"{head}.md"
    if record.is_file() and record_written(record):
        return 0
    print(f"Review gate: HEAD {head} has commits not on '{base}' and no review record at {record.as_posix()}. "
          "Before ending: send this commit to kit:adversarial-reviewer, check its findings against the real files, "
          "then write the record (reviewer, commit, verdict, findings and what was done) as kit:orchestrate describes. "
          "If the owner waived review, write the record with 'waived by owner:' and their reason.", file=sys.stderr)
    return 2


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else ""
    if mode not in ("pre", "post", "stop"):
        print(f"usage: guard.py pre|post|stop (got {mode!r})", file=sys.stderr)
        return 1
    try:
        # Claude Code sends UTF-8; sys.stdin would decode with the locale (cp1252 on Windows) and garble
        # every non-ASCII path, so a protected "dữ-liệu/**" never matched. A non-UTF-8 event is reported.
        event = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
        if not isinstance(event, dict):
            raise ValueError("expected a JSON object")
    except (ValueError, RecursionError) as error:
        print(f"Guardrails: cannot read the hook event ({error}); protection did not run.", file=sys.stderr)
        return 2
    if mode == "stop" and event.get("stop_hook_active"):
        return 0
    try:
        cwd = event.get("cwd")
        if cwd is not None and not isinstance(cwd, str):
            raise EventError(f"cwd must be a string, got {cwd!r}")
        if cwd and "\x00" in cwd:
            raise EventError("cwd contains a NUL byte")
        file_path = target_of(event, "file_path", "notebook_path") if mode != "stop" else None
        if mode != "stop" and not file_path:
            keys = sorted(str(key)[:40] for key in event)[:20]
            raise EventError(f"it names no file (no tool_input.file_path or tool_input.notebook_path; top-level "
                             f"keys {keys}). This hook reads Claude Code's event format and is wired only to "
                             "file-editing tools, so an event without a file comes from another tool or a "
                             "changed format; it is blocked rather than let through")
    except EventError as error:
        print(f"Guardrails: malformed hook event ({error}); protection did not run.", file=sys.stderr)
        return 2
    try:
        root = find_root(Path(cwd or "."))
        ctx = Context(root, find_config(root))
        try:
            ctx.load()
        except ConfigError as error:
            if mode == "pre" and file_path and is_config_file(file_path, ctx):
                ctx.config = {}
            else:
                return report(ctx, error)
        if mode == "pre":
            return pre(event, ctx)
        if mode == "post":
            return post(event, ctx)
        return stop(ctx)
    except EventError as error:
        print(f"Guardrails: malformed hook event ({error}); protection did not run.", file=sys.stderr)
        return 2
    except OSError as error:  # a device name, a pipe or a path the OS refuses to inspect: cannot judge, so block
        print(f"Guardrails: cannot inspect a path in the hook event ({error}); protection did not run.", file=sys.stderr)
        return 2


def run(argv: list[str]) -> int:
    """Entry point: an exception main() did not foresee blocks (exit 2), because exit 1 lets the tool call through.
    Tests call main() directly so such an exception still shows up as a failure there."""
    try:
        return main(argv)
    except Exception as error:  # noqa: BLE001 - fail closed on anything unforeseen
        print(f"Guardrails: internal error ({type(error).__name__}: {error}); protection did not run, so this "
              "call is blocked. Report it to the owner.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    # Messages name paths; in a Windows locale (cp1252) printing a non-ASCII name would raise.
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(run(sys.argv))
