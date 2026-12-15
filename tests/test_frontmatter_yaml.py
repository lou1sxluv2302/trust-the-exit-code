"""The hand-written frontmatter reader in scripts/check_kit.py must agree with real YAML (PyYAML).

tests/fixtures/frontmatter_yaml.json holds a list of frontmatter cases (written by
scripts/gen_frontmatter_fixture.py) and what PyYAML made of each. This test is stdlib only: it feeds
every case to check_kit and compares. Per case, one of four things holds:

  agree        PyYAML loads a mapping and the reader returns the same values for the keys it supports
  rejected     PyYAML raises and the reader fails closed (see `closed`): it never accepts silently
  DIVERGENCES  PyYAML loads it, the reader reads it differently, and it still fails closed
  OPEN_GAPS    a disagreement that does NOT fail closed: a baseline to shrink, never a decision

Refresh after editing the case list: python scripts/gen_frontmatter_fixture.py (needs PyYAML).
Check another version of the reader: KIT_CHECK_PATH=<path to a check_kit.py> python -m unittest tests.test_frontmatter_yaml
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "frontmatter_yaml.json"


def _load_reader():
    path = os.environ.get("KIT_CHECK_PATH")
    if not path:
        sys.path.insert(0, str(ROOT / "scripts"))
        import check_kit
        return check_kit
    spec = importlib.util.spec_from_file_location("check_kit_under_test", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


ck = _load_reader()
FIXTURE_DATA = json.loads(FIXTURE.read_text(encoding="utf-8"))
CASES: dict[str, dict] = FIXTURE_DATA["cases"]

# --- what each disagreement means ------------------------------------------------------------
# name -> (reason, observable that fails closed). Observables: "parse" (parse_frontmatter returns
# None), "tab" (tab_indented), "skills" (is_block_list(text, "skills") is False), "error:<text>"
# (check() reports an ERROR containing <text> for the case written as an agent).
DIVERGENCES: dict[str, tuple[str, str]] = {
    "ok_closer_trailing_space": (
        "the reader wants a closing line of exactly `---`; YAML tolerates trailing blanks",
        "parse",
    ),
    "beyond_explicit_document_end": (
        "a `...` document end is not a closing `---`; the reader finds no frontmatter",
        "parse",
    ),
    "bad_skills_mixed_item_indent_deeper": (
        "a deeper `- x` line is a continuation of the previous plain scalar in YAML; the reader refuses mixed item indent",
        "skills",
    ),
    "bad_skills_mixed_item_indent_zero_then_two": (
        "same: items must share one indent, YAML folds the deeper line into the first item",
        "skills",
    ),
    "bad_skills_item_continuation_line": (
        "a multi-line plain scalar item; the reader allows one line per item",
        "skills",
    ),
    "bad_skills_nested_list": (
        "an item that is itself a list; the reader keeps '- kit:alpha' as a name that no skill has",
        "error:neither in the kit",
    ),
    "bad_skills_item_is_mapping": (
        "an item that is a mapping; the reader keeps 'a: b' as a name that no skill has",
        "error:neither in the kit",
    ),
    "beyond_skills_flow_list": (
        "flow list `[a, b]` rejected by owner decision Q7: block list only",
        "skills",
    ),
    "beyond_skills_flow_list_empty": (
        "flow list `[]` rejected by owner decision Q7",
        "skills",
    ),
    "beyond_skills_null_word": (
        "`null` is YAML null but the reader sees the word; only an empty value is null",
        "skills",
    ),
    "beyond_skills_null_tilde": (
        "`~` is YAML null but the reader sees the character",
        "skills",
    ),
    "beyond_skills_anchor": (
        "an anchor on the key's value is outside the subset",
        "skills",
    ),
    "beyond_skills_tag": (
        "a tag on the key's value is outside the subset",
        "skills",
    ),
    "beyond_skills_item_anchor": (
        "an anchor on an item stays in the name, so it matches no skill",
        "error:neither in the kit",
    ),
    "beyond_skills_item_tag": (
        "a tag on an item stays in the name, so it matches no skill",
        "error:neither in the kit",
    ),
    "beyond_skills_item_comment": (
        "a comment after an item stays in the name, so it matches no skill",
        "error:neither in the kit",
    ),
    "beyond_skills_item_multiline_plain": (
        "a multi-line plain scalar item; the reader allows one line per item",
        "skills",
    ),
    "beyond_skills_item_empty": (
        "an empty item is YAML null; the reader refuses a bare `-` line",
        "skills",
    ),
    "beyond_skills_item_null": (
        "`- ~` is YAML null; the reader keeps '~' as a name that no skill has",
        "error:neither in the kit",
    ),
}

# name -> reason. Real disagreements where the reader accepts the file silently. Each is a bug or a
# decision for the owner; the test pins that it is still open, so fixing one fails the test until the
# entry is deleted (a ratchet: the list only shrinks).
OPEN_GAPS: dict[str, str] = {
    "beyond_description_trailing_comment":
        "trailing comment: the reader keeps '# trailing' in the value (rules read description)",
    "beyond_tools_item_comment":
        "trailing comment on a tools item stays in the tool name",
    "beyond_tools_scalar_comment_disabled_tool":
        "trailing comment on `tools:` hides TodoWrite from DISABLED_TOOLS (name 'TodoWrite # note')",
    "beyond_tools_item_comment_disabled_tool":
        "trailing comment on a tools item hides TodoWrite from DISABLED_TOOLS",
    "beyond_isolation_trailing_comment":
        "trailing comment makes 'worktree # note' != 'worktree': the memory + worktree rule is skipped",
    "beyond_user_only_trailing_comment":
        "trailing comment makes 'true # note' != 'true': a user-only skill is not seen as user-only",
    "beyond_description_multiline_plain":
        "continuation line of a plain scalar is dropped: description is cut short",
    "beyond_description_folded_block":
        "block scalar `>`: the reader's description is the single character '>'",
    "beyond_description_literal_block":
        "block scalar `|`: the reader's description is the single character '|'",
    "beyond_description_block_scalar_read_only":
        "a read-only claim inside a `>` block is invisible to READ_ONLY_RE",
    "beyond_description_quoted_multiline":
        "a quoted scalar over two lines: the reader sees only the first line with its open quote",
    "beyond_tools_flow_list":
        "flow list for tools stays a string '[Read, Grep]': names become '[Read' and 'Grep]'",
    "beyond_quoted_key":
        "a quoted key such as tools in double quotes is not a key to the reader: the whole field is ignored",
    "bad_key_hash_without_space":
        "`description:#x` is invalid YAML; the reader takes '#x' as the value",
    "bad_key_hash_without_space_tools":
        "`tools:#x` is invalid YAML; the reader takes '#x' as the value",
    "bad_duplicate_colon_value":
        "`tools: Read: Grep` is invalid YAML; the reader takes the whole text as the value",
    "bad_unclosed_quote":
        "an unclosed quote is invalid YAML; the reader keeps the quote as text",
    "bad_bare_text_line":
        "a line that is neither `key:` nor `- item` is dropped silently",
    "bad_item_before_any_key":
        "a `- item` line before any key is dropped silently",
    "bad_opener_four_dashes":
        "`----` as opener is no document marker; the reader accepts any line starting with `---`",
    "bad_opener_dashes_word":
        "`---x` as opener; same",
    "bad_opener_with_content":
        "`--- tools: Read` as opener; same",
}


def _scalar(value: object) -> str | None:
    """A PyYAML scalar as the reader would spell it, or None if the reader cannot hold it."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float, str)):
        return str(value)
    return None


