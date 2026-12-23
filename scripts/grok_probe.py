#!/usr/bin/env python3
"""Record the SHAPE of what Grok Build sends to a hook, never its values.

A dev-only tool for the Grok Build test rounds (docs/platforms/grok-round-a.md); it is not part of the plugin.

    python scripts/grok_probe.py setup DIR [--force]
                                    make a throwaway project in DIR whose hook configs call `log` on every event
    python scripts/grok_probe.py log [--source S] [--event E] [--log FILE]
                                    a hook: read the payload on stdin, append one JSON line to FILE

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
`setup` refuses to overwrite a hook file without `--force`, refuses to write through a hard link (a file with more than
one link) even with it, refuses a `.cursor`, `.grok` or `.claude` folder that is a symlink, a junction or resolves
outside DIR, and turns a file error into exit 2 with a message.
The hook command is `python <this file> log ...`, so `python` must be on the PATH of the hook's shell.

What `log` writes, and what it does not. It records the shape of the event and no value of it, so the file holds nothing
personal and can be sent as it is. One call writes one line, one JSON object, ASCII only, whatever stdin held:
  source, event      the `--source` and `--event` arguments, only when they are names (NAME below), else `<name len=N>`
  utc, platform      the time and `sys.platform`
  cwd                the shape of the hook's working directory (a string shape, below)
  stdin_bytes        the true byte count of stdin, also beyond the 1 MB the probe keeps; stdin_capped says it was cut
  stdin_complete     false when stdin was not at its end after 1 s (the TUI kills a SessionEnd hook after 1.5 s and a
                     PreToolUse hook after 5 s, https://docs.grok.com/build/features/hooks, "Configuration", the timeout
                     table); the line is written and the call ends without waiting for stdin
  encoding           utf-8, utf-8-sig, utf-16-le/be or utf-32-le/be (by byte order mark only), or `undecodable`: bytes that
                     are not valid UTF-8 and have no mark; only the byte count is logged then
  payload_event, payload_event_camel, payload_tool
                     the payload's `hook_event_name` (else `hookEventName`) as payload_event, and `hookEventName` as
                     payload_event_camel only when both keys exist (the TUI sends both, with different values for some
                     events); `tool_name` / `toolName` as payload_tool; each only when it is a name, else `<name len=N>`
  key_style, top_keys
                     which spelling of the event key is used (`hookEventName`, `hook_event_name`, both, none) and the
                     top-level keys
  shape              the payload with every value replaced by its shape: a string by {"str": length, "path": "abs-win" |
                     "abs-posix" | "unc" | "rel" | null, "sep": "\\" | "/" | null} (path and sep tell whether a file path is
                     absolute or relative and which separator it uses), a number by "int" or "float", true, false and
                     null as they are, an array by {"array": length, "first": shapes of the first 3 items}, an object by
                     its keys with their shapes. A key that is not an identifier (KEY below) becomes `<key N>`, N its
                     position, so a path or an address used as a key is never written. Depth is cut at 8 levels and the
                     count of nodes at 2000, and `truncated` says so. A body that is not JSON is {"not_json": length}.
  env                the names, never the values, of the variables starting with GROK_, CURSOR_ or CLAUDE_
  shell_env          whether SHELL, ComSpec and PSModulePath are set (which shell runs the hook)
A string value is never written, with the two exceptions above (event and tool name, which a matcher needs) and only when
they have the form of a name.

`log` never blocks the session: it exits 0 whatever happens, unknown arguments, closed output streams and an unwritable
log included. The reference documents what a non-zero exit does (`plugins/kit/skills/platforms/references/grok-build.md`,
rows "Exit codes, desktop" and "Exit codes, TUI"): exit 2 blocks on both surfaces, any other non-zero exit fails open on the desktop, and a timeout, crash or
malformed output fails open on the TUI; the probe never exits non-zero, so it cannot show that and probe P3 does it with a
separate command. Each line is written with one `write` that concurrent hooks cannot interleave or lose (append mode on POSIX,
a lock on Windows). Every step is linear in the input, and the shaper visits at most 2000 nodes.
"""
from __future__ import annotations

import json
import os
import re
import stat
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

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
SHELL_NAMES = ("SHELL", "ComSpec", "PSModulePath")
ENV_NAME = re.compile(r"(GROK|CURSOR|CLAUDE)_[A-Za-z0-9_]{0,60}")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,63}")  # the only strings the probe ever writes: event and tool names
KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")  # an object key is kept only when it is an identifier
MAX_STDIN = 1_000_000
STDIN_SECONDS = 1.0  # the TUI kills a SessionEnd hook after 1.5 s; the line must be written before that
MAX_DEPTH, MAX_NODES, MAX_KEYS, MAX_ENV = 8, 2000, 100, 200
EVENT_KEYS = ("hook_event_name", "hookEventName")
TOOL_KEYS = ("tool_name", "toolName")
BOMS = ((b"\xff\xfe\x00\x00", "utf-32-le"), (b"\x00\x00\xfe\xff", "utf-32-be"), (b"\xff\xfe", "utf-16-le"),
        (b"\xfe\xff", "utf-16-be"), (b"\xef\xbb\xbf", "utf-8-sig"))


