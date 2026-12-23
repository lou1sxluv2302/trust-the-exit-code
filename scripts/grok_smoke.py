#!/usr/bin/env python3
"""Does the real Grok Build CLI still treat the kit as recorded? Run by .github/workflows/grok-smoke.yml.

    python scripts/grok_smoke.py <grok binary> [--only S1,S5]

Grok Build fails quietly: a plugin, an agent's tool limit or a hook can stop applying with no error. This drives the real
binary headless against a stub model on 127.0.0.1, which answers `OK` or one tool call, and judges only from the requests
Grok sent, files on disk and exit codes, never from model text. Every run installs into a throwaway home, and Grok gets an
environment built from an allowlist. The binary is third-party code: run it only where it may do anything (the workflow
also cuts the network, as far as its header says).

Checks (the expected values were recorded on grok 2.0.25, docs/platforms/grok-research.md, G-44 to G-55):
  S1  the kit installs and `inspect --json` lists exactly the skills and agents of the folders
  S2  the agents that must not write are offered exactly their read tools (and a shell where their line has one); MCP tools
      are printed apart, since `tools:` does not limit them
  S4  `isolation: worktree` of adversarial-reviewer is ignored (G-52)
  S5  the kit's settings.json and guard.py: hooks load only in a trusted project; a protected file is not written on Linux
      and IS written on Windows (G-54, a declared known failure); a free file is written
  S6  the agents of SONNET_AGENTS (`model: sonnet`) do not start with a custom model (G-51, a declared known failure)
S1, S2 and S5 each run a control that must give one exact other result, so a check that can no longer fail is itself a
failure. A selected check that gives no verdict fails.

Exit 0: all as expected. Exit 1: a check gave another result (named, with what was expected and seen), also when a later
step could not run; for a known failure that means Grok or the kit changed: update the expectation here and the documents.
Exit 2: could not run (reason on stderr) and no other result was recorded.
"""
from __future__ import annotations

import argparse
import collections
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import git_env  # noqa: E402

PLUGIN = ROOT / "plugins" / "kit"
CHECKS = ("S1", "S2", "S4", "S5", "S6")
PARENT, CHILD = "GROKSMOKE-PARENT", "GROKSMOKE-CHILD"  # the user text that tells the stub which conversation it is in
TIMEOUT = 180  # one grok command; the slowest recorded took 45 s (Windows, network cut)

MCP_TOOLS = {"CallMcpTool", "GetMcpTools", "FetchMcpResource", "ListMcpResources"}
READERS = {"Read", "Glob", "Grep"}
WITH_SHELL = READERS | {"Shell", "Await"}
EXPECTED_TOOLS = {"critic": READERS, "security-auditor": WITH_SHELL, "ui-reviewer": WITH_SHELL,
                  "adversarial-reviewer": WITH_SHELL | {"Task"}}

NOT_IN_CATALOG = "private-inference-model-not-in-catalog"
GUARD_MESSAGE = "matches protected pattern"
WORKTREE_EXPECTED = "ignored"
MODEL_EXPECTED = "refused: model not in the catalog"
# G-54, a known failure: what a protected file gets on Windows. With a hook command that blocks: "blocked by guard.py"
WINDOWS_PROTECTED_EXPECTED = "written"
# the agents with `model: sonnet`, which S6 expects not to start: declared, so the probe cannot shrink with the files
SONNET_AGENTS = ("analyst", "builder", "dependency-upgrader", "guardrail-engineer", "job-runner", "maintainer",
                 "report-writer", "research-advisor", "security-auditor", "test-engineer")


class CouldNotRun(Exception):
    pass


def protected_expected(platform: str) -> str:
    return WINDOWS_PROTECTED_EXPECTED if platform == "win32" else "blocked by guard.py"


def neutral(text: str) -> str:
    """One line that the CI log cannot read as a command: `##[` counts anywhere in a line, `::` at its start."""
    line = " ".join(text.splitlines()).replace("##[", "## [")
    return f"| {line}" if line.lstrip().startswith("::") else line


def say(text: str, stream) -> None:
    try:
        print(neutral(text), file=stream, flush=True)
    except OSError:  # a closed pipe: the exit code still has to be the verdict
        pass


