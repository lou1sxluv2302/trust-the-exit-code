"""Regenerate tests/fixtures/frontmatter_yaml.json: what real YAML (PyYAML) makes of each frontmatter
case that tests/test_frontmatter_yaml.py feeds to the hand-written reader in check_kit.py.

Needs PyYAML (pip install pyyaml); nothing else does: the test only reads the committed JSON.

Usage: python scripts/gen_frontmatter_fixture.py          rewrite the fixture
       python scripts/gen_frontmatter_fixture.py --check  exit 1 if the fixture is stale

The case list lives here, and the fixture carries each case's text too, so the test can tell a case
added here without regenerating (or a stale fixture entry) from a real disagreement.
"""
from __future__ import annotations

import json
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


def keyed(key: str, *lines: str) -> str:
    """An agent with a valid name and description, except where `key` is the one under test."""
    base = [l for l in ("name: probe", "description: An agent.") if not l.startswith(key + ":")]
    return "\n".join(["---", *base, *lines, "---", "", "Body."]) + "\n"


def generated() -> list[tuple[str, str]]:
    """For every key a rule reads: each indicator as the first character of a value and of a list item,
    the null spellings, and a valid and a broken nested mapping. The test classifies them all."""
    out: list[tuple[str, str]] = []
    for key in CONSUMED_KEYS:
        for label, value in INDICATOR_VALUES.items():
            out.append((f"gen_{key}_value_{label}", keyed(key, f"{key}: {value}")))
            out.append((f"gen_{key}_item_{label}", keyed(key, f"{key}:", f"  - {value}")))
        for label, value in NULL_VALUES.items():
            out.append((f"gen_{key}_null_{label}", keyed(key, f"{key}: {value}")))
        for label, rows in MAPPINGS.items():
            out.append((f"gen_{key}_map_{label}", keyed(key, f"{key}:", *rows)))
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
    ("ok_quoted_multiline_blank_line", agent("tools: Read").replace("description: An agent.", "description: 'a\n\n  b'")),
    ("ok_quoted_multiline_two_blank_lines", agent("tools: Read").replace("description: An agent.", 'description: "a\n\n\n  b"')),
]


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
        raise SystemExit("this PyYAML has no libyaml (CSafeLoader); install a build that has it")
    names = [name for name, _ in CASES]
    if len(set(names)) != len(names):
        raise SystemExit("duplicate case names in CASES")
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


def main(argv: list[str]) -> int:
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


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
