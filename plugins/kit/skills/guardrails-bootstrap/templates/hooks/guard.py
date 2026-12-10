"""Claude Code hook for guardrails. Stdlib only, works on Windows, macOS and Linux.

Wire it in .claude/settings.json (see settings.json next to this file):
  PreToolUse  (Edit|Write|MultiEdit|NotebookEdit): python .claude/hooks/guard.py pre
  PostToolUse (Edit|Write|MultiEdit):              python .claude/hooks/guard.py post

Config: .claude/guardrails.json
  {"protected": ["data/**", ".env*"],                 # edits here are blocked
   "lint": {"*.py": "ruff check {file}", "*.ts": "npx eslint {file}"}}  # run after each edit

Exit code 2 = block (pre) or send the lint output back to Claude (post). Exit 0 = fine.

Scope: "protected" stops Claude's file-editing tools only. A shell command (Bash/PowerShell) can
still write there; deny those with permission rules or keep the data outside the repo.
"""
from __future__ import annotations

import fnmatch
import json
import shlex
import shutil
import subprocess
import sys
from pathlib import Path


def load_config(project: Path) -> dict:
    path = project / ".claude" / "guardrails.json"
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def relative(file_path: str, project: Path) -> str:
    path = Path(file_path)
    try:
        return path.resolve().relative_to(project.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def matches(rel: str, pattern: str) -> bool:
    return fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(Path(rel).name, pattern)


def pre(event: dict, config: dict, project: Path) -> int:
    file_path = (event.get("tool_input") or {}).get("file_path") or (event.get("tool_input") or {}).get("notebook_path")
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
    file_path = (event.get("tool_input") or {}).get("file_path")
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


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else ""
    event = json.loads(sys.stdin.read() or "{}")
    project = Path(event.get("cwd") or ".")
    config = load_config(project)
    if mode == "pre":
        return pre(event, config, project)
    if mode == "post":
        return post(event, config, project)
    print(f"usage: guard.py pre|post (got {mode!r})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
