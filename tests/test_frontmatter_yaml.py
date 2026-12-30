"""The hand-written frontmatter reader in scripts/check_kit.py must agree with real YAML (PyYAML).

tests/fixtures/frontmatter_yaml.json holds a list of frontmatter cases (written by
scripts/gen_frontmatter_fixture.py) and what PyYAML made of each. This test is stdlib only: it feeds
every case to check_kit and compares. Per case, one of four things holds:

  agree        PyYAML loads a mapping and the reader returns the same values for the keys it supports
  rejected     PyYAML raises and the reader fails closed (see `closed`): it never accepts silently
  DIVERGENCES  PyYAML loads it, the reader reads it differently, and it still fails closed
  OPEN_GAPS    a disagreement that does NOT fail closed: a baseline to shrink, never a decision (empty)

Refresh after editing the case list: python scripts/gen_frontmatter_fixture.py (needs PyYAML).
Check another version of the reader: KIT_CHECK_PATH=<path to a check_kit.py> python -m unittest tests.test_frontmatter_yaml
"""
from __future__ import annotations

# Rule (moved from the CLAUDE.md rules table, 2026-12-20):
# | The hand-written frontmatter reader (`frontmatter_lines`, `parse_frontmatter`, `is_block_list`, `tab_indented`)
# agrees with PyYAML on every case in `tests/fixtures/frontmatter_yaml.json`: same values for the keys a rule reads, and
# where YAML rejects or reads differently it fails closed; `OPEN_GAPS` (silent disagreements) is empty and must stay so,
# `DIVERGENCES` and `DIVERGENCE_PATTERNS` list each deliberate one with its reason; the generator holds the case list |
# `tests/test_frontmatter_yaml.py` (stdlib only; the fixture comes from `scripts/gen_frontmatter_fixture.py`, and the
# test fails when the two case lists drift) |

import functools
import importlib.util
import re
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
# (check() reports an ERROR containing <text> for the case written as an agent; "is not supported" is
# the message for a frontmatter line the reader does not understand).
DIVERGENCES: dict[str, tuple[str, str]] = {
    "bad_skills_dash_no_space": (
        "a value on the line after the key is not supported",
        "error:is not supported",
    ),
    "bad_skills_dash_no_space_plain": (
        "a value on the line after the key is not supported",
        "error:is not supported",
    ),
    "bad_skills_scalar_then_item": (
        "a value that continues on the next line is not supported",
        "error:is not supported",
    ),
    "beyond_description_multiline_plain": (
        "a plain scalar that continues on the next line is not supported",
        "error:is not supported",
    ),
    "beyond_description_quoted_multiline": (
        "a quoted scalar that continues on the next line is not supported",
        "error:is not supported",
    ),
    "beyond_quoted_multiline_blank_line": (
        "a quoted scalar that continues on the next line is not supported",
        "error:is not supported",
    ),
    "beyond_quoted_multiline_two_blank_lines": (
        "a quoted scalar that continues on the next line is not supported",
        "error:is not supported",
    ),
    "bad_skills_mapping": (
        "a mapping under a key a rule reads is not supported",
        "skills",
    ),
    "bad_skills_mapping_two_keys": (
        "a mapping under a key a rule reads is not supported",
        "skills",
    ),
    "ok_opener_trailing_space": (
        "the opener must be exactly `---`; YAML tolerates trailing blanks",
        "parse",
    ),
    "ok_closer_trailing_space": (
        "the reader wants a closing line of exactly `---`; YAML tolerates trailing blanks",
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
        "an item that is itself a list is outside the subset",
        "error:is not supported",
    ),
    "bad_skills_item_is_mapping": (
        "an item that is a mapping is outside the subset",
        "error:is not supported",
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
        "an anchor on an item is outside the subset",
        "error:is not supported",
    ),
    "beyond_skills_item_tag": (
        "a tag on an item is outside the subset",
        "error:is not supported",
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
        "`- ~` is YAML null; null items are not supported",
        "error:is not supported",
    ),
    "beyond_tools_flow_list": (
        "a flow list in tools is not supported; write a block list",
        "error:is not supported",
    ),
    "beyond_scalar_anchor_alias": (
        "anchors and aliases are outside the subset",
        "error:is not supported",
    ),
    "beyond_scalar_tag": (
        "tags are outside the subset",
        "error:is not supported",
    ),
    "beyond_quoted_key": (
        "a quoted key is outside the subset; a field under one would vanish",
        "error:is not supported",
    ),
    "beyond_flow_mapping_value": (
        "a flow mapping is outside the subset",
        "error:is not supported",
    ),
    "beyond_explicit_document_end": (
        "a `...` document end is not a closing `---`; the reader finds no frontmatter",
        "parse",
    ),
}

