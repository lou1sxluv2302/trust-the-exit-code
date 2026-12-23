"""Regenerate tests/fixtures/frontmatter_yaml.json: what real YAML (PyYAML) makes of each frontmatter
case that tests/test_frontmatter_yaml.py feeds to the hand-written reader in check_kit.py.

Needs PyYAML (pip install pyyaml); nothing else does: the test only reads the committed JSON.

Usage: python scripts/gen_frontmatter_fixture.py          rewrite the fixture
       python scripts/gen_frontmatter_fixture.py --check  exit 1 if the fixture is stale
       python scripts/gen_frontmatter_fixture.py --fuzz N [--seed S] [--reader check_kit.py]   property check (CI: scripts/fuzz_if_reader_changed.py)

--fuzz writes N random one-file kits and holds check_kit to this: apply its rules to PyYAML's own reading
of the file (the same data written back in a form check_kit surely reads), and every ERROR that gives must
also be an ERROR for the original file, unless check_kit already refused the file as unsupported (an
"is not supported", missing-frontmatter, tab or skills-form ERROR). A file PyYAML rejects must get an ERROR.

The case list lives here, and the fixture carries each case's text too, so the test can tell a case
added here without regenerating (or a stale fixture entry) from a real disagreement.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "frontmatter_yaml.json"


def agent(*lines: str, eol: str = "\n", opener: str = "---", closer: str = "---", name: bool = True,
          body: str = "Body.") -> str:
    """An agent file: a valid name and description, then the case's own frontmatter lines."""
    head = ["name: probe", "description: An agent."] if name else []
    return eol.join([opener, *head, *lines, closer, "", body]) + eol