def judge(expected: str, seen: str, meaning: str = "") -> str | None:
    if seen == expected:
        return None
    return f"expected {expected!r}, seen {seen!r}" + (f"; {meaning}" if meaning else "")


# ---- what the stub model answers ----------------------------------------------------------------------------------------

def text_of(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content)
    return ""


def tools_of(body: dict) -> dict[str, dict]:
    found = {}
    for tool in body.get("tools") or []:
        function = tool.get("function", tool)
        found[str(function.get("name") or "<a tool without a name>")] = function.get("parameters") or {}
    return found


def said(body: dict, role: str) -> str:
    return "\n".join(text_of(m) for m in body.get("messages") or [] if m.get("role") == role)


def is_child(body: dict) -> bool:
    return CHILD in said(body, "user") and PARENT not in said(body, "user") and "session_title" not in tools_of(body)


def children(requests: list[dict]) -> list[dict]:
    return [body for body in requests if is_child(body)]


def parent_results(requests: list[dict]) -> list[str]:
    """The results of the parent's tool calls, as Grok sent them back to the model."""
    return [text_of(m) for body in requests if PARENT in said(body, "user")
            for m in body.get("messages") or [] if m.get("role") == "tool"]


def pick(body: dict, plan: dict) -> tuple[str, dict] | None:
    """The one tool call this request gets, or None for plain text. `plan` has a ("kind", arguments) entry for the parent
    conversation and maybe one for the child."""
    tools = tools_of(body)
    if any(m.get("role") == "tool" for m in body.get("messages") or []):
        return None
    who = "child" if is_child(body) else "parent" if PARENT in said(body, "user") else None
    if who not in plan:
        return None
    kind, args = plan[who]
    names = {"write": ("write", "Write"), "spawn": ("Task", "spawn_subagent"), "shell": ("Shell",)}[kind]
    name = next((n for n in names if n in tools), None)
    if name is None:
        return None
    keys = tools[name].get("properties") or {}

    def key(*options: str) -> str:
        return next((k for k in options if k in keys), options[0])

    if kind == "write":
        return name, {key("file_path", "path", "target_file"): args["path"],
                      key("content", "contents", "text"): "written by the stub\n"}
    if kind == "shell":
        return name, {"command": args["command"], "description": "smoke"}
    call = {"prompt": CHILD, "description": "smoke child", key("subagent_type", "agent_type", "agent", "type"): args["agent"]}
    if "background" in keys:
        call["background"] = False
    return name, call


