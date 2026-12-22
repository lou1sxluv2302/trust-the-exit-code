"""scripts/grok_probe.py: nothing personal reaches the log, and the hook never blocks.

Each case runs the script as a real process, the way a Grok Build hook does: payload on stdin, a fake home directory and
user name in the environment. `GROK_PROBE_PATH=<grok_probe.py>` swaps the script (a copy without the redaction fails
the tests that look for a leak).
"""
from __future__ import annotations

import base64
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import quote, quote_plus

sys.path.insert(0, str(Path(__file__).resolve().parent))
import growth  # noqa: E402
import input_variants  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(os.environ.get("GROK_PROBE_PATH") or ROOT / "scripts" / "grok_probe.py")
_spec = importlib.util.spec_from_file_location("grok_probe_under_test", SCRIPT)
probe = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(probe)  # the same file the process tests run, for the cases that need many inputs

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
        return run_probe(["log", "--source", "cursor-hooks", "--event", "preToolUse", "--log", str(self.log)], self.payload(), self.dir, extra_env)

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
        self.assertEqual((entry["source"], entry["event"]), ("cursor-hooks", "preToolUse"))
        self.assertEqual((entry["key_style"], entry["top_keys"][0]), ("hook_event_name", "cwd"))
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
                self.assertIn(f"--source cursor-hooks --event {event}", hook["command"])
                self.assertIn(" log ", hook["command"])
            # The TUI file has the shape its page documents: PascalCase event, a list of {matcher?, hooks: [{type, command}]}.
            tui = json.loads((project / ".grok/hooks/kit-probe.json").read_text(encoding="utf-8"))
            self.assertNotIn("version", tui)
            for event in ("PreToolUse", "PostToolUse", "Stop", "SubagentStop", "SessionStart"):
                (group,) = tui["hooks"][event]
                (hook,) = group["hooks"]
                self.assertEqual(hook["type"], "command")
                self.assertIn(f"--source grok-hooks --event {event}", hook["command"])
                self.assertIn(" log ", hook["command"])