# (case name, file text). A name starting with "ok_" is meant to be valid YAML, "bad_" invalid, "beyond_"
# valid YAML that the reader deliberately handles differently; the fixture records what PyYAML says,
# these prefixes are only for people reading the list.
CASES: list[tuple[str, str]] = [
    # --- valid and equal -------------------------------------------------------------------
    ("ok_basic", agent("tools: Read, Grep", "skills:", "  - kit:alpha", "  - kit:beta")),
    ("ok_no_skills_key", agent("tools: Read")),
    ("ok_skills_null", agent("skills:", "tools: Read")),
    ("ok_skills_last_key", agent("tools: Read", "skills:", "  - kit:alpha")),
    ("ok_skills_last_key_null", agent("tools: Read", "skills:")),
    ("ok_skills_zero_indent", agent("skills:", "- kit:alpha", "- kit:beta", "tools: Read")),
    ("ok_skills_four_space_indent", agent("skills:", "    - kit:alpha", "    - kit:beta")),
    ("ok_skills_comment_after_key", agent("skills: # note", "  - kit:alpha")),
    ("ok_skills_comment_after_key_tab", agent("skills:\t# note", "  - kit:alpha")),
    ("ok_skills_comment_lines_and_blanks", agent("skills:", "  # first", "  - kit:alpha", "", "  # second", "  - kit:beta", "", "tools: Read")),
    ("ok_skills_quoted_items", agent("skills:", '  - "kit:alpha"', "  - 'kit:beta'")),
    ("ok_skills_quoted_item_with_hash", agent("skills:", '  - "kit:alpha # not a comment"')),
    ("ok_skills_repeated_key", agent("skills:", "  - kit:alpha", "tools: Read", "skills:", "  - kit:beta")),
    ("ok_skills_repeated_key_second_null", agent("skills:", "  - kit:alpha", "skills:")),
    ("ok_skills_empty_item_list_then_key", agent("skills:", "tools: Read")),
    ("ok_tools_block_list", agent("tools:", "  - Read", "  - Grep")),
    ("ok_tools_block_list_zero_indent", agent("tools:", "- Read", "- Grep")),
    ("ok_crlf", agent("tools: Read, Grep", "skills:", "  - kit:alpha", "  - kit:beta", eol="\r\n")),
    ("ok_crlf_comment_after_key", agent("skills: # note", "  - kit:alpha", eol="\r\n")),
    ("ok_quoted_scalars", agent('model: "inherit"', "color: 'blue'", 'tools: "Read, Grep"')),
    ("ok_quoted_scalar_with_hash_and_colon", agent('x-note: "a: b # c"')),
    ("ok_single_quote_escape", agent("x-note: 'it''s'")),
    ("ok_comment_line_at_top_and_blank_lines", agent("# a comment", "", "tools: Read", "", "# another", "model: sonnet")),
    ("ok_repeated_scalar_key", agent("model: sonnet", "model: opus")),
    ("ok_tab_inside_value", agent("tools: Read,\tGrep")),
    ("ok_tab_after_colon", agent("tools:\tRead")),
    ("ok_tab_trailing", agent("tools: Read\t")),
    ("ok_tab_in_body_only", agent("tools: Read", body="Body.\n\t- a tab indented line\n\tkey:\tvalue")),
    ("ok_nested_metadata", agent("metadata:", "  type: reference", "  tags:", "    - a", "    - b", "tools: Read")),
    ("ok_nested_metadata_last", agent("tools: Read", "metadata:", "  type: reference")),
    ("ok_description_comment", agent("model: sonnet", name=True).replace("description: An agent.", "description: # x")),
    ("beyond_description_trailing_comment", agent("tools: Read").replace("An agent.", "An agent. # trailing")),
    ("ok_hash_inside_scalar", agent("x-note: a#b")),
    ("ok_colon_inside_scalar", agent("x-note: a:b")),
    ("ok_key_with_dash_and_digit", agent("x-note-2: v")),
    ("ok_boolean_and_number_scalars", agent("background: true", "maxTurns: 5")),
    ("ok_opener_trailing_space", agent("tools: Read", opener="--- ")),
    ("ok_closer_trailing_space", agent("tools: Read", closer="--- ")),
    ("ok_skills_item_with_trailing_comment_free_space", agent("skills:", "  - kit:alpha  ")),
    # --- no frontmatter at all -------------------------------------------------------------
    ("ok_no_closing_rule", "---\nname: probe\ndescription: An agent.\ntools: Read\n\nBody.\n"),
    ("ok_empty_file", ""),
    ("ok_body_only", "Body.\n"),
    ("ok_hr_later_without_frontmatter", "# Title\n\nSome text.\n\n---\n\nMore text.\n"),
    ("ok_hr_later_with_key_lines", "# Title\n\n---\nname: probe\ndescription: An agent.\n---\n\nBody.\n"),
    ("ok_second_rule_is_a_rule", agent("tools: Read") + "\n---\n\nMore body.\n"),
    ("ok_unclosed_opener_then_rule_in_body_text", "---\nname: probe\n\ntext --- not a rule\n"),
    # --- invalid YAML ------------------------------------------------------------------------
    ("bad_skills_mapping", agent("skills:", "  kit:alpha: x")),
    ("bad_skills_mapping_two_keys", agent("skills:", "  a: 1", "  b: 2")),
    ("bad_skills_dash_no_space", agent("skills:", "  -kit:alpha")),
    ("bad_skills_dash_no_space_plain", agent("skills:", "  -item")),
    ("bad_skills_empty_quoted_string", agent("skills: ''")),
    ("bad_skills_empty_double_quoted_string", agent('skills: ""')),
    ("bad_skills_scalar", agent("skills: kit:alpha")),
    ("bad_skills_comma_string", agent("skills: kit:alpha, kit:beta")),
    ("bad_skills_mixed_item_indent_deeper", agent("skills:", "  - kit:alpha", "    - kit:beta")),
    ("bad_skills_mixed_item_indent_shallower", agent("skills:", "    - kit:alpha", "  - kit:beta")),
    ("bad_skills_mixed_item_indent_zero_then_two", agent("skills:", "- kit:alpha", "  - kit:beta")),
    ("bad_skills_item_continuation_line", agent("skills:", "  - kit:alpha", "    continued")),
    ("bad_skills_nested_list", agent("skills:", "  - - kit:alpha")),
    ("bad_skills_item_is_mapping", agent("skills:", "  - a: b")),
    ("bad_skills_scalar_then_item", agent("skills: kit:alpha", "  - kit:beta")),
    ("bad_skills_hash_without_space", agent("skills:#x", "  - kit:alpha")),
    ("bad_key_hash_without_space", agent("description:#x")),
    ("bad_key_hash_without_space_tools", agent("tools:#x")),
    ("bad_tab_indented_tools_items", agent("tools:", "\t- Read", "\t- TodoWrite")),
    ("bad_tab_indented_skills_items", agent("skills:", "\t- kit:alpha")),
    ("bad_tab_indented_key", agent("\ttools: Read")),
    ("bad_tab_after_space_indent", agent("skills:", " \t- kit:alpha")),
    ("bad_tab_indented_nested_metadata", agent("metadata:", "\ttype: reference")),
    ("bad_tab_indented_with_opener_space", agent("tools:", "\t- TodoWrite", opener="--- ")),
    ("bad_opener_four_dashes", agent("tools: Read", opener="----")),
    ("bad_opener_four_dashes_tab_items", agent("tools:", "\t- TodoWrite", opener="----")),
    ("bad_opener_dashes_word", agent("tools: Read", opener="---x")),
    ("bad_opener_with_content", agent("tools: Read", opener="--- tools: Read")),
    ("bad_closer_four_dashes", agent("tools: Read", closer="----")),
    ("bad_text_after_inline_comment", agent("tools: Read").replace("An agent.", "An agent. # note\n  more")),
    ("bad_text_after_comment_line", agent("tools: Read").replace("An agent.", "An agent.\n  # note\n  more")),
    ("ok_block_scalar_literal_keeps_lines", agent("tools: Read").replace("description: An agent.", "description: |\n  one\n  two\n\n  three")),
    ("ok_block_scalar_folded_blank_line", agent("tools: Read").replace("description: An agent.", "description: >-\n  one\n  two\n\n  three")),
    ("bad_duplicate_colon_value", agent("tools: Read: Grep")),
    ("bad_unclosed_quote", agent('x-note: "oops')),
    ("bad_unclosed_flow_list", agent("skills: [a, b")),
    ("bad_bare_text_line", agent("tools: Read", "not a mapping line")),
    ("bad_item_before_any_key", "---\n- a\n- b\nname: probe\ndescription: An agent.\n---\n\nBody.\n"),
    ("bad_crlf_tab_indented", agent("tools:", "\t- TodoWrite", eol="\r\n")),
    ("bad_tab_indent_before_dash_and_tab_after", agent("skills:", "\t-\tkit:alpha")),
    # --- valid YAML beyond the subset the reader supports -----------------------------------
    ("beyond_skills_flow_list", agent("skills: [kit:alpha, kit:beta]")),
    ("beyond_skills_flow_list_empty", agent("skills: []")),
    ("beyond_skills_null_word", agent("skills: null")),
    ("beyond_skills_null_tilde", agent("skills: ~")),
    ("beyond_skills_anchor", agent("skills: &s", "  - kit:alpha")),
    ("beyond_skills_tag", agent("skills: !!seq", "  - kit:alpha")),
    ("beyond_skills_item_anchor", agent("skills:", "  - &a kit:alpha")),
    ("beyond_skills_item_tag", agent("skills:", "  - !!str kit:alpha")),
    ("beyond_skills_item_comment", agent("skills:", "  - kit:alpha # note", "  - kit:beta")),
    ("beyond_skills_item_multiline_plain", agent("skills:", "  - kit:alpha", "    kit:beta")),
    ("beyond_skills_item_empty", agent("skills:", "  -", "  - kit:alpha")),
    ("beyond_skills_item_null", agent("skills:", "  - ~")),
    ("beyond_description_multiline_plain", agent("tools: Read").replace("An agent.", "An agent\n  that goes on.")),
    ("beyond_description_folded_block", agent("tools: Read").replace("description: An agent.", "description: >\n  An agent\n  that goes on.")),
    ("beyond_description_literal_block", agent("tools: Read").replace("description: An agent.", "description: |\n  An agent\n  that goes on.")),
    ("beyond_description_quoted_multiline", agent("tools: Read").replace("description: An agent.", 'description: "An agent\n  that goes on."')),
    ("beyond_tools_flow_list", agent("tools: [Read, Grep]")),
    ("beyond_tools_item_comment", agent("tools:", "  - Read # note", "  - Grep")),
    ("beyond_tools_scalar_comment_disabled_tool", agent("tools: Read, TodoWrite # note")),
    ("beyond_tools_item_comment_disabled_tool", agent("tools:", "  - Read", "  - TodoWrite # note")),
    ("beyond_isolation_trailing_comment", agent("memory: project", "isolation: worktree # note")),
    ("beyond_user_only_trailing_comment", "---\nname: probe\ndescription: A skill.\ndisable-model-invocation: true # note\n---\n\nBody.\n"),
    ("beyond_description_block_scalar_read_only", agent("tools: Read").replace("description: An agent.", "description: >\n  A read-only agent.")),
    ("beyond_scalar_null", agent("model: null")),
    ("beyond_scalar_tilde", agent("model: ~")),
    ("beyond_scalar_anchor_alias", agent("model: &m sonnet", "x-alias: *m")),
    ("beyond_scalar_tag", agent("model: !!str sonnet")),
    ("beyond_scalar_trailing_comment", agent("model: sonnet # note")),
    ("beyond_scalar_double_quoted_escape", agent('x-note: "a\\tb"')),
    ("beyond_quoted_key", agent('"tools": Read')),
    ("beyond_flow_mapping_value", agent("x-note: {a: 1}")),
    ("beyond_explicit_document_end", agent("tools: Read", closer="...")),
]


