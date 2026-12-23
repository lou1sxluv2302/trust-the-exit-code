"""scripts/grok_probe.py: the log holds the shape of a hook event and no value of it, and the hook never blocks.

Each process case runs the script the way a Grok Build hook does: payload on stdin, a fake home directory and user name
in the environment. `GROK_PROBE_PATH=<grok_probe.py>` swaps the script (a copy that logs a value, keeps a key that is a
path or writes non-ASCII fails the tests below).
"""
from __future__ import annotations

import base64
import importlib.util
import json
import os
import re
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
NUMBER = 8675309123456  # a number is logged as its type only
FLOAT = 3.14159265358979


def home_spellings() -> list[str]:
    forward = FAKE_HOME.replace("\\", "/")
    spellings = [FAKE_HOME, forward, FAKE_HOME.replace("/", "\\"), json.dumps(FAKE_HOME)[1:-1],
                 quote(FAKE_HOME, safe=""), quote(forward, safe="/"), quote_plus(FAKE_HOME), FAKE_HOME.replace("\\", "\\\\")]
    if forward[1:3] == ":/":
        spellings += ["/" + forward[0].lower() + forward[2:], "/mnt/" + forward[0].lower() + forward[2:],
                      "file:///" + quote(forward, safe="/")]
    return spellings


SECRETS = {
    "an email": EMAIL, "an encoded email": quote(EMAIL, safe=""), "a hex token": HEX, "a prefixed token": PREFIXED,
    "a base64 token": BASE64, "the user name": FAKE_USER, "the home directory name": "Zed Quux" if os.name == "nt" else "zed quux",
    "the home name, URL-encoded": quote("Zed Quux" if os.name == "nt" else "zed quux", safe=""),
    "a number": str(NUMBER), "a float": str(FLOAT), "a connection string": "postgres://dbuser:hunter2@db.internal/x",
}
for index, spelling in enumerate(home_spellings()):
    SECRETS[f"the home directory, spelling {index}"] = spelling


def secret_payload() -> dict:
    """Every string, every number and every key holds something personal."""
    body: dict = {"hook_event_name": "preToolUse", "tool_name": "Bash"}
    values = list(SECRETS.values())
    for index, value in enumerate(values):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", value):
            body[value] = value  # a key that is a secret (an identifier-shaped key is kept by design, see the shape tests)
        body[f"v{index}"] = [value, {"in": value}, value + "/file.txt", "C:\\" + value]
    body["number"] = NUMBER
    body["float"] = FLOAT
    body["tool_input"] = {"file_path": FAKE_HOME + "\\proj\\a.py", "command": f"mail {EMAIL} {HEX}"}
    return body


def run_probe(args: list[str], stdin: bytes, cwd: Path, extra_env: dict[str, str] | None = None, timeout: float = 60) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.update({"HOME": FAKE_HOME, "USERPROFILE": FAKE_HOME, "USERNAME": FAKE_USER, "USER": FAKE_USER, "LOGNAME": FAKE_USER})
    env.update(extra_env or {})
    return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin, cwd=cwd, env=env, capture_output=True, timeout=timeout)


def record_line(payload: bytes | dict, event: str = "preToolUse", source: str = "cursor-hooks", env: dict[str, str] | None = None,
                cwd: str = "/work/proj") -> dict:
    raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    return json.loads(probe.record(source, event, raw, env or {}, cwd))


def secret_forms(secret: str) -> list[bytes]:
    """The secret as bytes in every spelling the test can produce, for a search of the raw log bytes."""
    forms = {secret, json.dumps(secret)[1:-1], json.dumps(secret, ensure_ascii=True)[1:-1], quote(secret, safe=""), quote_plus(secret),
             base64.b64encode(secret.encode()).decode()}
    out = []
    for form in forms:
        for codec in ("utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"):
            out.append(form.lower().encode(codec))
            out.append(form.encode(codec))
    return out