# Generated cases (scripts/gen_frontmatter_fixture.py, one per key a rule reads) that diverge the same
# way for every key: regex over the case name -> (reason, observable). A pattern that matches no
# diverging case is stale and fails the test.
KEYS = r"[\w-]+?"
DIVERGENCE_PATTERNS: dict[str, tuple[str, str]] = {
    rf"gen_{KEYS}_item_(pipe|gt)": ("a block scalar as a list item is outside the subset", "error:is not supported"),
    rf"gen_{KEYS}_item_(question_space|dash|dash_space)": ("a complex key or a nested list as an item is outside the subset", "error:is not supported"),
    rf"gen_{KEYS}_item_(open_square|open_curly|anchor)": ("a flow collection or an anchor as an item is outside the subset", "error:is not supported"),
    rf"gen_{KEYS}_item_comment": ("`- # note` is a null item; null items are not supported", "error:is not supported"),
    rf"gen_{KEYS}_value_(open_square|open_curly|anchor)": ("a flow collection or an anchor as a value is outside the subset", "error:is not supported"),
    rf"gen_{KEYS}_map_(valid|deeper_is_continuation)": ("a mapping under a key a rule reads is not supported: a name a rule looks for would hide in it", "error:is not supported"),
    r"gen_skills_null_(null|tilde|Null|NULL|null_comment|null_trailing_blank)": ("only an empty `skills:` is null for is_block_list (owner decision Q7: block list only)", "skills"),
    rf"gen_{KEYS}_boolitem_\d+": ("a boolean word as a list item is not supported; quote it if it is text", "error:is not supported"),
    rf"gen_{KEYS}_nextline_(plain|single|double|null|tilde|bool|plain_comment)": ("a value on the line after the key is not supported: put it on the key line, or use | or >", "error:is not supported"),
    r"gen_tools_map_disabled_tool": ("a mapping under tools would hide TodoWrite and Bash from every tools rule", "error:is not supported"),
}

# name -> reason. Real disagreements where the reader accepts the file silently. Empty: every one found
# so far is closed. An entry is a bug or a decision for the owner, never a deliberate choice; the test
# pins that it is still open, so fixing it fails the test until the entry is deleted.
OPEN_GAPS: dict[str, str] = {}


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
    "effort", "color", "maxTurns", "background", "context", "agent", "user-invocable",
    "allowed-tools", "disallowed-tools", "readonly", "is_background",
}


def _squash(value: object) -> object:
    """Whitespace-normalised text, so the comparison does not depend on where a line break lands.
    The reader folds the common shapes as YAML does (a line break is a space, a blank line a newline;
    tests/test_check_kit.py pins those exactly), but not every one: more-indented lines of a `>` scalar,
    escaped line breaks in a double-quoted scalar and trailing blanks can differ from PyYAML. Every rule
    reads these values with a regex search, a membership test, an equality on a one-word value or a split
    on commas, none of which sees a difference in whitespace; the null spellings and `#`-in-a-word are
    compared by value, not by whitespace."""
    return " ".join(value.split()) if isinstance(value, str) else value


FRONT_NAMES = {"fm", "front", "frontmatter"}
PASS_THROUGH = {"len", "sorted", "set", "list", "tuple", "bool", "any", "all"}  # see names only