# Every key a rule reads (tests/test_frontmatter_yaml.py CONSUMED, which a test ties to check_kit).
CONSUMED_KEYS = [
    "name", "description", "tools", "disallowedTools", "skills", "memory", "isolation",
    "disable-model-invocation", "hooks", "mcpServers", "permissionMode", "initialPrompt",
    "effort", "color", "maxTurns", "background", "context", "agent", "user-invocable",
    "allowed-tools", "disallowed-tools", "readonly", "is_background",
]
# What can start a value or a list item: every YAML indicator, a block-scalar header with and without
# its own text, and the quotes. PyYAML decides which of them are valid.
INDICATOR_VALUES = {
    "at": "@x", "backtick": "`x", "percent": "%x", "close_square": "]x", "close_curly": "}x", "comma": ",x",
    "pipe_text": "|x", "gt_text": ">x", "gt_space_text": "> text", "pipe_space_text": "| text",
    "pipe": "|", "gt": ">", "question_space": "? x", "question_word": "?x", "dash": "-", "dash_space": "- ",
    "dash_word": "-x", "colon_space": ": x", "colon_word": ":x", "open_square": "[x]", "open_curly": "{a: b}",
    "anchor": "&a x", "alias": "*a", "tag": "!t x", "quote_single": "'q'", "quote_double": '"q"',
    "comment": "# note", "plain": "word", "tab_separated": "\tword",
    "dash_tab": "-\tx", "question_tab": "?\tx", "colon_tab": ":\tx",
}
NEXT_LINE_VALUES = {"plain": "Read, Glob", "single": "'Read, Glob'", "double": '"Read, Glob"', "null": "null", "tilde": "~", "bool": "yes", "plain_comment": "Read # c"}
BOOL_WORDS = [
    "yes", "Yes", "YES", "no", "No", "NO", "on", "On", "ON", "off", "Off", "OFF", "true", "True", "TRUE",
    "false", "False", "FALSE", "y", "Y", "n", "N", "yEs", "oN", "yes please", "'yes'", '"off"',
]
CONTROL_CHARS = {
    "x01": "\x01", "x08": "\x08", "x0b": "\x0b", "x0c": "\x0c", "x1b": "\x1b", "x1f": "\x1f", "x7f": "\x7f",
    "x80": "\x80", "x85": "\x85", "x9f": "\x9f", "u2028": "\u2028", "u2029": "\u2029", "ufeff": "\ufeff",
}
NULL_VALUES = {
    "null": "null", "tilde": "~", "Null": "Null", "NULL": "NULL", "mixed_case_string": "nuLL",
    "null_comment": "null # c", "null_trailing_blank": "null ", "null_then_text": "null more",
}
MAPPINGS = {
    "valid": ["  a: b", "  c:", "    d: e"],
    "broken_double_colon": ["  a: b", "  c: d: e"],
    "broken_item_after_mapping": ["  a: b", "  - c"],
    "broken_bare_line": ["  a: b", " bad"],
    "broken_bare_text": ["  a: b", "  bare text"],
    "broken_unclosed_quote": ["  a: 'b"],
    "broken_indicator_value": ["  a: @b"],
    "deeper_is_continuation": ["  a: b", "    deeper"],
}