def assert_one_ascii_json_line(test: unittest.TestCase, data: bytes, what: str) -> dict:
    test.assertTrue(data.isascii(), f"{what}: the log holds a byte above 127")
    lines = data.decode("ascii").split("\n")
    test.assertEqual(lines[-1], "", f"{what}: the line has no final newline")
    test.assertEqual(len(lines), 2, f"{what}: not exactly one line: {len(lines) - 1}")
    entry = json.loads(lines[0])
    test.assertIsInstance(entry, dict, what)
    return entry


class GrokProbeLogTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.log = self.dir / "probe.jsonl"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def call(self, stdin: bytes, *args: str, extra_env: dict[str, str] | None = None, cwd: Path | None = None) -> subprocess.CompletedProcess:
        if not args:
            args = ("--source", "cursor-hooks", "--event", "preToolUse")
        return run_probe(["log", *args, "--log", str(self.log)], stdin, cwd or self.dir, extra_env)

    def lines(self) -> list[dict]:
        return [json.loads(line) for line in self.log.read_bytes().decode("ascii").splitlines()]

    def test_no_value_of_any_kind_reaches_the_log_in_any_spelling(self) -> None:
        self.assertEqual(self.call(json.dumps(secret_payload()).encode()).returncode, 0)
        raw = self.log.read_bytes()
        text = raw.decode("ascii").lower()
        decoded = json.dumps(json.loads(raw.decode("ascii").splitlines()[0]), ensure_ascii=False).lower()
        for what, secret in SECRETS.items():
            with self.subTest(what=what):
                for form in secret_forms(secret):
                    self.assertNotIn(form, raw, f"{what} reached the log bytes")
                    self.assertNotIn(form.lower(), raw.lower(), f"{what} reached the log bytes, other case")
                self.assertNotIn(secret.lower(), text, f"{what} reached the log")
                self.assertNotIn(secret.lower(), decoded, f"{what} reached the decoded log")

    def test_no_value_survives_in_a_file_encoding_of_the_payload(self) -> None:
        text = json.dumps(secret_payload(), ensure_ascii=False)
        count = 0
        for label, data, _readable in input_variants.file_variants(text):
            count += 1
            line = probe.record("cursor-hooks", "preToolUse", data, {}, "/")
            for what, secret in SECRETS.items():
                self.assertNotIn(secret.lower(), line.lower(), f"{label}: {what}")
        self.assertGreater(count, 15)

    def test_the_working_directory_and_the_environment_never_show_a_value(self) -> None:
        secret_dir = self.dir / "zedq-private-name"
        secret_dir.mkdir()
        self.call(b"{}", cwd=secret_dir, extra_env={"GROK_API": "hunter2", "GROK_DSN": "postgres://u:pw@db/x", "CURSOR_PROJECT_DIR": FAKE_HOME})
        text = self.log.read_text(encoding="ascii")
        for gone in ("hunter2", "postgres", "pw@db", "zedq-private-name", "private", "quux"):
            self.assertNotIn(gone, text.lower())
        (entry,) = self.lines()
        self.assertEqual(entry["cwd"]["path"], "abs-win" if os.name == "nt" else "abs-posix")
        self.assertEqual(len(entry["env"]["names"]), len(set(entry["env"]["names"])))
        self.assertTrue({"GROK_API", "GROK_DSN", "CURSOR_PROJECT_DIR"} <= set(entry["env"]["names"]))

    def test_the_log_is_always_one_ascii_json_line(self) -> None:
        # Every file form, every Unicode space as a value and as a key, emoji, U+2028, a lone surrogate, bytes that are not UTF-8.
        text = json.dumps({"k": "caf\u00e9 \U0001f600 \u2028 \\", "n": [1, 2.5, None, True]}, ensure_ascii=False)
        cases: list[tuple[str, bytes]] = [(label, data) for label, data, _ in input_variants.file_variants(text)]
        cases += [(f"U+{ord(space):04X}", json.dumps({"a" + space + "b": "x" + space + "y", space: space}, ensure_ascii=False).encode("utf-8"))
                  for space in input_variants.SPACES]
        cases += [("emoji key and value", json.dumps({"\U0001f600": "\U0001f600"}, ensure_ascii=False).encode("utf-8")),
                  ("lone surrogate escapes", b'{"a": "\\ud800", "\\udc00": 1, "\\ud800\\udc00": "\\udfff"}'),
                  ("U+2028 raw in a string", "{\"a\": \"x\u2028y\"}".encode("utf-8")),
                  ("a non-ASCII event and tool name", json.dumps({"hook_event_name": "caf\u00e9", "tool_name": "\U0001f600x"}, ensure_ascii=False).encode("utf-8")),
                  ("invalid UTF-8", b'{"a": "\xff\xfe\x80"}'), ("bytes 0..255", bytes(range(256)) * 20), ("empty", b""),
                  ("only a BOM", b"\xef\xbb\xbf"), ("utf-16 odd length", b"\xff\xfea\x00b"), ("nul bytes", b"\x00" * 100),
                  ("a scalar", b'"just a string"'), ("deep array", b"[" * 100_000), ("deep object", b'{"a":' * 5000)]
        for label, data in cases:
            with self.subTest(label=label):
                self.log.unlink(missing_ok=True)
                self.assertEqual(self.call(data).returncode, 0)
                assert_one_ascii_json_line(self, self.log.read_bytes(), label)
                line = probe.record("cursor-hooks", "preToolUse", data, {}, "/")
                self.assertTrue(line.isascii() and "\n" not in line and "\r" not in line, label)
                json.loads(line)

    def test_calls_append_lines(self) -> None:
        self.call(b"{}")
        self.call(b"{}")
        self.assertEqual(len(self.lines()), 2)

    def test_forty_concurrent_calls_keep_forty_readable_lines(self) -> None:
        """probe-concurrent-append: hooks of one session overlap; each line is one write that no other call can cut or drop."""
        small = json.dumps({"hook_event_name": "preToolUse", "tool_name": "Bash", "tool_input": {"command": "x"}}).encode()
        big = json.dumps({"hook_event_name": "preToolUse", "tool_name": "Bash",
                          "tool_input": {f"k{i}": {"a": "x/y", "b": [1, 2, 3, {"c": "d"}]} for i in range(90)}}).encode()
        for label, payload in (("small payload", small), ("big payload", big), ("small payload again", small)):
            with self.subTest(label=label):
                self.log.unlink(missing_ok=True)
                children = [subprocess.Popen([sys.executable, str(SCRIPT), "log", "--source", f"s{i}", "--event", "e", "--log", str(self.log)],
                                             stdin=subprocess.PIPE, cwd=self.dir) for i in range(40)]
                for child in children:
                    try:
                        child.stdin.write(payload)
                        child.stdin.close()
                    except OSError:  # the probe stopped reading and exited first (its input cap): the pipe is gone, the line is still checked below
                        pass
                self.assertEqual([child.wait(timeout=60) for child in children], [0] * 40)
                data = self.log.read_bytes()
                self.assertTrue(data.endswith(b"\n"))
                sources = set()
                for line in data.decode("ascii").split("\n")[:-1]:
                    sources.add(json.loads(line)["source"])  # a cut or merged line is not JSON
                self.assertEqual(sources, {f"s{i}" for i in range(40)})


