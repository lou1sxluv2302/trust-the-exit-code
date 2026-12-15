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
exist the worktree's wins. No config anywhere means the hook does nothing. post and stop use only the
session's root. `pre` also checks the context of the edited file's own git tree (found from the
nearest existing folder of the target; skipped outside git or when it is the same root), so a file in
another checkout or repo is judged by that project's config too, and either one may block.
A config that cannot be read or fails validation (invalid JSON, wrong types, unknown key) is reported
with its path and exit code 2 in every mode, never silently ignored. The one exception: `pre` still
allows an edit of that config file itself, so it can be fixed. A hook event with fields of the wrong
type, or a target path that cannot be resolved, is reported the same way (exit 2), because exit 1
would not block anything. On Windows the target is resolved first and then respelled plainly (extended-length prefix and
admin-share forms removed, an unresolvable Volume or GLOBALROOT form refused), so every name of one
file is judged alike.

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
import socket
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
        except ValueError:
            return path.as_posix()

    def load(self) -> None:
        if self.path is None:
            return
        try:
            self.config = validate(json.loads(self.path.read_text(encoding="utf-8-sig")))
        except (ValueError, OSError) as error:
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
    main = main_checkout(root)
    if main and main.resolve() != root.resolve():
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
    return config


def plain_path(file_path: str) -> str:
    """Spell a resolved Windows path the plain way: no `\\\\?\\` prefix, and an admin share of this machine
    (`\\\\localhost\\C$\\x`) as the drive path it is (`C:\\x`). Pure string work."""
    if len(file_path) >= 4 and file_path[0] in "\\/" and file_path[1] in "\\/" and file_path[2] == "?" and file_path[3] in "\\/":
        rest = file_path[4:]
        file_path = file_path[:2] + rest[4:] if rest[:3].lower() == "unc" and rest[3:4] in ("\\", "/") else rest
    parts = file_path.replace("/", "\\").split("\\")
    local = {"localhost", "127.0.0.1", ".", socket.gethostname().lower()}
    if len(parts) >= 4 and parts[0] == "" and parts[1] == "" and parts[2].lower() in local \
            and len(parts[3]) == 2 and parts[3][0].isalpha() and parts[3][1] == "$":
        return parts[3][0].upper() + ":\\" + "\\".join(parts[4:])
    return file_path


def resolved(path: Path) -> Path:
    """Path.resolve(), with the errors a hostile or absurd path can raise reported as a malformed event.

    On Windows the resolved path is respelled plainly (see plain_path) because one file has many names. The
    original is resolved first: stripping a prefix before resolving would turn `\\\\?\\Volume{guid}\\x` into a
    relative path judged under the cwd. A form resolve() leaves unresolved is refused, never guessed."""
    try:
        result = path.resolve()
    except (OSError, ValueError, RuntimeError) as error:
        raise EventError(f"cannot resolve the path {str(path)[:80]!r}... ({error})") from error
    if os.name != "nt":
        return result
    plain = Path(plain_path(str(result)))
    if not plain.drive:
        raise EventError(f"cannot tell which file {str(path)[:80]!r} names")
    return plain


def relative(file_path: str, project: Path) -> str:
    path = Path(file_path)
    try:
        return resolved(path).relative_to(resolved(project)).as_posix()
    except ValueError:
        return resolved(path).as_posix()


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
    rel = relative(file_path, ctx.root)
    for pattern in ctx.config.get("protected", []):
        if matches(rel, pattern):
            return (f"Blocked: '{rel}' matches protected pattern '{pattern}' in {ctx.shown}. "
                    "Ask the user before changing it, or change the config if the rule is wrong.")
    return None


def file_root(file_path: str) -> Path | None:
    """Git toplevel of the tree the target file lives in (nearest existing folder), or None outside git."""
    folder = resolved(Path(file_path)).parent
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    top = git(folder, "rev-parse", "--show-toplevel")
    return Path(top) if top else None


def is_config_file(file_path: str, ctx: Context) -> bool:
    """True when the target is this context's guardrails config (its own path or the one in use)."""
    candidates = {resolved(ctx.root / ".claude" / "guardrails.json")}
    if ctx.path:
        candidates.add(resolved(ctx.path))
    return resolved(Path(file_path)) in candidates


def report(ctx: Context, error: ConfigError) -> int:
    print(f"Guardrails: cannot use {ctx.shown}: {error}. Fix the file (editing it is always allowed), "
          "or tell the owner the guardrails are off.", file=sys.stderr)
    return 2


def pre(event: dict, session: Context) -> int:
    file_path = target_of(event, "file_path", "notebook_path")
    if not file_path:
        return 0
    contexts = [session]
    other = file_root(file_path)
    if other is not None and other.resolve() != session.root.resolve():
        contexts.append(Context(other, find_config(other), absolute=True))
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
    rel = relative(file_path, project)
    for pattern, command in ctx.config.get("lint", {}).items():
        if not matches(rel, pattern):
            continue
        args = [part.replace("{file}", rel) for part in shlex.split(command)]
        # No shell: a file name can never inject a command. which() finds npx.cmd etc. on Windows.
        args[0] = shutil.which(args[0]) or args[0]
        try:
            result = subprocess.run(args, cwd=project, capture_output=True, text=True)
        except FileNotFoundError:
            print(f"Lint command not found for {rel}: {command}", file=sys.stderr)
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
    gate = config["review_gate"]
    base = gate.get("base", "main") if isinstance(gate, dict) else None
    if not isinstance(base, str) or not base.strip():
        print(f"Review gate: review_gate in {ctx.shown} must look like {{\"base\": \"main\"}}, got {gate!r}. "
              "Fix it, or remove the key to turn the gate off.", file=sys.stderr)
        return 2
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
        event = json.loads(sys.stdin.read() or "{}")
        if not isinstance(event, dict):
            raise ValueError("expected a JSON object")
    except ValueError as error:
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
    except EventError as error:
        print(f"Guardrails: malformed hook event ({error}); protection did not run.", file=sys.stderr)
        return 2
    root = find_root(Path(cwd or "."))
    ctx = Context(root, find_config(root))
    try:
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


if __name__ == "__main__":
    sys.exit(main(sys.argv))
