"""scripts/grok_probe.py: nothing personal reaches the log, and the hook never blocks.

Each case runs the script as a real process, the way a Grok Build hook does: payload on stdin, a fake home directory and
user name in the environment. `GROK_PROBE_PATH=<grok_probe.py>` swaps the script (a copy without the redaction fails
the tests that look for a leak).
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote, quote_plus

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(os.environ.get("GROK_PROBE_PATH") or ROOT / "scripts" / "grok_probe.py")

FAKE_HOME = "C:\\Users\\Zed Quux" if os.name == "nt" else "/home/zed quux"
FAKE_USER = "zedq"
EMAIL = "someone.private" + chr(64) + "example.org"  # built here so no address is written in the file
HEX = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
PREFIXED = "ghp_" + "Ab3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hJ6"
BASE64 = base64.b64encode(bytes(range(7, 61))).decode()


def home_spellings() -> list[str]:
    forward = FAKE_HOME.replace("\\", "/")
    spellings = [FAKE_HOME, forward, FAKE_HOME.replace("/", "\\"), json.dumps(FAKE_HOME)[1:-1],
                 quote(FAKE_HOME, safe=""), quote(forward, safe="/"), quote_plus(FAKE_HOME)]
    if forward[1:3] == ":/":
        spellings += ["/" + forward[0].lower() + forward[2:], "/mnt/" + forward[0].lower() + forward[2:],
                      "file:///" + quote(forward, safe="/")]
    return spellings


SECRETS = {
    "an email": EMAIL, "an encoded email": quote(EMAIL, safe=""), "a hex token": HEX, "a prefixed token": PREFIXED,
    "a base64 token": BASE64, "the user name": FAKE_USER, "the home directory name": "Zed Quux" if os.name == "nt" else "zed quux",
    "the home name, URL-encoded": quote("Zed Quux" if os.name == "nt" else "zed quux", safe=""),
}
for index, spelling in enumerate(home_spellings()):
    SECRETS[f"the home directory, spelling {index}"] = spelling


def run_probe(args: list[str], stdin: bytes, cwd: Path, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update({"HOME": FAKE_HOME, "USERPROFILE": FAKE_HOME, "USERNAME": FAKE_USER, "USER": FAKE_USER, "LOGNAME": FAKE_USER})
    env.update(extra_env or {})
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, cwd=cwd, env=env, capture_output=True, timeout=60)


class GrokProbeLogTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.log = self.dir / "probe.jsonl"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def payload(self) -> bytes:
        body = {"hook_event_name": "preToolUse", "email": EMAIL, "encoded": quote(EMAIL, safe=""), "tokens": [HEX, PREFIXED, BASE64],
                "cwd": FAKE_HOME + ("\\proj" if os.name == "nt" else "/proj"), "user": FAKE_USER}
        for index, spelling in enumerate(home_spellings()):
            body[f"home{index}"] = spelling + "/file.txt"
        return json.dumps(body).encode()

    def call(self, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        return run_probe(["log", "--surface", "desktop", "--event", "preToolUse", "--log", str(self.log)], self.payload(), self.dir, extra_env)

    def lines(self) -> list[dict]:
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_no_secret_survives_in_any_spelling(self) -> None:
        self.assertEqual(self.call().returncode, 0)
        text = self.log.read_text(encoding="utf-8")
        for what, secret in SECRETS.items():
            with self.subTest(what=what):
                self.assertNotIn(secret.lower(), text.lower(), f"{what} reached the log")
                self.assertNotIn(json.dumps(secret)[1:-1].lower(), text.lower(), f"{what} reached the log JSON-escaped")

    def test_the_line_is_one_json_object_with_the_event_and_the_byte_count(self) -> None:
        self.call()
        (entry,) = self.lines()
        self.assertEqual((entry["surface"], entry["event"]), ("desktop", "preToolUse"))
        self.assertEqual(entry["stdin_bytes"], len(self.payload()))
        self.assertIn("<token>", entry["stdin"])
        self.assertIn("<email>", entry["stdin"])

    def test_environment_names_are_recorded_and_values_redacted(self) -> None:
        self.call({"CURSOR_PROJECT_DIR": FAKE_HOME + "/proj", "GROK_API_KEY": "plain-secret-value", "OTHER_NAME": "ignored"})
        (entry,) = self.lines()
        env = entry["env"]
        self.assertIsNone(env["CLAUDE_PROJECT_DIR"])  # the name is listed, unset
        self.assertIn("<home>", env["CURSOR_PROJECT_DIR"])
        self.assertEqual(env["GROK_API_KEY"], "<set, value withheld>")
        self.assertNotIn("OTHER_NAME", env)
        self.assertNotIn("plain-secret-value", self.log.read_text(encoding="utf-8"))

    def test_calls_append_lines(self) -> None:
        self.call()
        self.call()
        self.assertEqual(len(self.lines()), 2)

    def test_it_exits_0_for_binary_input_an_unwritable_log_and_no_arguments(self) -> None:
        self.assertEqual(run_probe(["log", "--log", str(self.log)], bytes(range(256)) * 50, self.dir).returncode, 0)
        self.assertEqual(len(self.lines()), 1)
        self.assertEqual(run_probe(["log", "--log", str(self.dir)], b"{}", self.dir).returncode, 0)  # a directory, not a file
        self.assertEqual(run_probe(["log"], b"", self.dir).returncode, 0)


class GrokProbeSetupTest(unittest.TestCase):
    def test_setup_writes_a_hook_config_for_each_surface(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "throwaway"
            result = run_probe(["setup", str(project)], b"", Path(tmp))
            self.assertEqual(result.returncode, 0, result.stderr)
            config = json.loads((project / ".cursor/hooks.json").read_text(encoding="utf-8"))
            self.assertEqual(config["version"], 1)
            for event in ("preToolUse", "beforeReadFile", "afterFileEdit", "stop"):
                (hook,) = config["hooks"][event]
                self.assertIn(f"--surface desktop --event {event}", hook["command"])
                self.assertIn(" log ", hook["command"])
            # The TUI file has the shape its page documents: PascalCase event, a list of {matcher?, hooks: [{type, command}]}.
            tui = json.loads((project / ".grok/hooks/kit-probe.json").read_text(encoding="utf-8"))
            self.assertNotIn("version", tui)
            for event in ("PreToolUse", "PostToolUse", "Stop", "SubagentStop", "SessionStart"):
                (group,) = tui["hooks"][event]
                (hook,) = group["hooks"]
                self.assertEqual(hook["type"], "command")
                self.assertIn(f"--surface tui --event {event}", hook["command"])
                self.assertIn(" log ", hook["command"])


if __name__ == "__main__":
    unittest.main()
