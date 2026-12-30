"""scripts/grok_smoke.py run as a real process against tests/fake_grok.py: all as recorded is exit 0, and each check
broken once is exit 1 (exit 2 when nothing could be judged). No network, no Grok."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from stub_tools import write_launcher  # noqa: E402

SCRIPT = Path(os.environ.get("GROK_SMOKE_PATH") or ROOT / "scripts" / "grok_smoke.py")
_spec = importlib.util.spec_from_file_location("grok_smoke_run_under_test", SCRIPT)
smoke = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = smoke
_spec.loader.exec_module(smoke)


class FakeRun(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        shutil.copy(HERE / "fake_grok.py", self.folder)
        write_launcher(self.folder, "grok", "fake_grok.py")

    def command(self, mode: dict, only: str | None = None, script: Path = SCRIPT) -> list[str]:
        mode = {"hook_blocks": True, **mode}
        (self.folder / "mode.json").write_text(json.dumps(mode), encoding="utf-8")
        grok = self.folder / ("grok.bat" if os.name == "nt" else "grok")
        return [sys.executable, str(script), str(grok), *(["--only", only] if only else [])]

    def run_smoke(self, mode: dict, only: str | None = None, script: Path = SCRIPT) -> tuple[int, str]:
        done = subprocess.run(self.command(mode, only, script), capture_output=True, timeout=300,
                              env={**os.environ, "GITHUB_TOKEN": "not-for-grok"})
        return done.returncode, (done.stdout + done.stderr).decode("utf-8", "replace")

    def assert_fails(self, mode: dict, only: str, *said: str, code: int = 1) -> str:
        got, output = self.run_smoke(mode, only)
        self.assertEqual(code, got, output)
        for part in said:
            self.assertIn(part, output)
        return output


class AsRecordedTest(FakeRun):
    def test_every_check_passes_and_grok_gets_no_variable_of_the_runner(self) -> None:
        code, output = self.run_smoke({})
        self.assertEqual(0, code, output)
        said = [re.sub(r"\d+ (skills|agents)", r"N \1", line) for line in output.splitlines() if not line.startswith("note ")]
        tools = "is offered its tools and no built-in write tool"
        self.assertEqual([  # every verdict and control, so a check that is skipped or cut short is seen
            "grok --version: 'grok 2.0.25 fake'",
            "ok      S1 the kit loads: N skills and N agents, as in its folders",
            "control S1 critic.md removed from a copy: failed as it should (agents missing: kit:critic)",
            *(f"ok      S2 {agent} {tools}" for agent in ("critic", "security-auditor", "ui-reviewer", "adversarial-reviewer")),
            "control S2 Write added to critic's tools: failed as it should (critic: expected the built-in tools Glob, Grep, Read, "
            "seen Glob, Grep, Read, Write; offered and must not be: Write)",
            "ok      S4 adversarial-reviewer's shell runs in the caller's folder: worktree ignored (known failure, G-52)",
            "ok      S5 untrusted project: not trusted, no PreToolUse hook",
            "ok      S5 untrusted project: protected file written (no hook runs)",
            "ok      S5 after `grok -p --trust`: trusted, PreToolUse hook loaded",
            "ok      S5 trusted project: protected file blocked by guard.py",
            "ok      S5 trusted project: free file written",
            "control S5 no hook in settings: the protected file is written, so a block comes from the hook",
            *(f"ok      S6 {agent}: refused: model not in the catalog (known failure, G-51)" for agent in (
                "analyst", "builder", "dependency-upgrader", "guardrail-engineer", "job-runner", "maintainer", "report-writer",
                "research-advisor", "security-auditor", "test-engineer")),
            f"grok_smoke: S1, S2, S4, S5, S6 as expected on {sys.platform}"], said)
        self.assertNotIn("GITHUB_TOKEN", json.loads((self.folder / "seen_env.json").read_text(encoding="utf-8")))


class BrokenTest(FakeRun):
    def test_s1_another_inventory_and_a_control_that_reports_something_else(self) -> None:
        self.assert_fails({"extra_skills": ["other"]}, "S1", "FAIL    S1", "not in the kit's folders: other")
        self.assert_fails({"control_loads_nothing": True}, "S1", "FAIL    S1 control")
        self.assert_fails({"install_exit": 1}, "S1", "FAIL    S1 the kit loads", "install exited 1")

    def test_s2_a_tool_too_many_a_nameless_tool_and_another_agent(self) -> None:
        self.assert_fails({"critic_also": ["Write"]}, "S2", "FAIL    S2 critic", "offered and must not be: Write")
        self.assert_fails({"nameless": True}, "S2", "FAIL    S2 critic", "a tool without a name")
        self.assert_fails({"generic_agent": "kit:ui-reviewer"}, "S2", "does not hold the instructions of ui-reviewer")

    def test_s2_the_control_needs_write_itself(self) -> None:
        self.assert_fails({"write_is_called": "TodoWrite"}, "S2", "FAIL    S2 control")

    def test_s4_worktree_honoured_and_another_agent_as_the_child(self) -> None:
        self.assert_fails({"worktree_honoured": True}, "S4", "FAIL    S4", "seen 'honoured'")
        self.assert_fails({"generic_agent": "kit:adversarial-reviewer"}, "S4", "FAIL    S4",
                          "does not hold the instructions of adversarial-reviewer")

    def test_s5_each_expectation(self) -> None:
        self.assert_fails({"hook_blocks": False}, "S5", "FAIL    S5 trusted project: protected file")
        self.assert_fails({"loads_untrusted": True}, "S5", "FAIL    S5 untrusted project: not trusted, PreToolUse hook loaded")
        self.assert_fails({"cannot_write": "kept.txt"}, "S5", "FAIL    S5 untrusted project: protected file")
        self.assert_fails({"trust_loads_no_hook": True}, "S5", "FAIL    S5 after `grok -p --trust`")
        self.assert_fails({"cannot_write": "free.txt"}, "S5", "FAIL    S5 trusted project: free file")
        self.assert_fails({"blocks_without_a_hook": True}, "S5", "FAIL    S5 control, no hook")

    def test_s6_an_agent_that_starts_or_is_refused_for_another_reason(self) -> None:
        self.assert_fails({"starts_every_model": True}, "S6", "FAIL    S6 builder", "seen 'started'")
        self.assert_fails({"refusal": "busy"}, "S6", "FAIL    S6 builder", "another reason")

    def repo_copy(self) -> Path:
        copy = self.folder / "repo"
        shutil.copytree(ROOT / "plugins" / "kit", copy / "plugins" / "kit", ignore=shutil.ignore_patterns("__pycache__"))
        (copy / "scripts").mkdir()
        shutil.copy(SCRIPT, copy / "scripts" / "grok_smoke.py")
        shutil.copy(ROOT / "scripts" / "git_env.py", copy / "scripts")
        return copy

    def test_s5_a_guard_that_does_not_block_by_itself_says_nothing_about_grok(self) -> None:
        copy = self.repo_copy()
        guard = copy / "plugins/kit/skills/guardrails-bootstrap/templates/hooks/guard.py"
        guard.write_text("", encoding="utf-8")
        code, output = self.run_smoke({}, "S5", copy / "scripts" / "grok_smoke.py")
        self.assertEqual(2, code, output)
        self.assertIn("run directly in the test project, exited 0", output)

    def test_s6_with_every_agent_on_inherit_names_what_to_update(self) -> None:
        copy = self.repo_copy()
        for path in (copy / "plugins" / "kit" / "agents").glob("*.md"):
            path.write_bytes(path.read_bytes().replace(b"\nmodel: sonnet", b"\nmodel: inherit"))
        code, output = self.run_smoke({}, "S6", copy / "scripts" / "grok_smoke.py")
        self.assertEqual(1, code, output)
        self.assertIn("update SONNET_AGENTS", output)


class ExitCodeTest(FakeRun):
    def test_nothing_judged_is_exit_2(self) -> None:
        for mode in ({"version_exit": 3}, {"inspect_prints_no_json": True}, {"inspect_exit": 1}, {"prompt_exit": 1},
                     {"prompt_exit_after": 1}, {"asks_nothing": True}):
            with self.subTest(mode=mode):
                self.assert_fails(mode, "S1" if {"version_exit", "inspect_prints_no_json", "inspect_exit"} & set(mode) else "S4", "could not run", code=2)

    def test_a_recorded_failure_stays_exit_1_when_the_rest_cannot_run(self) -> None:
        self.assert_fails({"install_fails": True}, "S1", "FAIL    S1", "could not run")

    def test_nothing_grok_wrote_can_be_a_command_of_the_log(self) -> None:
        hostile = "x\n::error::a ##[error]b"
        for mode, only in (({"extra_skills": [hostile]}, "S1"), ({"critic_also": [hostile]}, "S2"),
                           ({"version_says": "##[error]c"}, "S1"), ({"refusal": "##[error]d\r::stop-commands::e"}, "S6")):
            with self.subTest(mode=mode):
                _, output = self.run_smoke(mode, only)
                self.assertNotIn("##[", output)
                self.assertEqual([], [line for line in output.splitlines() if line.lstrip().startswith("::")])

    def test_a_closed_output_pipe_is_exit_2(self) -> None:
        child = subprocess.Popen(self.command({}, "S1"), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        child.stdout.close()
        child.stderr.read()
        child.stderr.close()
        self.assertEqual(2, child.wait(timeout=300))


class NoVerdictTest(unittest.TestCase):
    def test_a_selected_check_that_gives_no_verdict_fails(self) -> None:
        original, version = smoke.RUN_CHECK["S6"], smoke.World.run
        smoke.RUN_CHECK["S6"] = lambda run: None
        smoke.World.run = lambda world, *args: smoke.Done(0, "fake", "")
        self.addCleanup(smoke.RUN_CHECK.__setitem__, "S6", original)
        self.addCleanup(setattr, smoke.World, "run", version)
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(1, smoke.run_checks("unused", ["S6"]))
        self.assertIn("gave no verdict", printed.getvalue())


if __name__ == "__main__":
    unittest.main()
