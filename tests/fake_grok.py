"""A stand-in for the `grok` binary, for tests/test_grok_smoke_run.py: it answers the commands scripts/grok_smoke.py
runs the way grok 2.0.25 was recorded to (docs/platforms/grok-research.md, G-44 to G-55), talking to the script's stub
model and reading the kit's files. `mode.json` beside this file turns one behaviour into another."""
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODE = json.loads((HERE / "mode.json").read_text(encoding="utf-8"))
ARGS, PROJECT, STATE = sys.argv[1:], Path.cwd(), Path(os.environ["GROK_HOME"]) / "state.json"
S = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
ARGUMENTS = {"Task": ["subagent_type", "prompt"], "Write": ["file_path", "content"], "Shell": ["command"]}
OFFERED = {"Read": ["Read"], "Glob": ["Glob"], "Grep": ["Grep"], "Bash": ["Shell", "Await"], "Agent": ["Task"],
           "Write": ["Write"], "TodoWrite": ["TodoWrite"]}


def save() -> None:
    STATE.write_text(json.dumps(S), encoding="utf-8")


def agents() -> dict:
    plugin = S.get("plugin")
    return {f"kit:{f.stem}": f.read_text(encoding="utf-8") for f in Path(plugin).glob("agents/*.md")} if plugin else {}


def inspect() -> None:
    plugin = S.get("plugin")
    names = list(agents())
    skills = [f.parent.name for f in Path(plugin).glob("skills/*/SKILL.md")] if plugin else []
    if "s1-control" in str(plugin) and MODE.get("control_loads_nothing"):
        names, skills = [], []
    loads = S.get("trust") and not MODE.get("trust_loads_no_hook") or MODE.get("loads_untrusted")
    hooked = loads and (PROJECT / ".claude" / "settings.json").exists()
    print(json.dumps({"skills": [{"name": n} for n in skills + MODE.get("extra_skills", [])],
                      "agents": [{"name": n} for n in names + ["explore"]],
                      "hooks": [{"event": "pre_tool_use"}] if hooked else [], "projectTrusted": bool(S.get("trust"))}))


def ask(messages: list, tools: list) -> list | None:
    offered = [{"type": "function", "function": {"name": n, "parameters": {"properties": {k: {} for k in ARGUMENTS.get(n, [])}}}}
               for n in tools]
    offered += [{"type": "function", "function": {}}] if MODE.get("nameless") and messages[1]["content"] == "GROKSMOKE-CHILD" else []
    request = urllib.request.Request(os.environ["GROK_MODELS_BASE_URL"] + "/chat/completions",
                                     json.dumps({"messages": messages, "tools": offered}).encode(),
                                     {"Content-Type": "application/json"})
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    reply = direct.open(request, timeout=30).read().decode()
    return json.loads(reply.split("data: ")[1])["choices"][0]["delta"].get("tool_calls")


def talk(system: str, user: str, tools: list) -> None:
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    for _ in range(3):
        calls = ask(messages, tools)
        if not calls:
            return
        call = calls[0]["function"]
        result = use(call["name"], json.loads(call["arguments"]))
        messages += [{"role": "assistant", "content": "", "tool_calls": calls}, {"role": "tool", "content": result}]


def blocked_by_hook(path: str) -> str | None:
    """Runs the project's guard.py the way the hook would, when the mode says this platform's hook command works."""
    settings = PROJECT / ".claude" / "settings.json"
    if MODE.get("blocks_without_a_hook"):
        return "Blocked: it matches protected pattern 'data/**'." if "kept" in path else None
    if not (MODE.get("hook_blocks") and S.get("trust") and settings.exists()):
        return None
    event = {"cwd": str(PROJECT), "hook_event_name": "PreToolUse", "tool_name": "Write", "tool_input": {"file_path": path}}
    done = subprocess.run([sys.executable, str(PROJECT / ".claude" / "hooks" / "guard.py"), "pre"],
                          input=json.dumps(event).encode(), capture_output=True,
                          env={**os.environ, "CLAUDE_PROJECT_DIR": str(PROJECT)})
    return done.stderr.decode() if done.returncode == 2 else None


def use(name: str, given: dict) -> str:
    if name == "Write":
        refusal = blocked_by_hook(given["file_path"])
        if refusal:
            return refusal
        if Path(given["file_path"]).name != MODE.get("cannot_write"):
            Path(given["file_path"]).write_text(given["content"], encoding="utf-8")
        return "ok"
    if name == "Shell":
        folder = PROJECT.parent / "elsewhere" if MODE.get("worktree_honoured") else PROJECT
        folder.mkdir(exist_ok=True)
        subprocess.run(given["command"], shell=True, cwd=folder)
        return "done"
    _, front, body = agents()[given["subagent_type"]].split("---\n", 2)
    model = re.search(r"^model: *(\S+)", front, re.M)
    if model and model[1] != "inherit" and not MODE.get("starts_every_model"):
        return MODE.get("refusal", "Error: Local loop cannot run this turn: private-inference-model-not-in-catalog")
    line = re.search(r"^tools: *(.*)", front, re.M)
    listed = [t.strip() for t in line[1].split(",")] if line else list(OFFERED)
    also = []
    if given["subagent_type"] == "kit:critic":
        listed = [MODE.get("write_is_called", "Write") if t == "Write" else t for t in listed]
        also = MODE.get("critic_also", [])
    if given["subagent_type"] == MODE.get("generic_agent"):
        body = "You are a general helper."
    tools = sorted({"CallMcpTool", "GetMcpTools", *also}.union(*[OFFERED.get(t, []) for t in listed]))
    talk(body, given["prompt"], tools)
    return "child done"


if ARGS[0] == "--version":
    (HERE / "seen_env.json").write_text(json.dumps(sorted(os.environ)), encoding="utf-8")
    print("grok 2.0.25 " + MODE.get("version_says", "fake"))
    sys.exit(MODE.get("version_exit", 0))
if ARGS[:2] == ["plugin", "install"]:
    if MODE.get("install_fails"):
        sys.exit("cannot install")
    S["plugin"] = ARGS[2]
    save()
    sys.exit(MODE.get("install_exit", 0))
elif ARGS[0] == "inspect":
    if MODE.get("inspect_prints_no_json"):
        print("hello")
    else:
        inspect()
        sys.exit(MODE.get("inspect_exit", 0))
elif ARGS[0] == "-p":
    if MODE.get("prompt_exit"):
        sys.exit(MODE["prompt_exit"])
    if "--trust" in ARGS:
        S["trust"] = True
        save()
    if not MODE.get("asks_nothing"):
        talk("You are Grok.", ARGS[1], ["Task", "Write", "Shell", "Read"])
    sys.exit(MODE.get("prompt_exit_after", 0))