# The frontmatter keys some rule reads (check_kit: fm.get(...), fields.get(...)), plus the keys whose
# mere presence is an error. The reader's value for any other key is never examined, so a different
# reading of it (`model: null`, `x-note: 'it''s'`) cannot let anything through.
CONSUMED = {
    "name", "description", "tools", "disallowedTools", "skills", "memory", "isolation",
    "disable-model-invocation", "hooks", "mcpServers", "permissionMode", "initialPrompt",
}


def disagreements(text: str, ref: dict) -> list[str]:
    """How the reader's result differs from PyYAML's loaded mapping, for the keys a rule reads."""
    fm = ck.parse_frontmatter(text)
    if fm is None:
        return ["parse_frontmatter returned None"]
    out = []
    value = ref["value"]
    if (set(fm) ^ set(value)) & CONSUMED:
        out.append(f"keys {sorted(fm)} != {sorted(value)}")
    for key, want in value.items():
        if key not in CONSUMED or key == "skills":
            continue
        got = fm.get(key)
        if want is None:
            if got != []:
                out.append(f"{key}: null read as {got!r}")
        elif isinstance(want, dict):
            pass  # a nested mapping: the reader keeps the key only
        elif isinstance(want, list):
            items = [_scalar(v) for v in want]
            if got != items:
                out.append(f"{key}: list {want!r} read as {got!r}")
        elif got != _scalar(want):
            out.append(f"{key}: {want!r} read as {got!r}")
    if "skills" in value:
        skills, got = value["skills"], fm.get("skills")
        is_list = skills is None or isinstance(skills, list)
        accepts = getattr(ck, "is_block_list", lambda _t, _k: True)(text, "skills")
        if accepts != is_list:
            out.append(f"is_block_list(skills) is {accepts} for {skills!r}")
        elif is_list and got != [_scalar(v) for v in skills or []]:
            out.append(f"skills: list {skills!r} read as {got!r}")
    return out


def observables(text: str) -> dict[str, bool]:
    """Which ways the reader can fail closed on this text."""
    errors = _check_errors(text)
    return {
        "parse": ck.parse_frontmatter(text) is None,
        "tab": getattr(ck, "tab_indented", lambda _t: False)(text),
        "skills": not getattr(ck, "is_block_list", lambda _t, _k: True)(text, "skills"),
        "error": bool(errors),
        "_errors": errors,
    }