def frontmatter_reads(source: str, fields: set[str]) -> tuple[set[str], list[str]]:
    """(documented keys `source` reads from a parsed frontmatter, uses it cannot follow).
    A frontmatter is a name in FRONT_NAMES, `<x>.frontmatter`, `parse_frontmatter(...)` or a name assigned
    from one of them. A key is a string literal, or a name bound to literals at module level or by
    `for name in <literal collection or such a name>`. Allowed uses: `.get`, `.pop`, `.setdefault`,
    subscript and `in` with such a key; `.keys()`, iteration, truthiness, `is None`, assignment to a name and
    `len`/`sorted`/`set`/... (key names only). Every other use is a problem: the finder cannot say which key
    it reads."""
    import ast
    tree = ast.parse(source)
    consts: dict[str, set[str]] = {}

    def lits(node: ast.AST) -> set[str] | None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return {node.value}
        if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
            parts = [lits(e) for e in node.elts]
            return None if any(p is None for p in parts) else set().union(*parts)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"frozenset", "set", "tuple", "list", "sorted"} and len(node.args) == 1:
            return lits(node.args[0])
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            a, b = lits(node.left), lits(node.right)
            return None if a is None or b is None else a | b
        if isinstance(node, ast.Name):
            return consts.get(node.id)
        return None

    for _ in range(2):  # a loop over a constant defined above it, or a constant built from another
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                got = lits(node.value)
                if got is not None:
                    consts.setdefault(node.targets[0].id, set()).update(got)
            elif isinstance(node, (ast.For, ast.comprehension)) and isinstance(node.target, ast.Name):
                got = lits(node.iter)
                if got is not None:
                    consts.setdefault(node.target.id, set()).update(got)

    tainted = set(FRONT_NAMES)

    def is_front(node: ast.AST) -> bool:
        if isinstance(node, ast.Name):
            return node.id in tainted
        if isinstance(node, ast.Attribute):
            return node.attr == "frontmatter"
        if isinstance(node, ast.Call):
            return isinstance(node.func, ast.Name) and node.func.id == "parse_frontmatter"
        if isinstance(node, ast.BoolOp):
            return any(is_front(v) for v in node.values)
        if isinstance(node, ast.IfExp):
            return is_front(node.body) or is_front(node.orelse)
        return False

    while True:  # `x = front` makes x a frontmatter too
        before = len(tainted)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and is_front(node.value):
                tainted.update(t.id for t in node.targets if isinstance(t, ast.Name))
        if len(tainted) == before:
            break

    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    read: set[str] = set()
    problems: list[str] = []

    def key(node: ast.AST, where: ast.AST) -> None:
        got = lits(node)
        if got is None:
            problems.append(f"line {where.lineno}: key `{ast.unparse(node)}` is not a literal or a constant of literals")
        else:
            read.update(got & fields)

    def bad(where: ast.AST, why: str) -> None:
        problems.append(f"line {where.lineno}: `{ast.unparse(where)[:60]}` {why}")

    def unpacked_into_front(row: ast.Tuple, item: ast.AST) -> bool:
        """`[(kind, a.frontmatter, ...) for a in xs] + [...]` iterated by `for kind, front, ... in <that>`:
        the item sits in a row whose position the loop target names with a frontmatter name."""
        top: ast.AST = row
        while isinstance(parents.get(top), (ast.ListComp, ast.List, ast.BinOp)):
            top = parents[top]
        loop = parents.get(top)
        if not (isinstance(loop, (ast.For, ast.comprehension)) and loop.iter is top and isinstance(loop.target, ast.Tuple)):
            return False
        i = row.elts.index(item)
        return len(loop.target.elts) == len(row.elts) and isinstance(loop.target.elts[i], ast.Name) and loop.target.elts[i].id in tainted

    for node in ast.walk(tree):
        if not is_front(node) or isinstance(getattr(node, "ctx", None), (ast.Store, ast.Del)):
            continue
        up = parents.get(node)
        if up is not None and is_front(up) and isinstance(up, (ast.BoolOp, ast.IfExp)):
            continue  # the enclosing `fm or {}` is the one examined
        if isinstance(node, ast.Call) and not (isinstance(node.func, ast.Name) and node.func.id == "parse_frontmatter"):
            continue
        if isinstance(up, ast.Assign) and up.value is node:
            continue
        if isinstance(up, ast.Subscript) and up.value is node:
            key(up.slice, up)
        elif isinstance(up, ast.Attribute) and up.value is node:
            call = parents.get(up)
            if not (isinstance(call, ast.Call) and call.func is up):
                bad(up, "uses a mapping method without calling it")
            elif up.attr in {"get", "pop", "setdefault"}:
                if call.args and not any(isinstance(a, ast.Starred) for a in call.args):
                    key(call.args[0], call)
                else:
                    bad(call, "has no positional key")
            elif up.attr != "keys":
                bad(call, f"calls .{up.attr}(), which can read values under keys the finder cannot name")
        elif isinstance(up, ast.Compare) and any(isinstance(op, (ast.In, ast.NotIn)) for op in up.ops) and up.comparators[0] is node:
            key(up.left, up)
        elif isinstance(up, ast.Compare) and all(isinstance(op, (ast.Is, ast.IsNot)) for op in up.ops):
            continue
        elif isinstance(up, (ast.For, ast.comprehension)) and up.iter is node:
            continue
        elif isinstance(up, (ast.If, ast.While, ast.IfExp)) and up.test is node:
            continue
        elif isinstance(up, ast.UnaryOp) and isinstance(up.op, ast.Not):
            continue
        elif isinstance(up, ast.Call) and node in up.args and isinstance(up.func, ast.Name) and up.func.id in PASS_THROUGH:
            continue
        elif isinstance(up, ast.Tuple) and unpacked_into_front(up, node):
            continue
        elif isinstance(up, ast.keyword) and isinstance(parents.get(up), ast.Call) and getattr(parents[up].func, "id", "") in {"AgentDef", "SkillDef"}:
            continue
        elif isinstance(up, ast.Call) and node in up.args and getattr(up.func, "id", "") in {"AgentDef", "SkillDef"}:
            continue
        else:
            bad(up if up is not None else node, "passes the frontmatter on or reads it in a way the finder cannot follow")
    return read, problems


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
        elif isinstance(want, bool):
            if got is not want:
                out.append(f"{key}: {want!r} read as {got!r}")
        elif _squash(got) != _squash(_scalar(want)):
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