BLOCK_HEADERS = ["|", ">", "|-", "|2"]
BLOCK_BLANKS = [0, 2, 4]  # spaces on a blank line before the first text line
BLOCK_INDENTS = [2, 3]


def keyed(key: str, *lines: str) -> str:
    """An agent with a valid name and description, except where `key` is the one under test."""
    base = [l for l in ("name: probe", "description: An agent.") if not l.startswith(key + ":")]
    return "\n".join(["---", *base, *lines, "---", "", "Body."]) + "\n"


def generated() -> list[tuple[str, str]]:
    """For every key a rule reads: each indicator as the first character of a value and of a list item,
    the null spellings, the boolean words, control characters, a value on the line after the key, and a
    valid and a broken nested mapping. The test classifies them all."""
    out: list[tuple[str, str]] = []
    for key in CONSUMED_KEYS:
        for label, value in INDICATOR_VALUES.items():
            out.append((f"gen_{key}_value_{label}", keyed(key, f"{key}: {value}")))
            out.append((f"gen_{key}_item_{label}", keyed(key, f"{key}:", f"  - {value}")))
        for label, value in NULL_VALUES.items():
            out.append((f"gen_{key}_null_{label}", keyed(key, f"{key}: {value}")))
        for label, rows in MAPPINGS.items():
            out.append((f"gen_{key}_map_{label}", keyed(key, f"{key}:", *rows)))
        for header in BLOCK_HEADERS:
            for blank in BLOCK_BLANKS:
                for indent in BLOCK_INDENTS:
                    name = f"gen_{key}_block_{header.replace('|', 'pipe').replace('>', 'gt').replace('-', 'strip')}_b{blank}_i{indent}"
                    out.append((name, keyed(key, f"{key}: {header}", " " * blank, " " * indent + "Read, Glob", " " * indent + "more")))
        for label, value in NEXT_LINE_VALUES.items():
            out.append((f"gen_{key}_nextline_{label}", keyed(key, f"{key}:", f"  {value}")))
        out.append((f"gen_{key}_plain_then_zero_indent_items", keyed(key, f"{key}: Read", "- Bash")))
        out.append((f"gen_{key}_empty_then_text_then_items", keyed(key, f"{key}:", "  Read", "- Bash")))
        for label, word in enumerate(BOOL_WORDS):
            out.append((f"gen_{key}_bool_{label}", keyed(key, f"{key}: {word}")))
            out.append((f"gen_{key}_boolitem_{label}", keyed(key, f"{key}:", f"  - {word}")))
        for label, char in CONTROL_CHARS.items():
            out.append((f"gen_{key}_ctrl_{label}", keyed(key, f"{key}: Read{char}Grep")))
            out.append((f"gen_{key}_ctrlitem_{label}", keyed(key, f"{key}:", f"  - Read{char}Grep")))
    for label, rows in MAPPINGS.items():
        out.append((f"gen_metadata_map_{label}", keyed("metadata", "metadata:", *rows)))
    out.append(("gen_tools_map_disabled_tool", keyed("tools", "tools:", "  TodoWrite: true", "  Bash: true")))
    return out


