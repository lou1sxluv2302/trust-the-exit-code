#!/usr/bin/env python3
"""Record what Grok Build really sends to a hook, with personal data removed before anything is written.

A dev-only tool for the Grok Build test rounds (docs/platforms/grok-round-a.md); it is not part of the plugin.

    python scripts/grok_probe.py setup DIR     make a throwaway project in DIR whose hook configs call `log` on every event
    python scripts/grok_probe.py log [--surface S] [--event E] [--log FILE]
                                               a hook: read the payload on stdin, append one redacted JSON line to FILE

`setup` writes, for the two surfaces:
  DIR/.cursor/hooks.json           Grok desktop: {"version": 1, "hooks": {"<camelCase event>": [{"command": ...}]}}
                                   (shape and events: https://docs.grok.com/build/agents-window/reference/plugins, section "Hooks format", read 2026-12-22;
                                   the "version" key and the project path are from the PR #16 port, not tested)
  DIR/.grok/hooks/kit-probe.json   Grok TUI: {"hooks": {"<PascalCase event>": [{"hooks": [{"type": "command", "command": ...}]}]}}
                                   (https://docs.grok.com/build/features/hooks, sections "Configuration" and "Events", read
                                   2026-12-22). Project hooks need `/hooks-trust`. The TUI also reads `.cursor/hooks.json`,
                                   so one action may log under both surfaces: that is one of the things round A records.
The hook command is `python <this file> log ...`, so `python` must be on the PATH of the hook's shell.

`log` never blocks the session: it exits 0 whatever happens (a hook that exits 2 blocks in Claude Code; whether Grok
treats a non-zero exit the same is unknown, so the probe never tries). What it writes, per call, one JSON object:
  surface, event, utc time, platform, redacted cwd, the byte count of stdin, the redacted stdin text, and the environment:
  for each name in ENV_NAMES whether it is set, plus every other variable starting with GROK_, CURSOR_ or CLAUDE_. A value
  is redacted like the payload; a variable whose name suggests a secret (KEY, TOKEN, SECRET, PASSWORD, AUTH, CREDENTIAL)
  is recorded as set with no value.
Redaction runs on the text before it is stored and once more on the finished line: email addresses, the home directory
(plain, with the other slash, as /c/... and /mnt/c/..., JSON-escaped, URL-encoded), the user name (also URL-encoded),
and long hex or base64-like tokens. It errs towards removing too much.
"""
from __future__ import annotations

import getpass
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, quote_plus