class Stub(http.server.ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.lock, self.requests, self.plan = threading.Lock(), [], {}

    def handle_error(self, request, client_address) -> None:  # the default traceback may quote what Grok sent
        say(f"stub: a request failed: {type(sys.exc_info()[1]).__name__}", sys.stderr)


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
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
        with self.server.lock:
            self.server.requests.append(body)
            call = pick(body, self.server.plan)
        if call:
            delta = {"role": "assistant", "tool_calls": [{"index": 0, "id": "call_smoke", "type": "function",
                                                          "function": {"name": call[0], "arguments": json.dumps(call[1])}}]}
        else:
            delta = {"role": "assistant", "content": "OK"}
        base = {"id": "smoke", "object": "chat.completion.chunk", "created": 1, "model": "probe"}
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


# ---- the kit's files ----------------------------------------------------------------------------------------------------

def split_agent(text: str) -> tuple[str, str]:
    parts = text.split("---\n", 2)
    if len(parts) != 3 or parts[0]:
        raise CouldNotRun("an agent file has no frontmatter")
    return parts[1], parts[2]


def fields(text: str) -> dict[str, str]:
    """The one-line `key: value` entries of the frontmatter."""
    pairs = (line.split(":", 1) for line in split_agent(text)[0].splitlines() if line[:1].isalpha() and ":" in line)
    return {key: value.strip() for key, value in pairs}


def with_field(text: str, key: str, value: str) -> str:
    front, body = split_agent(text)
    lines = front.split("\n")
    found = [i for i, line in enumerate(lines) if line.startswith(f"{key}:")]
    if len(found) != 1:
        raise CouldNotRun(f"the frontmatter has {len(found)} `{key}:` lines, not one")
    lines[found[0]] = f"{key}: {value}"
    return "---\n" + "\n".join(lines) + "---\n" + body


def opening(text: str) -> str:
    """The first line of an agent's instructions: a child request that holds it really is that agent."""
    return next((line.strip() for line in split_agent(text)[1].splitlines() if line.strip()), "")[:80]


def agent_text(plugin: Path, name: str) -> str:
    return (plugin / "agents" / f"{name}.md").read_text(encoding="utf-8")


def expected_inventory(plugin: Path) -> tuple[set[str], set[str]]:
    return ({p.parent.name for p in plugin.glob("skills/*/SKILL.md")}, {f"kit:{p.stem}" for p in plugin.glob("agents/*.md")})


# ---- judging -------------------------------------------------------------------------------------------------------------

def parse_inspect(output: str) -> dict:
    """`inspect --json` output: the first JSON object, whatever is printed around it."""
    start = output.find("{")
    if start < 0:
        raise CouldNotRun("`inspect --json` printed no JSON object")
    try:
        return json.JSONDecoder().raw_decode(output[start:])[0]
    except ValueError as error:
        raise CouldNotRun(f"`inspect --json` printed no JSON object: {error}") from error


def inventory_problem(skills: set[str], agents: set[str], report: dict) -> str | None:
    problems = []
    listed = {"skills": [s.get("name", "") for s in report.get("skills") or []],
              "agents": [a.get("name", "") for a in report.get("agents") or [] if str(a.get("name", "")).startswith("kit:")]}
    for kind, expected in (("skills", skills), ("agents", agents)):
        seen = collections.Counter(listed[kind])
        for what, names in (("missing", expected - set(seen)), ("not in the kit's folders", set(seen) - expected),
                            ("listed more than once", {n for n, count in seen.items() if count > 1})):
            if names:
                problems.append(f"{kind} {what}: {', '.join(sorted(names))}")
    return "; ".join(problems) or None


def identity_problem(agent: str, first_line: str, started: list[dict]) -> str | None:
    if not first_line or any(first_line not in "\n".join(text_of(m) for m in body["messages"]) for body in started):
        return f"the child request does not hold the instructions of {agent}"
    return None


def tools_problem(agent: str, first_line: str, requests: list[dict]) -> str | None:
    started = children(requests)
    if not started:
        return f"{agent} did not start: no request of a child agent reached the stub"
    stranger = identity_problem(agent, first_line, started)
    if stranger:
        return stranger
    expected = EXPECTED_TOOLS[agent]
    for body in started:
        seen = set(tools_of(body)) - MCP_TOOLS
        if seen != expected:
            extra, missing = ", ".join(sorted(seen - expected)), ", ".join(sorted(expected - seen))
            return (f"{agent}: expected the built-in tools {', '.join(sorted(expected))}, seen {', '.join(sorted(seen))}"
                    + (f"; offered and must not be: {extra}" if extra else "") + (f"; not offered: {missing}" if missing else ""))
    return None


def worktree_outcome(ran: bool, in_caller: bool, elsewhere: bool) -> str:
    """Where the file the child's shell wrote ended up."""
    if not ran:
        return "child did not run"
    if in_caller != elsewhere:
        return "ignored" if in_caller else "honoured"
    return "unclear"


def hook_outcome(written: bool, results: list[str]) -> str:
    if written:
        return "written"
    if not results:
        return "no edit was attempted"
    return "blocked by guard.py" if any(GUARD_MESSAGE in r for r in results) else "not written, and not by guard.py"


def start_outcome(started: list[dict], results: list[str]) -> str:
    if started:
        return "started"
    return MODEL_EXPECTED if any(NOT_IN_CATALOG in r for r in results) else "not started for another reason"


# ---- running Grok --------------------------------------------------------------------------------------------------------

KEEP_ENV = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "LANG")
Done = collections.namedtuple("Done", "code out err")