CASES += generated()
CASES += [
    ("ok_hash_inside_a_value_is_text", agent("tools: Read#notes, Bash")),
    ("ok_block_scalar_explicit_indent", agent("tools: Read").replace("description: An agent.", "description: |2\n   read-only agent")),
    ("ok_block_scalar_explicit_indent_chomp", agent("tools: Read").replace("description: An agent.", "description: >2-\n   read-only agent")),
    ("ok_block_scalar_chomp_then_indent", agent("tools: Read").replace("description: An agent.", "description: |+1\n  read-only agent")),
    ("beyond_quoted_multiline_blank_line", agent("tools: Read").replace("description: An agent.", "description: 'a\n\n  b'")),
    ("beyond_quoted_multiline_two_blank_lines", agent("tools: Read").replace("description: An agent.", 'description: "a\n\n\n  b"')),
]


# --- property check: check_kit's ERRORs on the file must cover the ERRORs YAML's reading would give ----
CLOSED_MARKERS = ("is not supported", "missing YAML frontmatter", "indented with a tab", "skills must be a YAML block list")
CLOSED_SQUASHED = tuple(re.sub(r"\s+", "", marker) for marker in CLOSED_MARKERS)  # errors() compares without whitespace
FUZZ_VALUES = (
    list(INDICATOR_VALUES.values()) + list(NULL_VALUES.values()) + BOOL_WORDS + [
        "Read, Grep", "Read, Bash", "Read, TodoWrite", "Read, TodoWrite # note", "Read#notes, Bash", "TodoWrite",
        "worktree", "worktree # c", "'worktree'", '"worktree"', "project", "true", "false", "An agent.",
        "A read-only reviewer.", "> A read-only reviewer.", "kit:alpha", "kit:beta", "'kit:beta'", "alpha", "probe",
        "Read: Grep", "a b: c", "'unclosed", '"unclosed', "@x", "[kit:beta]", "{a: b}", "&a x", "*a", "!!str x",
    ]
)
SENSITIVE_KEYS = ["tools", "tools", "tools", "isolation", "memory", "disable-model-invocation", "description", "disallowedTools", "skills"]
FUZZ_KEYS = CONSUMED_KEYS + ["model", "metadata", "x-note"]


