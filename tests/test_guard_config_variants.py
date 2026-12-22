"""The config loader of guard.py (the hook template) reads every sibling form of the config like the canonical one, or
reports it as an invalid config (exit 2); it never runs with defaults or with a partial config. Driven as a real process,
the way tests/test_guard_hook.py does. Forms come from tests/input_variants.py (file_variants) and, for the values the hook
compares as text, from the helpers below. GUARD_PATH swaps the hook, to show a test failing against an older copy."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import git_env  # noqa: E402
import input_variants  # noqa: E402

os.environ.pop("CLAUDE_PROJECT_DIR", None)
git_env.scrub_process_environment()
GUARD = Path(os.environ.get("GUARD_PATH") or Path(__file__).resolve().parents[1] / "plugins/kit/skills/guardrails-bootstrap/templates/hooks/guard.py")
FAIL = f'"{sys.executable}" -c "import sys; sys.exit(1)"'
CANONICAL = {
    "protected": ["données/**", ".env"],
    "lint": {"*.bad": FAIL},
    "review_gate": {"base": "no-such-base"},
    "usage_log": True,
}
REFUSED = 2


class GuardConfigVariantsTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.project = Path(self._tmp.name)
        git_env.run_git("init", "-q", cwd=self.project, check=True, capture_output=True)
        git_env.run_git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x", cwd=self.project,
                        check=True, capture_output=True)  # the review gate needs a HEAD
        (self.project / ".claude").mkdir()
        self.config = self.project / ".claude" / "guardrails.json"
        self.log = self.project / ".git" / "kit-usage.jsonl"

    def hook(self, mode: str, file_path: str | None = None, extra: dict | None = None) -> subprocess.CompletedProcess:
        event: dict = {"cwd": str(self.project), "tool_name": "Edit", **(extra or {})}
        if file_path:
            event["tool_input"] = {"file_path": str(self.project / file_path)}
        return subprocess.run([sys.executable, str(GUARD), mode], input=json.dumps(event).encode(), cwd=self.project,
                              capture_output=True)

    def behaviour(self) -> tuple:
        """What the hook does with the config now: exit codes of every mode, the protected-path verdicts, the lint verdict,
        the review gate verdict and whether the usage log got a line. Equal tuples mean equal behaviour."""
        if self.log.exists():
            self.log.unlink()
        out = [self.hook("pre", "données/x.csv").returncode, self.hook("pre", ".env").returncode,
               self.hook("pre", "free.txt").returncode, self.hook("post", "a.bad").returncode,
               self.hook("post", "a.ok").returncode, self.hook("stop", extra={"last_assistant_message": "x"}).returncode]
        self.hook("usage", extra={"tool_name": "Skill", "tool_input": {"skill": "kit:tdd"}, "session_id": "s"})
        out.append(self.log.exists())
        return tuple(out)

    def test_canonical_config_does_what_it_says(self) -> None:
        self.config.write_text(json.dumps(CANONICAL, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        self.assertEqual((2, 2, 0, 2, 0, 2, True), self.behaviour())

    def test_file_forms_read_like_the_canonical_config_or_are_reported(self) -> None:
        text = json.dumps(CANONICAL, ensure_ascii=False, indent=1) + "\n"
        self.config.write_bytes(text.encode("utf-8"))
        canonical = self.behaviour()
        checked = 0
        for label, data, readable in input_variants.file_variants(text):
            with self.subTest(label):
                self.config.write_bytes(data)
                got = self.behaviour()
                checked += 1
                if readable:
                    self.assertEqual(canonical, got)
                else:
                    # same behaviour (a form JSON itself reads alike, such as a bare CR) or reported in pre, post and stop
                    refused = got[2:6] == (REFUSED,) * 4  # a free path, post with and without a lint failure, stop
                    self.assertTrue(got == canonical or refused, f"neither the canonical behaviour {canonical} nor refused: {got}")
        self.assertGreater(checked, 20)


    # H2: values the hook compares as text. A pattern that can never match the path it was written for is a protected path that
    # silently stops being protected, so each such spelling must be reported (exit 2 naming the config) like a bad type.
    def write(self, raw: str | dict) -> None:
        self.config.write_text(raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False), encoding="utf-8")

    def assert_guards(self, label: str, config: str | dict, target: str, mode: str = "pre") -> None:
        """Either the target is blocked (it is covered, as in the canonical form) or the config is reported: never exit 0."""
        self.write(config)
        done = self.hook(mode, target)
        self.assertEqual(REFUSED, done.returncode, f"{label}: the target {target!r} went through: {config!r}")
        self.assertNotIn(b"Traceback", done.stderr)

    def test_pattern_spellings_that_never_match_are_not_silent(self) -> None:
        spaces = input_variants.SPACES
        forms = [(f"U+{ord(sp):04X} {where}", pattern)
                 for sp in spaces for where, pattern in (("after", "data/**" + sp), ("before", sp + "data/**"))]
        forms += [("empty", ""), ("leading ./", "./data/**"), ("trailing slash", "data/"), ("backslash", "data\\**"),
                  ("NUL", "da\x00ta/**"), ("NFD of a composed letter", __import__("unicodedata").normalize("NFD", "données/**"))]
        for label, pattern in forms:
            target = "données/x" if "NFD" in label else "data/x"
            with self.subTest(label):
                self.assert_guards(label, {"protected": [pattern]}, target)

    def test_a_backslash_is_reported_not_read_by_platform(self) -> None:
        self.write({"protected": ["data\\**"]})
        done = self.hook("pre", "free.txt")
        self.assertEqual(REFUSED, done.returncode)
        self.assertIn(b"cannot use", done.stderr)

    def test_nfd_pattern_protects_the_composed_path_like_the_canonical_one(self) -> None:
        import unicodedata
        for form in ("NFC", "NFD"):
            self.write({"protected": [unicodedata.normalize(form, "données/**")]})
            for target in ("NFC", "NFD"):
                done = self.hook("pre", unicodedata.normalize(target, "données/x"))
                self.assertEqual(REFUSED, done.returncode, (form, target, done.stderr))
                self.assertIn(b"Blocked", done.stderr)

    def test_lint_key_spellings_that_never_match_are_not_silent(self) -> None:
        for label, key in (("trailing space", "*.bad "), ("leading nbsp", "\u00a0*.bad"), ("empty", ""), ("NUL", "*.b\x00ad")):
            with self.subTest(label):
                self.assert_guards(label, {"lint": {key: FAIL}}, "a.bad", "post")

    def test_a_repeated_key_is_reported_not_last_wins(self) -> None:
        for label, raw, mode in (("protected", '{"protected": ["data/**"], "protected": []}', "pre"),
                                 ("lint", '{"lint": {"*.bad": "x", "*.bad": "y"}}', "post"),
                                 ("nested", '{"review_gate": {"base": "a", "base": "b"}}', "pre"),
                                 ("usage_log", '{"usage_log": true, "usage_log": false}', "pre")):
            with self.subTest(label):
                self.write(raw)
                done = self.hook(mode, "a.bad" if mode == "post" else "free.txt")
                self.assertEqual(REFUSED, done.returncode, raw)
                self.assertIn(b"cannot use", done.stderr)

    def test_review_gate_base_with_spaces_is_reported(self) -> None:
        for base in (" main", "main ", "main\u00a0"):
            with self.subTest(base=base):
                self.write({"review_gate": {"base": base}})
                done = self.hook("stop", extra={"last_assistant_message": "x"})
                self.assertEqual(REFUSED, done.returncode, base)


if __name__ == "__main__":
    unittest.main()