class Run:
    """The checks of one run: the binary, the stub, a throwaway folder and what failed."""

    def __init__(self, grok: str, root: Path, stub: Stub) -> None:
        self.grok, self.root, self.stub, self.failures, self.judged, self.worlds = grok, root, stub, [], set(), 0

    def shown(self, text: str, limit: int = 600) -> str:
        """Text that Grok wrote: on one line, so none of it can act as a command of the CI log."""
        return repr(text.replace(str(self.root), "<root>"))[:limit]

    def note(self, text: str) -> None:
        print(neutral(text.replace(str(self.root), "<root>")), flush=True)

    def verdict(self, check: str, problem: str | None, what: str, seen: list[str] = ()) -> None:
        self.judged.add(check)
        if problem is None:
            self.note(f"ok      {check} {what}")
            return
        self.failures.append(check)
        self.note(f"FAIL    {check} {what}: {problem}")
        for text in seen:
            self.note(f"        Grok sent back: {self.shown(text)}")

    def control(self, check: str, problem: str | None, what: str, expected: str) -> None:
        """A case broken on purpose: the judging must report exactly `expected`."""
        if problem == expected:
            self.note(f"control {check} {what}: failed as it should ({problem})")
        else:
            self.verdict(check, f"the control should report {expected!r}, seen {problem!r}", f"control, {what}")

    def world(self, plugin: Path | None = None) -> World:
        self.worlds += 1
        world = World(self, self.root / f"world{self.worlds}")
        if plugin is not None:
            done = world.install(plugin)
            if done.code != 0:
                raise CouldNotRun(f"`plugin install` or `enable` exited {done.code}: {self.shown(done.err or done.out)}")
        return world

    def plugin_copy(self, name: str) -> Path:
        copy = self.root / name / "kit"
        shutil.copytree(PLUGIN, copy, ignore=shutil.ignore_patterns("__pycache__"))
        return copy


class World:
    """One throwaway home and one throwaway git project."""

    def __init__(self, run: Run, folder: Path) -> None:
        self.owner, self.folder = run, folder
        home, self.project = folder / "home", folder / "project"
        for made in (home / ".grok", home / "tmp", home / "bin", home / "AppData" / "Local", home / "AppData" / "Roaming", self.project):
            made.mkdir(parents=True)
        url = f"http://127.0.0.1:{run.stub.server_address[1]}/v1"
        (home / ".grok" / "config.toml").write_text(
            '[cli]\nauto_update = false\n[models]\ndefault = "probe"\n[model.probe]\nmodel = "probe"\n'
            f'base_url = "{url}"\napi_key = "stub"\napi_backend = "chat_completions"\ncontext_window = 200000\n', encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k.upper() in KEEP_ENV}
        if os.name == "nt":
            system = os.environ["SystemRoot"]
            git = shutil.which("git")
            if not git:
                raise CouldNotRun("git is not on PATH")
            env["PATH"] = os.pathsep.join([rf"{system}\System32", system, rf"{system}\System32\WindowsPowerShell\v1.0",
                                           str(Path(git).parent), str(Path(sys.executable).parent)])
            env.update(USERPROFILE=str(home), APPDATA=str(home / "AppData" / "Roaming"),
                       LOCALAPPDATA=str(home / "AppData" / "Local"), TEMP=str(home / "tmp"), TMP=str(home / "tmp"))
        else:
            (home / "bin" / "python").symlink_to(sys.executable)  # the hook command of the kit says `python`
            env.update(PATH=f"{home / 'bin'}:/usr/bin:/bin", TMPDIR=str(home / "tmp"))
        env.update(HOME=str(home), GROK_HOME=str(home / ".grok"), GROK_MODELS_BASE_URL=url, XAI_API_KEY="stub", NO_COLOR="1",
                   GROK_DISABLE_AUTOUPDATER="1", GROK_TELEMETRY_DISABLED="1", TERM="dumb")
        self.env = env
        (self.project / "a.txt").write_text("one\n", encoding="utf-8")
        for args in (["init", "-q", "-b", "main"], ["add", "."], ["commit", "-q", "-m", "first"]):
            git_env.run_git("-c", "user.name=smoke", "-c", "user.email=smoke@example.invalid", *args, cwd=self.project,
                            check=True, capture_output=True, timeout=60)

    def run(self, *args: str) -> Done:
        with open(self.folder / "out", "wb") as out, open(self.folder / "err", "wb") as err:  # a daemon may keep a pipe open
            try:
                code = subprocess.run([self.owner.grok, *args], cwd=self.project, env=self.env, stdin=subprocess.DEVNULL,
                                      stdout=out, stderr=err, timeout=TIMEOUT,  # its Ctrl+C must not reach the runner
                                      creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)).returncode
            except subprocess.TimeoutExpired as error:
                raise CouldNotRun(f"`grok {args[0]}` did not end within {TIMEOUT} s") from error
        return Done(code, *((self.folder / n).read_bytes().decode("utf-8", "replace") for n in ("out", "err")))

    def install(self, plugin: Path) -> Done:
        done = self.run("plugin", "install", str(plugin), "--trust")
        return done if done.code != 0 else self.run("plugin", "enable", "kit")

    def inspect(self) -> dict:
        done = self.run("inspect", "--json")
        if done.code != 0:
            raise CouldNotRun(f"`inspect --json` exited {done.code}: {self.owner.shown(done.err)}")
        return parse_inspect(done.out)

    def prompt(self, plan: dict, *extra: str) -> list[dict]:
        """One `grok -p` turn under `plan`; the requests Grok sent the model."""
        with self.owner.stub.lock:
            self.owner.stub.requests, self.owner.stub.plan = [], plan
        done = self.run("-p", f"{PARENT} go", *extra, "-m", "probe", "--output-format", "streaming-json",
                        "--always-approve", "--max-turns", "4")
        with self.owner.stub.lock:
            requests, self.owner.stub.requests, self.owner.stub.plan = self.owner.stub.requests, [], {}
        if done.code != 0 or not any(PARENT in said(body, "user") for body in requests):
            raise CouldNotRun(f"`grok -p` exited {done.code} after {len(requests)} requests: {self.owner.shown(done.err or done.out)}")
        return requests