# Events of the Grok desktop hooks reference (https://docs.grok.com/build/agents-window/reference/plugins, "Available hook events"): agent hooks, then Tab and app hooks.
EVENTS = (
    "sessionStart", "sessionEnd", "preToolUse", "postToolUse", "postToolUseFailure", "subagentStart", "subagentStop",
    "beforeShellExecution", "afterShellExecution", "beforeMCPExecution", "afterMCPExecution", "beforeReadFile",
    "afterFileEdit", "beforeSubmitPrompt", "preCompact", "stop", "afterAgentResponse", "afterAgentThought",
    "beforeTabFileRead", "afterTabFileEdit", "workspaceOpen",
)
ENV_NAMES = (
    "CLAUDE_PROJECT_DIR", "CLAUDE_PLUGIN_ROOT", "CURSOR_PROJECT_DIR", "CURSOR_PLUGIN_ROOT",
    "GROK_PROJECT_DIR", "GROK_PLUGIN_ROOT", "GROK_PLUGIN_DATA", "GROK_SESSION_ID",
)
ENV_PREFIXES = ("GROK_", "CURSOR_", "CLAUDE_")
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|AUTH|CREDENTIAL", re.IGNORECASE)
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+(?:@|%40|\\u0040)[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", re.IGNORECASE)
HEX_TOKEN = re.compile(r"(?<![0-9A-Za-z])[0-9A-Fa-f]{32,}(?![0-9A-Za-z])")
MIXED_TOKEN = re.compile(r"(?=[A-Za-z0-9+/_\-]*[0-9])(?=[A-Za-z0-9+/_\-]*[a-z])(?=[A-Za-z0-9+/_\-]*[A-Z])[A-Za-z0-9+/_\-]{32,}={0,2}")
PREFIXED_TOKEN = re.compile(r"\b(?:sk|pk|ghp|gho|ghs|github_pat|xox[a-z]|AKIA|AIza)[A-Za-z0-9_\-]{16,}")
MAX_STDIN = 1_000_000
HOME_MARK, USER_MARK, TOKEN_MARK, EMAIL_MARK = "<home>", "<user>", "<token>", "<email>"


def home_forms(home: str) -> list[str]:
    """Every spelling of the home directory worth removing, longest first."""
    plain = home.rstrip("/\\")
    forward = plain.replace("\\", "/")
    if len(forward) < 4:
        return []
    forms = {plain, forward, forward.replace("/", "\\")}
    drive = re.match(r"^([A-Za-z]):/(.*)$", forward)
    if drive:
        letter, rest = drive.groups()
        forms |= {f"/{letter.lower()}/{rest}", f"/{letter.upper()}/{rest}", f"/mnt/{letter.lower()}/{rest}"}
    for form in list(forms):
        forms.add(json.dumps(form)[1:-1])  # JSON-escaped: backslashes doubled
        forms.add(json.dumps(json.dumps(form)[1:-1])[1:-1])  # escaped twice, a payload inside a string
        forms.add(quote(form, safe=""))
        forms.add(quote(form, safe="/"))
        forms.add(quote_plus(form))
    return sorted(forms, key=len, reverse=True)


def user_forms(names: list[str]) -> list[str]:
    forms = set()
    for name in names:
        if len(name) >= 3:
            forms |= {name, quote(name, safe=""), quote_plus(name), json.dumps(name)[1:-1]}
    return sorted(forms, key=len, reverse=True)


class Redactor:
    def __init__(self, home: str, user: str) -> None:
        names = [user, Path(home.replace("\\", "/")).name]
        self.home = _alternation(home_forms(home))
        self.user = _alternation(user_forms([n for n in names if n]))

    def __call__(self, text: str) -> str:
        text = EMAIL.sub(EMAIL_MARK, text)
        if self.home:
            text = self.home.sub(HOME_MARK, text)
        if self.user:
            text = self.user.sub(USER_MARK, text)
        for token in (PREFIXED_TOKEN, HEX_TOKEN, MIXED_TOKEN):
            text = token.sub(TOKEN_MARK, text)
        return text


def _alternation(forms: list[str]) -> re.Pattern[str] | None:
    return re.compile("|".join(re.escape(f) for f in forms), re.IGNORECASE) if forms else None


def current_redactor() -> Redactor:
    home = str(Path.home())
    try:
        user = getpass.getuser()
    except Exception:
        user = ""
    return Redactor(home, user)


def environment(redact: Redactor, env: dict[str, str]) -> dict[str, object]:
    seen: dict[str, object] = {name: None for name in ENV_NAMES}
    for name, value in env.items():
        if name in ENV_NAMES or name.startswith(ENV_PREFIXES):
            seen[name] = "<set, value withheld>" if SECRET_NAME.search(name) else redact(value)
    return seen


def record(redact: Redactor, surface: str, event: str, raw: bytes, env: dict[str, str], cwd: str) -> str:
    """The finished log line: built from redacted parts, then redacted once more as a whole."""
    text = raw[:MAX_STDIN].decode("utf-8", errors="replace")
    line = json.dumps({
        "surface": surface,
        "event": event,
        "utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platform": sys.platform,
        "cwd": redact(cwd),
        "stdin_bytes": len(raw),
        "stdin": redact(text),
        "env": environment(redact, env),
    }, ensure_ascii=True)
    return redact(line)


def log_main(args: list[str]) -> int:
    """Always 0. A failure is noted in the log when that is possible, never raised into the session."""
    options = {"--surface": "unknown", "--event": "unknown", "--log": "grok-probe-log.jsonl"}
    for name, value in zip(args[::2], args[1::2]):
        if name in options:
            options[name] = value
    redact = None
    try:
        redact = current_redactor()
        raw = sys.stdin.buffer.read(MAX_STDIN + 1) if sys.stdin is not None else b""
        line = record(redact, options["--surface"], options["--event"], raw, dict(os.environ), os.getcwd())
    except Exception as error:
        text = f"probe error: {type(error).__name__}: {error}"
        line = json.dumps({"surface": options["--surface"], "event": options["--event"], "error": redact(text) if redact else "probe error"})
    try:
        with open(options["--log"], "a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
    except Exception:
        pass
    return 0


# Events of the TUI hooks page (https://docs.grok.com/build/features/hooks, "Events").
TUI_EVENTS = (
    "SessionStart", "SessionEnd", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure",
    "PermissionDenied", "Stop", "StopFailure", "Notification", "SubagentStart", "SubagentStop", "PreCompact", "PostCompact",
)


def hook_command(surface: str, event: str, script: Path, log: Path) -> str:
    return f'python "{script}" log --surface {surface} --event {event} --log "{log}"'


def hook_config(surface: str, script: Path, log: Path) -> dict[str, object]:
    if surface == "tui":
        return {"hooks": {event: [{"hooks": [{"type": "command", "command": hook_command(surface, event, script, log)}]}] for event in TUI_EVENTS}}
    return {"version": 1, "hooks": {event: [{"command": hook_command(surface, event, script, log)}] for event in EVENTS}}


def setup_main(args: list[str]) -> int:
    if len(args) != 1:
        print("usage: grok_probe.py setup DIR", file=sys.stderr)
        return 2
    project = Path(args[0]).resolve()
    script = Path(__file__).resolve()
    log = project / "grok-probe-log.jsonl"
    targets = {"desktop": project / ".cursor" / "hooks.json", "tui": project / ".grok" / "hooks" / "kit-probe.json"}
    for surface, path in targets.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(hook_config(surface, script, log), indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"wrote {path}")
    print(f"each hook call appends one redacted line to {log}")
    print("TUI: run /hooks-trust in the project before the first prompt (https://docs.grok.com/build/features/hooks, section Configuration).")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) >= 2 and argv[1] == "log":
        return log_main(argv[2:])
    if len(argv) >= 2 and argv[1] == "setup":
        return setup_main(argv[2:])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
