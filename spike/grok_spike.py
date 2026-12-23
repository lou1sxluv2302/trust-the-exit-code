#!/usr/bin/env python3
"""Spike (branch grok/spike only, never merged): can the real grok 2.x be driven by a stub model, with no login?

    python spike/grok_spike.py <grok binary> <plugin folder>

The stub listens on 127.0.0.1 and answers `OK`, or one tool call picked from the tools grok offered. Nothing is judged from
model text: only from the requests grok sent, files on disk and exit codes. Exit 0 when the stubbed edit AND the stubbed
spawn really executed, 1 when one did not, 2 when the spike could not run. The binary is third-party code: it gets a
throwaway home and an environment built from an allowlist, so no GitHub variable or token reaches it."""
from __future__ import annotations

import http.server
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading

EDIT = "SPIKE-EDIT"
SPAWN = "SPIKE-SPAWN"
CHILD = "SPIKE-CHILD"
KEEP_ENV = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "LANG")
requests: list[dict] = []
lock = threading.Lock()
target = ""
agent = "kit:critic"


def text_of(message: dict) -> str:
    content = message.get("content")
    return content if isinstance(content, str) else json.dumps(content)


def tools_of(body: dict) -> dict[str, dict]:
    found = {}
    for tool in body.get("tools") or []:
        function = tool.get("function", tool)
        if function.get("name"):
            found[function["name"]] = function.get("parameters") or {}
    return found


def pick(body: dict) -> tuple[str, dict] | None:
    """The tool call this request should get, or None for plain text."""
    messages = body.get("messages") or []
    if not messages or any(m.get("role") == "tool" for m in messages):
        return None
    said = " ".join(text_of(m) for m in messages if m.get("role") == "user")
    tools = tools_of(body)
    if CHILD in said and SPAWN not in said:
        if "Shell" in tools and "session_title" not in tools:
            return "Shell", {"command": "pwd; cat a.txt; git rev-parse --show-toplevel", "description": "where am I"}
        return None
    if EDIT in said:
        for name in ("write", "Write", "write_file", "create_file"):
            if name in tools:
                keys = (tools[name].get("properties") or {})
                path = next((k for k in ("file_path", "path", "target_file") if k in keys), "file_path")
                content = next((k for k in ("content", "contents", "text") if k in keys), "content")
                return name, {path: target, content: "written by the stub\n"}
    if SPAWN in said:
        for name in ("spawn_subagent", "Task", "task", "Agent"):
            if name in tools:
                keys = (tools[name].get("properties") or {})
                call = {"prompt": CHILD, "description": "spike child"}
                kind = next((k for k in ("subagent_type", "agent_type", "agent", "type") if k in keys), None)
                if kind:
                    call[kind] = agent
                if "background" in keys:
                    call["background"] = False
                return name, call
    return None