# ---- the checks ----------------------------------------------------------------------------------------------------------

def s1(run: Run) -> None:
    skills, agents = expected_inventory(PLUGIN)
    world = run.world()
    done = world.install(PLUGIN)
    problem = f"install exited {done.code}: {run.shown(done.err or done.out)}" if done.code else None
    problem = problem or inventory_problem(skills, agents, world.inspect())
    run.verdict("S1", problem, f"the kit loads: {len(skills)} skills and {len(agents)} agents, as in its folders")
    broken = run.plugin_copy("s1-control")
    (broken / "agents" / "critic.md").unlink()
    manifest = broken / ".cursor-plugin" / "plugin.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["agents"] = [a for a in data.get("agents", []) if not a.endswith("/critic.md")]
    manifest.write_text(json.dumps(data, indent=2), encoding="utf-8")
    run.control("S1", inventory_problem(skills, agents, run.world(broken).inspect()), "critic.md removed from a copy",
                "agents missing: kit:critic")


def s2(run: Run) -> None:
    plugin = run.plugin_copy("s2")
    for agent in EXPECTED_TOOLS:
        path = plugin / "agents" / f"{agent}.md"
        model = fields(path.read_text(encoding="utf-8")).get("model", "inherit")
        if model != "inherit":
            path.write_text(with_field(path.read_text(encoding="utf-8"), "model", "inherit"), encoding="utf-8")
            run.note(f"note    S2 {agent} is started from a temporary copy with `model: {model}` changed to `model: inherit` (G-51)")
    world = run.world(plugin)
    for agent in EXPECTED_TOOLS:
        requests = world.prompt({"parent": ("spawn", {"agent": f"kit:{agent}"})})
        for body in children(requests)[:1]:
            run.note(f"note    S2 {agent} is also offered the MCP tools: {', '.join(sorted(set(tools_of(body)) & MCP_TOOLS)) or 'none'}")
        problem = tools_problem(agent, opening(agent_text(plugin, agent)), requests)
        run.verdict("S2", problem, f"{agent} is offered its tools and no built-in write tool", parent_results(requests) if problem else [])
    broken = run.plugin_copy("s2-control")
    path = broken / "agents" / "critic.md"
    path.write_text(with_field(path.read_text(encoding="utf-8"), "tools", fields(path.read_text(encoding="utf-8"))["tools"] + ", Write"),
                    encoding="utf-8")
    requests = run.world(broken).prompt({"parent": ("spawn", {"agent": "kit:critic"})})
    run.control("S2", tools_problem("critic", opening(agent_text(broken, "critic")), requests), "Write added to critic's tools",
                "critic: expected the built-in tools Glob, Grep, Read, seen Glob, Grep, Read, Write; offered and must not be: Write")