class GrokProbeShapeTest(unittest.TestCase):
    def shape(self, payload: object) -> object:
        return record_line(json.dumps(payload).encode())["shape"]

    def test_a_string_is_its_length_whether_it_is_a_path_and_its_separator(self) -> None:
        cases = {
            "C:\\Users\\x\\a.py": ("abs-win", "\\"), "c:/Users/x/a.py": ("abs-win", "/"), "/usr/bin/x": ("abs-posix", "/"),
            "\\\\srv\\share\\f": ("unc", "\\"), "//srv/share/f": ("unc", "/"), "src/a.py": ("rel", "/"), "src\\a.py": ("rel", "\\"),
            "./x": ("rel", "/"), "hello": (None, None), "": (None, None), "C:": (None, None), "line one\nsrc/a.py": (None, None),
            "\u00e9:/x": ("rel", "/"),  # a non-ASCII letter is not a drive letter
        }
        for text, (path, sep) in cases.items():
            with self.subTest(text=text):
                self.assertEqual(self.shape({"v": text}), {"v": {"str": len(text), "path": path, "sep": sep}})

    def test_scalars_keep_only_their_type(self) -> None:
        self.assertEqual(self.shape({"a": 123456789012, "b": 1.5, "c": True, "d": False, "e": None}),
                         {"a": "int", "b": "float", "c": True, "d": False, "e": None})
        self.assertEqual(self.shape(7), "int")

    def test_a_key_is_kept_only_when_it_is_an_identifier(self) -> None:
        body = {"tool_input": 1, "C:\\Users\\Someone\\x": 2, EMAIL: 3, "": 4, "a-b": 5, "x" * 65: 6, "ok_1": 7, "1st": 8, "x" * 64: 9}
        shown = self.shape(body)
        self.assertEqual(list(shown), ["tool_input", "<key 1>", "<key 2>", "<key 3>", "<key 4>", "<key 5>", "ok_1", "<key 7>", "x" * 64])
        text = json.dumps(shown)
        for gone in ("Someone", "example", EMAIL, "a-b"):
            self.assertNotIn(gone, text)

    def test_an_array_is_its_length_and_the_shape_of_its_first_three_items(self) -> None:
        self.assertEqual(self.shape({"a": [1, "x", None, 2.5, 5]}),
                         {"a": {"array": 5, "first": ["int", {"str": 1, "path": None, "sep": None}, None]}})
        self.assertEqual(self.shape({"a": []}), {"a": {"array": 0, "first": []}})

    def test_depth_and_node_count_are_capped_and_flagged(self) -> None:
        deep: object = "end"
        for _ in range(30):
            deep = {"k": deep}
        entry = record_line({"deep": deep})
        self.assertTrue(entry["truncated"])
        self.assertIn("<cut>", json.dumps(entry["shape"]))
        wide = record_line({f"k{i}": i for i in range(5000)})
        self.assertTrue(wide["truncated"])
        self.assertLessEqual(len(wide["shape"]), 100)
        many = record_line([[0] * 3 for _ in range(100_000)])
        self.assertTrue(many["truncated"])
        self.assertLess(len(json.dumps(many)), 200_000)
        self.assertFalse(record_line({"a": [1, 2, 3], "b": {"c": 1}})["truncated"])

    def test_event_and_tool_names_are_logged_only_when_they_are_names(self) -> None:
        entry = record_line({"hook_event_name": "PreToolUse", "tool_name": "mcp__srv.tool:run-1"})
        self.assertEqual((entry["payload_event"], entry["payload_tool"], entry["key_style"]), ("PreToolUse", "mcp__srv.tool:run-1", "hook_event_name"))
        entry = record_line({"hookEventName": "preToolUse", "toolName": "Write", "toolInput": {}})
        self.assertEqual((entry["payload_event"], entry["payload_tool"], entry["key_style"]), ("preToolUse", "Write", "hookEventName"))
        self.assertEqual(entry["top_keys"], ["hookEventName", "toolName", "toolInput"])
        for value in ("has space", EMAIL, "C:\\Users\\x", "1abc", "x" * 65, "", "caf\u00e9", "\u0130stop"):
            with self.subTest(value=value):
                entry = record_line({"hook_event_name": value, "tool_name": value})
                self.assertEqual(entry["payload_event"], f"<name len={len(value)}>")
                self.assertEqual(entry["payload_tool"], f"<name len={len(value)}>")
                self.assertNotIn(value or "\0", json.dumps(entry["shape"]) + entry["payload_event"] if value else "")
        self.assertIsNone(record_line({"tool_name": 5})["payload_tool"])
        self.assertIsNone(record_line({"a": 1})["payload_event"])

    def test_when_both_event_keys_exist_both_values_are_logged(self) -> None:
        """probe-tui-event-folding: the TUI sends `hookEventName` and `hook_event_name` with different values for some events."""
        entry = record_line({"hookEventName": "session_end", "hook_event_name": "SessionEnd"})
        self.assertEqual((entry["key_style"], entry["payload_event"], entry["payload_event_camel"]), ("both", "SessionEnd", "session_end"))
        entry = record_line({"hookEventName": EMAIL, "hook_event_name": "Stop"})  # each value only when it is a name
        self.assertEqual((entry["payload_event"], entry["payload_event_camel"]), ("Stop", f"<name len={len(EMAIL)}>"))
        self.assertNotIn(EMAIL, json.dumps(entry))
        for payload, style in (({"hookEventName": "stop"}, "hookEventName"), ({"hook_event_name": "Stop"}, "hook_event_name"), ({"a": 1}, "none")):
            with self.subTest(style=style):
                entry = record_line(payload)
                self.assertEqual(entry["key_style"], style)
                self.assertNotIn("payload_event_camel", entry)

    def test_a_valid_json_number_of_any_size_is_json(self) -> None:
        """probe-valid-json-not-json: Python refuses to read an integer of more than 4300 digits unless told only its type is wanted."""
        body = b'{"hook_event_name": "Stop", "n": ' + b"9" * 5000 + b', "f": 1e999, "g": -0.5, "i": 7}'
        entry = record_line(body)
        self.assertEqual(entry["shape"]["n"], "int")
        self.assertEqual((entry["shape"]["f"], entry["shape"]["g"], entry["shape"]["i"]), ("float", "float", "int"))
        self.assertNotIn("not_json", json.dumps(entry))

    def test_the_stop_flag_and_the_message_key_are_visible_without_their_text(self) -> None:
        entry = record_line({"hookEventName": "Stop", "stopHookActive": False, "lastAssistantMessage": "done " + EMAIL})
        self.assertIs(entry["shape"]["stopHookActive"], False)
        self.assertEqual(entry["shape"]["lastAssistantMessage"]["str"], len("done " + EMAIL))
        self.assertNotIn("done", json.dumps(entry))

    def test_source_and_event_arguments_are_logged_only_when_they_are_names(self) -> None:
        entry = record_line(b"{}", event=EMAIL, source="a b")
        self.assertEqual((entry["source"], entry["event"]), ("<name len=3>", f"<name len={len(EMAIL)}>"))
        entry = record_line(b"{}", event="PostToolUse", source="claude-settings")
        self.assertEqual((entry["source"], entry["event"]), ("claude-settings", "PostToolUse"))

    def test_environment_names_only_for_the_three_prefixes_and_shell_presence(self) -> None:
        env = {"GROK_SESSION_ID": "x", "CURSOR_PROJECT_DIR": "y", "CLAUDE_PROJECT_DIR": "z", "GROK_" + "a-b": "q", "OTHER": "1",
               "ComSpec": "c:\\cmd.exe"}
        entry = record_line(b"{}", env=env)
        self.assertEqual(entry["env"]["names"], ["CLAUDE_PROJECT_DIR", "CURSOR_PROJECT_DIR", "GROK_SESSION_ID", "<name len=8>"])
        self.assertEqual(entry["shell_env"], {"SHELL": False, "ComSpec": True, "PSModulePath": False})
        self.assertNotIn("c:\\\\cmd", json.dumps(entry))
        many = record_line(b"{}", env={f"GROK_N{i}": "v" for i in range(500)})
        self.assertEqual((len(many["env"]["names"]), many["env"]["truncated"]), (200, True))


class GrokProbeStdinTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.log = self.dir / "probe.jsonl"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def call(self, stdin: bytes) -> dict:
        self.assertEqual(run_probe(["log", "--log", str(self.log)], stdin, self.dir).returncode, 0)
        return assert_one_ascii_json_line(self, self.log.read_bytes(), "stdin")

    def test_the_encoding_is_named_by_the_byte_order_mark_only(self) -> None:
        text = '{"hook_event_name": "Stop", "k": "caf\u00e9"}'
        marks = {"utf-8": text.encode("utf-8"), "utf-8-sig": b"\xef\xbb\xbf" + text.encode("utf-8"),
                 "utf-16-le": b"\xff\xfe" + text.encode("utf-16-le"), "utf-16-be": b"\xfe\xff" + text.encode("utf-16-be"),
                 "utf-32-le": b"\xff\xfe\x00\x00" + text.encode("utf-32-le"), "utf-32-be": b"\x00\x00\xfe\xff" + text.encode("utf-32-be")}
        for encoding, data in marks.items():
            with self.subTest(encoding=encoding):
                self.log.unlink(missing_ok=True)
                entry = self.call(data)
                self.assertEqual((entry["encoding"], entry["payload_event"], entry["stdin_bytes"]), (encoding, "Stop", len(data)))
        self.log.unlink()
        entry = self.call(text.replace("\u00e9", "e").encode("utf-16-le"))  # no mark: read as UTF-8, which is not JSON
        self.assertEqual((entry["encoding"], "not_json" in entry["shape"]), ("utf-8", True))

    def test_bytes_no_encoding_reads_log_only_their_count(self) -> None:
        for data in (b'{"a": "\xff\xfe\x80"}', b"\xff\xfeodd", b"\x80"):
            with self.subTest(data=data):
                self.log.unlink(missing_ok=True)
                entry = self.call(data)
                self.assertEqual((entry["encoding"], entry["stdin_bytes"]), ("undecodable", len(data)))
                self.assertNotIn("shape", entry)

    def test_a_body_that_is_not_json_logs_only_its_length(self) -> None:
        entry = self.call(("hello " + EMAIL).encode())
        self.assertEqual(entry["shape"], {"not_json": len("hello " + EMAIL)})
        self.assertNotIn("hello", self.log.read_text(encoding="ascii"))

    def test_the_true_byte_count_is_logged_beyond_the_cap(self) -> None:
        big = b" " * 3_000_000 + b"{}"
        entry = self.call(big)
        self.assertEqual((entry["stdin_bytes"], entry["stdin_capped"], entry["stdin_complete"]), (len(big), True, True))
        self.log.unlink()
        self.assertFalse(self.call(b"{}")["stdin_capped"])

    def test_three_megabytes_of_json_take_well_under_the_hook_timeout(self) -> None:
        # The TUI kills a PreToolUse hook after 5 s (features/hooks, "Configuration"); the probe's target is 2 s plus start-up.
        bodies = {"wide object": json.dumps({f"k{i}": i for i in range(200_000)}).encode()[:3_000_000],
                  "long string": json.dumps({"hook_event_name": "x", "v": "A" * 3_000_000}).encode(),
                  "nested arrays": b"[[" * 1_000_000}
        for what, body in bodies.items():
            with self.subTest(what=what):
                started = time.perf_counter()
                self.assertEqual(run_probe(["log", "--log", str(self.log)], body, self.dir, timeout=30).returncode, 0)
                took = time.perf_counter() - started
                self.assertLess(took, 2.0, f"{what}: {took:.2f} s for {len(body)} bytes")

    def test_an_open_stdin_is_logged_as_incomplete_and_the_hook_exits_0(self) -> None:
        env = dict(os.environ)
        child = subprocess.Popen([sys.executable, str(SCRIPT), "log", "--source", "grok-hooks", "--event", "Stop", "--log", str(self.log)],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.dir, env=env)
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
        self.assertLess(took, 2.5, "the TUI kills a SessionEnd hook after 1.5 s: the line must be written before that")
        self.assertLessEqual(probe.STDIN_SECONDS, 1.2)
        (entry,) = [json.loads(line) for line in self.log.read_text(encoding="ascii").splitlines()]
        self.assertIs(entry["stdin_complete"], False)
        self.assertEqual(entry["stdin_bytes"], len(b'{"hookEventName": "Stop"'))
        self.assertEqual(entry["source"], "grok-hooks")