class Stub(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        with lock:
            requests.append({"method": "GET", "path": self.path, "body": {}})
        data = json.dumps({"object": "list", "data": [{"id": "probe", "object": "model", "created": 0, "owned_by": "stub"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            body = json.loads(raw)
        except ValueError:
            body = {}
        with lock:
            requests.append({"method": "POST", "path": self.path, "body": body})
        call = pick(body)
        if call:
            delta = {"role": "assistant", "tool_calls": [{"index": 0, "id": "call_spike", "type": "function",
                                                          "function": {"name": call[0], "arguments": json.dumps(call[1])}}]}
        else:
            delta = {"role": "assistant", "content": "OK"}
        base = {"id": "spike", "object": "chat.completion.chunk", "created": 1, "model": "probe"}
        chunks = [{**base, "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                  {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls" if call else "stop"}],
                   "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        try:
            for chunk in chunks:
                self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
            self.wfile.write(b"data: [DONE]\n\n")
        except OSError:
            pass


RECORDER = """import json, os, pathlib, sys
raw = sys.stdin.buffer.read().decode("utf-8", "replace")
with open(pathlib.Path(__file__).with_name("record.jsonl"), "a", encoding="utf-8") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "stdin": raw,
                        "env": sorted(k for k in os.environ if k.startswith(("CLAUDE", "GROK", "CURSOR")))}) + "\\n")
"""


def more(plugin: str, root: pathlib.Path, run, common, git) -> None:
    """Measurements only, printed as MEASURE lines: child tool sets, worktrees, hook commands."""
    global target, agent
    quiet = {"limit": 0}

    def drain() -> list[dict]:
        with lock:
            seen = list(requests)
            requests.clear()
        return seen

    def repo(name: str) -> pathlib.Path:
        folder = root / name
        folder.mkdir()
        (folder / "a.txt").write_text("one\n", encoding="utf-8")
        for args in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-q", "-m", "first"]):
            subprocess.run([*git, *args], cwd=folder, check=True)
        run.place[0] = folder
        return folder

    folder = repo("agents")
    (folder / "a.txt").write_text("dirty\n", encoding="utf-8")
    # control: a copy of the plugin named kitinherit in which only `model: sonnet` became `model: inherit`
    twin = root / "kitinherit"
    shutil.copytree(plugin, twin)
    for manifest in twin.glob(".*-plugin/plugin.json"):
        manifest.write_text(manifest.read_text(encoding="utf-8").replace('"name": "kit"', '"name": "kitinherit"', 1), encoding="utf-8")
    names = ["kit:builder", "kit:adversarial-reviewer"]
    for path in sorted((twin / "agents").glob("*.md")):
        text = path.read_text(encoding="utf-8")
        if "\nmodel: sonnet\n" in text:
            path.write_text(text.replace("\nmodel: sonnet\n", "\nmodel: inherit\n", 1), encoding="utf-8")
            names.append(f"kitinherit:{path.stem}")
    run("install twin", "plugin", "install", str(twin), "--trust")
    run("enable twin", "plugin", "enable", "kitinherit")
    for agent in names:
        drain()
        _, said = run(f"spawn {agent}", "-p", f"{SPAWN} start it", *common, **quiet)
        tools = None
        for r in drain():
            users = json.dumps([m for m in r["body"].get("messages") or [] if m.get("role") == "user"])
            for m in r["body"].get("messages") or []:
                if CHILD in users and SPAWN not in users and m.get("role") == "tool":
                    print(f"MEASURE agent {agent} child shell said {text_of(m)[:600]!r}")
            if CHILD in users and SPAWN not in users and "session_title" not in tools_of(r["body"]):
                tools = sorted(tools_of(r["body"]))
        done = [json.loads(line).get("rawOutput") or {} for line in said.splitlines() if '"rawOutput":{' in line]
        print(f"MEASURE agent {agent} tools {tools}")
        for d in done:
            where = d.get("worktree_path")
            print(f"MEASURE agent {agent} type {d.get('type')} worktree {where}", end="" if d.get("type") else f" raw {json.dumps(d)[:700]}")
            if where and pathlib.Path(where).is_dir():
                print(f" a.txt {pathlib.Path(where, 'a.txt').read_text(encoding='utf-8')!r}", end="")
            print()
        if not done:
            print(f"MEASURE agent {agent} no result: {said[-600:]!r}")
    print("MEASURE git worktree list:", subprocess.run([*git, "worktree", "list"], cwd=folder, capture_output=True, text=True).stdout)

    guard = pathlib.Path(plugin, "skills", "guardrails-bootstrap", "templates", "hooks", "guard.py")
    script = {"template": '"$CLAUDE_PROJECT_DIR"/.claude/hooks/{}', "whole": '"$CLAUDE_PROJECT_DIR/.claude/hooks/{}"',
              "relative": ".claude/hooks/{}"}
    cases = [(f"{q} {name}", f"python {form.format(name)} pre") for q, form in script.items() for name in ("recorder.py", "guard.py")]
    cases.append(("whole guard.py LASTEXITCODE", f"python {script['whole'].format('guard.py')} pre; exit $LASTEXITCODE"))
    cases.append(("no hook", ""))
    for number, (label, command) in enumerate(cases):
        folder = repo(f"hook{number}")
        hooks = folder / ".claude" / "hooks"
        hooks.mkdir(parents=True)
        shutil.copy(guard, hooks / "guard.py")
        (hooks / "recorder.py").write_text(RECORDER, encoding="utf-8")
        (folder / ".claude" / "guardrails.json").write_text('{"protected": ["data/**"]}', encoding="utf-8")
        if command:
            (folder / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"PreToolUse": [
                {"matcher": "Edit|Write|MultiEdit|NotebookEdit", "hooks": [{"type": "command", "command": command}]}]}}), encoding="utf-8")
        if number == 0:
            for when in ("before --trust", "after --trust"):
                _, inspected = run("inspect hooks", "inspect", "--json", **quiet)
                report = json.loads(inspected[inspected.index("{"):])
                print("MEASURE inspect hooks", when, json.dumps(report.get("hooks"))[:1500], "trusted", report.get("projectTrusted"))
                run("trust", "-p", "Say OK.", "--trust", *common, limit=0)
        (folder / "data").mkdir()
        for wanted in ("data/kept.txt", "free.txt"):
            target = str(folder / wanted)
            _, said = run(f"{label}: {wanted}", "-p", f"{EDIT} write the file", "--trust", *common, **quiet)
            notes = [line for line in said.splitlines() if '"status":"failed"' in line or '"type":"hook' in line or "blocked" in line.lower()]
            print(f"MEASURE hook [{label}] {wanted} written {pathlib.Path(target).is_file()}")
            if label != "no hook":
                print("   ", " | ".join(notes)[:900])
        record = hooks / "record.jsonl"
        if "recorder" in label:
            print(f"MEASURE recorder [{label}]", record.read_text(encoding="utf-8")[:2500] if record.exists() else "never ran")
        drain()


def main() -> int:
    global target, agent
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    grok, plugin = (str(pathlib.Path(a).resolve()) for a in sys.argv[1:3])
    root = pathlib.Path(tempfile.mkdtemp(prefix="grok-spike-"))
    home, work = root / "home", root / "work"
    for folder in (home / ".grok", home / "tmp", home / "AppData" / "Local", home / "AppData" / "Roaming", work):
        folder.mkdir(parents=True)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/v1"
    (home / ".grok" / "config.toml").write_text(
        '[cli]\nauto_update = false\n[models]\ndefault = "probe"\n[model.probe]\nmodel = "probe"\n'
        f'base_url = "{url}"\napi_key = "stub"\napi_backend = "chat_completions"\ncontext_window = 200000\n', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k.upper() in KEEP_ENV}
    if os.name == "nt":
        system = os.environ["SystemRoot"]
        env["PATH"] = os.pathsep.join([rf"{system}\System32", system, rf"{system}\System32\WindowsPowerShell\v1.0",
                                       r"C:\Program Files\Git\cmd", str(pathlib.Path(sys.executable).parent)])
        env.update(USERPROFILE=str(home), APPDATA=str(home / "AppData" / "Roaming"), LOCALAPPDATA=str(home / "AppData" / "Local"),
                   TEMP=str(home / "tmp"), TMP=str(home / "tmp"))
    else:
        (home / "bin").mkdir()
        (home / "bin" / "python").symlink_to(sys.executable)
        env.update(PATH=f"{home / 'bin'}:/usr/bin:/bin", TMPDIR=str(home / "tmp"))
    env.update(HOME=str(home), GROK_HOME=str(home / ".grok"), GROK_MODELS_BASE_URL=url, XAI_API_KEY="stub", NO_COLOR="1",
               GROK_DISABLE_AUTOUPDATER="1", GROK_TELEMETRY_DISABLED="1", TERM="dumb")

    place = [work]

    def run(label: str, *args: str, timeout: int = 120, limit: int = 1500) -> tuple[int, str]:
        with open(root / "out", "wb") as out, open(root / "err", "wb") as err:  # files: a daemon may keep a pipe open
            try:
                code = subprocess.run([grok, *args], cwd=place[0], env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                      creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),  # its Ctrl+C must not reach the runner
                                      timeout=timeout).returncode
            except subprocess.TimeoutExpired:
                code = 124
        said, wrong = ((root / n).read_bytes().decode("utf-8", "replace") for n in ("out", "err"))
        print(f"\n== {label}: exit {code}\n{said[:limit]}" + (f"\n[stderr] {wrong[-800:]}" if wrong.strip() else ""), flush=True)
        return code, said

    run.place = place
    git = ["git", "-c", "user.name=spike", "-c", "user.email=spike@example.invalid"]
    (work / "a.txt").write_text("one\n", encoding="utf-8")
    for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "first"]):
        subprocess.run([*git, *args], cwd=work, check=True)
    code, _ = run("version", "--version")
    if code != 0:
        return 2
    run("help", "--help", limit=5000)
    run("plugin install", "plugin", "install", plugin, "--trust")
    run("plugin enable", "plugin", "enable", "kit")
    run("plugin list", "plugin", "list")
    _, inspected = run("inspect", "inspect", "--json", limit=300)
    try:
        report = json.loads(inspected[inspected.index("{"):])
        for key, value in report.items():
            names = [v.get("name") for v in value if isinstance(v, dict)] if isinstance(value, list) else None
            print(f"inspect.{key}: {type(value).__name__} {len(value) if hasattr(value, '__len__') else value} {names if names else ''}"[:1800])
    except ValueError as error:
        print(f"inspect gave no JSON object: {error}")

    def summary(label: str) -> list[dict]:
        with lock:
            seen = list(requests)
            requests.clear()
        print(f"-- {label}: {len(seen)} requests")
        for r in seen:
            messages = r["body"].get("messages") or []
            print("  ", r["method"], r["path"], "roles", [m.get("role") for m in messages], "tools", sorted(tools_of(r["body"])),
                  "keys", sorted(r["body"]))
        return seen

    common = ("-m", "probe", "--output-format", "streaming-json", "--always-approve", "--max-turns", "4")
    summary("before the first prompt")
    run("text", "-p", "Say OK.", *common)
    summary("text")
    target = str(work / "made-by-stub.txt")
    run("edit", "-p", f"{EDIT} write the file", *common)
    summary("edit")
    edited = pathlib.Path(target).is_file()
    run("spawn", "-p", f"{SPAWN} start the critic", *common, timeout=180, limit=4000)
    seen = summary("spawn")
    children = [r for r in seen if CHILD in json.dumps([m for m in r["body"].get("messages") or [] if m.get("role") == "user"])
                and SPAWN not in json.dumps(r["body"].get("messages"))]
    for r in children:
        system = " ".join(text_of(m) for m in r["body"]["messages"] if m.get("role") in ("system", "developer"))
        print("child tools:", sorted(tools_of(r["body"])), "| pointer in its text:", "kit:platforms" in json.dumps(r["body"]),
              "| system chars:", len(system))
    more(plugin, root, run, common, git)
    print(f"\nRESULT edit executed: {edited}; subagent started: {bool(children)}")
    server.shutdown()
    return 0 if edited and children else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:  # 1 means "a stubbed call did not execute"
        print(f"grok_spike: could not run: {type(error).__name__}: {error}", file=sys.stderr)
        sys.exit(2)