def name_or_length(value: object) -> object:
    """The text itself when it has the form of a name, else `<name len=N>`; None for anything that is not text."""
    if not isinstance(value, str):
        return None
    return value if NAME.fullmatch(value) else f"<name len={len(value)}>"


def string_shape(text: str) -> dict[str, object]:
    """Length, whether the text reads as a file path (and how), and its first separator: never a character of it."""
    if text[:2] == "\\\\" or text[:2] == "//":
        kind = "unc"
    elif len(text) >= 3 and text[0].isascii() and text[0].isalpha() and text[1] == ":" and text[2] in "\\/":
        kind = "abs-win"
    elif text[:1] == "/":
        kind = "abs-posix"
    elif ("/" in text or "\\" in text) and "\n" not in text and "\r" not in text:
        kind = "rel"
    else:
        kind = None
    sep = None
    if kind:
        slash, back = text.find("/"), text.find("\\")
        sep = "/" if back < 0 or 0 <= slash < back else "\\"
    return {"str": len(text), "path": kind, "sep": sep}


class Shaper:
    """The payload with every value replaced by its shape; visits at most MAX_NODES nodes."""

    def __init__(self) -> None:
        self.nodes = 0
        self.truncated = False

    def shape(self, node: object, depth: int = 0) -> object:
        self.nodes += 1
        if self.nodes > MAX_NODES or depth > MAX_DEPTH:
            self.truncated = True
            return "<cut>"
        if node is None or isinstance(node, bool):
            return node
        if isinstance(node, int):
            return "int"
        if isinstance(node, float):
            return "float"
        if isinstance(node, str):
            return string_shape(node)
        if isinstance(node, list):
            if len(node) > 3:
                self.truncated = True
            return {"array": len(node), "first": [self.shape(item, depth + 1) for item in node[:3]]}
        if isinstance(node, dict):
            out: dict[str, object] = {}
            for position, (key, item) in enumerate(node.items()):
                if position >= MAX_KEYS:
                    self.truncated = True
                    break
                out[key if KEY.fullmatch(key) else f"<key {position}>"] = self.shape(item, depth + 1)
            return out
        return "<other>"


def top_keys(payload: object) -> list[str]:
    if not isinstance(payload, dict):
        return []
    return [key if KEY.fullmatch(key) else f"<key {position}>" for position, key in enumerate(list(payload)[:MAX_KEYS])]


def key_style(payload: object) -> str:
    keys = payload if isinstance(payload, dict) else {}
    camel, snake = "hookEventName" in keys, "hook_event_name" in keys
    return "hookEventName" if camel and not snake else "hook_event_name" if snake and not camel else "both" if camel else "none"


def event_names(payload: object) -> dict[str, object]:
    """payload_event: `hook_event_name`, else `hookEventName`; payload_event_camel: `hookEventName` when both keys exist."""
    keys = payload if isinstance(payload, dict) else {}
    out: dict[str, object] = {"payload_event": first_value(payload, EVENT_KEYS)}
    if "hookEventName" in keys and "hook_event_name" in keys:
        out["payload_event_camel"] = name_or_length(keys["hookEventName"])
    return out


def first_value(payload: object, keys: tuple[str, ...]) -> object:
    if isinstance(payload, dict):
        for key in keys:
            if key in payload:
                return name_or_length(payload[key])
    return None


def decode_bytes(raw: bytes) -> tuple[str, str | None]:
    """(encoding, text); the text is None when the bytes are not valid in the encoding their mark names or in UTF-8."""
    for mark, codec in BOMS:
        if raw.startswith(mark):
            try:
                return codec, raw[len(mark):].decode("utf-8" if codec == "utf-8-sig" else codec)
            except ValueError:
                return "undecodable", None
    try:
        return "utf-8", raw.decode("utf-8")
    except ValueError:
        return "undecodable", None


def environment(env: dict[str, str]) -> dict[str, object]:
    names = sorted(name for name in env if name.startswith(("GROK_", "CURSOR_", "CLAUDE_")))
    shown = [name if ENV_NAME.fullmatch(name) else f"<name len={len(name)}>" for name in names[:MAX_ENV]]
    return {"names": shown, "truncated": len(names) > MAX_ENV}