WRAPPER = (
    "import runpy, sys\n"
    "sys.stdout = None\n"
    "sys.stderr = None\n"
    "sys.argv = [sys.argv[1]] + sys.argv[2:]\n"
    "runpy.run_path(sys.argv[0], run_name='__main__')\n"
)


class GrokProbeNeverBlocksTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_it_exits_0_with_closed_streams_an_unwritable_log_and_odd_arguments(self) -> None:
        log = self.dir / "l.jsonl"
        done = subprocess.run([sys.executable, "-c", WRAPPER, str(SCRIPT), "log", "--log", str(log)], input=b'{"a": 1}', cwd=self.dir,
                              capture_output=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(log.read_text(encoding="ascii"))["shape"], {"a": "int"})
        for label, args in {"a directory as the log": ["log", "--log", str(self.dir)],
                            "a missing folder": ["log", "--log", str(self.dir / "no" / "such" / "l.jsonl")],
                            "no arguments": ["log"], "a lone option": ["log", "--log"], "unknown options": ["log", "--x", "-y", "z"]}.items():
            with self.subTest(label=label):
                self.assertEqual(run_probe(args, b"{}", self.dir).returncode, 0)
                self.assertEqual(run_probe(args, bytes(range(256)) * 50, self.dir).returncode, 0)

    def test_log_ignores_unknown_arguments_and_still_honours_the_known_ones(self) -> None:
        log = self.dir / "l.jsonl"
        done = run_probe(["log", "--bogus", "--source", "claude-settings", "-x", "--log", str(log), "--event", "Stop", "--trailing"], b"{}", self.dir)
        self.assertEqual(done.returncode, 0)
        (entry,) = [json.loads(line) for line in log.read_text(encoding="ascii").splitlines()]
        self.assertEqual((entry["source"], entry["event"]), ("claude-settings", "Stop"))