def closed(text: str) -> bool:
    obs = observables(text)
    return obs["parse"] or obs["tab"] or obs["skills"] or obs["error"]


def _check_errors(text: str) -> list[str]:
    """ERROR messages check() reports for `text` written as agent `probe` of an otherwise clean kit."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        files = {
            "plugins/kit/.claude-plugin/plugin.json": json.dumps({"name": "kit"}),
            "plugins/kit/skills/alpha/SKILL.md": "---\nname: alpha\ndescription: Does a thing.\n---\n\nBody.\n",
            "plugins/kit/skills/beta/SKILL.md": "---\nname: beta\ndescription: Does a thing.\n---\n\nBody.\n",
            "plugins/kit/agents/probe.md": text,
            "plugins/kit/external-skills.txt": "# external\n",
        }
        for rel, body in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="") as fh:  # keep the case's own line endings
                fh.write(body)
        try:
            findings = ck.check(root)
        except Exception as exc:  # an old reader may crash on a case: that is not a pass either
            return [f"check() raised {type(exc).__name__}: {exc}"]
        return [f.message for f in findings if f.level == "ERROR" and f.path.endswith("agents/probe.md")]


def classify(name: str) -> tuple[str, list[str]]:
    """(verdict, disagreements) for one case; verdict is agree, rejected, diverges or open."""
    case = CASES[name]
    text, ref = case["text"], case["libyaml"]
    if ref["status"] in ("none", "other"):
        bad = [] if ck.parse_frontmatter(text) is None else ["parse_frontmatter found frontmatter in a file that has none"]
        return ("agree" if not bad else "open"), bad
    if ref["status"] == "error":
        return ("rejected" if closed(text) else "open"), ([] if closed(text) else ["accepted silently"])
    diffs = disagreements(text, ref)
    if not diffs:
        return "agree", []
    return ("diverges" if closed(text) else "open"), diffs


class FrontmatterAgreesWithYaml(unittest.TestCase):
    def test_fixture_matches_the_case_list_in_the_generator(self) -> None:
        """A case added to (or dropped from) the generator without regenerating fails here."""
        sys.path.insert(0, str(ROOT / "scripts"))
        import gen_frontmatter_fixture as gen
        listed = dict(gen.CASES)
        self.assertEqual(
            sorted(set(listed) ^ set(CASES)), [],
            "scripts/gen_frontmatter_fixture.py and the fixture disagree on case names; "
            "run: python scripts/gen_frontmatter_fixture.py",
        )
        stale = [n for n in listed if listed[n] != CASES[n]["text"]]
        self.assertEqual(stale, [], "case text changed; run: python scripts/gen_frontmatter_fixture.py")

    def test_the_two_lists_name_real_cases(self) -> None:
        unknown = (set(DIVERGENCES) | set(OPEN_GAPS)) - set(CASES)
        self.assertEqual(sorted(unknown), [])
        self.assertEqual(sorted(set(DIVERGENCES) & set(OPEN_GAPS)), [])

    def test_every_case(self) -> None:
        """Each case lands where the lists say it does; nothing else may disagree or pass silently."""
        problems = []
        for name in CASES:
            verdict, diffs = classify(name)
            if name in DIVERGENCES:
                reason, observable = DIVERGENCES[name]
                obs = observables(CASES[name]["text"])
                fired = any(e for e in obs["_errors"] if observable.split(":", 1)[1] in e) if observable.startswith("error:") else obs[observable]
                if verdict != "diverges":
                    problems.append(f"{name}: listed as a deliberate divergence ({reason}) but is {verdict}")
                elif not fired:
                    problems.append(f"{name}: does not fail closed through '{observable}'; observed {obs}")
            elif name in OPEN_GAPS:
                if verdict != "open":
                    problems.append(f"{name}: listed in OPEN_GAPS but is now {verdict}; delete the entry")
            elif verdict not in ("agree", "rejected"):
                problems.append(f"{name}: {verdict}: {'; '.join(diffs)}")
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_consumed_keys_cover_what_the_rules_read(self) -> None:
        """A rule that starts reading a new key must be compared too: add it to CONSUMED."""
        import re
        source = Path(ck.__file__).read_text(encoding="utf-8")
        read = set(re.findall(r"""(?:fm|fields|\(fm or \{\}\))\.get\(["']([^"']+)["']""", source))
        read |= set(getattr(ck, "PLUGIN_AGENT_IGNORED_FIELDS", ()))
        self.assertEqual(sorted(read - CONSUMED), [], "check_kit reads keys that CONSUMED lacks")

    def test_bounds_have_one_reader(self) -> None:
        """tab_indented and parse_frontmatter go through the same bounds, so neither sees lines the other skips."""
        if not hasattr(ck, "frontmatter_lines"):
            self.skipTest("this reader has no frontmatter_lines")
        for name, case in CASES.items():
            text = case["text"]
            self.assertEqual(ck.frontmatter_lines(text) is None, ck.parse_frontmatter(text) is None, name)


if __name__ == "__main__":
    unittest.main()
