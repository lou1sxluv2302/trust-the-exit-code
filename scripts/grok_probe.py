#!/usr/bin/env python3
"""Record what Grok Build really sends to a hook, with personal data removed before anything is written.

A dev-only tool for the Grok Build test rounds (docs/platforms/grok-round-a.md); it is not part of the plugin.

    python scripts/grok_probe.py setup DIR [--force]
                                    make a throwaway project in DIR whose hook configs call `log` on every event
    python scripts/grok_probe.py log [--source S] [--event E] [--log FILE]
                                    a hook: read the payload on stdin, append one redacted JSON line to FILE

`setup` writes, one file per config source (the TUI also reads `.cursor/hooks.json`, so one action may log under both
sources: that is one of the things round A records, and `--source` in each command says which file fired it):
  DIR/.cursor/hooks.json           source `cursor-hooks`: {"version": 1, "hooks": {"<camelCase event>": [{"command": ...}]}}
                                   (https://docs.grok.com/build/agents-window/hooks, "One hooks.json with version 1, at
                                   .cursor/hooks.json"; events: https://docs.grok.com/build/agents-window/reference/plugins,
                                   "Hooks format", read 2026-12-22)
  DIR/.grok/hooks/kit-probe.json   source `grok-hooks`: {"hooks": {"<PascalCase event>": [{"hooks": [{"type": "command", "command": ...}]}]}}
                                   (https://docs.grok.com/build/features/hooks, "Configuration" and "Events", read
                                   2026-12-22; project hooks need `/hooks-trust`)
A hook run from `.claude/settings.json` is added by hand (probe P3) with `--source claude-settings`.
`setup` refuses to overwrite a hook file without `--force`, refuses a `.cursor`, `.grok` or `.claude` folder that is a
symlink, a junction or resolves outside DIR, and turns a file error into exit 2 with a message.
The hook command is `python <this file> log ...`, so `python` must be on the PATH of the hook's shell.

`log` never blocks the session: it exits 0 whatever happens, unknown arguments included (a hook that exits 2 blocks in
Claude Code; whether Grok treats a non-zero exit the same is unknown, so the probe never tries). It reads stdin with a
deadline of STDIN_SECONDS (the TUI kills a PreToolUse hook after 5 s, https://docs.grok.com/build/features/hooks,
"Configuration"); a payload not finished by then is logged as read, with "stdin_complete": false. What it writes, per
call, one JSON object: source, event, utc time, platform, redacted cwd, the byte count of stdin, the redacted stdin,
the top-level payload key names and their style (`hookEventName` camelCase, `hook_event_name` snake_case), the
environment (for each name in ENV_NAMES whether it is set, plus every other variable starting with GROK_, CURSOR_ or
CLAUDE_; a variable whose name suggests a secret is recorded as set with no value) and whether SHELL, ComSpec and
PSModulePath are set (which shell runs the hook).

Redaction. Stdin is decoded (UTF-8, UTF-16 or UTF-32 by BOM or by the NUL-byte pattern; undecodable input is logged as
{"undecodable": <byte count>} and nothing else). When it parses as JSON, the string values are redacted and the keys,
the event and the source are not; the result is serialised again. A text that is not JSON is redacted whole. Before
matching, each text is decoded to a fixed point (NFKC, `\\uXXXX` escapes, percent encoding, up to 5 rounds), so an escaped
or repeatedly encoded secret cannot hide; the logged text is the decoded one. Removed: email addresses (internationalised
ones too), the home directory in every spelling (plain, other slash, doubled backslash, /c/..., /mnt/c/..., the Windows 8.3 short
form), a name of the form `<first 6 characters of the user name, upper case>~<digits>`, the user name where it stands as a
word or path segment (never inside a longer word), `scheme://user:pass@` userinfo, `Bearer <token>`, JWTs, prefixed
tokens (sk-, ghp_, ...), and any run of 32 or more of [A-Za-z0-9+/_-] that is all hex or holds a digit, a lower and an
upper case letter. Every pattern is linear in the input: runs are matched once and judged in Python, and the email,
userinfo and Bearer scans walk a bounded window around each marker, so a 1 MB payload of one repeated character takes
well under a second (tests/test_grok_probe.py measures growth with tests/growth.py).
"""
from __future__ import annotations

import getpass
import json
import os
import re
import stat
import sys
import threading
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