COMMON_VALUES = [
    "Read, Grep", "Read, Bash", "Read, TodoWrite", "Read, TodoWrite # note", "TodoWrite", "worktree", "worktree # c",
    "'worktree'", "project", "true", "yes", "off", "null", "~", "An agent.", "A read-only reviewer.", "kit:alpha",
    "kit:beta", "'kit:beta'", "alpha", "probe", "'Read, Glob, Bash'", '"Read, Bash"', "word", "probe # c",
]


def _pick(rng) -> str:
    return rng.choice(COMMON_VALUES) if rng.random() < 0.75 else rng.choice(FUZZ_VALUES)


def _fuzz_entry(rng, key: str) -> list[str]:
    """Lines for one key, from the forms an author (or a mistake) might write."""
    value = _pick(rng)
    shape = rng.choice([0, 0, 0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 13])
    if shape == 0:
        return [f"{key}: {value}"]
    if shape == 1:
        return [f"{key}:"]
    if shape == 2:
        return [f"{key}:", *[f"{rng.choice(['  ', '', '    '])}- {_pick(rng)}" for _ in range(rng.randint(1, 3))]]
    if shape == 3:
        return [f"{key}:", f"  {value}"]
    if shape == 4:
        return [f"{key}: {value}", f"  {_pick(rng)}"]
    if shape == 5:
        return [f"{key}: {value}", f"- {_pick(rng)}"]
    if shape == 6:
        blank = [" " * rng.randint(0, 5)] if rng.random() < 0.5 else []
        pad = " " * rng.choice([1, 2, 3])
        return [f"{key}: {rng.choice(['>', '|', '>-', '|+', '|2', '>1'])}", *blank, f"{pad}{value}", f"{pad}{_pick(rng)}"]
    if shape == 7:
        return [f"{key}:", *[f"  {rng.choice(['a', 'TodoWrite', 'Bash'])}: {_pick(rng)}" for _ in range(rng.randint(1, 3))]]
    if shape == 8:
        tail = rng.choice(["", " # c", "\t", "\x01", "\x7f", "\x0c"])
        return [f"{key}: {value}{tail}"]
    if shape == 9:
        return [f"{key}: '{_pick(rng)}'"]
    if shape == 10:
        quoted = _pick(rng)
        return [f'{key}: "{quoted}"']
    if shape == 11:
        lead = rng.choice(["\t", " "])
        return [f"{lead}{key}: {value}"]
    if shape == 12:
        return [f"{key}:", f"\t- {value}"]
    return [f"{key}: {value}"]