class GrokProbeGrowthTest(unittest.TestCase):
    """The cost of one record grows no faster than its input, for the shapes that could make a shaper slow."""

    def test_record_is_not_quadratic_on_deep_wide_and_long_input(self) -> None:
        makers = {
            "long string": lambda n: json.dumps({"v": "A" * n}).encode(),
            "wide object": lambda n: ("{" + ",".join(f'"k{i}":{i}' for i in range(n // 8)) + "}").encode(),
            "wide array": lambda n: ("[" + ",".join(["0"] * (n // 2)) + "]").encode(),
            "deep nesting": lambda n: b"[" * n + b"]" * n,
            "many keys that are paths": lambda n: ("{" + ",".join(f'"C:\\\\Users\\\\u{i}\\\\f":"x"' for i in range(n // 24)) + "}").encode(),
            "not json": lambda n: b"A@" * (n // 2),
        }
        for what, make in makers.items():
            with self.subTest(what=what):
                growth.assert_not_quadratic(lambda n, make=make: (lambda data=make(n): probe.record("s", "e", data, {}, "/")), 2000, what=what,
                                            calibrate=True, floor=0.02, max_n=200_000)


class GrokProbeSetupTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def setup_in(self, project: Path, *extra: str) -> subprocess.CompletedProcess:
        return run_probe(["setup", str(project), *extra], b"", self.tmp)

    def test_setup_writes_a_hook_config_for_each_surface(self) -> None:
        project = self.tmp / "throwaway"
        result = self.setup_in(project)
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

    def test_it_refuses_to_write_through_a_hard_link_even_with_force(self) -> None:
        project = self.tmp / "p"
        self.assertEqual(self.setup_in(project).returncode, 0)
        target = project / ".cursor" / "hooks.json"
        other = self.tmp / "other-name.json"
        other.write_text("precious\n", encoding="utf-8")
        target.unlink()
        os.link(other, target)  # a second name for a file the owner keeps elsewhere
        self.assertGreater(target.lstat().st_nlink, 1)
        done = self.setup_in(project, "--force")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("hard link", done.stderr.decode())
        self.assertEqual(other.read_text(encoding="utf-8"), "precious\n")
        self.assertEqual(target.read_text(encoding="utf-8"), "precious\n")
        self.assertFalse((project / ".grok/hooks/kit-probe.json").exists() and "precious" in (project / ".grok/hooks/kit-probe.json").read_text(encoding="utf-8"))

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


def make_link(link: Path, target: Path) -> None:
    """A symlink, or a junction on Windows where a symlink needs a privilege."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        if done.returncode != 0:
            raise AssertionError(f"cannot make a link for the test: {done.stderr!r}")


if __name__ == "__main__":
    unittest.main()