# Events of the Grok desktop hooks reference (https://docs.grok.com/build/agents-window/reference/plugins, "Available hook events"): agent hooks, then Tab and app hooks.
EVENTS = (
    "sessionStart", "sessionEnd", "preToolUse", "postToolUse", "postToolUseFailure", "subagentStart", "subagentStop",
    "beforeShellExecution", "afterShellExecution", "beforeMCPExecution", "afterMCPExecution", "beforeReadFile",
    "afterFileEdit", "beforeSubmitPrompt", "preCompact", "stop", "afterAgentResponse", "afterAgentThought",
    "beforeTabFileRead", "afterTabFileEdit", "workspaceOpen",
)
# Events of the TUI hooks page (https://docs.grok.com/build/features/hooks, "Events").
TUI_EVENTS = (
    "SessionStart", "SessionEnd", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure",
    "PermissionDenied", "Stop", "StopFailure", "Notification", "SubagentStart", "SubagentStop", "PreCompact", "PostCompact",
)
SOURCES = {"cursor-hooks": ".cursor/hooks.json", "grok-hooks": ".grok/hooks/kit-probe.json"}
ENV_NAMES = (
    "CLAUDE_PROJECT_DIR", "CLAUDE_PLUGIN_ROOT", "CURSOR_PROJECT_DIR", "CURSOR_PLUGIN_ROOT",
    "GROK_PROJECT_DIR", "GROK_PLUGIN_ROOT", "GROK_PLUGIN_DATA", "GROK_SESSION_ID", "GROK_HOOK_EVENT", "GROK_HOOK_NAME",
    "GROK_WORKSPACE_ROOT",
)
SHELL_NAMES = ("SHELL", "ComSpec", "PSModulePath")
ENV_PREFIXES = ("GROK_", "CURSOR_", "CLAUDE_")
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|AUTH|CREDENTIAL", re.IGNORECASE)

TOKEN_CLASS = "A-Za-z0-9+/_\\-"
# Each pattern starts only at the start of a run (a lookbehind on the run's class), so a long run is read once.
TOKEN_RUN = re.compile(rf"(?<![{TOKEN_CLASS}])[{TOKEN_CLASS}]{{32,}}={{0,2}}")
DOTTED_RUN = re.compile(r"(?<![A-Za-z0-9_\-.])[A-Za-z0-9_\-]{4,}(?:\.[A-Za-z0-9_\-]{4,}){2,}")
PREFIXED_TOKEN = re.compile(r"(?<![A-Za-z0-9])(?:sk|pk|ghp|gho|ghs|github_pat|xox[a-z]|AKIA|AIza)[A-Za-z0-9_\-]{16,}")
HEX_ONLY = re.compile(r"[0-9A-Fa-f]+")
MAX_STDIN = 1_000_000
STDIN_SECONDS = 3.0
LOCAL_MAX, DOMAIN_MAX, USERINFO_MAX = 64, 255, 512
HOME_MARK, USER_MARK, TOKEN_MARK, EMAIL_MARK, USERINFO_MARK = "<home>", "<user>", "<token>", "<email>", "<userinfo>"
ESCAPE_U = re.compile(r"\\u([0-9a-fA-F]{4})")


