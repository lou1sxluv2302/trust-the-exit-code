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

Project context, the same in all three modes: the project root is `git rev-parse --show-toplevel` run
from the event's cwd (so a session that cd'd into a subfolder, or works in a worktree, is judged by its
own tree); outside git it is $CLAUDE_PROJECT_DIR, then the cwd. If the root is a worktree with no
config of its own, the main checkout's config is used; when both exist the worktree's wins. No config
anywhere means the hook does nothing. A config that cannot be read or fails validation (invalid JSON,
wrong types, unknown key) is reported with its path and exit code 2 in every mode, never silently
ignored. The one exception: `pre` still allows an edit of the config file itself, so it can be fixed.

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


def find_config(root: Path) -> Path | None:
    own = root / ".claude" / "guardrails.json"
    if own.is_file():
        return own
    common = git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if common:
        main = Path(common).parent / ".claude" / "guardrails.json"
        if main.is_file():
            return main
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


def load_config(path: Path | None) -> dict:
    if path is None:
        return {}
    try:
        return validate(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, OSError) as error:
        raise ConfigError(str(error)) from error


def relative(file_path: str, project: Path) -> str:
    path = Path(file_path)
    try:
        return path.resolve().relative_to(project.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def matches(rel: str, pattern: str) -> bool:
    return fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(Path(rel).name, pattern)


def target_of(event: dict, *keys: str) -> str | None:
    tool_input = event.get("tool_input") or {}
    return next((tool_input[key] for key in keys if tool_input.get(key)), None)


def pre(event: dict, config: dict, project: Path) -> int:
    file_path = target_of(event, "file_path", "notebook_path")
    if not file_path:
        return 0
    rel = relative(file_path, project)
    for pattern in config.get("protected", []):
        if matches(rel, pattern):
            print(f"Blocked: '{rel}' matches protected pattern '{pattern}' in .claude/guardrails.json. "
                  "Ask the user before changing it, or change the config if the rule is wrong.", file=sys.stderr)
            return 2
    return 0


def post(event: dict, config: dict, project: Path) -> int:
    file_path = target_of(event, "file_path")
    if not file_path:
        return 0
    rel = relative(file_path, project)
    for pattern, command in config.get("lint", {}).items():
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


def stop(config: dict, root: Path) -> int:
    if "review_gate" not in config:
        return 0
    gate = config["review_gate"]
    base = gate.get("base", "main") if isinstance(gate, dict) else None
    if not isinstance(base, str) or not base.strip():
        print(f"Review gate: review_gate in .claude/guardrails.json must look like {{\"base\": \"main\"}}, got {gate!r}. "
              "Fix it, or remove the key to turn the gate off.", file=sys.stderr)
        return 2
    head = git(root, "rev-parse", "HEAD")
    if not head:
        return 0
    if git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}") is None:
        print(f"Review gate: base '{base}' is not a commit here. Set review_gate.base in .claude/guardrails.json "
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


def is_config_file(event: dict, root: Path, config_path: Path | None) -> bool:
    """True when a `pre` event edits the guardrails config (the project's own or the one in use)."""
    file_path = target_of(event, "file_path", "notebook_path")
    if not file_path:
        return False
    candidates = {(root / ".claude" / "guardrails.json").resolve()}
    if config_path:
        candidates.add(config_path.resolve())
    return Path(file_path).resolve() in candidates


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
    root = find_root(Path(event.get("cwd") or "."))
    config_path = find_config(root)
    try:
        config = load_config(config_path)
    except ConfigError as error:
        if mode == "pre" and is_config_file(event, root, config_path):
            return 0
        shown = (config_path or root / ".claude" / "guardrails.json").as_posix()
        print(f"Guardrails: cannot use {shown}: {error}. Fix the file (editing it is always allowed), "
              "or tell the owner the guardrails are off.", file=sys.stderr)
        return 2
    if mode == "pre":
        return pre(event, config, root)
    if mode == "post":
        return post(event, config, root)
    return stop(config, root)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