def _int_type(_text: str) -> int:
    return 0  # the shaper logs the type only; a 5000-digit integer is valid JSON and must not be read as a number


def _float_type(_text: str) -> float:
    return 0.0


def record(source: str, event: str, raw: bytes, env: dict[str, str], cwd: str, complete: bool = True, total: int | None = None) -> str:
    """The finished log line: ASCII, one line, no value. `raw` is what was kept, `total` the true byte count."""
    total = len(raw) if total is None else total
    entry: dict[str, object] = {
        "source": name_or_length(source), "event": name_or_length(event),
        "utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "platform": sys.platform,
        "stdin_bytes": total, "stdin_complete": complete, "stdin_capped": total > len(raw),
    }
    encoding, text = decode_bytes(raw)
    entry["encoding"] = encoding
    if text is not None:
        try:
            payload = json.loads(text, parse_int=_int_type, parse_float=_float_type)
        except (ValueError, RecursionError):
            entry["shape"] = {"not_json": len(text)}
        else:
            shaper = Shaper()
            entry.update({**event_names(payload), "payload_tool": first_value(payload, TOOL_KEYS),
                          "key_style": key_style(payload), "top_keys": top_keys(payload), "shape": shaper.shape(payload),
                          "truncated": shaper.truncated})
        entry["cwd"] = string_shape(cwd)
        entry["env"] = environment(env)
        entry["shell_env"] = {name: name in env for name in SHELL_NAMES}
    return json.dumps(entry, ensure_ascii=True)


def read_stdin(seconds: float) -> tuple[bytes, int, bool]:
    """(the first MAX_STDIN bytes, the true byte count, whether stdin reached its end within `seconds`).

    A reader thread, so it works on Windows pipes; bytes beyond the cap are counted and dropped."""
    if sys.stdin is None:
        return b"", 0, True
    state: dict[str, object] = {"chunks": [], "kept": 0, "total": 0, "eof": False}
    done = threading.Event()

    def reader() -> None:
        try:
            fd = sys.stdin.fileno()
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    state["eof"] = True
                    break
                state["total"] += len(chunk)  # type: ignore[operator]
                room = MAX_STDIN - state["kept"]  # type: ignore[operator]
                if room > 0:
                    state["chunks"].append(chunk[:room])  # type: ignore[attr-defined]
                    state["kept"] += min(room, len(chunk))  # type: ignore[operator]
        except Exception:
            pass
        done.set()

    threading.Thread(target=reader, daemon=True).start()
    done.wait(seconds)
    chunks = list(state["chunks"])  # type: ignore[call-overload]
    return b"".join(chunks), int(state["total"]), bool(state["eof"])  # type: ignore[call-overload]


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


LOCK_OFFSET = 1 << 40  # a byte far beyond the end of the log: locking it never blocks a reader of the log


def append_line(path: str, line: str) -> None:
    """Append `line` and a newline with one write, so concurrent hooks neither interleave nor lose lines.

    POSIX: O_APPEND makes each write land at the end of the file. Windows: the C runtime's append mode seeks to the end and then
    writes, which two processes can do at once, so the write is made while holding a lock on a byte nobody reads."""
    data = (line + "\n").encode("ascii")
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o666)
    try:
        if sys.platform == "win32":
            import msvcrt

            locked = False
            for _ in range(400):  # about 2 s at most; a hook that cannot lock still writes its line
                try:
                    os.lseek(fd, LOCK_OFFSET, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    locked = True
                    break
                except OSError:
                    time.sleep(0.005)
            try:
                os.write(fd, data)
            finally:
                if locked:
                    os.lseek(fd, LOCK_OFFSET, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            os.write(fd, data)
    finally:
        os.close(fd)


def log_main(args: list[str]) -> int:
    """Always 0. A failure is noted in the log when that is possible, never raised into the session."""
    options = parse_log_args(args)
    complete = True
    try:
        raw, total, complete = read_stdin(STDIN_SECONDS)
        line = record(options["--source"], options["--event"], raw, os.environ, os.getcwd(), complete, total)  # type: ignore[arg-type]
    except Exception as error:
        line = json.dumps({"source": name_or_length(options["--source"]), "event": name_or_length(options["--event"]),
                           "error": name_or_length(type(error).__name__)})
    try:
        append_line(options["--log"], line)
    except Exception:
        pass
    if not complete:  # the reader thread is still blocked on stdin: leave without waiting for it
        try:
            sys.stdout.flush()
        except Exception:
            pass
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
        for path in targets.values():  # a write through a hard link would change the file at its other name too
            if path.exists() and not path.is_symlink() and path.lstat().st_nlink > 1:
                print(f"refused: {path} has more than one hard link; remove the other links first", file=sys.stderr)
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
    print(f"each hook call appends one line (shapes, no values) to {log}")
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