def short_home(home: str) -> str | None:
    """The Windows 8.3 short form of the home directory, or None (not Windows, no short form, any error)."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        buffer = ctypes.create_unicode_buffer(1024)
        size = ctypes.windll.kernel32.GetShortPathNameW(home, buffer, len(buffer))  # type: ignore[attr-defined]
        return buffer.value if 0 < size < len(buffer) and buffer.value.lower() != home.lower() else None
    except Exception:
        return None


def home_forms(home: str) -> list[str]:
    """Every spelling of the home directory worth removing (matched case-insensitively, on decoded text), longest first."""
    plain = home.rstrip("/\\")
    forward = plain.replace("\\", "/")
    if len(forward) < 4:
        return []
    forms = {plain, forward, forward.replace("/", "\\")}
    short = short_home(plain)
    if short:
        forms |= {short, short.replace("\\", "/")}
    for form in list(forms):
        drive = re.match(r"^([A-Za-z]):/(.*)$", form.replace("\\", "/"))
        if drive:
            letter, rest = drive.groups()
            forms |= {f"/{letter.lower()}/{rest}", f"/{letter.upper()}/{rest}", f"/mnt/{letter.lower()}/{rest}"}
    for form in list(forms):
        forms.add(form.replace("\\", "\\\\"))  # a backslash path inside a string that was escaped once more
        forms.add(form.replace(" ", "+"))  # form-encoded (quote_plus)
    return sorted(forms, key=len, reverse=True)


def short_prefixes(names: list[str]) -> list[str]:
    """The first 6 characters, upper case, of each name without spaces and dots: the start of its 8.3 form."""
    return sorted({re.sub(r"[ .]", "", n)[:6].upper() for n in names if len(re.sub(r"[ .]", "", n)) >= 3})


def decode_fixed_point(text: str) -> str:
    """NFKC, `\\uXXXX` escapes and percent encoding undone until the text stops changing (at most 5 rounds)."""
    for _ in range(5):
        new = unicodedata.normalize("NFKC", text)
        new = ESCAPE_U.sub(lambda m: chr(int(m.group(1), 16)), new)
        new = unquote(new)
        if new == text:
            break
        text = new
    return text


def _token_like(run: str) -> bool:
    body = run.rstrip("=")
    if HEX_ONLY.fullmatch(body):
        return True
    return any(c.isdigit() for c in body) and any(c.islower() for c in body) and any(c.isupper() for c in body)


def _redact_runs(text: str) -> str:
    text = DOTTED_RUN.sub(lambda m: TOKEN_MARK if m.group(0).startswith("eyJ") else m.group(0), text)
    text = PREFIXED_TOKEN.sub(TOKEN_MARK, text)
    return TOKEN_RUN.sub(lambda m: TOKEN_MARK if _token_like(m.group(0)) else m.group(0), text)


def _redact_userinfo(text: str) -> str:
    out, pos = [], 0
    while True:
        at = text.find("://", pos)
        if at < 0:
            break
        start, end = at + 3, at + 3
        limit = min(len(text), start + USERINFO_MAX)
        while end < limit and text[end] not in "/\\ \t\r\n\"'?#@":
            end += 1
        if end < len(text) and text[end] == "@" and end > start:
            out.append(text[pos:start] + USERINFO_MARK)
            pos = end
        else:
            out.append(text[pos:start])
            pos = start
    out.append(text[pos:])
    return "".join(out)


def _redact_bearer(text: str) -> str:
    lowered, out, pos = text.lower(), [], 0
    while True:
        at = lowered.find("bearer", pos)
        if at < 0:
            break
        start = at + 6
        gap = start
        while gap < len(text) and gap < start + 8 and text[gap] in " \t":
            gap += 1
        end = gap
        while end < len(text) and end < gap + 4096 and (text[end].isalnum() or text[end] in "._~+/=-"):
            end += 1
        if gap > start and end - gap >= 8:
            out.append(text[pos:gap] + TOKEN_MARK)
            pos = end
        else:
            out.append(text[pos:start])
            pos = start
    out.append(text[pos:])
    return "".join(out)


def _redact_emails(text: str) -> str:
    """Each `@` with a bounded local part before it and a dotted domain after it (letters of any script allowed)."""
    out, pos, at = [], 0, text.find("@")
    while at >= 0:
        left = at
        while left > pos and at - left < LOCAL_MAX and (text[left - 1].isalnum() or text[left - 1] in "._%+-"):
            left -= 1
        right = at + 1
        while right < len(text) and right - at <= DOMAIN_MAX and (text[right].isalnum() or text[right] in ".-"):
            right += 1
        domain = text[at + 1:right].rstrip(".-")
        tld = domain.rsplit(".", 1)[-1]
        if left < at and "." in domain and len(tld) >= 2 and tld.isalpha() and domain.split(".", 1)[0] != "":
            out.append(text[pos:left] + EMAIL_MARK)
            pos = at + 1 + len(domain)
            at = text.find("@", pos)
        else:
            at = text.find("@", at + 1)
    out.append(text[pos:])
    return "".join(out)


class Redactor:
    def __init__(self, home: str, user: str) -> None:
        names = [n for n in (user, Path(home.replace("\\", "/")).name) if len(n) >= 3]
        forms = home_forms(home)
        self.home = re.compile("|".join(re.escape(f) for f in forms), re.IGNORECASE) if forms else None
        words = [re.escape(n) for n in sorted(set(names), key=len, reverse=True)]
        self.user = re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(words) + r")(?![A-Za-z0-9])", re.IGNORECASE) if words else None
        prefixes = short_prefixes(names)
        self.short = re.compile(r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(p) for p in prefixes) + r")~[0-9]+", re.IGNORECASE) if prefixes else None

    def __call__(self, text: str, user: bool = True) -> str:
        """The text decoded to a fixed point, then redacted. `user=False` leaves the user name (a word) alone."""
        text = decode_fixed_point(text)
        if self.home:  # first: a path is also a long run of token characters
            text = self.home.sub(HOME_MARK, text)
        if self.short:
            text = self.short.sub(USER_MARK, text)
        text = _redact_userinfo(text)
        text = _redact_bearer(text)
        text = _redact_runs(text)
        text = _redact_emails(text)
        if user and self.user:
            text = self.user.sub(USER_MARK, text)
        return text

    def value(self, node: object) -> object:
        """Redact the string values of a parsed JSON structure; keys and numbers stay."""
        if isinstance(node, str):
            return self(node)
        if isinstance(node, list):
            return [self.value(item) for item in node]
        if isinstance(node, dict):
            return {key: self.value(item) for key, item in node.items()}
        return node


def current_redactor() -> Redactor:
    home = str(Path.home())
    try:
        user = getpass.getuser()
    except Exception:
        user = ""
    return Redactor(home, user)


def decode_bytes(raw: bytes) -> str | None:
    """The text of the payload, or None when no known encoding reads it (BOM first, then the NUL-byte pattern)."""
    for mark, codec in ((b"\xff\xfe\x00\x00", "utf-32"), (b"\x00\x00\xfe\xff", "utf-32"), (b"\xff\xfe", "utf-16"),
                        (b"\xfe\xff", "utf-16"), (b"\xef\xbb\xbf", "utf-8-sig")):
        if raw.startswith(mark):
            codec_try = codec
            break
    else:
        codec_try = "utf-8"
        if b"\x00" in raw[:4]:
            head = raw[:4].ljust(4, b"\x01")
            if head[1:4] == b"\x00\x00\x00" and head[0] != 0:
                codec_try = "utf-32-le"
            elif head[0:3] == b"\x00\x00\x00" and head[3] != 0:
                codec_try = "utf-32-be"
            elif head[1] == 0 and head[0] != 0:
                codec_try = "utf-16-le"
            elif head[0] == 0 and head[1] != 0:
                codec_try = "utf-16-be"
    try:
        return raw.decode(codec_try) if codec_try != "utf-8" else raw.decode("utf-8", errors="replace")
    except (UnicodeDecodeError, ValueError):
        return None


def key_style(payload: object) -> str:
    keys = payload if isinstance(payload, dict) else {}
    camel, snake = "hookEventName" in keys, "hook_event_name" in keys
    return "hookEventName" if camel and not snake else "hook_event_name" if snake and not camel else "both" if camel else "none"


def environment(redact: Redactor, env: dict[str, str]) -> dict[str, object]:
    seen: dict[str, object] = {name: None for name in ENV_NAMES}
    for name, value in env.items():
        if name in ENV_NAMES or name.startswith(ENV_PREFIXES):
            seen[name] = "<set, value withheld>" if SECRET_NAME.search(name) else redact(value)
    return seen


def record(redact: Redactor, source: str, event: str, raw: bytes, env: dict[str, str], cwd: str, complete: bool = True) -> str:
    """The finished log line. The source and the event are the hook's own arguments and are not redacted."""
    entry: dict[str, object] = {"source": source, "event": event}
    text = decode_bytes(raw[:MAX_STDIN])
    if text is None:
        entry["undecodable"] = len(raw)
        return json.dumps(entry, ensure_ascii=True)
    try:
        payload = json.loads(text.lstrip("\ufeff"))
    except ValueError:
        payload = None
    if isinstance(payload, (dict, list)):
        shown = json.dumps(redact.value(payload), ensure_ascii=True)
        keys = sorted(payload) if isinstance(payload, dict) else []
    else:
        shown, keys = redact(text), []
    entry.update({
        "utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platform": sys.platform,
        "cwd": redact(cwd),
        "stdin_bytes": len(raw),
        "stdin_complete": complete,
        "key_style": key_style(payload),
        "top_keys": keys,
        "stdin": shown,
        "env": environment(redact, env),
        "shell_env": {name: name in env for name in SHELL_NAMES},
    })
    line = json.dumps(entry, ensure_ascii=True)
    return redact(line, user=False)  # a second pass for what a key or a name might carry; the user name is a word and stays


