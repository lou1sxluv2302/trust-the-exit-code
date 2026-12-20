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
file: the other side is the guard at a base commit (`git show <base>:<path>`), chosen as described below.

The boundary: this records the arguments of `run_prose_tool`, not what it does with them inside (the -c flag, the
rule file's line endings, the process handling); tests/test_guard_hook.py covers those.

The other side is the guard at a base commit, chosen by `choose_base`: env `KIT_GUARD_BASE` when set and in history
(CI sets it: the pushed branch's `event.before` on a push, the pull request's base sha on a pull request; all zeros, a
new branch, or a sha not in history, a force push, is ignored and printed). Unset, the merge-base with `main`
(else `origin/main`); when HEAD is on main's line (a local run after a fast-forward, before the push) `origin/main`
if it differs from HEAD; when that is HEAD too ("HEAD is the pushed main") there is nothing to compare and the
comparison tests pass. No git or no base at all fails with the reason (CI checks out with `fetch-depth: 0`).

INTENDED lists differences a change means to make, so they do not fail the test while the change is in review: entries
of (reply or "*", field, reason, base commit). The base commit is the full 40-hex sha of the base the comparison will
use, which is not always `git merge-base HEAD main`:

- the owner's flow (branch, fast-forward to main, push): `git merge-base HEAD main` equals the pushed `event.before`
  as long as main did not move since the branch forked;
- a pull request: the PR base, the current main tip (`git rev-parse origin/main` after a fetch), which differs from the
  merge-base once main moved;
- main moved after the entry was written: rewrite the key.

The chosen base is then reduced by `effective_base` (`git merge-base <base> HEAD`): a base that diverged from HEAD is
compared from the fork point, so an entry for that case is keyed by the fork point, not by the base; a base HEAD is
behind leaves nothing to compare. An entry applies only when it equals the base finally used. Any other entry is printed "for another base, inert" and never
fails; an applying entry no difference uses fails the test. After the push the base moves on, so the entry is inert
and can be deleted any time. It is empty today.

The guarantee and its limits: a change to the gate that is not declared fails on the branch and, with the same base,
on main. The base on main is the pre-push main (`event.before`), so what the branch run compared and what main
compares are the same whenever main has not moved since the entry was written; if it moved (a rebase or merge of a
stale branch) the entry's sha is no longer the base, the entry is inert, and the gate change turns red until the entry
is rewritten against the new base. A push straight to main with no earlier branch run compares against
`event.before`, so a gate change pushed without an entry turns main red; that is the intent. Four things compare
nothing and so pass: a force push to main (`event.before` is not in history: ignored, then the merge-base of main with
itself is HEAD and `origin/main` is HEAD too), a local `KIT_GUARD_BASE` that resolves to HEAD (`HEAD`, `@`, the branch
name), HEAD being the pushed main, and HEAD being behind the base. An entry for (reply or `*`, field) covers every change to that field on that
base, not one change: keep entries narrow (name the reply) and delete them after the push.
The verdict flow is `compare`, one function that the real test and the replay in test_prose_gate_base_replay.py share.
Needs no uvx and no network (the tools are replaced). About 1 s."""
from __future__ import annotations

# Rule (moved from the CLAUDE.md rules table, 2026-12-20):
# | The Stop prose gate sends its lint tools the same input (tool, args, rules with their full configuration, exact
# text, label, order, as passed to `run_prose_tool`: what it does inside, such as the `-c` flag or the rule file's line
# endings, is `tests/test_guard_hook.py`'s; LF and CRLF replies; every corpus reply and the names variants) as the guard
# at a base commit, except differences declared in `INTENDED` with a reason and the full sha of the base the comparison
# will use (the owner's flow, branch then fast-forward then push: `git merge-base HEAD main`, which equals the pushed
# `event.before` while main did not move; a pull request: the PR base, `git rev-parse origin/main` after a fetch; if
# main moved, rewrite the key). Base: env `KIT_GUARD_BASE` when set and in history (CI: push `event.before`, pull
# request base sha; all zeros or an unknown sha is ignored and printed), else the merge-base with main, else when HEAD
# is on main's line `origin/main` if it differs, else nothing to compare and the comparison passes; no git or no base
# fails with the reason (`fetch-depth: 0`). An entry for another base is printed inert and never fails; an unused entry
# for this base fails; entries are not keyed by blob, so a revert cannot revive one. Guarantee: an undeclared gate
# change fails on the branch and on main with the same base, and a gate change pushed straight to main without an entry
# turns main red (intended). Limit: if main moved after the entry was written, the entry is inert on main and the change
# reads as undeclared until it is rewritten against the new base. A chosen base that diverged from HEAD is compared from
# the fork point (`git merge-base <base> HEAD`, `effective_base`), so an entry for that case is keyed by the fork point,
# not by the base. Four cases compare nothing, so a change passes: a force push to main (`before` not in history), a
# local `KIT_GUARD_BASE` that resolves to HEAD, HEAD being the pushed main, and HEAD behind the base. An entry (reply or
# `*`, field) covers every change to that field on that base, so keep entries narrow and delete them after the push. The
# verdict flow is one function (`compare`, with `base_to_compare` from `scripts/git_base.py` shared with the version
# check) used by the real test and the replay. No committed golden; no uvx, about 1 s |
# `tests/test_prose_gate_tool_inputs.py`, and `tests/test_prose_gate_base_replay.py` (throwaway repos: ff, two commits,
# rebase, squash, merge commit, revert, undeclared second change, env base over merge-base) |

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import NamedTuple
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import test_prose_gate_differential as differential  # noqa: E402  (helpers only; its test classes do not run from here)
from git_base import ZEROS, base_to_compare, choose_base  # noqa: E402
from git_env import git_runner, run_git  # noqa: E402

ROOT = differential.ROOT
GUARD_PATH = "plugins/kit/skills/guardrails-bootstrap/templates/hooks/guard.py"
SCAN = differential.SCAN
CORPUS = differential.CORPUS
MIN_WORDS = differential.MIN_WORDS
ORIGINAL_WHICH = shutil.which
UVX = "UVX-STUB"
TOKENS = {sys.executable: "<python>", str(SCAN): "<scan.py>", UVX: "<uvx>"}

# (reply name or "*", field, reason, base commit sha, 40 hex). Fields: code, order, run count, tool, args, rules, text, had_cr, label.
INTENDED: list[tuple[str, str, str, str]] = []


git = git_runner(ROOT)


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


def split_intended(entries, base: str | None) -> tuple[list, list]:
    """(entries written against this base commit, entries for another base: inert). With no base all are inert."""
    return [e for e in entries if base is not None and e[3] == base], [e for e in entries if base is None or e[3] != base]


def allowed(key: str, field: str, entries) -> bool:
    return any(reply in (key, "*") and entry_field == field for reply, entry_field, *_ in entries)


def judge(diffs: dict[str, set[str]], entries) -> tuple[list[str], list[tuple]]:
    """(differences nobody declared, declared entries no difference uses). `entries` are the applying ones."""
    unexpected = [f"{key}: {field}" for key, fields in sorted(diffs.items()) for field in sorted(fields) if not allowed(key, field, entries)]
    unused = [entry for entry in entries
              if not any(entry[0] in (key, "*") and entry[1] in fields for key, fields in diffs.items())]
    return unexpected, unused


class Verdict(NamedTuple):
    base: str | None
    how: str
    inert: list
    unexpected: list
    unused: list


def compare(run, head: str, env: str | None, entries, record_at) -> Verdict:
    """The whole verdict: choose the base from `env` and git (`run`), split `entries` into the ones for that base and the
    inert, record every reply with the guard at the base (`record_at(base)`) and at HEAD (`record_at(None)`), diff the
    records and judge. `record_at(ref)` returns {(reply, line endings): record}. The real test and the replay in
    test_prose_gate_base_replay.py both call this, so they cannot drift."""
    base, how = base_to_compare(run, head, env)
    applying, inert = split_intended(entries, base)
    if base is None:
        return Verdict(base, how, inert, [], [])
    old, new = record_at(base), record_at(None)
    diffs: dict[str, set[str]] = {}
    for (key, _mode), record_new in new.items():
        fields = diff_fields(old[(key, _mode)], record_new)
        if fields:
            diffs.setdefault(key, set()).update(fields)
    unexpected, unused = judge(diffs, applying)
    return Verdict(base, how, inert, unexpected, unused)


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
        cls.new = load_guard(None, "guard_head")
        cls.old = None
        cls.texts = replies()

        def record_at(base: str | None) -> dict:
            module = cls.new
            if base is not None:
                done = run_git("-C", str(ROOT), "show", f"{base}:{GUARD_PATH}", capture_output=True)
                if done.returncode != 0:
                    raise RuntimeError(f"git show {base}:{GUARD_PATH} failed: {done.stderr.decode('utf-8', 'replace').strip()}")
                module = cls.old = load_guard(done.stdout, "guard_base")
            return {(key, mode): record(module, text) for key, mode, text in line_endings(cls.texts)}

        try:
            cls.verdict = compare(git, git("rev-parse", "HEAD"), os.environ.get("KIT_GUARD_BASE"), INTENDED, record_at)
        except RuntimeError as error:
            raise AssertionError(f"cannot get the guard to compare with: {error}") from error
        cls.base = cls.verdict.base
        print(f"\nprose gate tool inputs: HEAD against {cls.base and cls.base[:7]} ({cls.verdict.how})", file=sys.stderr)
        cls.new_records = [(key, mode, record(cls.new, text)) for key, mode, text in line_endings(cls.texts)]

    def test_the_guard_at_head_is_compared_with_an_earlier_one(self) -> None:
        self.assertGreaterEqual(len(self.texts), len(list(CORPUS.glob("*.md"))) + 60)  # corpus plus the names variants
        if self.base is not None:
            self.assertNotEqual(self.base, git("rev-parse", "HEAD"))

    def test_setup_reads_kit_guard_base_from_the_environment(self) -> None:
        # The call site, not only compare(): CI's event.before reaches the comparison through os.environ.
        parent = git("rev-parse", "HEAD~1")
        probe = type("Probe", (ProseGateToolInputsTest,), {})
        with mock.patch.dict(os.environ, {"KIT_GUARD_BASE": parent}):
            probe.setUpClass()
        self.assertEqual(probe.base, parent)
        self.assertTrue(probe.verdict.how.startswith("KIT_GUARD_BASE"), probe.verdict.how)

    def test_recording_leaves_shutil_which_alone(self) -> None:
        record(self.new, "word " * 60)
        self.assertIs(shutil.which, ORIGINAL_WHICH)
        self.assertIs(self.new.shutil, shutil)
        if self.old:
            self.assertIs(self.old.shutil, shutil)

    def test_every_reply_with_vietnamese_records_a_scan_run(self) -> None:
        wanted = []
        for key, text in self.texts.items():
            stripped = differential.reference_strip(text)
            if len(re.findall(r"\w+", stripped)) >= MIN_WORDS and differential.has_vietnamese(stripped):
                wanted.append(key)
        self.assertGreaterEqual(len(wanted), 10, "the corpus has too few Vietnamese replies for the comparison to mean anything")
        for module in (m for m in (self.old, self.new) if m):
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
        verdict = self.verdict
        for reply, field, reason, sha in verdict.inert:
            print(f"INTENDED entry ({reply}, {field}) is for base {sha[:7]}, the base is {self.base and self.base[:7]}: "
                  "for another base, inert, delete any time", file=sys.stderr)
        self.assertEqual([], verdict.unexpected, f"the gate sends different input to its tools than the guard at {self.base and self.base[:7]} "
                         "(add an INTENDED entry with a reason if the change means it)")
        self.assertEqual([], verdict.unused, "INTENDED entries for this base that no difference uses: delete them")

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

    def test_an_entry_for_another_base_is_inert_instead_of_failing(self) -> None:
        entries = [("a.md", "text", "r", "B1"), ("b.md", "args", "r", "B2")]
        self.assertEqual(([entries[0]], [entries[1]]), split_intended(entries, "B1"))
        self.assertEqual(([], entries), split_intended(entries, "B3"))
        self.assertEqual(([], entries), split_intended(entries, None))
        applying, _ = split_intended(entries, "B3")
        self.assertEqual(([], []), judge({}, applying))  # nothing applies, so nothing is unused
        self.assertEqual((["a.md: text"], []), judge({"a.md": {"text"}}, split_intended([entries[1]], "B3")[0]))

    def test_intended_entries_name_a_full_commit_sha(self) -> None:
        for entry in INTENDED:
            self.assertRegex(entry[3], r"^[0-9a-f]{40}$", f"{entry[:2]}: the base is the full sha from `git merge-base HEAD main`")

    def test_choose_base(self) -> None:
        H, P, O, M, Z = "h" * 40, "p" * 40, "o" * 40, "m" * 40, ZEROS

        def runner(**table):
            def run(*args):
                value = table.get(" ".join(args))
                if value is None:
                    raise RuntimeError(f"git {' '.join(args)} failed: unknown")
                return value
            return run
        known = {"rev-parse --verify --quiet " + P + "^{commit}": P}
        branch = runner(**{"merge-base HEAD main": M})
        on_main = runner(**{"merge-base HEAD main": H, "rev-parse --verify --quiet origin/main^{commit}": O})
        pushed = runner(**{"merge-base HEAD main": H, "rev-parse --verify --quiet origin/main^{commit}": H})
        # env set and in history: it wins over everything
        run = runner(**known, **{"merge-base HEAD main": M})
        self.assertEqual(P, choose_base(run, H, P)[0])
        # all zeros (new branch) and a sha not in history (force push): as if unset, and say why
        base, how = choose_base(branch, H, Z)
        self.assertEqual(M, base)
        self.assertIn("all zeros", how)
        base, how = choose_base(branch, H, "f" * 40)
        self.assertEqual(M, base)
        self.assertIn("not in history", how)
        self.assertEqual(M, choose_base(branch, H, "")[0])
        self.assertEqual(M, choose_base(branch, H, None)[0])
        self.assertEqual(M, choose_base(branch, H, "-x")[0])  # an option, not a sha
        # a branch falls back to origin/main when there is no local main
        self.assertEqual(M, choose_base(runner(**{"merge-base HEAD origin/main": M}), H, None)[0])
        # HEAD on main's line: origin/main when it differs; nothing to compare when it is HEAD; no origin/main: fail
        self.assertEqual(O, choose_base(on_main, H, None)[0])
        self.assertEqual((None, "nothing to compare: HEAD is the pushed main"), choose_base(pushed, H, None))
        self.assertEqual(O, choose_base(on_main, H, Z)[0])
        with self.assertRaises(RuntimeError):
            choose_base(runner(**{"merge-base HEAD main": H}), H, None)
        # an env value that is HEAD (a re-run of the pushed commit) has nothing to compare either
        self.assertIsNone(choose_base(runner(**{"rev-parse --verify --quiet " + H + "^{commit}": H}), H, H)[0])
        # no git history at all: fail with the reason
        with self.assertRaisesRegex(RuntimeError, "fetch-depth"):
            choose_base(runner(), H, None)

    def test_the_record_carries_the_rule_configuration(self) -> None:
        lexical = [run["rules"] for _, _, new in self.new_records for run in new["runs"] if run["rules"] is not None]
        self.assertTrue(lexical, "no reply in the corpus makes a lexical slop-guard run")
        for rules in lexical:
            self.assertTrue(all(isinstance(config, dict) and config for _, config in rules), rules)


if __name__ == "__main__":
    unittest.main()