def make_link(link: Path, target: Path) -> None:
    """A symlink, or a junction on Windows where a symlink needs a privilege."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        if done.returncode != 0:
            raise AssertionError(f"cannot make a link for the test: {done.stderr!r}")


def redactor(home: str = FAKE_HOME, user: str = FAKE_USER):
    return probe.Redactor(home, user)


def record_line(payload: bytes, home: str = FAKE_HOME, user: str = FAKE_USER, event: str = "preToolUse") -> dict:
    return json.loads(probe.record(redactor(home, user), "cursor-hooks", event, payload, {}, home + "/proj"))


class GrokProbeGrowthTest(unittest.TestCase):
    """probe-quadratic-redaction: EMAIL and MIXED_TOKEN took 0.15, 0.61, 2.50 s on 5k, 10k, 20k characters of `A`."""

    PATTERNS = {"a run of A": "A", "a run of -": "-", "a run of a@": "a@", "digits": "1", "token prefixes": "sk", "dotted runs": "eyJ.",
                "schemes": "x://", "Bearer words": "Bearer ", "percent signs": "%41", "escapes": "\\u0041"}

    def test_the_redactor_is_not_quadratic_on_pathological_input(self) -> None:
        redact = redactor()
        for what, unit in self.PATTERNS.items():
            with self.subTest(what=what):
                growth.assert_not_quadratic(lambda n, unit=unit: (lambda text=(unit * n)[:n]: redact(text)), 2000, what=what,
                                            calibrate=True, floor=0.02, max_n=100_000)

    def test_a_megabyte_of_each_kind_is_logged_well_under_the_hook_timeout(self) -> None:
        # The TUI kills a PreToolUse hook after 5 s (features/hooks, "Configuration").
        with tempfile.TemporaryDirectory() as tmp:
            for what, unit in self.PATTERNS.items():
                body = json.dumps({"hook_event_name": "preToolUse", "tool_input": {"command": (unit * 1_000_000)[:1_000_000]}}).encode()
                started = time.perf_counter()
                done = run_probe(["log", "--log", str(Path(tmp) / "l.jsonl")], body, Path(tmp))
                took = time.perf_counter() - started
                self.assertEqual(done.returncode, 0, what)
                self.assertLess(took, 4.0, f"{what}: {took:.1f} s for 1 MB")


class GrokProbeRedactionTest(unittest.TestCase):
    """probe-redaction-gaps, probe-short-name-leak, probe-over-redaction, probe-test-blind-home-forms."""

    def secrets_survive(self, text: str, secrets: dict[str, str]) -> list[str]:
        return [what for what, secret in secrets.items() if secret.lower() in text.lower()]

    def payload_text(self, space: str = " ") -> str:
        return json.dumps({"hook_event_name": "preToolUse", "note": f"mail{space}{EMAIL}{space}x", "cd": f"cd{space}{FAKE_HOME}/proj{space}",
                           "token": f"t{space}{HEX}{space}u", "word": "caf\u00e9"}, ensure_ascii=False)

    def test_each_home_spelling_is_replaced_by_home_on_its_own(self) -> None:
        # The home folder's last part ("Zed Quux") differs from the user name ("zedq"), so only a home form can take it out.
        for index, spelling in enumerate(home_spellings()):
            with self.subTest(spelling=spelling):
                shown = record_line(json.dumps({"p": spelling + "/file.txt"}).encode())["stdin"]
                self.assertIn("<home>", shown)
                self.assertNotIn("<user>", shown)
                self.assertNotIn("quux", shown.lower())

    def test_encodings_of_the_payload_do_not_let_a_secret_through(self) -> None:
        secrets = {"email": EMAIL, "home": FAKE_HOME, "hex token": HEX, "prefixed token": PREFIXED}
        count = 0
        for label, data, _readable in input_variants.file_variants(self.payload_text()):
            count += 1
            text = probe.record(redactor(), "cursor-hooks", "preToolUse", data, {}, "/")
            leaked = self.secrets_survive(text, secrets)
            self.assertEqual(leaked, [], f"{label}: {leaked} reached the log")
        self.assertGreater(count, 15)

    def test_every_unicode_space_around_a_secret_changes_nothing(self) -> None:
        secrets = {"email": EMAIL, "home": FAKE_HOME, "hex token": HEX}
        for space in input_variants.SPACES:
            text = probe.record(redactor(), "cursor-hooks", "preToolUse", self.payload_text(space).encode("utf-8"), {}, "/")
            self.assertEqual(self.secrets_survive(text, secrets), [], f"U+{ord(space):04X} around the secrets")

    def test_escaped_and_repeatedly_encoded_forms_are_decoded_before_matching(self) -> None:
        at = chr(64)
        forms = {
            "u-escaped at sign in a string": {"m": EMAIL.replace(at, "\\u0040")},
            "u-escaped email in a JSON text string": {"m": json.dumps(EMAIL)},
            "percent-encoded twice": {"m": quote(quote(EMAIL, safe=""), safe="")},
            "percent-encoded three times": {"m": quote(quote(quote(EMAIL, safe=""), safe=""), safe="")},
            "internationalised email": {"m": "t\u00ebst" + at + "b\u00fccher.example"},
            "fullwidth at sign": {"m": EMAIL.replace(at, "\uff20")},
            "home, percent-encoded twice": {"m": quote(quote(FAKE_HOME + "/x", safe=""), safe="")},
            "home, doubled backslashes": {"m": FAKE_HOME.replace("\\", "\\\\") + "\\\\x"},
        }
        for what, body in forms.items():
            with self.subTest(what=what):
                shown = record_line(json.dumps(body).encode())["stdin"]
                for gone in ("example", "b\u00fccher", "quux", "someone", "%40", "u0040"):
                    self.assertNotIn(gone, shown.lower())

    def test_bearer_jwt_url_userinfo_and_env_values_are_redacted(self) -> None:
        jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJl"
        info = "dbuser:pw" + "s3cret"
        body = {"h": "Authorization: Bearer abcDEF123xyz", "j": jwt, "u": "postgres://" + info + chr(64) + "db.internal/x", "plain": "https://example.invalid/path"}
        shown = record_line(json.dumps(body).encode())["stdin"]
        for gone in ("abcDEF123xyz", jwt[:12], "pws3cret", "dbuser"):
            self.assertNotIn(gone, shown)
        self.assertIn("https://example.invalid/path", shown)  # a URL without userinfo is left alone
        line = probe.record(redactor(), "x", "y", b"{}", {"GROK_DSN": "mysql://" + info + chr(64) + "h/db", "GROK_NOTE": "Bearer abcDEF123xyz"}, "/")
        self.assertNotIn("pws3cret", line)
        self.assertNotIn("abcDEF123xyz", line)

    def test_keys_the_event_and_the_source_are_never_redacted(self) -> None:
        for user in ("tool", "use", "admin"):
            with self.subTest(user=user):
                payload = {"hook_event_name": "preToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": "D:\\work\\administrator"}
                entry = record_line(json.dumps(payload).encode(), home="C:\\Users\\" + user, user=user)
                self.assertEqual((entry["source"], entry["event"]), ("cursor-hooks", "preToolUse"))
                self.assertEqual(entry["top_keys"], ["cwd", "hook_event_name", "tool_input", "tool_name"])
                shown = json.loads(entry["stdin"])
                self.assertEqual(shown["tool_name"], "Bash")
                self.assertEqual(shown["tool_input"], {"command": "ls"})
                self.assertEqual(shown["cwd"], "D:\\work\\administrator")  # a longer word that holds the name is not the name

    def test_the_user_name_is_removed_as_a_word_or_path_segment_in_values(self) -> None:
        shown = json.loads(record_line(json.dumps({"p": "/opt/admin/x", "q": "run as admin now", "r": "administration"}).encode(),
                                       home="C:\\Users\\Someone Else", user="admin")["stdin"])
        self.assertEqual(shown, {"p": "/opt/<user>/x", "q": "run as <user> now", "r": "administration"})

    def test_the_short_form_of_a_long_user_name_is_removed(self) -> None:
        user = "longusername01"
        payload = {"a": "C:\\Users\\LONGUS~1\\proj", "b": "c:/users/longus~2/x", "c": "C:\\Users\\ZEDQUU~1\\x", "d": "C:\\PROGRA~1\\keep"}
        text = probe.record(redactor("C:\\Users\\Zed Quux Long", user), "cursor-hooks", "preToolUse", json.dumps(payload).encode(), {}, "/")
        for gone in ("LONGUS~", "ZEDQUU~"):
            self.assertNotIn(gone.lower(), text.lower())
        self.assertIn("PROGRA~1", text)  # another 8.3 name is not personal

    @unittest.skipUnless(os.name == "nt", "8.3 short names only exist on Windows")
    def test_the_windows_short_form_of_the_real_home_directory_is_removed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / "A Rather Long Home Directory Name"
            home.mkdir()
            short = probe.short_home(str(home))
            if short is None:  # 8.3 names are switched off on this volume: there is no short form to leak
                return
            shown = json.loads(record_line(json.dumps({"p": short + "\\file.txt", "q": short.replace("\\", "/") + "/file.txt"}).encode(), home=str(home), user="zedq")["stdin"])
            self.assertEqual(shown, {"p": "<home>\\file.txt", "q": "<home>/file.txt"})

    def test_undecodable_input_logs_only_its_size(self) -> None:
        entry = record_line(b"\xff\xfe" + b"a\x00b\x00c")  # a UTF-16 mark with an odd number of bytes
        self.assertEqual(entry["undecodable"], 7)
        self.assertNotIn("stdin", entry)

    def test_a_json_payload_is_logged_as_json_with_its_key_style(self) -> None:
        entry = record_line(json.dumps({"hookEventName": "PreToolUse", "toolInput": {}}).encode())
        self.assertEqual((entry["key_style"], entry["top_keys"]), ("hookEventName", ["hookEventName", "toolInput"]))
        self.assertTrue(entry["stdin_complete"])
        self.assertEqual(entry["shell_env"].keys(), {"SHELL", "ComSpec", "PSModulePath"})


class GrokProbeStdinTest(unittest.TestCase):
    def test_an_open_stdin_is_logged_as_incomplete_and_the_hook_exits_0(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "l.jsonl"
            env = dict(os.environ)
            child = subprocess.Popen([sys.executable, str(SCRIPT), "log", "--source", "grok-hooks", "--event", "Stop", "--log", str(log)],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=tmp, env=env)
            try:
                child.stdin.write(b'{"hookEventName": "Stop"')  # never finished, never closed
                child.stdin.flush()
                started = time.perf_counter()
                code = child.wait(timeout=20)
                took = time.perf_counter() - started
            finally:
                child.kill()
                child.stdin.close()
                child.stdout.close()
                child.stderr.close()
            self.assertEqual(code, 0)
            self.assertLess(took, 10)
            (entry,) = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
            self.assertIs(entry["stdin_complete"], False)
            self.assertEqual(entry["stdin_bytes"], len(b'{"hookEventName": "Stop"'))
            self.assertEqual(entry["source"], "grok-hooks")


class GrokProbeSetupEdgesTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def setup_in(self, project: Path, *extra: str) -> subprocess.CompletedProcess:
        return run_probe(["setup", str(project), *extra], b"", self.tmp)

    def test_it_refuses_to_overwrite_a_hook_file_without_force(self) -> None:
        project = self.tmp / "p"
        self.assertEqual(self.setup_in(project).returncode, 0)
        target = project / ".cursor" / "hooks.json"
        target.write_text("mine\n", encoding="utf-8")
        again = self.setup_in(project)
        self.assertEqual(again.returncode, 2)
        self.assertIn("--force", again.stderr.decode())
        self.assertEqual(target.read_text(encoding="utf-8"), "mine\n")
        self.assertEqual(self.setup_in(project, "--force").returncode, 0)
        self.assertIn('"version": 1', target.read_text(encoding="utf-8"))

    def test_it_refuses_a_config_folder_that_is_a_link_or_resolves_outside(self) -> None:
        for folder in (".cursor", ".grok", ".claude"):
            with self.subTest(folder=folder):
                project = self.tmp / ("p" + folder.strip("."))
                outside = self.tmp / ("outside" + folder.strip("."))
                project.mkdir()
                outside.mkdir()
                make_link(project / folder, outside)
                done = self.setup_in(project)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn("refused", done.stderr.decode())
                self.assertEqual(list(outside.iterdir()), [])

    def test_a_file_error_is_exit_2_with_a_message(self) -> None:
        blocker = self.tmp / "afile"
        blocker.write_text("x", encoding="utf-8")
        done = self.setup_in(blocker)
        self.assertEqual(done.returncode, 2)
        self.assertNotIn("Traceback", done.stderr.decode())
        self.assertIn("setup failed", done.stderr.decode())

    def test_log_ignores_unknown_arguments_and_still_honours_the_known_ones(self) -> None:
        log = self.tmp / "l.jsonl"
        done = run_probe(["log", "--bogus", "--source", "claude-settings", "-x", "--log", str(log), "--event", "Stop", "--trailing"], b"{}", self.tmp)
        self.assertEqual(done.returncode, 0)
        (entry,) = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual((entry["source"], entry["event"]), ("claude-settings", "Stop"))


if __name__ == "__main__":
    unittest.main()