def read_stdin(seconds: float) -> tuple[bytes, bool]:
    """Everything stdin gives within `seconds` and whether it reached the end (a reader thread: works on Windows pipes)."""
    if sys.stdin is None:
        return b"", True
    chunks: list[bytes] = []
    done = threading.Event()

    def reader() -> None:
        try:
            fd = sys.stdin.fileno()
            total = 0
            while total <= MAX_STDIN:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
        except Exception:
            pass
        done.set()

    threading.Thread(target=reader, daemon=True).start()
    finished = done.wait(seconds)
    return b"".join(list(chunks)), finished


def parse_log_args(args: list[str]) -> dict[str, str]:
    """Known options only; anything else is skipped, never an error."""
    options = {"--source": "unknown", "--event": "unknown", "--log": "grok-probe-log.jsonl"}
    index = 0
    while index < len(args):
        if args[index] in options and index + 1 < len(args):
            options[args[index]] = args[index + 1]
            index += 2
        else:
            index += 1
    return options


def log_main(args: list[str]) -> int:
    """Always 0. A failure is noted in the log when that is possible, never raised into the session."""
    options = parse_log_args(args)
    redact = None
    complete = True
    try:
        redact = current_redactor()
        raw, complete = read_stdin(STDIN_SECONDS)
        line = record(redact, options["--source"], options["--event"], raw, dict(os.environ), os.getcwd(), complete)
    except Exception as error:
        text = f"probe error: {type(error).__name__}: {error}"
        line = json.dumps({"source": options["--source"], "event": options["--event"], "error": redact(text) if redact else "probe error"})
    try:
        with open(options["--log"], "a", encoding="utf-8", newline="\n") as handle:
            handle.write(line + "\n")
    except Exception:
        pass
    if not complete:  # the reader thread is still blocked on stdin: leave without waiting for it
        sys.stdout.flush()
        os._exit(0)
    return 0


