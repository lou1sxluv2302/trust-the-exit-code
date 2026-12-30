"""scripts/grok_smoke.py without Grok: what the stub model answers, what is read from Grok's requests and reports, and how
each observation is judged. The samples are cut from the logs of the spike runs on grok 2.0.25 (docs/platforms/
grok-research.md, G-44 to G-55), with no path of a person. The checks against the real binary run only in
.github/workflows/grok-smoke.yml."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(os.environ.get("GROK_SMOKE_PATH") or ROOT / "scripts" / "grok_smoke.py")
_spec = importlib.util.spec_from_file_location("grok_smoke_under_test", SCRIPT)
smoke = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = smoke
_spec.loader.exec_module(smoke)

# recorded: the tools a `model: inherit` child of critic was offered, and the whole set of an agent with no tools line
CRITIC_TOOLS = ["CallMcpTool", "GetMcpTools", "Glob", "Grep", "Read"]
ALL_TOOLS = ["Await", "CallMcpTool", "Delete", "EditNotebook", "Execute", "FetchMcpResource", "GetMcpTools", "Glob", "Grep",
             "ListMcpResources", "Read", "Shell", "StrReplace", "SwitchMode", "Task", "TodoWrite", "Write"]
# what Grok sends the model for a refused start (run 51256626416); the longer sentence is only in its event stream
CATALOG = ("Error: Local loop cannot run this turn: private-inference-model-not-in-catalog\n\nAgent ID: 0 (can be used with "
           "the `resume` parameter to send a follow-up)")
BLOCKED = "Blocked: 'data/kept.txt' matches protected pattern 'data/**' in .claude/guardrails.json."
OPENING = "You are an independent critic."


def request(*tools: str, user: str = "hello", system: str = "system text", results: tuple[str, ...] = (), schema: dict | None = None) -> dict:
    messages = [{"role": "system", "content": system}, {"role": "user", "content": [{"type": "text", "text": user}]}]
    messages += [{"role": "tool", "content": r} for r in results]
    return {"messages": messages, "tools": [{"type": "function", "function": {"name": n, "parameters": schema or {}}} for n in tools]}


class StubTest(unittest.TestCase):
    PLAN = {"parent": ("spawn", {"agent": "kit:critic"}), "child": ("shell", {"command": "echo smoke"})}

    def pick(self, body: dict):
        return smoke.pick(body, self.PLAN)

    def test_the_parent_is_told_to_start_the_agent_with_the_child_marker(self) -> None:
        name, args = self.pick(request("Task", "Write", user=f"{smoke.PARENT} go", schema={"properties": {"subagent_type": {}, "prompt": {}}}))
        self.assertEqual("Task", name)
        self.assertEqual(("kit:critic", smoke.CHILD), (args["subagent_type"], args["prompt"]))

    def test_the_child_gets_its_own_call(self) -> None:
        self.assertEqual(("Shell", "echo smoke"), (lambda c: (c[0], c[1]["command"]))(self.pick(request("Shell", user=smoke.CHILD))))

    def test_no_call_for_the_title_request_after_a_result_or_for_a_tool_that_is_not_offered(self) -> None:
        for body in (request("session_title", user=f"{smoke.PARENT} go"), request("Task", user=f"{smoke.PARENT} go", results=("done",)),
                     request("Read", user=f"{smoke.PARENT} go"), request("Read", user=smoke.CHILD)):
            self.assertIsNone(self.pick(body))

    def test_a_write_uses_the_argument_names_of_the_offered_schema(self) -> None:
        name, args = smoke.pick(request("Write", user=smoke.PARENT, schema={"properties": {"path": {}, "contents": {}}}),
                                {"parent": ("write", {"path": "/tmp/p/free.txt"})})
        self.assertEqual(("Write", "/tmp/p/free.txt", ["contents", "path"]), (name, args["path"], sorted(args)))

    def test_children_and_tool_results_are_read_from_the_requests(self) -> None:
        requests = [request("session_title", user=f"{smoke.PARENT} go"), request("Task", user=f"{smoke.PARENT} go"),
                    request(*CRITIC_TOOLS, user=smoke.CHILD), request("Task", user=f"{smoke.PARENT} go", results=(CATALOG,)),
                    request("session_title", user=smoke.CHILD)]  # a child's title request is not the child
        self.assertEqual([requests[2]], smoke.children(requests))
        self.assertEqual([CATALOG], smoke.parent_results(requests))


class InventoryTest(unittest.TestCase):
    def report(self, skills, agents) -> str:
        import json
        return "some notice\n" + json.dumps({"skills": [{"name": n} for n in skills], "plugins": [{"name": "kit"}],
                                             "agents": [{"name": n} for n in ["general-purpose", "explore", "plan", *agents]]}, indent=2)

    def test_exactly_the_folders_is_no_problem(self) -> None:
        self.assertIsNone(smoke.inventory_problem({"tdd", "pr"}, {"kit:critic"}, smoke.parse_inspect(self.report(["pr", "tdd"], ["kit:critic"]))))

    def test_a_missing_extra_or_doubled_name_is_named(self) -> None:
        for skills, agents, named in ((["tdd"], ["kit:critic"], "pr"), (["tdd", "pr"], [], "kit:critic"),
                                      (["tdd", "pr", "other"], ["kit:critic"], "other"), (["tdd", "pr", "pr"], ["kit:critic"], "pr")):
            with self.subTest(skills=skills, agents=agents):
                problem = smoke.inventory_problem({"tdd", "pr"}, {"kit:critic"}, smoke.parse_inspect(self.report(skills, agents)))
                self.assertIn(named, problem or "")

    def test_the_expected_names_come_from_the_folders(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for relative in ("skills/tdd/SKILL.md", "skills/notes/readme.md", "agents/critic.md"):
                path = Path(tmp, relative)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x", encoding="utf-8")
            self.assertEqual(({"tdd"}, {"kit:critic"}), smoke.expected_inventory(Path(tmp)))


class ToolSetTest(unittest.TestCase):
    def problem(self, tools, system: str = OPENING, agent: str = "critic"):
        return smoke.tools_problem(agent, OPENING, [request(*tools, user=smoke.CHILD, system=system)])

    def test_the_recorded_set_of_critic_is_as_expected(self) -> None:
        self.assertIsNone(self.problem(CRITIC_TOOLS))

    def test_a_write_tool_a_shell_or_a_missing_reader_is_another_result(self) -> None:
        for extra in ("Write", "StrReplace", "Delete", "EditNotebook", "Shell", "SomethingNew"):
            with self.subTest(extra=extra):
                self.assertIn(extra, self.problem([*CRITIC_TOOLS, extra]) or "")
        self.assertIn("Read", self.problem(["Glob", "Grep"]) or "")

    def test_a_child_that_did_not_start_or_is_another_agent_is_another_result(self) -> None:
        self.assertIn("did not start", smoke.tools_problem("critic", OPENING, []) or "")
        self.assertIn("instructions", self.problem(CRITIC_TOOLS, system="a general helper") or "")

    def test_every_child_request_is_judged_and_an_agent_without_instructions_is_not_recognised(self) -> None:
        good = request(*CRITIC_TOOLS, user=smoke.CHILD, system=OPENING)
        for later, said in ((request(*CRITIC_TOOLS, "Write", user=smoke.CHILD, system=OPENING), "Write"),
                            (request(*CRITIC_TOOLS, user=smoke.CHILD, system="a general helper"), "instructions")):
            self.assertIn(said, smoke.tools_problem("critic", OPENING, [good, later]) or "")
        self.assertIn("instructions", smoke.tools_problem("critic", "", [good]) or "")

    def test_shell_agents_may_have_shell_and_no_write_tool(self) -> None:
        shell = ["Await", "CallMcpTool", "GetMcpTools", "Glob", "Grep", "Read", "Shell"]
        self.assertIsNone(self.problem(shell, agent="security-auditor"))
        self.assertIsNone(self.problem(shell, agent="ui-reviewer"))
        self.assertIsNone(self.problem([*shell, "Task"], agent="adversarial-reviewer"))
        self.assertIn("Write", self.problem(ALL_TOOLS, agent="security-auditor") or "")


class AgentFileTest(unittest.TestCase):
    TEXT = "---\nname: critic\ntools: Read, Grep\nmodel: sonnet\n---\n\nYou are an independent critic. You do not defend.\nmodel: sonnet\n"

    def test_a_field_is_changed_in_the_frontmatter_only(self) -> None:
        changed = smoke.with_field(self.TEXT, "model", "inherit")
        self.assertEqual(self.TEXT.replace("model: sonnet", "model: inherit", 1), changed)
        self.assertEqual("inherit", smoke.fields(changed)["model"])

    def test_a_field_that_is_not_there_is_an_error(self) -> None:
        with self.assertRaises(smoke.CouldNotRun):
            smoke.with_field(self.TEXT, "isolation", "none")

    def test_the_opening_is_the_first_line_of_the_body(self) -> None:
        self.assertEqual("You are an independent critic. You do not defend.", smoke.opening(self.TEXT))


class OutcomeTest(unittest.TestCase):
    def test_worktree(self) -> None:
        self.assertEqual("ignored", smoke.worktree_outcome(ran=True, in_caller=True, elsewhere=False))
        self.assertEqual("honoured", smoke.worktree_outcome(ran=True, in_caller=False, elsewhere=True))
        self.assertEqual("child did not run", smoke.worktree_outcome(ran=False, in_caller=False, elsewhere=False))
        for in_caller, elsewhere in ((False, False), (True, True)):
            self.assertEqual("unclear", smoke.worktree_outcome(ran=True, in_caller=in_caller, elsewhere=elsewhere))

    def test_a_protected_file_counts_as_blocked_only_when_the_guard_said_so(self) -> None:
        self.assertEqual("written", smoke.hook_outcome(written=True, results=["ok"]))
        self.assertEqual("blocked by guard.py", smoke.hook_outcome(written=False, results=[BLOCKED]))
        self.assertEqual("not written, and not by guard.py", smoke.hook_outcome(written=False, results=["tool failed"]))
        self.assertEqual("no edit was attempted", smoke.hook_outcome(written=False, results=[]))

    def test_an_agent_start(self) -> None:
        self.assertEqual("started", smoke.start_outcome([request("Read")], []))
        self.assertEqual("refused: model not in the catalog", smoke.start_outcome([], [CATALOG]))
        self.assertEqual("not started for another reason", smoke.start_outcome([], ["no such agent"]))
        self.assertEqual("not started for another reason", smoke.start_outcome([], []))

    def test_an_expected_value_passes_and_any_other_is_reported_with_both(self) -> None:
        self.assertIsNone(smoke.judge("ignored", "ignored", "now honoured, update the documents"))
        said = smoke.judge("ignored", "honoured", "now honoured, update the documents") or ""
        for part in ("ignored", "honoured", "update the documents"):
            self.assertIn(part, said)

    def test_no_printed_line_can_start_a_command_of_the_log(self) -> None:
        for text in ("::error::x", "  ::set-env::x", "##[error]x"):
            with self.subTest(text=text):
                line = smoke.neutral(text)
                self.assertFalse(line.lstrip().startswith("::") or "##[" in line, line)

    def test_the_known_failures_are_declared_and_a_fix_has_to_flip_them(self) -> None:
        self.assertEqual(("ignored", "refused: model not in the catalog"), (smoke.WORKTREE_EXPECTED, smoke.MODEL_EXPECTED))
        self.assertEqual("blocked by guard.py", smoke.PROTECTED_EXPECTED)


class CommandLineTest(unittest.TestCase):
    def run_script(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, timeout=120)

    def test_what_cannot_run_exits_2_with_a_reason(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = str(Path(tmp, "no-grok"))
            for args in ((missing,), (), ("--help",), (sys.executable, "--only", "S9"), (sys.executable, "--only", "")):
                with self.subTest(args=args):
                    done = self.run_script(*args)
                    self.assertEqual(2, done.returncode, done.stderr)
                    self.assertTrue(done.stderr.strip())
                    self.assertNotIn(b"Traceback", done.stderr)


if __name__ == "__main__":
    unittest.main()