@functools.lru_cache(maxsize=None)
def observables(text: str) -> dict[str, bool]:
    """Which ways the reader can fail closed on this text."""
    errors = _check_errors(text)
    return {
        "parse": ck.parse_frontmatter(text) is None,
        "problems": bool(problems(text)),
        "tab": getattr(ck, "tab_indented", lambda _t: False)(text),
        "skills": not getattr(ck, "is_block_list", lambda _t, _k: True)(text, "skills"),
        "error": bool(errors),
        "_errors": errors,
    }


def problems(text: str) -> list[str]:
    return getattr(ck, "frontmatter_problems", lambda _t: [])(text)


def closed(text: str) -> bool:
    obs = observables(text)
    return obs["parse"] or obs["problems"] or obs["tab"] or obs["skills"] or obs["error"]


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
    if not diffs and not problems(text):
        return "agree", []
    diffs = diffs or problems(text)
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
        problems, used = [], set()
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
            elif verdict == "diverges":
                pattern = next((p for p in DIVERGENCE_PATTERNS if re.fullmatch(p, name)), None)
                if pattern is None:
                    problems.append(f"{name}: diverges and is not listed: {'; '.join(diffs)}")
                else:
                    used.add(pattern)
                    reason, observable = DIVERGENCE_PATTERNS[pattern]
                    obs = observables(CASES[name]["text"])
                    fired = any(observable.split(":", 1)[1] in e for e in obs["_errors"]) if observable.startswith("error:") else obs[observable]
                    if not fired:
                        problems.append(f"{name}: does not fail closed through '{observable}' ({reason}); observed {obs}")
            elif verdict != "agree" and verdict != "rejected":
                problems.append(f"{name}: {verdict}: {'; '.join(diffs)}")
        problems += [f"stale pattern {p}: it matches no diverging case" for p in DIVERGENCE_PATTERNS if p not in used]
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_consumed_keys_cover_what_the_rules_read(self) -> None:
        """A rule that starts reading a new key must be compared too: add it to CONSUMED. Every read of a parsed
        frontmatter (`fm`, `front`, `.frontmatter`, `parse_frontmatter(...)` and what they are assigned to) must
        name its key by a literal or by a name the finder resolves to literals; any other read, or passing the
        mapping on, is a problem here because the finder cannot see which key it reads."""
        source = Path(ck.__file__).read_text(encoding="utf-8")
        documented = set(getattr(ck, "AGENT_FIELDS", ())) | set(getattr(ck, "SKILL_FIELDS", ()))
        read, problems = frontmatter_reads(source, documented)
        self.assertEqual(problems, [], "check_kit reads frontmatter in a way this test cannot follow: " + "; ".join(problems))
        read |= set(getattr(ck, "PLUGIN_AGENT_IGNORED_FIELDS", ()))
        read |= set(getattr(ck, "TYPED_AGENT_FIELDS", ())) | set(getattr(ck, "TYPED_SKILL_FIELDS", ()))
        self.assertEqual(sorted(read - CONSUMED), [], "check_kit reads keys that CONSUMED lacks")

    def test_the_key_finder_sees_a_read_under_any_variable_name(self) -> None:
        """Red proof for the hole a4b9ef3 opened: values read through `front` and `known` were invisible."""
        snippet = 'def f(front, known):\n    a = front.get("effort")\n    b = front["maxTurns"]\n    c = "color" in front\n    d = known.get("zzz")\n'
        found, problems = frontmatter_reads(snippet, {"effort", "maxTurns", "color", "name"})
        self.assertEqual((sorted(found), problems), (["color", "effort", "maxTurns"], []))

    def test_the_key_finder_follows_or_flags_every_way_to_read_a_value(self) -> None:
        """Each snippet reads `paths` (or `shell`, `license`) without a string literal at the read. The finder
        must report the key (a constant or loop it resolves) or a problem (a key it cannot resolve)."""
        fields = {"paths", "shell", "license", "model"}
        resolved = {
            "loop over a literal tuple": 'for f in ("paths",):\n    front.get(f)\n',
            "module constant": 'K = "model"\nfront.get(K)\n',
            "constant tuple loop": 'KS = ("paths", "shell")\nfor f in KS:\n    front[f]\n',
            "frozenset constant": 'KS = frozenset({"paths"})\nfor f in sorted(KS):\n    front.get(f)\n',
            "pop": 'front.pop("paths")\n',
            "alias": 'x = front\nx.get("shell")\n',
            "or-default": '(fm or {}).get("license")\n',
            "frontmatter attribute": 'agent.frontmatter.get("paths")\n',
            "parse result": 'd = parse_frontmatter(t)\nd["paths"]\n',
            "membership": 'if "shell" in front:\n    pass\n',
        }
        for name, snippet in resolved.items():
            found, problems = frontmatter_reads(snippet, fields)
            self.assertTrue(found and not problems, f"{name}: found {found}, problems {problems}")
        flagged = {
            "helper function": 'val(front, "paths")\n',
            "getattr": 'getattr(front, "get")("shell")\n',
            "keyword key": 'front.get(key=name)\n',
            "items loop": 'for k, v in front.items():\n    if k == "license":\n        pass\n',
            "values": 'any(v for v in front.values())\n',
            "parameter as key": 'def r(front, name):\n    return front.get(name)\n',
            "unresolved loop": 'for f in names():\n    front.get(f)\n',
            "subscript by call": 'front[pick()]\n',
            "dict copy": 'dict(front)\n',
            "unpacked": 'g = {**front}\n',
            "stored in a list": 'rows = [front]\n',
            "bare method": 'g = front.get\ng("paths")\n',
            "dunder": 'front.__getitem__("paths")\n',
            "member of a nonliteral": 'if name in front:\n    pass\n',
        }
        for name, snippet in flagged.items():
            found, problems = frontmatter_reads(snippet, fields)
            self.assertTrue(problems, f"{name}: no problem reported (found {found})")

    def test_the_finder_flags_a_new_rule_with_a_loop_variable_key(self) -> None:
        """The mutation that passed the old finder: a rule `for field in ("paths",): front.get(field)` whose
        key it did not know. It is now read as `paths`, which CONSUMED must list."""
        source = Path(ck.__file__).read_text(encoding="utf-8")
        source += '\n\ndef extra(front):\n    for field in ("paths",):\n        if front.get(field) == "x":\n            pass\n'
        read, problems = frontmatter_reads(source, set(ck.SKILL_FIELDS))
        self.assertEqual(problems, [])
        self.assertIn("paths", read - CONSUMED)

    def test_consumed_keys_are_the_ones_check_kit_names(self) -> None:
        if not hasattr(ck, "RULE_KEYS"):
            self.skipTest("this reader has no RULE_KEYS")
        self.assertEqual(sorted(CONSUMED), sorted(ck.RULE_KEYS))

    def test_generator_covers_every_consumed_key(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        import gen_frontmatter_fixture as gen
        self.assertEqual(sorted(gen.CONSUMED_KEYS), sorted(CONSUMED))

    def test_bounds_have_one_reader(self) -> None:
        """tab_indented and parse_frontmatter go through the same bounds, so neither sees lines the other skips."""
        if not hasattr(ck, "frontmatter_lines"):
            self.skipTest("this reader has no frontmatter_lines")
        for name, case in CASES.items():
            text = case["text"]
            self.assertEqual(ck.frontmatter_lines(text) is None, ck.parse_frontmatter(text) is None, name)


if __name__ == "__main__":
    unittest.main()
