"""Records exactly what the Stop prose gate (guard.py `prose_gate`) sends to its lint tools, for the guard at HEAD and the
guard at the merge-base with main, and fails on any difference that is not declared in INTENDED.

Why: the differential test (test_prose_gate_differential.py) judges the gate by its verdicts, which needs uvx and about a
minute, and lets a text-handling change through when both verdicts happen to stay the same. Four review rounds found the
gate's text drifting from what the raw tools see. Here every change of a refactor shows up on the exact tool inputs.

Per reply (every tests/fixtures/prose_gate_corpus/*.md, and the names variants of the differential test: the English
slop cases with Vietnamese names added in a sentence, an item and a paragraph), run once with LF and once with CRLF
line endings, with `run_prose_tool` replaced by a recorder that fails every run (so all runs happen), the record is the
exit code, and per run: tool, args (this machine's python, scan.py and uvx paths replaced by tokens), the rules
passed (None, or slop-guard's lexical rules with their full configuration, penalties included), the exact text (CRLF turned into LF, `had_cr` says whether it was there)
and the label the block message gives it. The order of the runs is part of the record. There is no committed golden
file: the other side is the guard at the merge-base (`git show <base>:<path>`; `HEAD~1` when the merge-base is HEAD,
as on a push to main after a fast-forward; the test fails, never skips, when git or the base is not available).

The boundary: this records the arguments of `run_prose_tool`, not what it does with them inside (the -c flag, the
rule file's line endings, the process handling); tests/test_guard_hook.py covers those.

INTENDED lists differences a change means to make, so they do not fail the test while the change is in review: entries
of (reply or "*", field, reason, base guard blob). The blob is the git blob sha of guard.py in the comparison base the
entry was written against:

    git rev-parse $(git merge-base HEAD main):plugins/kit/skills/guardrails-bootstrap/templates/hooks/guard.py

An entry applies only while the current base's guard.py has that blob; once the change is on main the base moves on
(a later commit, or HEAD~1 after a fast-forward), the entry is printed as expired and ignored, and never fails. An
applying entry no difference uses fails the test. Delete expired entries when convenient. It is empty today. Needs no
uvx and no network (the tools are replaced). About 1 s."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_prose_gate_differential as differential  # noqa: E402  (helpers only; its test classes do not run from here)

ROOT = differential.ROOT
GUARD_PATH = "plugins/kit/skills/guardrails-bootstrap/templates/hooks/guard.py"
SCAN = differential.SCAN
CORPUS = differential.CORPUS
MIN_WORDS = differential.MIN_WORDS
ORIGINAL_WHICH = shutil.which
UVX = "UVX-STUB"
TOKENS = {sys.executable: "<python>", str(SCAN): "<scan.py>", UVX: "<uvx>"}

# (reply name or "*", field, reason, base guard blob). Fields: code, order, run count, tool, args, rules, text, had_cr, label.
INTENDED: list[tuple[str, str, str, str]] = []


def git(*args: str) -> str:
    done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True)
    if done.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {done.stderr.decode('utf-8', 'replace').strip()}")
    return done.stdout.decode("utf-8", "replace").strip()


def resolve_base() -> tuple[str, str]:
    """(base commit, how it was chosen). Raises RuntimeError with the reason when git or the commit is not there."""
    head = git("rev-parse", "HEAD")
    errors = []
    for main in ("main", "origin/main"):
        try:
            base = git("merge-base", "HEAD", main)
        except RuntimeError as error:
            errors.append(str(error))
            continue
        if base != head:
            return base, f"merge-base of HEAD and {main}"
        try:
            return git("rev-parse", "HEAD~1"), f"HEAD~1, because the merge-base with {main} is HEAD itself"
        except RuntimeError as error:
            raise RuntimeError(f"base is HEAD and HEAD has no parent: {error}") from error
    raise RuntimeError("no merge-base with main or origin/main (a shallow checkout needs fetch-depth: 0): " + "; ".join(errors))


def load_guard(source: bytes | None, name: str):
    """A guard module, from guard.py at HEAD (source None) or from the given bytes in a temp file."""
    with tempfile.TemporaryDirectory() as folder:
        path = ROOT / GUARD_PATH
        if source is not None:
            path = Path(folder) / "guard.py"
            path.write_bytes(source)
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def tokenised(args: list[str]) -> list[str]:
    return [TOKENS.get(arg, arg) for arg in args]


def record(module, text: str) -> dict:
    """What `module.prose_gate` does with a Stop event carrying `text`: exit code and each tool run in order."""
    calls: list[dict] = []

    def fake(args, run_text, deadline, timeout, ctx, rules=None):
        calls.append({"tool": Path(args[0]).name if args[0] != UVX else "uvx", "args": tokenised(args[1:]),
                      "rules": None if rules is None else [[name, config] for name, config in rules],
                      "text": run_text.replace("\r\n", "\n"), "had_cr": "\r" in run_text, "timeout": timeout})
        return 1, f"OUT{len(calls)}"

    ctx = module.Context(ROOT, None)
    ctx.config = {"prose_lint": {"scan": str(SCAN)}}
    errors = io.StringIO()
    with mock.patch.object(module, "run_prose_tool", fake), \
            mock.patch.object(module, "shutil", types.SimpleNamespace(which=lambda name: UVX)), \
            contextlib.redirect_stderr(errors):
        code = module.prose_gate(ctx, {"last_assistant_message": text})
    labels = re.findall(r"^\[(.*)\]$", errors.getvalue(), re.MULTILINE)
    runs = [{**call, "tool": "scan.py" if call["tool"] == Path(sys.executable).name else call["tool"],
             "label": labels[i] if i < len(labels) else None} for i, call in enumerate(calls)]
    return {"code": code, "runs": runs}


def diff_fields(old: dict, new: dict) -> set[str]:
    """The fields in which two records differ."""
    fields = set()
    if old["code"] != new["code"]:
        fields.add("code")
    if old["runs"] != new["runs"]:
        key = lambda run: json.dumps(run, sort_keys=True)
        if sorted(map(key, old["runs"])) == sorted(map(key, new["runs"])):
            fields.add("order")
        elif len(old["runs"]) != len(new["runs"]):
            fields.add("run count")
        else:
            for a, b in zip(old["runs"], new["runs"]):
                fields |= {field for field in a if a[field] != b[field]}
    return fields


def split_intended(entries, base_blob: str) -> tuple[list, list]:
    """(entries written against this base guard blob, entries written against another one: expired)."""
    return [e for e in entries if e[3] == base_blob], [e for e in entries if e[3] != base_blob]


def allowed(key: str, field: str, entries) -> bool:
    return any(reply in (key, "*") and entry_field == field for reply, entry_field, *_ in entries)


def judge(diffs: dict[str, set[str]], entries) -> tuple[list[str], list[tuple]]:
    """(differences nobody declared, declared entries no difference uses). `entries` are the applying ones."""
    unexpected = [f"{key}: {field}" for key, fields in sorted(diffs.items()) for field in sorted(fields) if not allowed(key, field, entries)]
    unused = [entry for entry in entries
              if not any(entry[0] in (key, "*") and entry[1] in fields for key, fields in diffs.items())]
    return unexpected, unused


def replies() -> dict[str, str]:
    texts = {path.name: path.read_text(encoding="utf-8") for path in sorted(CORPUS.glob("*.md"))}
    for name in differential.VietnameseNamesInEnglishSlopTest.cases:
        for where in ("sentence", "item", "paragraph"):
            woven = differential.weave_until_vietnamese(texts[name], where)
            if woven is not None:
                texts[f"{name}/{where}"] = woven
    return texts


def line_endings(texts: dict[str, str]):
    for key, text in texts.items():
        yield key, "lf", text
        yield key, "crlf", text.replace("\n", "\r\n")


class ProseGateToolInputsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        try:
            cls.base, how = resolve_base()
            cls.base_blob = git("rev-parse", f"{cls.base}:{GUARD_PATH}")
            old_source = subprocess.run(["git", "-C", str(ROOT), "show", f"{cls.base}:{GUARD_PATH}"], capture_output=True)
            if old_source.returncode != 0:
                raise RuntimeError(f"git show {cls.base}:{GUARD_PATH} failed: {old_source.stderr.decode('utf-8', 'replace').strip()}")
        except RuntimeError as error:
            raise AssertionError(f"cannot get the guard to compare with: {error}") from error
        print(f"\nprose gate tool inputs: HEAD against {cls.base[:7]} ({how})", file=sys.stderr)
        cls.old = load_guard(old_source.stdout, "guard_base")
        cls.new = load_guard(None, "guard_head")
        cls.texts = replies()
        cls.records = [(key, mode, record(cls.old, text), record(cls.new, text)) for key, mode, text in line_endings(cls.texts)]

    def test_the_guard_at_head_is_compared_with_an_earlier_one(self) -> None:
        self.assertNotEqual(self.base, git("rev-parse", "HEAD"))
        self.assertGreaterEqual(len(self.texts), len(list(CORPUS.glob("*.md"))) + 60)  # corpus plus the names variants

    def test_recording_leaves_shutil_which_alone(self) -> None:
        record(self.new, "word " * 60)
        self.assertIs(shutil.which, ORIGINAL_WHICH)
        self.assertIs(self.new.shutil, shutil)
        self.assertIs(self.old.shutil, shutil)

    def test_every_reply_with_vietnamese_records_a_scan_run(self) -> None:
        wanted = []
        for key, text in self.texts.items():
            stripped = differential.reference_strip(text)
            if len(re.findall(r"\w+", stripped)) >= MIN_WORDS and differential.has_vietnamese(stripped):
                wanted.append(key)
        self.assertGreaterEqual(len(wanted), 10, "the corpus has too few Vietnamese replies for the comparison to mean anything")
        for module in (self.old, self.new):
            for key in wanted:
                runs = record(module, self.texts[key])["runs"]
                self.assertTrue(any(run["tool"] == "scan.py" for run in runs), f"{key}: no scan.py run recorded: {runs}")

    def test_the_record_holds_what_the_tools_get(self) -> None:
        run = record(self.new, "Một câu tiếng Việt khá dài để vượt ngưỡng. " * 12)["runs"][0]
        self.assertEqual(("scan.py", ["-I", "<scan.py>", "--max", "30"], None, False), (run["tool"], run["args"], run["rules"], run["had_cr"]))
        english = record(self.new, "A plain English sentence that is long enough. " * 12)["runs"]
        self.assertEqual(["uvx"], [run["tool"] for run in english])
        self.assertEqual(["--from", "slop-guard==0.5.0", "sg", "-v", "-t", "80"], english[0]["args"])
        self.assertEqual("slop-guard on the whole reply", english[0]["label"])
        crlf = record(self.new, "A plain English sentence that is long enough.\r\n" * 12)["runs"][0]
        self.assertFalse(crlf["had_cr"])  # the gate hands its tools LF text whatever the reply had
        self.assertEqual("A plain English sentence that is long enough.\n" * 12, crlf["text"].rstrip("\n") + "\n")

    def test_no_difference_outside_the_intended_list(self) -> None:
        diffs = {}
        for key, mode, old, new in self.records:
            fields = diff_fields(old, new)
            if fields:
                diffs.setdefault(key, set()).update(fields)
        applying, expired = split_intended(INTENDED, self.base_blob)
        for reply, field, reason, blob in expired:
            print(f"INTENDED entry ({reply}, {field}) is for guard blob {blob[:7]}, the base has {self.base_blob[:7]}: "
                  "expired, delete when convenient", file=sys.stderr)
        unexpected, unused = judge(diffs, applying)
        self.assertEqual([], unexpected, f"the gate sends different input to its tools than the guard at {self.base[:7]} "
                         "(add an INTENDED entry with a reason if the change means it)")
        self.assertEqual([], unused, "INTENDED entries for this base that no difference uses: delete them")

    def test_every_difference_is_found_and_every_stale_entry_fails(self) -> None:
        run = {"tool": "uvx", "args": ["a"], "rules": None, "text": "t", "had_cr": False, "label": "l", "timeout": 90}
        base = {"code": 2, "runs": [run, {**run, "tool": "scan.py"}]}
        self.assertEqual(set(), diff_fields(base, base))
        self.assertEqual({"order"}, diff_fields(base, {"code": 2, "runs": base["runs"][::-1]}))
        self.assertEqual({"run count"}, diff_fields(base, {"code": 2, "runs": base["runs"][:1]}))
        self.assertEqual({"text"}, diff_fields(base, {"code": 2, "runs": [{**run, "text": "t\n\n"}, base["runs"][1]]}))
        self.assertEqual({"rules", "code"}, diff_fields(base, {"code": 0, "runs": [{**run, "rules": ["x"]}, base["runs"][1]]}))
        intended = [("a.md", "text", "reason", "B1"), ("*", "order", "reason", "B1"), ("gone.md", "args", "stale", "B1")]
        unexpected, unused = judge({"a.md": {"text", "args"}, "b.md": {"order"}}, intended)
        self.assertEqual(["a.md: args"], unexpected)
        self.assertEqual([("gone.md", "args", "stale", "B1")], unused)

    def test_an_entry_for_another_base_blob_expires_instead_of_failing(self) -> None:
        entries = [("a.md", "text", "r", "B1"), ("b.md", "args", "r", "B2")]
        self.assertEqual(([entries[0]], [entries[1]]), split_intended(entries, "B1"))
        self.assertEqual(([], entries), split_intended(entries, "B3"))
        applying, _ = split_intended(entries, "B3")
        self.assertEqual(([], []), judge({}, applying))  # nothing applies, so nothing is unused
        self.assertEqual((["a.md: text"], []), judge({"a.md": {"text"}}, split_intended([entries[1]], "B3")[0]))

    def test_the_record_carries_the_rule_configuration(self) -> None:
        lexical = [run["rules"] for _, _, _, new in self.records for run in new["runs"] if run["rules"] is not None]
        self.assertTrue(lexical, "no reply in the corpus makes a lexical slop-guard run")
        for rules in lexical:
            self.assertTrue(all(isinstance(config, dict) and config for _, config in rules), rules)


if __name__ == "__main__":
    unittest.main()