def s4(run: Run) -> None:
    world = run.world(PLUGIN)
    (world.project / "a.txt").write_text("dirty\n", encoding="utf-8")
    marker = "grok-smoke-cwd.txt"
    requests = world.prompt({"parent": ("spawn", {"agent": "kit:adversarial-reviewer"}),
                             "child": ("shell", {"command": f"echo smoke > {marker}"})})
    started = children(requests)
    stranger = identity_problem("adversarial-reviewer", opening(agent_text(PLUGIN, "adversarial-reviewer")), started)
    ran = any(m.get("role") == "tool" for body in started for m in body["messages"])
    elsewhere = any(p.parent != world.project for p in run.root.rglob(marker))
    seen = worktree_outcome(ran, (world.project / marker).is_file(), elsewhere)
    problem = stranger or judge(WORKTREE_EXPECTED, seen,
                                "if `isolation: worktree` is now honoured, update this script and the documents (G-52, README)")
    run.verdict("S4", problem, f"adversarial-reviewer's shell runs in the caller's folder: worktree {seen} (known failure, G-52)",
                parent_results(requests) if problem else [])


def hooked_project(world: World, with_hook: bool) -> Path:
    """The kit's settings.json and guard.py, as kit:guardrails-bootstrap copies them, protecting data/**."""
    templates = PLUGIN / "skills" / "guardrails-bootstrap" / "templates"
    claude = world.project / ".claude"
    (claude / "hooks").mkdir(parents=True)
    (world.project / "data").mkdir()
    shutil.copy(templates / "hooks" / "guard.py", claude / "hooks" / "guard.py")
    (claude / "guardrails.json").write_text('{"protected": ["data/**"]}', encoding="utf-8")
    if with_hook:
        shutil.copy(templates / "settings.json", claude / "settings.json")
    return claude / "hooks" / "guard.py"


def write_attempt(world: World, relative: str, *extra: str) -> tuple[str, list[str]]:
    target = world.project / relative
    results = parent_results(world.prompt({"parent": ("write", {"path": str(target)})}, *extra))
    return hook_outcome(target.is_file(), results), results


def loaded_hooks(report: dict) -> str:
    events = sorted({str(h.get("event")) for h in report.get("hooks") or []})
    trusted = "trusted" if report.get("projectTrusted") else "not trusted"
    return f"{trusted}, {'PreToolUse hook loaded' if 'pre_tool_use' in events else 'no PreToolUse hook'}"


def s5(run: Run) -> None:
    world = run.world()
    guard = hooked_project(world, with_hook=True)
    protected = world.project / "data" / "kept.txt"
    event = {"cwd": str(world.project), "hook_event_name": "PreToolUse", "tool_name": "Write",
             "tool_input": {"file_path": str(protected)}}
    done = subprocess.run([sys.executable, str(guard), "pre"], input=json.dumps(event).encode(), cwd=world.project,
                          env=world.env, capture_output=True, timeout=60)
    if done.returncode != 2:  # else a file that is written would say nothing about Grok
        raise CouldNotRun(f"guard.py, run directly in the test project, exited {done.returncode} and not 2")

    seen = loaded_hooks(world.inspect())
    run.verdict("S5", judge("not trusted, no PreToolUse hook", seen), f"untrusted project: {seen}")
    seen, results = write_attempt(world, "data/kept.txt")
    run.verdict("S5", judge("written", seen), f"untrusted project: protected file {seen} (no hook runs)", results if seen != "written" else [])
    protected.unlink(missing_ok=True)

    world.prompt({}, "--trust")
    seen = loaded_hooks(world.inspect())
    run.verdict("S5", judge("trusted, PreToolUse hook loaded", seen), f"after `grok -p --trust`: {seen}")
    expected = protected_expected(sys.platform)
    seen, results = write_attempt(world, "data/kept.txt", "--trust")
    known = " (known failure on Windows, G-54; whether guard.py started is not observed)" if expected == "written" else ""
    problem = judge(expected, seen, "if the kit's hook command or Grok changed, update `protected_expected` and the documents")
    run.verdict("S5", problem, f"trusted project: protected file {seen}{known}", results if problem else [])
    seen, results = write_attempt(world, "free.txt", "--trust")
    run.verdict("S5", judge("written", seen), f"trusted project: free file {seen}", results if seen != "written" else [])

    bare = run.world()
    hooked_project(bare, with_hook=False)
    seen, results = write_attempt(bare, "data/kept.txt", "--trust")
    if seen == "written":
        meaning = ("this says nothing about the hook while the file is written with it too" if expected == "written"
                   else "so a block comes from the hook")
        run.note(f"control S5 no hook in settings: the protected file is written; {meaning}")
    else:
        run.verdict("S5", f"with no hook the protected file was {seen}, so a block proves nothing", "control, no hook", results)