def hook_command(source: str, event: str, script: Path, log: Path) -> str:
    return f'python "{script}" log --source {source} --event {event} --log "{log}"'


def hook_config(source: str, script: Path, log: Path) -> dict[str, object]:
    if source == "grok-hooks":
        return {"hooks": {event: [{"hooks": [{"type": "command", "command": hook_command(source, event, script, log)}]}] for event in TUI_EVENTS}}
    return {"version": 1, "hooks": {event: [{"command": hook_command(source, event, script, log)}] for event in EVENTS}}


def _unsafe_folder(folder: Path, project: Path) -> str | None:
    """Why `folder` may not be written through, or None."""
    if not folder.exists() and not folder.is_symlink():
        return None
    try:
        info = folder.lstat()
    except OSError as error:
        return f"cannot be read ({error})"
    if folder.is_symlink() or getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
        return "is a symlink or junction"
    try:
        folder.resolve().relative_to(project.resolve())
    except ValueError:
        return "resolves outside the project folder"
    return None


def setup_main(args: list[str]) -> int:
    force = "--force" in args
    names = [a for a in args if a != "--force"]
    if len(names) != 1:
        print("usage: grok_probe.py setup DIR [--force]", file=sys.stderr)
        return 2
    try:
        project = Path(names[0]).resolve()
        script = Path(__file__).resolve()
        log = project / "grok-probe-log.jsonl"
        for folder in (".cursor", ".grok", ".claude"):
            for path in (project / folder, project / folder / "hooks"):
                why = _unsafe_folder(path, project)
                if why:
                    print(f"refused: {path} {why}; remove it or use another folder", file=sys.stderr)
                    return 2
        targets = {source: project / rel for source, rel in SOURCES.items()}
        clash = [p for p in targets.values() if p.exists() or p.is_symlink()]
        if clash and not force:
            print(f"refused: {clash[0]} exists; pass --force to overwrite it", file=sys.stderr)
            return 2
        for source, path in targets.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            why = _unsafe_folder(path.parent, project)
            if why:
                print(f"refused: {path.parent} {why}", file=sys.stderr)
                return 2
            path.write_text(json.dumps(hook_config(source, script, log), indent=2) + "\n", encoding="utf-8", newline="\n")
            print(f"wrote {path}")
    except OSError as error:
        print(f"setup failed: {error}", file=sys.stderr)
        return 2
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