def _canonical(data: dict) -> str | None:
    """PyYAML's reading of a frontmatter, written back in the plain form check_kit reads exactly; None
    if it holds a value check_kit cannot hold (a nested mapping), which the differential test covers."""
    lines = []
    for key, value in data.items():
        key = str(key)
        if not re.fullmatch(r"[A-Za-z][\w-]*", key):
            return None
        if value is None:
            lines.append(f"{key}:")
        elif isinstance(value, bool):
            lines.append(f"{key}: {'true' if value else 'false'}")
        elif isinstance(value, (int, float)):
            lines.append(f"{key}: {value}")
        elif isinstance(value, str):
            lines.append(f"{key}: '" + " ".join(value.split()).replace("'", "''") + "'")
        elif isinstance(value, list) and all(isinstance(v, (str, int, float)) and not isinstance(v, bool) for v in value):
            lines.append(f"{key}:")
            lines += ["  - '" + " ".join(str(v).split()).replace("'", "''") + "'" for v in value]
        else:
            return None
    return "\n".join(["---", *lines, "---", "", "Body."]) + "\n"


def fuzz(count: int, seed: int, reader: str = "") -> int:
    import random
    import tempfile
    import yaml

    if reader:
        import importlib.util
        spec = importlib.util.spec_from_file_location("check_kit_under_test", reader)
        check_kit = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = check_kit
        spec.loader.exec_module(check_kit)
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import check_kit

    rng = random.Random(seed)
    base = {
        "plugins/kit/.claude-plugin/plugin.json": json.dumps({"name": "kit"}),
        "plugins/kit/skills/alpha/SKILL.md": "---\nname: alpha\ndescription: Does a thing.\n---\n\nBody.\n",
        "plugins/kit/skills/beta/SKILL.md": "---\nname: beta\ndescription: Does a thing.\n---\n\nBody.\n",
        "plugins/kit/agents/probe.md": "---\nname: probe\ndescription: An agent.\ntools: Read\n---\n\nBody.\n",
        "plugins/kit/external-skills.txt": "# external\n",
        "plugins/kit/agents/consumer.md": "---\nname: consumer\ndescription: An agent.\ntools: Read\nskills:\n  - kit:alpha\n  - kit:beta\n---\n\nBody.\n",
    }
    stats = {"trees": 0, "yaml_rejected": 0, "yaml_expected_errors": 0, "skipped_canonical": 0, "failures": 0}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def errors(files: dict[str, str]) -> set[str]:
            for rel, text in {**base, **files}.items():
                path = root / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "w", encoding="utf-8", newline="") as fh:
                    fh.write(text)
            # whitespace removed: a block scalar keeps its line breaks, the canonical form does not
            return {re.sub(r"\s+", "", f"{f.path}: {f.message}") for f in check_kit.check(root) if f.level == "ERROR"}

        clean = errors({})
        if clean:  # the harness is only meaningful if an untouched tree has no ERROR of its own
            print(f"the base tree is not clean: {sorted(clean)}")
            return 2
        for index in range(count):
            as_skill = rng.random() < 0.3
            name = "beta" if as_skill else "probe"
            rel = f"plugins/kit/skills/{name}/SKILL.md" if as_skill else f"plugins/kit/agents/{name}.md"
            lines = [] if rng.random() < 0.1 else [f"name: {name}"]
            if rng.random() < 0.95:
                lines.append(rng.choice(["description: An agent.", "description: A read-only reviewer."]))
            if rng.random() < 0.35:  # a read-only agent with one sensitive entry: where a misread hides a rule
                lines = [f"name: {name}", "description: A read-only reviewer."]
            for _ in range(1 if rng.random() < 0.35 else rng.randint(1, 3)):
                lines += _fuzz_entry(rng, rng.choice(SENSITIVE_KEYS) if rng.random() < 0.6 else rng.choice(FUZZ_KEYS))
            eol = rng.choice(["\n", "\n", "\r\n"])
            text = eol.join(["---", *lines, "---", "", "Body."]) + eol
            stats["trees"] += 1
            got = errors({rel: text})
            own = {e for e in got if e.startswith(re.sub(r"\s+", "", rel))}  # the fuzzed file's own ERRORs
            try:
                loaded = next(iter(yaml.load_all(text, yaml.CSafeLoader)), None)
            except yaml.YAMLError:
                stats["yaml_rejected"] += 1
                if not own:
                    stats["failures"] += 1
                    print(f"FAIL tree {index} (seed {seed}): PyYAML rejects the file and check_kit reports nothing\n{text!r}")
                continue
            if not isinstance(loaded, dict):
                continue
            canonical = _canonical(loaded)
            if canonical is None:
                stats["skipped_canonical"] += 1
                continue
            want = errors({rel: canonical})
            if want:
                stats["yaml_expected_errors"] += 1
            missing = {e for e in want if e not in got}
            if missing and not any(marker in e for e in own for marker in CLOSED_SQUASHED):
                stats["failures"] += 1
                print(f"FAIL tree {index} (seed {seed}): YAML's reading gives {sorted(missing)} that check_kit does not report\n{text!r}")
    print(f"fuzz seed {seed}: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
    return 1 if stats["failures"] else 0


def yaml_view(text: str, loader_name: str) -> dict:
    """What PyYAML makes of the frontmatter of `text`: its first YAML document, if the file opens with
    a `---` line. SafeLoader is the pure-Python scanner; CSafeLoader is libyaml's, which follows the
    YAML spec where the pure one is stricter (it rejects a tab inside a value)."""
    import yaml  # PyYAML: only this script needs it

    if not text.startswith("---"):
        return {"status": "none"}
    try:
        loaded = next(iter(yaml.load_all(text, getattr(yaml, loader_name))), None)
    except yaml.YAMLError as exc:
        return {"status": "error", "error": type(exc).__name__}
    if isinstance(loaded, dict):
        return {"status": "mapping", "value": {str(k): _jsonable(v) for k, v in loaded.items()}}
    return {"status": "other", "type": type(loaded).__name__}


def _jsonable(value: object) -> object:
    if isinstance(value, dict):
        return {"__mapping__": {str(k): _jsonable(v) for k, v in value.items()}}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return {"__other__": type(value).__name__}


def build() -> dict:
    import yaml

    if not yaml.__with_libyaml__:
        raise RuntimeError("this PyYAML has no libyaml (CSafeLoader); install a build that has it")
    names = [name for name, _ in CASES]
    if len(set(names)) != len(names):
        raise RuntimeError("duplicate case names in CASES")
    return {
        "pyyaml_version": yaml.__version__,
        "regenerate": "python scripts/gen_frontmatter_fixture.py",
        "cases": {
            name: {"text": text, "libyaml": yaml_view(text, "CSafeLoader"), "pure": yaml_view(text, "SafeLoader")}
            for name, text in CASES
        },
    }


def render(data: dict) -> str:
    return json.dumps(data, indent=1, ensure_ascii=True, sort_keys=False) + "\n"


def run_main(argv: list[str]) -> int:
    if "--fuzz" in argv:
        try:
            count = int(argv[argv.index("--fuzz") + 1])
            seed = int(argv[argv.index("--seed") + 1]) if "--seed" in argv else 0
            reader = argv[argv.index("--reader") + 1] if "--reader" in argv else ""
            return fuzz(count, seed, reader)
        except ImportError:
            print("PyYAML is required: pip install pyyaml", file=sys.stderr)
            return 2
    try:
        data = build()
    except ImportError:
        print("PyYAML is required to regenerate the fixture: pip install pyyaml", file=sys.stderr)
        return 2
    out = render(data)
    if "--check" in argv:
        current = FIXTURE.read_text(encoding="utf-8") if FIXTURE.exists() else ""
        if current != out:
            print(f"{FIXTURE} is stale: run python scripts/gen_frontmatter_fixture.py", file=sys.stderr)
            return 1
        return 0
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    with open(FIXTURE, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(out)
    cases = data["cases"].values()
    lib = sum(1 for c in cases if c["libyaml"]["status"] == "error")
    pure = sum(1 for c in cases if c["pure"]["status"] == "error")
    print(f"wrote {FIXTURE.name}: {len(data['cases'])} cases; PyYAML {data['pyyaml_version']} rejects {lib} (libyaml) / {pure} (pure Python)")
    return 0


def main(argv: list[str]) -> int:
    try:
        if sys.stderr is None:  # print(file=None) would write the messages to stdout
            sys.stderr = open(os.devnull, "w", encoding="utf-8")
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):  # not None, and not a test's StringIO
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        return run_main(argv)
    except Exception as error:  # 1 means the fixture is stale or the fuzz failed; anything unexpected is "could not run"
        print(f"gen_frontmatter_fixture: internal error: {type(error).__name__}: {' '.join(str(error).split())}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