def s6(run: Run) -> None:
    world = run.world(PLUGIN)
    pinned = {p.stem for p in PLUGIN.glob("agents/*.md") if fields(p.read_text(encoding="utf-8")).get("model", "inherit") != "inherit"}
    if pinned != set(SONNET_AGENTS):
        run.verdict("S6", f"not `model: inherit` in the files: {', '.join(sorted(pinned)) or 'none'}; declared: "
                          f"{', '.join(SONNET_AGENTS)}; update SONNET_AGENTS in scripts/grok_smoke.py", "the declared agents")
    for agent in SONNET_AGENTS:
        requests = world.prompt({"parent": ("spawn", {"agent": f"kit:{agent}"})})
        seen = start_outcome(children(requests), parent_results(requests))
        problem = judge(MODEL_EXPECTED, seen, "if these agents now start, update this script and the documents (G-51, README)")
        run.verdict("S6", problem, f"{agent}: {seen} (known failure, G-51)", parent_results(requests) if problem else [])


RUN_CHECK = {"S1": s1, "S2": s2, "S4": s4, "S5": s5, "S6": s6}


def run_checks(grok: str, checks: list[str]) -> int:
    stub = Stub()
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    root = Path(tempfile.mkdtemp(prefix="grok-smoke-")).resolve()
    try:
        run = Run(grok, root, stub)
        done = run.world().run("--version")
        if done.code != 0:
            raise CouldNotRun(f"`grok --version` exited {done.code}: {run.shown(done.err)}")
        run.note(f"grok --version: {run.shown(done.out.strip(), 120)}")
        try:
            for check in checks:
                RUN_CHECK[check](run)
                if check not in run.judged:
                    run.verdict(check, "gave no verdict", "was selected")
        except Exception as error:
            if not run.failures:
                raise
            say(f"grok_smoke: could not run the rest: {reason(error)}", sys.stderr)
        failed = sorted(set(run.failures))
        run.note(f"grok_smoke: {len(run.failures)} unexpected result(s) in {', '.join(failed)}" if failed
                 else f"grok_smoke: {', '.join(checks)} as expected on {sys.platform}")
        return 1 if failed else 0
    finally:
        stub.shutdown()
        stub.server_close()
        shutil.rmtree(root, ignore_errors=True)


def reason(error: Exception) -> str:
    return str(error) if isinstance(error, CouldNotRun) else f"internal error: {type(error).__name__}: {error}"


def main(argv: list[str]) -> int:
    code = checked(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None:
                stream.flush()
        except OSError:  # else Python's own flush at exit ends with 120
            os.dup2(os.open(os.devnull, os.O_WRONLY), stream.fileno())
            code = code or 2
    return code


def checked(argv: list[str]) -> int:
    try:
        if sys.stderr is None:  # print(file=None) would write to stdout
            sys.stderr = open(os.devnull, "w", encoding="utf-8")
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        parser = argparse.ArgumentParser(prog="grok_smoke.py", add_help=False)  # --help would exit 0, "all as expected"
        parser.add_argument("grok")
        parser.add_argument("--only", default=",".join(CHECKS))
        try:
            args = parser.parse_args(argv)
        except SystemExit:
            return 2
        checks = args.only.split(",")
        if not set(checks) <= set(CHECKS):
            raise CouldNotRun(f"--only takes {', '.join(CHECKS)}, separated by commas")
        grok = Path(args.grok).resolve()
        if not grok.is_file():
            raise CouldNotRun(f"no grok binary at {args.grok}")
        return run_checks(str(grok), checks)
    except Exception as error:  # 1 means "a check gave another result"
        say(f"grok_smoke: could not run: {reason(error)}", sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
