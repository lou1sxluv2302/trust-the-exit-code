"""Claude Code hook for guardrails. Stdlib only, works on Windows, macOS and Linux.

Wire it in .claude/settings.json (see settings.json next to this file):
  PreToolUse  (Edit|Write|MultiEdit|NotebookEdit): python .claude/hooks/guard.py pre
  PostToolUse (Edit|Write|MultiEdit):              python .claude/hooks/guard.py post
  Stop:                                            python .claude/hooks/guard.py stop

Config: .claude/guardrails.json
  {"protected": ["data/**", ".env*"],                 # edits here are blocked
   "lint": {"*.py": "ruff check {file}", "*.ts": "npx eslint {file}"},  # run after each edit
   "review_gate": {"base": "main"}}                    # opt-in: no stopping with unreviewed commits

Exit code 2 = block (pre), send the lint output back to Claude (post), or keep Claude working
(stop). Exit 0 = fine.

Review gate: while HEAD has commits that `base` lacks, Claude may not end its turn until
<git common dir>/kit-reviews/<HEAD sha>.md exists and is not empty (written after a review, see
kit:orchestrate). It lives inside .git, so it is never committed and worktrees share it. The
second Stop in a row (stop_hook_active) is let through, so a refusal cannot loop forever. Config is
read from the repo root, so a session that cd'd into a subfolder is still gated. A broken config or a
base that is not a commit is reported, never silently ignored.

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


def git(project: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(["git", *args], cwd=project, capture_output=True, text=True)
    except FileNotFoundError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def record_written(record: Path) -> bool:
    """True when the record holds some text. Tolerates any encoding (PowerShell writes ANSI or UTF-16)."""
    try:
        text = record.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return False
    return bool("".join(ch for ch in text if ch not in "\ufeff\ufffd\x00").strip())


def stop(event: dict, cwd: Path) -> int:
    if event.get("stop_hook_active"):
        return 0
    top = git(cwd, "rev-parse", "--show-toplevel")
    if not top:
        return 0
    root = Path(top)
    try:
        config = load_config(root)
    except (ValueError, OSError) as error:
        print(f"Review gate: cannot read {root.as_posix()}/.claude/guardrails.json ({error}). Fix the file, "
              "or tell the owner the gate is off.", file=sys.stderr)
        return 2
    if not isinstance(config, dict) or "review_gate" not in config:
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


def main(argv: list[str]) -> int:
    mode = argv[1] if len(argv) > 1 else ""
    event = json.loads(sys.stdin.read() or "{}")
    project = Path(event.get("cwd") or ".")
    if mode == "stop":
        return stop(event, project)
    config = load_config(project)
    if mode == "pre":
        return pre(event, config, project)
    if mode == "post":
        return post(event, config, project)
    print(f"usage: guard.py pre|post|stop (got {mode!r})", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
