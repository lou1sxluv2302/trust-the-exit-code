"""Deterministic checks for trust-the-exit-code. Stdlib only.

Usage: python scripts/check_kit.py [repo_root]
Exit code 1 if any ERROR. WARN lines do not fail the run.
Each rule has a must-fail test in tests/test_check_kit.py.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from git_env import run_git  # noqa: E402
except ImportError:  # a copy of this file outside scripts/ (KIT_CHECK_PATH=<copy> python -m unittest tests.test_frontmatter_yaml): use the repo's helper
    sys.path.append(str(Path.cwd() / "scripts"))
    from git_env import run_git  # noqa: E402

PLUGIN_DIR = Path("plugins/kit")
PLUGIN_NAME = "kit"
MAX_PRELOADED_SKILLS = 32

# Terms from the project this kit was extracted from. Case-sensitive, whole token.
# Never committed (the list itself would disclose them): one per line in the gitignored
# .leaked-terms file, or newline-separated in the KIT_LEAKED_TERMS environment variable (a CI secret).
LEAKED_TERMS_FILE = ".leaked-terms"
LEAKED_TERMS_ENV = "KIT_LEAKED_TERMS"
LEAK_SCOPES = [Path(".")]  # everything that gets published, minus SKIP_DIRS and the terms file

KNOWN_TOOLS = {
    "Read", "Write", "Edit", "Glob", "Grep", "Bash", "PowerShell", "WebSearch",
    "WebFetch", "Skill", "AskUserQuestion", "NotebookEdit", "Agent",
    "TaskCreate", "TaskGet", "TaskList", "TaskUpdate",
}
# Valid names that Claude Code no longer provides by default: listing one gives the agent nothing.
DISABLED_TOOLS = {
    "TodoWrite": "disabled by default in favor of TaskCreate, TaskGet, TaskList, TaskUpdate",
}
# Tools that write files. An agent that calls itself read-only must deny them in disallowedTools:
# `memory` re-adds Write and Edit, and they work outside the memory directory (docs, 2026-12-10).
WRITE_TOOLS = {"Write", "Edit"}
# A shell can write anything, and Claude Code ignores command patterns in an agent's `tools` and
# turns `disallowedTools: Bash(x)` into no Bash at all (tested 2026-12-10). So a read-only agent has none.
SHELL_TOOLS = {"Bash", "PowerShell"}
READ_ONLY_RE = re.compile(r"\bread-only\b", re.I)
# Silently ignored by Claude Code for plugin-shipped agents, so declaring them is a bug.
PLUGIN_AGENT_IGNORED_FIELDS = {"hooks", "mcpServers", "permissionMode", "initialPrompt"}
# Agent frontmatter fields. Source: https://code.claude.com/docs/en/sub-agents (frontmatter table),
# read 2026-12-19, Claude Code 2.1.353. Claude Code ignores any other key without an error.
AGENT_FIELDS = frozenset({
    "name", "description", "tools", "disallowedTools", "model", "permissionMode", "maxTurns",
    "autoCompactWindow", "skills", "mcpServers", "hooks", "memory", "background", "omitClaudeMd",
    "effort", "isolation", "color", "initialPrompt", "experimental",
    # Grok Build desktop subagent fields (https://docs.grok.com/build/agents-window/subagents, "Subagent files",
    # read 2026-12-22): `readonly` limits writes, `is_background` runs the subagent in the background. Claude Code
    # ignores both, so a kit agent can carry them for Grok without changing anything here.
    "readonly", "is_background",
})
GROK_BOOL_AGENT_FIELDS = ("readonly", "is_background")
# Skill (SKILL.md) frontmatter fields. Source: https://code.claude.com/docs/en/skills (frontmatter table),
# read 2026-12-19, Claude Code 2.1.353. Claude Code ignores any other key without an error.
SKILL_FIELDS = frozenset({
    "name", "description", "when_to_use", "argument-hint", "arguments", "disable-model-invocation",
    "user-invocable", "allowed-tools", "disallowed-tools", "model", "effort", "context", "agent",
    "background", "hooks", "paths", "shell", "metadata", "license", "compatibility",
})
# Values the docs pin (same two pages, same date): agent `color`, `effort` (agents and skills), skill `context`.
AGENT_COLORS = ("red", "blue", "green", "yellow", "purple", "orange", "pink", "cyan")
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")
SKILL_CONTEXTS = ("fork",)
BOOL_WORDS = {"true": True, "yes": True, "on": True, "1": True, "false": False, "no": False, "off": False, "0": False}

EM_DASH = "\u2014"
# Local, untracked state (agent memory, caches): never part of the published kit.
SKIP_DIRS = {".git", ".claude", ".upstream-cache", "__pycache__"}
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
KIT_REF_RE = re.compile(r"(?<![\w-])" + PLUGIN_NAME + r":([a-z0-9][a-z0-9-]*)")


@dataclass(frozen=True)
class Finding:
    level: str  # ERROR | WARN
    path: str
    message: str

    def __str__(self) -> str:
        return f"{self.level} {self.path}: {self.message}"


# A block-list item: spaces only (YAML forbids tabs in indentation), zero indent allowed, as in
# YAML a list may sit at the same indent as its key.
BLOCK_ITEM_RE = re.compile(r"^ *-[ \t]+(\S.*)$")
KEY_RE = re.compile(r"^([A-Za-z][\w-]*):[ \t]*(.*)$")


def _key_value(pair: re.Match[str]) -> str:
    """The value after `key:`, with a whole-value YAML comment (`key: # note`) read as empty.
    YAML starts a comment only after whitespace, so `key:#x` keeps `#x` as its value."""
    value = pair.group(2).rstrip()
    after_space = pair.start(2) > pair.end(1) + 1
    return "" if value.startswith("#") and after_space else value


def _split_lines(text: str) -> list[str]:
    """Split on the line breaks YAML knows (LF, CRLF, CR) only: str.splitlines also splits on form feed
    and other separators, which would hide a control character from the reader."""
    return re.split(r"\r\n|\r|\n", text)


def frontmatter_lines(text: str) -> list[str] | None:
    """The lines between the opening `---` and the closing `---` line, or None if there is no
    frontmatter. Both lines are exactly `---` (a `----` or `--- ` opener is not accepted: YAML
    tools disagree on it). The one reader of the bounds: every frontmatter parser here goes through it."""
    if not text.startswith("---"):
        return None
    lines = _split_lines(text)
    if lines[0] != "---":
        return None
    try:
        end = lines[1:].index("---") + 1
    except ValueError:
        return None
    return lines[1:end]


def tab_indented(text: str) -> bool:
    """True if a frontmatter line is indented with a tab. YAML forbids it, and parse_frontmatter
    would drop the line silently (a tab-indented tools item would escape every tools rule)."""
    return any("\t" in raw[: len(raw) - len(raw.lstrip())] for raw in frontmatter_lines(text) or [])


def parse_frontmatter(text: str) -> dict[str, object] | None:
    """Parse the YAML subset used by agents and skills: plain, quoted and block (| >) scalars,
    comments, block lists. Anything else is left to `frontmatter_problems`, which reports it."""
    lines = frontmatter_lines(text)
    return None if lines is None else _read(lines)[0]


def frontmatter_problems(text: str) -> list[str]:
    """One message per frontmatter line the reader does not understand, so nothing is dropped silently."""
    if not text.startswith("---"):
        return []
    first = _split_lines(text)[0]
    if first != "---":
        return [f"frontmatter line 1: {first!r} is not supported (the opener must be exactly ---)"]
    lines = frontmatter_lines(text)
    return [] if lines is None else _read(lines)[1]


# Reader grammar (moved from the CLAUDE.md rules table, 2026-12-20):
# | The frontmatter reader takes exactly this: a bare key (`[A-Za-z][\w-]*`) with a space after the colon; a value that
# fits on the key line, plain or quoted (no multi-line plain or quoted scalar), with `#` comments; a `\|` or `>` block
# scalar (header with optional chomping and indent digit); a block list of one-line items; and, under a key no rule
# reads (such as `metadata:`), a nested mapping whose every line is itself one of these. The YAML 1.1 words `null`,
# `Null`, `NULL`, `~` read as null and `yes/no/on/off/true/false` (as `yes`, `Yes`, `YES`, and so on, as PyYAML resolves
# them) as booleans, for every key, so `disable-model-invocation: yes` is true; as a list item they are an ERROR.
# Everything else is an ERROR naming the line and the reason, never a silent drop: a value on the line after the key, a
# continuation line, a zero-indent `- ` after a plain value, flow lists and mappings, anchors, tags, aliases, a value or
# item that starts with a YAML indicator, a quoted key, `key:#x`, `a: b: c`, an unclosed quote, bare text, an item
# before a key, a tab after a dash, a null or boolean item, a control character (C0, DEL, C1, line and paragraph
# separators), a mapping under a key a rule reads, a broken line inside a nested mapping, and an opener other than
# exactly `---` | check_kit `frontmatter_problems`, one test per reason in `tests/test_check_kit.py`, the generated
# per-key cases in the differential test, and `python scripts/gen_frontmatter_fixture.py --fuzz N --seed S` (property
# check; CI runs it only when the reader changed, see the fuzz row: check_kit's ERRORs must cover the ERRORs its rules
# give on PyYAML's own reading) |

# --- the reader behind parse_frontmatter and frontmatter_problems -----------------------------
TOP_KEY_RE = re.compile(r"^([A-Za-z][\w-]*):(.*)$")
TAB_AFTER_DASH_RE = re.compile(r"^ *- *\t")  # PyYAML rejects `-<TAB>x` and `- <TAB>x`
ITEM_RE = re.compile(r"^( *)-(?:[ \t]+(.*))?$")
COMMENT_RE = re.compile(r"(?:^|[ \t])#.*$")  # YAML: a comment starts at # after whitespace
COLON_SPACE_RE = re.compile(r":(?:[ \t]|$)")  # a mapping indicator inside what should be one scalar
BLOCK_HEADER_RE = re.compile(r"^[|>](?:[1-9][+-]?|[+-][1-9]?)?$")
DOUBLE_ESCAPES = {"\\": "\\", '"': '"', "/": "/", "n": "\n", "t": "\t"}
UNSUPPORTED_HINT = "the reader takes bare keys, plain, quoted and block (| >) scalars, # comments and block lists"


def _plain(text: str) -> str:
    return COMMENT_RE.sub("", text).strip()


def _quote_end(text: str, quote: str, start: int) -> int:
    """Index of the closing quote in `text` at or after `start`, or -1."""
    i = start
    while i < len(text):
        c = text[i]
        if quote == "'" and c == "'":
            if text[i + 1:i + 2] == "'":
                i += 2
                continue
            return i
        if quote == '"':
            if c == "\\":
                i += 2
                continue
            if c == '"':
                return i
        i += 1
    return -1


def _unescape(body: str, quote: str) -> str | None:
    """The value inside quotes; None if a double-quoted escape is not one of the few supported."""
    if quote == "'":
        return body.replace("''", "'")
    out, i = [], 0
    while i < len(body):
        if body[i] == "\\":
            mapped = DOUBLE_ESCAPES.get(body[i + 1:i + 2])
            if mapped is None:
                return None
            out.append(mapped)
            i += 2
        else:
            out.append(body[i])
            i += 1
    return "".join(out)


def _block_scalar(header: str, body: list[str]) -> tuple[str, bool]:
    """(value, ok) of a `|` or `>` scalar whose content lines are `body` (blank lines included)."""
    literal = header[0] == "|"
    chomp = "-" if "-" in header else "+" if "+" in header else ""
    digit = next((int(c) for c in header if c.isdigit()), None)
    first = next((l for l in body if l.strip()), None)
    indent = digit if digit else (len(first) - len(first.lstrip(" ")) if first is not None else 0)
    if digit is None:  # YAML: a blank line before the first text line may not be indented more than that line
        for line in body:
            if line.strip():
                break
            if len(line) > indent:
                return "", False
    rows = []
    for line in body:
        if not line.strip():
            rows.append("")
        elif len(line) - len(line.lstrip(" ")) < indent:
            return "", False
        else:
            rows.append(line[indent:])
    trailing = 0
    while rows and rows[-1] == "":
        rows.pop()
        trailing += 1
    if literal:
        text = "\n".join(rows)
    else:
        text, prev, blanks = "", None, 0
        for row in rows:
            if row == "":
                blanks += 1
                continue
            more = row[0] in " \t"
            if prev is None:
                text = "\n" * blanks + row
            elif more or prev == "more":
                text += "\n" * (blanks + 1) + row
            else:
                text += ("\n" * blanks if blanks else " ") + row
            prev, blanks = ("more" if more else "text"), 0
    if not rows:
        return ("\n" * trailing if chomp == "+" else ""), True
    return text + ("" if chomp == "-" else "\n" + ("\n" * trailing if chomp == "+" else "")), True


NULLS = {"null", "Null", "NULL", "~"}  # YAML 1.1 core, as PyYAML reads null
# Keys a rule reads: a mapping under one hides names a rule looks for, so it is reported, not skipped.
# Fields whose VALUE check_frontmatter_fields compares (the unknown-key WARN reads names only, which is not consuming).
TYPED_AGENT_FIELDS = frozenset({"effort", "color", "maxTurns", "background"}) | frozenset(GROK_BOOL_AGENT_FIELDS)
SKILL_TOOL_FIELDS = ("allowed-tools", "disallowed-tools")
TYPED_SKILL_FIELDS = frozenset({"effort", "context", "agent", "user-invocable", "background"}) | frozenset(SKILL_TOOL_FIELDS)
RULE_KEYS = frozenset({
    "name", "description", "tools", "disallowedTools", "skills", "memory", "isolation",
    "disable-model-invocation",
}) | frozenset(PLUGIN_AGENT_IGNORED_FIELDS) | TYPED_AGENT_FIELDS | TYPED_SKILL_FIELDS
MAP_LINE_RE = re.compile(r"""^( *)(?:"[^"]*"|'[^']*'|[^\s#'"\-\[{&*!|>%@][^#]*?):(?:[ \t]+(.*))?$""")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _start_problem(text: str) -> str | None:
    """Why a plain value may not start with its first character, or None. PyYAML rejects every one."""
    c = text[0]
    if c in "[{":
        return "a flow collection; write a block list"
    if c in "&*!":
        return "anchors, tags and aliases"
    if c in "@`%]},|>":
        return f"a value cannot start with {c!r} (YAML indicator)"
    if c in "?-:" and (len(text) == 1 or text[1] in " \t"):
        return "a nested list or an indicator followed by a space" if c == "-" else f"a value cannot start with {c!r} and a space (YAML indicator)"
    return None


def _value_problem(text: str) -> str | None:
    """Why a one-line value (after `key:` or `- `) is not supported, or None."""
    text = text.strip()
    if not text:
        return None
    if text[0] in "\"'":
        end = _quote_end(text, text[0], 1)
        if end < 0 or _plain(text[end + 1:]):
            return "quotes must close on the same line and only a comment may follow"
        return None if _unescape(text[1:end], text[0]) is not None else "this escape in a double-quoted value; use single quotes"
    text = _plain(text)
    if not text:
        return None
    if text in NULLS:
        return None
    return _start_problem(text) or ("a colon followed by a space inside a plain value; quote the value" if COLON_SPACE_RE.search(text) else None)


def _check_nested(rows: list[tuple[int, str]], bad) -> None:
    """Read every line of a nested block (a mapping, a list or a continued scalar) or report it.
    `rows` are its content lines (no blanks, comments or tab-indented lines) with their indexes."""
    if not rows:
        return
    base = _indent(rows[0][1])
    first = rows[0][1]
    if ITEM_RE.match(first):
        for idx, line in rows:
            item = ITEM_RE.match(line)
            if item is None or len(item.group(1)) != base:
                bad(idx, "a list item that continues on the next line, or items at different indents")
            elif TAB_AFTER_DASH_RE.match(line):
                bad(idx, "a tab after the dash")
            elif item.group(2) is None:
                bad(idx, "an empty list item")
            elif (why := _value_problem(item.group(2))) or item.group(2).strip()[:1] in ("|", ">"):
                bad(idx, why or "a block scalar as a list item")
    elif MAP_LINE_RE.match(first):
        k = 0
        while k < len(rows):
            idx, line = rows[k]
            pair = MAP_LINE_RE.match(line)
            k += 1
            sub = []
            while k < len(rows) and _indent(rows[k][1]) > base:
                sub.append(rows[k])
                k += 1
            if pair is None or len(pair.group(1)) != base:
                bad(idx, "a mapping line is `key: value`, all at one indent")
                continue
            value = (pair.group(2) or "").strip()
            value = "" if value.startswith("#") else value
            if not value:
                _check_nested(sub, bad)
            elif not BLOCK_HEADER_RE.match(_plain(value)):
                if (why := _value_problem(value)):
                    bad(idx, why)
                for sub_idx, _sub_line in sub:
                    bad(sub_idx, f"a value that continues on the next line; {NEXT_LINE_HINT}")
    else:
        for idx, _line in rows:
            bad(idx, NEXT_LINE_HINT)


CONTROL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f  ￾￿]")  # PyYAML rejects these, or reads them as line breaks
BOOL_TRUE = {"yes", "Yes", "YES", "true", "True", "TRUE", "on", "On", "ON"}  # YAML 1.1, as PyYAML resolves them
BOOL_FALSE = {"no", "No", "NO", "false", "False", "FALSE", "off", "Off", "OFF"}
NEXT_LINE_HINT = "put the value on the key line, or use | or >"


def _typed(value: str) -> object:
    """A plain scalar as YAML 1.1 types it, as far as a rule can tell: null is [], the boolean words are
    bools (so `disable-model-invocation: yes` is true and `memory: off` is false), anything else is text."""
    if value in NULLS:
        return []
    if value in BOOL_TRUE:
        return True
    if value in BOOL_FALSE:
        return False
    return value


def _read(lines: list[str]) -> tuple[dict[str, object], list[str]]:
    """(data, problems) for the frontmatter lines (the opener is file line 1). A value is one line:
    a plain or quoted scalar on the key line, a block scalar (| >), a block list, or (under a key
    no rule reads) a nested mapping."""
    data: dict[str, object] = {}
    problems: list[str] = []
    n = len(lines)

    def bad(idx: int, why: str) -> None:
        problems.append(f"frontmatter line {idx + 2}: {lines[idx].strip()!r} is not supported ({why}); {UNSUPPORTED_HINT}")

    def tabbed(line: str) -> bool:  # reported by tab_indented, not twice
        return "\t" in line[: len(line) - len(line.lstrip())]

    def item_value(idx: int, text: str) -> str | None:
        text = text.strip()
        if text[:1] in ("|", ">"):
            bad(idx, "a block scalar as a list item")
            return None
        why = _value_problem(text)
        if why:
            bad(idx, why)
            return None
        if text[:1] in ("'", '"'):
            return _unescape(text[1 : _quote_end(text, text[0], 1)], text[0])
        text = _plain(text)
        if text in NULLS or not text:
            bad(idx, "a null list item")
            return None
        if text in BOOL_TRUE or text in BOOL_FALSE:
            bad(idx, "a boolean word as a list item; quote it if it is text")
            return None
        return text

    for idx, line in enumerate(lines):
        if CONTROL_RE.search(line):
            bad(idx, "a control character")

    i = 0
    while i < n:
        raw = lines[i]
        if not raw.strip() or raw.lstrip().startswith("#") or tabbed(raw):
            i += 1
            continue
        pair = TOP_KEY_RE.match(raw)
        if not pair:
            bad(i, "a list item after a key that has a value, or before any key" if ITEM_RE.match(raw) else "a key is bare letters, digits, - or _ followed by a colon")
            i += 1
            continue
        key, rest = pair.group(1), pair.group(2)
        start = i
        i += 1
        if rest and rest[0] not in " \t":
            bad(start, "write a space after the colon")
            data[key] = rest.strip()
            continue
        head = rest.strip()
        quoted = head[:1] in ("'", '"')
        if not quoted:
            head = _plain(head)
        j = i  # the lines that belong to this key: blank, indented, and (for an empty value) zero-indent items
        while j < n:
            line = lines[j]
            if not line.strip() or line[0] in " \t" or (not head and (ITEM_RE.match(line) or line.startswith("#"))):
                j += 1
            else:
                break
        body = lines[i:j]
        content = [(k, l) for k, l in enumerate(body, i) if l.strip() and not l.strip().startswith("#") and not tabbed(l)]
        if BLOCK_HEADER_RE.match(head):
            k = i
            while k < n and (not lines[k].strip() or lines[k][0] == " "):
                k += 1
            value, ok = _block_scalar(head, lines[i:k])
            if not ok:
                bad(start, "a block scalar line is indented less than its first line, or a leading blank line is indented more than it")
            data[key] = value
            i = k
            continue
        i = j
        if head:  # a plain or quoted scalar: it ends on the key line
            if quoted:
                end = _quote_end(head, head[0], 1)
                why = _value_problem(head)
                if why:
                    bad(start, why)
                value = _unescape(head[1:end], head[0]) if end > 0 and not why else None
                data[key] = value if value is not None else head
            else:
                why = _value_problem(head)
                if why:
                    bad(start, why)
                data[key] = head if why else _typed(head)
            for idx, _line in content:
                bad(idx, f"a value that continues on the next line; {NEXT_LINE_HINT}")
            continue
        if not content:
            data[key] = []
            continue
        first = content[0][1]
        if ITEM_RE.match(first):
            indent = len(ITEM_RE.match(first).group(1))
            items: list[str] = []
            for m, line in content:
                item = ITEM_RE.match(line)
                if item is None:
                    bad(m, "a list item that continues on the next line; keep one line per item")
                elif len(item.group(1)) != indent:
                    bad(m, "list items at different indents")
                elif TAB_AFTER_DASH_RE.match(line):
                    bad(m, "a tab after the dash")
                elif item.group(2) is None:
                    bad(m, "an empty list item")
                elif (value := item_value(m, item.group(2))) is not None:
                    items.append(value)
            data[key] = items
        elif MAP_LINE_RE.match(first):
            if key in RULE_KEYS:
                bad(content[0][0], "a mapping under a key that a rule reads; a name a rule looks for would hide in it")
            else:
                _check_nested(content, bad)  # e.g. metadata: every line is read or reported, the values are not kept
            data[key] = []
        else:  # a plain or quoted value on the line after the key
            for idx, _line in content:
                bad(idx, NEXT_LINE_HINT)
            data[key] = []
    return data, problems


def is_block_list(text: str, key: str) -> bool:
    """True if `key:` in the frontmatter is empty (YAML null) or followed only by `- item` lines.
    parse_frontmatter turns an unmatched indented line or an empty quoted value into [], so a
    mapping, `-item` (no space) or `''` would look like an empty list without this."""
    lines = frontmatter_lines(text)
    if lines is None:
        return True
    inside = False
    indent: int | None = None  # every item of one list sits at the same indent
    for raw in lines:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        pair = KEY_RE.match(raw)
        if pair:
            inside = pair.group(1) == key
            indent = None
            if inside and _key_value(pair):
                return False
        elif inside:
            if not BLOCK_ITEM_RE.match(raw):
                return False
            item_indent = len(raw) - len(raw.lstrip(" "))
            if indent is None:
                indent = item_indent
            elif item_indent != indent:
                return False
    return True


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


@dataclass(frozen=True)
class AgentDef:
    name: str  # file stem
    path: Path
    frontmatter: dict[str, object] | None  # None: no YAML frontmatter
    tools: tuple[str, ...]  # base names, Agent(...) arguments dropped
    denied: tuple[str, ...]  # base names from disallowedTools
    allowlist: tuple[str, ...]  # raw Agent(...) arguments, e.g. "kit:builder"
    skill_entries: tuple[str, ...]  # raw `skills:` items, e.g. "kit:alpha"
    skills_is_block_list: bool  # False for any other form: undocumented, may be silently ignored
    tab_indented: bool = False  # a frontmatter line indented with a tab: invalid YAML
    problems: tuple[str, ...] = ()  # frontmatter lines the reader does not understand

    @property
    def skills(self) -> tuple[str, ...]:
        """Preloaded skills as bare names."""
        return tuple(_bare(entry) for entry in self.skill_entries)


@dataclass(frozen=True)
class SkillDef:
    name: str  # folder name
    folder: Path
    frontmatter: dict[str, object] | None  # None: no SKILL.md or no YAML frontmatter
    has_skill_md: bool
    user_only: bool  # disable-model-invocation: true
    tab_indented: bool = False  # a frontmatter line indented with a tab: invalid YAML
    problems: tuple[str, ...] = ()  # frontmatter lines the reader does not understand


@dataclass(frozen=True)
class Kit:
    """The kit as parsed once: every rule reads this, none re-reads frontmatter its own way."""
    root: Path
    plugin: Path
    agents: tuple[AgentDef, ...]
    skills: tuple[SkillDef, ...]
    external: frozenset[str]  # external-skills.txt
    forked: frozenset[str]  # skill names in upstream.json
    upstream: dict

    @property
    def skill_names(self) -> set[str]:
        return {s.name for s in self.skills}

    @property
    def agent_names(self) -> set[str]:
        return {a.name for a in self.agents}

    @property
    def user_only(self) -> set[str]:
        return {s.name for s in self.skills if s.user_only}

    def agent(self, name: str) -> AgentDef | None:
        return next((a for a in self.agents if a.name == name), None)


def _bare(entry: str) -> str:
    return entry.split(":", 1)[1] if entry.startswith(PLUGIN_NAME + ":") else entry


def load_kit(root: Path) -> Kit:
    """Read agents, skills, external-skills.txt and upstream.json once."""
    root = root.resolve()
    plugin = root / PLUGIN_DIR
    agents_dir, skills_dir = plugin / "agents", plugin / "skills"
    agents = []
    for path in sorted(agents_dir.glob("*.md")) if agents_dir.exists() else []:
        text = path.read_text(encoding="utf-8")
        fm = parse_frontmatter(text)
        fields = fm or {}
        skills = fields.get("skills") or []
        agents.append(AgentDef(
            name=path.stem, path=path, frontmatter=fm,
            tools=tuple(_tool_names(fields.get("tools"))),
            denied=tuple(_tool_names(fields.get("disallowedTools"))),
            allowlist=tuple(_agent_allowlist(fields.get("tools"))),
            skill_entries=tuple(skills) if isinstance(skills, list) else (),
            skills_is_block_list=isinstance(skills, list) and is_block_list(text, "skills"),
            tab_indented=tab_indented(text),
            problems=tuple(frontmatter_problems(text)),
        ))
    skills = []
    for folder in sorted(p for p in skills_dir.iterdir() if p.is_dir()) if skills_dir.exists() else []:
        skill_md = folder / "SKILL.md"
        text = skill_md.read_text(encoding="utf-8") if skill_md.exists() else ""
        fm = parse_frontmatter(text) if skill_md.exists() else None
        user_only = str((fm or {}).get("disable-model-invocation", "")).lower() == "true"
        skills.append(SkillDef(folder.name, folder, fm, skill_md.exists(), user_only, tab_indented(text), tuple(frontmatter_problems(text))))
    external: set[str] = set()
    ext_file = plugin / "external-skills.txt"
    if ext_file.exists():
        external = {
            line.strip() for line in ext_file.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")
        }
    upstream_file = root / "upstream.json"
    upstream = json.loads(upstream_file.read_text(encoding="utf-8")) if upstream_file.exists() else {"sources": {}}
    forked: set[str] = set()
    for source in upstream.get("sources", {}).values():
        forked.update(source.get("skills", {}).keys())
    return Kit(root, plugin, tuple(agents), tuple(skills), frozenset(external), frozenset(forked), upstream)


def check(root: Path) -> list[Finding]:
    kit = load_kit(root)
    return [finding for rule in RULES for finding in rule(kit)]


ROSTER_DOCS = ("README.md", "README.vi.md")
ROSTER_DIAGRAMS = ("docs/workflow.svg", "docs/workflow.vi.svg")


def check_roster(kit: Kit) -> list[Finding]:
    """Every agent is reachable from the coordinator and shown in each README and workflow diagram."""
    out = []
    coordinator = kit.agent("coordinator")
    if coordinator:
        for name in sorted(kit.agent_names - {"coordinator"}):
            if f"{PLUGIN_NAME}:{name}" not in coordinator.allowlist:
                out.append(Finding("ERROR", _rel(kit.root, coordinator.path), f"tools Agent(...) allowlist is missing {PLUGIN_NAME}:{name}"))
    for doc in ROSTER_DOCS:
        path = kit.root / doc
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for name in sorted(kit.agent_names):
            if f"`{name}`" not in text:
                out.append(Finding("ERROR", doc, f"agent '{name}' is not listed (as `{name}`)"))
    for diagram in ROSTER_DIAGRAMS:
        path = kit.root / diagram
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for name in sorted(kit.agent_names):
            if not re.search(r"(?<![A-Za-z0-9-])" + re.escape(name) + r"(?![A-Za-z0-9-])", text):
                out.append(Finding("ERROR", diagram, f"agent '{name}' is missing from the workflow diagram"))
    return out


def check_user_only(kit: Kit) -> list[Finding]:
    """User-only skills (disable-model-invocation: true) are neither preloaded into agents nor
    callable by the model (verified 2026-12-10, Claude Code 2.1.278)."""
    out = []
    user_only = kit.user_only
    for agent in kit.agents:
        for entry in agent.skill_entries:
            if _bare(entry) in user_only:
                out.append(Finding("ERROR", _rel(kit.root, agent.path), f"preloads '{entry}', which has disable-model-invocation: true and is silently skipped; drop it or tell the user to run /{PLUGIN_NAME}:{_bare(entry)}"))
    for path in sorted(kit.plugin.rglob("*.md")) if kit.plugin.exists() else []:
        text = path.read_text(encoding="utf-8")
        for clause in re.findall(r"Skill tool(?:[^.;:\n]|:(?=\S))*", text):
            for name in KIT_REF_RE.findall(clause):
                if name in user_only:
                    out.append(Finding("ERROR", _rel(kit.root, path), f"tells the model to call '{PLUGIN_NAME}:{name}' with the Skill tool, but it is user-only (disable-model-invocation)"))
    return out


def check_json(kit: Kit) -> list[Finding]:
    root, out = kit.root, []
    for path in root.rglob("*.json"):
        if SKIP_DIRS & set(path.relative_to(root).parts):
            continue
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            out.append(Finding("ERROR", _rel(root, path), f"invalid JSON: {exc}"))
    return out


def check_upstream(kit: Kit) -> list[Finding]:
    out = []
    for repo, source in kit.upstream.get("sources", {}).items():
        if not re.fullmatch(r"[0-9a-f]{7,40}", source.get("sha", "")):
            out.append(Finding("ERROR", "upstream.json", f"{repo}: missing or malformed sha"))
        for name in source.get("skills", {}):
            if name not in kit.skill_names:
                out.append(Finding("ERROR", "upstream.json", f"forked skill '{name}' not found in {PLUGIN_DIR.as_posix()}/skills"))
    return out


def check_skills(kit: Kit) -> list[Finding]:
    out = []
    for skill in kit.skills:
        skill_md = skill.folder / "SKILL.md"
        rel = _rel(kit.root, skill_md)
        if not skill.has_skill_md:
            out.append(Finding("ERROR", _rel(kit.root, skill.folder), "skill folder has no SKILL.md"))
            continue
        fm = skill.frontmatter
        out.extend(Finding("ERROR", rel, problem) for problem in skill.problems)
        if fm is None:
            out.append(Finding("ERROR", rel, "missing YAML frontmatter"))
            continue
        if skill.tab_indented:
            out.append(Finding("ERROR", rel, "frontmatter is indented with a tab; YAML allows spaces only, and the parser here would skip that line"))
        if fm.get("name") != skill.name:
            out.append(Finding("ERROR", rel, f"name '{fm.get('name')}' must equal folder name '{skill.name}'"))
        if not fm.get("description"):
            out.append(Finding("ERROR", rel, "description is empty"))
    return out


def _norm_key(key: str) -> str:
    return re.sub(r"[-_]", "", key).lower()


def _closest_field(key: str, fields: frozenset[str]) -> str | None:
    """The documented field a stray key most likely meant: a field name inside it first
    (`allowedTools` -> `tools`, not `disallowedTools`), else the nearest spelling."""
    norm = {_norm_key(f): f for f in fields}
    inside = [n for n in norm if len(n) >= 4 and n in _norm_key(key)]
    if inside:
        return norm[max(inside, key=len)]
    near = difflib.get_close_matches(_norm_key(key), list(norm), n=1, cutoff=0.7)
    return norm[near[0]] if near else None


def _is_set(value: object) -> bool:
    return value not in (None, [], "")


def _bool_value(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    return BOOL_WORDS.get(value.lower()) if isinstance(value, str) else None


def _raw_top_values(path: Path) -> dict[str, str]:
    """Each top-level `key: value` of the file's frontmatter as written (the reader drops quotes). Only a space or a tab is
    trimmed: str.strip would also drop a no-break space and the other Unicode spaces, which a YAML reader keeps."""
    try:
        lines = frontmatter_lines(path.read_text(encoding="utf-8")) or []
    except (OSError, UnicodeDecodeError):
        return {}
    return {m.group(1): m.group(2).strip(" \t") for m in map(TOP_KEY_RE.match, lines) if m}


# Grok Build flags (`readonly`, `is_background`) accept one spelling: the lowercase words `true` and `false`, unquoted, with
# an optional trailing comment. The reader's booleans (`_bool_value`) are the YAML 1.1 words PyYAML resolves (yes, no, on,
# off, any case), which Claude Code reads for `background`; whether Grok Build reads them is unknown (Inference: its agent
# files are parsed by a YAML 1.2 reader, where only true and false are booleans), so the check demands the one spelling every
# reader agrees on instead of guessing. `1`, `0`, a quoted value and a value padded with a Unicode space are other words.
GROK_FLAG_RE = re.compile(r"(?:true|false)(?:[ \t]+#.*)?")


def _grok_bool_problem(raw: str) -> bool:
    """True when the value as written (spaces and tabs trimmed) is anything but the plain `true` or `false`."""
    return GROK_FLAG_RE.fullmatch(raw) is None


def _tool_findings(rel: str, field: str, names: list[str]) -> list[Finding]:
    out = []
    for base in names:
        if base in DISABLED_TOOLS:
            out.append(Finding("ERROR", rel, f"{field}: '{base}' is {DISABLED_TOOLS[base]}"))
        elif base not in KNOWN_TOOLS and not base.startswith("mcp__"):
            out.append(Finding("WARN", rel, f"{field}: unknown tool '{base}'"))
    return out


def _skill_tool_names(value: object) -> list[str]:
    """Base tool names of a skill `allowed-tools`: a list, or a string split on commas or spaces outside parentheses."""
    items = value if isinstance(value, list) else [value] if isinstance(value, str) else []
    names = []
    for item in items:
        depth, buf = 0, ""
        for ch in str(item) + ",":
            depth += (ch == "(") - (ch == ")")
            if depth == 0 and (ch == "," or ch.isspace()):
                if buf:
                    names.append(buf.split("(", 1)[0])
                buf = ""
            else:
                buf += ch
    return names


def _parens_balanced(value: object) -> bool:
    """False when an `allowed-tools` item closes a parenthesis it never opened or leaves one open:
    _skill_tool_names would then lose the rest of the item."""
    depth = 0
    for ch in str(value):
        depth += (ch == "(") - (ch == ")")
        if depth < 0:
            return False
    return depth == 0


# Field check contract (moved from the CLAUDE.md rules table, 2026-12-20):
# | Agent and skill frontmatter keys are in the documented lists (`AGENT_FIELDS`, `SKILL_FIELDS`, from the sub-agents
# and skills docs; an unknown key warns with the closest field, since Claude Code ignores it silently), and documented
# fields with a pinned value are valid: agent `color`, `effort`, `maxTurns` (positive integer), `background` (boolean);
# skill `effort`, `context` (`fork`), `agent` (only with `context: fork`), `user-invocable` and `background` (boolean),
# and the tool names in `allowed-tools` / `disallowed-tools` (unknown tool warns, unbalanced parentheses are an ERROR);
# a field of the other file type says so instead of guessing a name. The typed fields are in `RULE_KEYS`, so the
# differential test compares their values with PyYAML; `test_consumed_keys_cover_what_the_rules_read` finds every value
# a rule reads from `fm`, `front`, `frontmatter`, an `.frontmatter` attribute or a `parse_frontmatter` result, follows
# loop and constant keys, and fails on a read it cannot follow (an AST tripwire: deliberate indirection such as
# `vars(a)["frontmatter"]` slips past; an agent once renamed variables to dodge the older regex, 2026-12-19) | check_kit
# `check_frontmatter_fields`, `tests/test_check_kit.py`, `tests/test_frontmatter_yaml.py` |

def check_frontmatter_fields(kit: Kit) -> list[Finding]:
    """Keys outside the documented field lists (Claude Code ignores them silently) and documented
    fields with a wrong value (also ignored). Tool names in skill allowed-tools go through the tool check."""
    out = []
    for kind, front, rel, known in (
        [("agent", a.frontmatter, _rel(kit.root, a.path), AGENT_FIELDS) for a in kit.agents]
        + [("skill", s.frontmatter, _rel(kit.root, s.folder / "SKILL.md"), SKILL_FIELDS) for s in kit.skills]
    ):
        path = kit.root / rel
        if not front:
            continue
        for key in front:
            if key not in known:
                other = SKILL_FIELDS if kind == "agent" else AGENT_FIELDS
                if key in other:
                    hint = f" ({'a skill' if kind == 'agent' else 'an agent'} field; {kind}s do not read it)"
                else:
                    near = _closest_field(key, known)
                    hint = f" (did you mean {near}?)" if near else ""
                out.append(Finding("WARN", rel, f"{key}: unknown {kind} field{hint}"))

        def bad(field: str, value: object, expect: str) -> None:
            out.append(Finding("ERROR", rel, f"{field}: '{value}' is not {expect}, so Claude Code ignores it"))

        if _is_set(front.get("effort")) and front["effort"] not in EFFORT_LEVELS:
            bad("effort", front["effort"], "one of " + ", ".join(EFFORT_LEVELS))
        if _is_set(front.get("background")) and _bool_value(front["background"]) is None:
            bad("background", front["background"], "a boolean")
        if kind == "agent":
            raw = _raw_top_values(path)
            for field in GROK_BOOL_AGENT_FIELDS:
                written = raw.get(field, "")
                if field in front and (_is_set(front[field]) or written and not written.startswith("#")) and _grok_bool_problem(written):
                    out.append(Finding("ERROR", rel, f"{field}: '{front[field]}' is not a YAML boolean written as plain true or false (lowercase, unquoted: Grok Build reads this flag more strictly than Claude Code's `background`, so yes, on, 1, True, a quoted value or a padded one may be ignored)"))
            if _is_set(front.get("color")) and front["color"] not in AGENT_COLORS:
                bad("color", front["color"], "one of " + ", ".join(AGENT_COLORS))
            turns = front.get("maxTurns")
            if _is_set(turns) and not (isinstance(turns, str) and turns.isascii() and turns.isdigit() and int(turns) > 0):
                bad("maxTurns", turns, "a positive integer")
        else:
            if _is_set(front.get("context")) and front["context"] not in SKILL_CONTEXTS:
                bad("context", front["context"], "one of " + ", ".join(SKILL_CONTEXTS))
            if _is_set(front.get("agent")) and front.get("context") != "fork":
                out.append(Finding("ERROR", rel, "agent is only read together with context: fork, so Claude Code ignores it"))
            if _is_set(front.get("user-invocable")) and _bool_value(front["user-invocable"]) is None:
                bad("user-invocable", front["user-invocable"], "a boolean")
            for field in SKILL_TOOL_FIELDS:
                raw = front.get(field)
                if not all(_parens_balanced(item) for item in (raw if isinstance(raw, list) else [raw] if isinstance(raw, str) else [])):
                    out.append(Finding("ERROR", rel, f"{field}: unbalanced parentheses in {raw!r}, so Claude Code cannot split it and the tools after it are lost"))
                out.extend(_tool_findings(rel, field, _skill_tool_names(raw)))
    return out


def check_agents(kit: Kit) -> list[Finding]:
    out = []
    for agent in kit.agents:
        rel = _rel(kit.root, agent.path)
        fm = agent.frontmatter
        out.extend(Finding("ERROR", rel, problem) for problem in agent.problems)
        if fm is None:
            out.append(Finding("ERROR", rel, "missing YAML frontmatter"))
            continue
        if agent.tab_indented:
            out.append(Finding("ERROR", rel, "frontmatter is indented with a tab; YAML allows spaces only, and the parser here would skip that line"))
        if fm.get("name") != agent.name:
            out.append(Finding("ERROR", rel, f"name '{fm.get('name')}' must equal file name '{agent.name}'"))
        if not fm.get("description"):
            out.append(Finding("ERROR", rel, "description is empty"))
        for field in sorted(PLUGIN_AGENT_IGNORED_FIELDS & fm.keys()):
            out.append(Finding("ERROR", rel, f"field '{field}' is ignored for plugin agents; enforce it another way"))
        for field, names in (("tools", agent.tools), ("disallowedTools", agent.denied)):
            out.extend(_tool_findings(rel, field, list(names)))
        if READ_ONLY_RE.search(str(fm.get("description", ""))):
            for tool in sorted((WRITE_TOOLS | SHELL_TOOLS) & set(agent.tools)):
                out.append(Finding("ERROR", rel, f"description says read-only but tools lists '{tool}'"))
            if not agent.tools:
                out.append(Finding("ERROR", rel, "description says read-only but has no tools list, so it inherits a shell"))
            missing = sorted(WRITE_TOOLS - set(agent.denied))
            if missing:
                out.append(Finding("ERROR", rel, f"description says read-only but disallowedTools does not deny {', '.join(missing)} (memory and inherited tools re-add them)"))
        if fm.get("memory") and fm.get("isolation") == "worktree":
            out.append(Finding("ERROR", rel, "memory with isolation: worktree writes memory into the temporary worktree, which is discarded; drop one"))
        if not agent.skills_is_block_list:
            out.append(Finding("ERROR", rel, "skills must be a YAML block list (one '- name' per line); any other form is undocumented and may be silently ignored"))
        if len(agent.skill_entries) > MAX_PRELOADED_SKILLS:
            out.append(Finding("ERROR", rel, f"{len(agent.skill_entries)} preloaded skills; max is {MAX_PRELOADED_SKILLS}"))
        for entry in agent.skill_entries:
            if _bare(entry) not in kit.skill_names and entry not in kit.external:
                out.append(Finding("ERROR", rel, f"skill '{entry}' is neither in the kit nor in external-skills.txt"))
    return out


def _tool_parts(value: object) -> list[str]:
    """The comma-separated entries of a `tools`-style field, given as a string or a YAML list."""
    if isinstance(value, list):
        value = ", ".join(value)
    return _split_tools(value) if isinstance(value, str) else []


def _tool_names(value: object) -> list[str]:
    """Base tool names from a `tools`-style field: 'Agent(x, y), Read' -> ['Agent', 'Read']."""
    return [tool.split("(", 1)[0].strip() for tool in _tool_parts(value)]


def _split_tools(tools: str) -> list[str]:
    parts, depth, buf = [], 0, ""
    for ch in tools:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(buf.strip())
            buf = ""
        else:
            buf += ch
    if buf.strip():
        parts.append(buf.strip())
    return parts


def _agent_allowlist(value: object) -> list[str]:
    """Arguments of Agent(...) in a `tools`-style field: 'Agent(kit:a, Explore), Read' -> ['kit:a', 'Explore']."""
    out: list[str] = []
    for tool in _tool_parts(value):
        match = re.fullmatch(r"Agent\((.*)\)", tool, re.S)
        if match:
            out += [arg.strip() for arg in match.group(1).split(",") if arg.strip()]
    return out


def _link_exists(base: Path, file_part: str) -> bool:
    """Exists on every OS: Windows strips trailing dots and spaces from names, so it alone
    would accept "ref.md." or "..../x" that Linux CI rejects."""
    for seg in file_part.split("/"):
        if seg not in ("", ".", "..") and seg != seg.rstrip(". "):
            return False
    return (base / file_part).exists()


def check_references(kit: Kit) -> list[Finding]:
    root, plugin, out = kit.root, kit.plugin, []
    if not plugin.exists():
        return out
    known = kit.skill_names | kit.agent_names
    for path in sorted(plugin.rglob("*.md")):
        rel = _rel(root, path)
        text = path.read_text(encoding="utf-8")
        for name in sorted(set(KIT_REF_RE.findall(text))):
            if name not in known:
                out.append(Finding("ERROR", rel, f"reference '{PLUGIN_NAME}:{name}' does not exist"))
        for target in LINK_RE.findall(strip_code(text)):
            if re.match(r"^[a-z]+:", target) or target.startswith("#"):
                continue
            file_part = target.split("#", 1)[0]
            if file_part.strip(".\u2026") == "" and file_part not in (".", ".."):
                continue  # "(...)" is an ellipsis placeholder in an example, not a path
            if file_part and not _link_exists(path.parent, file_part):
                out.append(Finding("ERROR", rel, f"broken relative link '{target}'"))
    return out


def strip_code(text: str) -> str:
    """Drop fenced blocks and inline code: links there are examples, not navigation."""
    text = re.sub(r"^```.*?^```", "", text, flags=re.S | re.M)
    return re.sub(r"`[^`\n]*`", "", text)


USES_RE = re.compile(r"^[\s#-]*uses:\s*([^\s@]+)@(\S+)", re.M)


def check_pinned_actions(kit: Kit) -> list[Finding]:
    """Every third-party action, also in commented template lines, is pinned to a full commit SHA:
    a tag can be moved to malicious code after review."""
    root, out = kit.root, []
    files = list((root / ".github").rglob("*.y*ml")) + list((root / PLUGIN_DIR).rglob("*.y*ml"))
    for path in sorted(files):
        for action, ref in USES_RE.findall(path.read_text(encoding="utf-8")):
            if action.startswith(("./", "docker://")):
                continue
            if not re.fullmatch(r"[0-9a-f]{40}", ref):
                out.append(Finding("ERROR", _rel(root, path), f"action '{action}@{ref}' is not pinned to a commit SHA; use @<sha> # <version>"))
    return out


def load_leaked_terms(root: Path) -> list[str]:
    lines = os.environ.get(LEAKED_TERMS_ENV, "").splitlines()
    path = root / LEAKED_TERMS_FILE
    if path.exists():
        lines += path.read_text(encoding="utf-8").splitlines()
    return sorted({line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")})


# Leak check contract (moved from the CLAUDE.md rules table, 2026-12-20):
# | No terms from the project the kit came from | check_kit `check_leaks`; the terms live only in the gitignored
# `.leaked-terms` and the `KIT_LEAKED_TERMS` CI secret, never in the repo (without them the check warns and skips; a
# pull request from a fork gets no secrets, so there it always skips and a leaked term is caught only on the push to
# main) |

def check_leaks(kit: Kit) -> list[Finding]:
    root = kit.root
    terms = load_leaked_terms(root)
    if not terms:
        return [Finding("WARN", LEAKED_TERMS_FILE, f"leak check skipped: no terms in {LEAKED_TERMS_FILE} or ${LEAKED_TERMS_ENV}")]
    out = []
    for scope in LEAK_SCOPES:
        base = root / scope
        if not base.exists():
            continue
        for path in sorted(p for p in base.rglob("*") if p.is_file()):
            if SKIP_DIRS & set(path.relative_to(root).parts) or path.name == LEAKED_TERMS_FILE:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            for term in terms:
                pattern = r"(?<![\w])" + re.escape(term) + (r"(?![\w])" if term[-1].isalnum() else "")
                if re.search(pattern, text):
                    out.append(Finding("ERROR", _rel(root, path), f"project-specific term '{term}' leaked into the kit"))
    return out


def check_em_dash(kit: Kit) -> list[Finding]:
    root, out = kit.root, []
    forked_dirs = {root / PLUGIN_DIR / "skills" / name for name in kit.forked}
    candidates = [p for p in root.rglob("*.md") if not SKIP_DIRS & set(p.relative_to(root).parts)]
    for path in sorted(candidates):
        if any(d in path.parents for d in forked_dirs):
            continue
        if "fixtures" in path.parts:
            continue
        if EM_DASH in path.read_text(encoding="utf-8"):
            out.append(Finding("ERROR", _rel(root, path), "em dash found; use '-' (third-party forked files are exempt)"))
    return out


# Files that deliver prose for human readers must point at kit:prose-lint, the one
# source of the lint step. Listed by hand: "instructions to write a report" cannot be
# detected without false positives (audit skills say "report" for evidence tables).
# The list also guards the forks, whose local addition a re-vendor would drop.
PROSE_LINT_FILES = (
    "skills/orchestrate/SKILL.md",
    "skills/improve-codebase-architecture/SKILL.md",
    "skills/pr/SKILL.md",
    "skills/to-questionnaire/SKILL.md",
    "agents/report-writer.md",
)


def check_prose_lint(kit: Kit) -> list[Finding]:
    out = []
    required = any(skill.name == "prose-lint" for skill in kit.skills)  # minimal fixtures without the skill skip the list
    for rel in PROSE_LINT_FILES:
        path = kit.plugin / rel
        if not path.exists():
            if required:
                out.append(Finding("ERROR", _rel(kit.root, path), "listed in PROSE_LINT_FILES but missing; fix the list"))
            continue
        if "prose-lint" not in KIT_REF_RE.findall(path.read_text(encoding="utf-8")):
            out.append(Finding("ERROR", _rel(kit.root, path),
                               "delivers prose for people: must reference kit:prose-lint"))
    return out


# A subagent with `isolation: worktree` starts on the repository's default branch, not on
# the caller's HEAD, so a brief that does not say "check out the commit first" reviews
# the wrong code (interrogate did this until 712fb1d; adversarial-reviewer already says it).
WORKTREE_RE = re.compile(r"""\bisolation["']?\s*[:=]\s*["']?worktree\b""", re.I)  # YAML, JSON and keyword forms
CHECKOUT_RE = re.compile(r"git (?:checkout|switch)(?![-\w])")


def check_worktree_checkout(kit: Kit) -> list[Finding]:
    """Kit-written agent and skill files that set or ask for worktree isolation must say how to reach the commit.

    Forked skills (upstream.json) are exempt like in the em-dash rule: their text is third-party and
    re-vendoring would drop an edit, so a fork that needs this appends a local addition instead.
    """
    root, out = kit.root, []
    forked_dirs = {kit.plugin / "skills" / name for name in kit.forked}
    files = list((kit.plugin / "agents").glob("*.md")) + list((kit.plugin / "skills").rglob("*.md"))
    for path in sorted(files):
        if any(d in path.parents for d in forked_dirs):
            continue
        text = path.read_text(encoding="utf-8")
        front = frontmatter_lines(text)
        body = text if front is None else "\n".join(_split_lines(text)[len(front) + 2:])
        asks = (parse_frontmatter(text) or {}).get("isolation") == "worktree" or WORKTREE_RE.search(body)
        if asks and not CHECKOUT_RE.search(text):
            out.append(Finding("ERROR", _rel(root, path),
                               "sets or asks for isolation: worktree but never says to check out the commit; "
                               "a worktree starts on the default branch: tell the agent to run `git checkout --detach <commit>` first"))
    return out


# No file of the plugin runs a merge of a pull request: the merge script only reports a verdict and the owner merges by
# hand, so any text that merges one is a way around that. The text is read in several shapes. A line continuation (a
# backslash or, in PowerShell, a backtick at the end of a line) is joined both ways, with a space (`gh pr \` + newline +
# `merge`) and with nothing (`mer\` + newline + `ge`, which bash reads as one word). Flattened: quotes, commas and
# brackets become spaces, so `["gh", "pr", "merge"]` and `gh "pr" merge` read as `gh pr merge`. Spliced: quotes,
# backslashes and backticks are deleted and a quoted `+` concatenation is joined, so `'mer''ge'`, `mer\ge` and
# `"gh pr " + "merge"` read as `gh pr merge`. Found: `gh pr merge` (also `gh.exe`, and flags before or after `pr`, such as
# `gh -R o/r pr merge`, `gh -Ro/r pr merge` and `gh pr --body "all done" merge`: what stands between counts only when it
# starts with a flag, `-x`, `--xx`, `--xx=v`, with up to 5 value words after it, or a PowerShell `@(` before the first word,
# so prose such as "use gh to read the pr merge state" is not found; the price is that "gh --help to find the pr merge rules" is),
# `gh api` on a `/merges` path, the REST merge endpoint `/pulls/<n>/merge` in any client (`gh api`, `hub api`, curl,
# requests, Invoke-RestMethod, ...), the route `/pulls/<n>/ccr/auto_merge` that the GitHub proxy of a Claude Code cloud
# session offers in place of GraphQL, the octokit call `pulls.merge`, and the GraphQL mutations `mergePullRequest` and
# `enablePullRequestAutoMerge`. `merge-base` and `merge-queue` are not a merge. Not found, by design: a variable or a command
# substitution that builds the word (`m=merge; gh pr $m`, `gh pr $(echo merge)`), the merge call of a client library other
# than octokit, and `git merge` or `git push` to the default branch (a git push is not a pull request merge; the branch
# protection of the repository is what stops it). This reads text, it does not run code.
GH = r"\bgh(?:\.exe|\.cmd|\.bat)?\b"
_WORD = r"[^\s;|&]+"  # a token that does not end the command
FLAGS = rf"(?:\s+@)?(?:\s+-(?:{_WORD})?(?:\s+(?!-){_WORD}){{0,5}})*"  # PowerShell `@(`, then flags, each with up to 5 value words
MERGE_RE = re.compile(rf"{GH}{FLAGS}\s+pr{FLAGS}\s+merge(?![\w-])"
                      rf"|{GH}{FLAGS}\s+api\b[\s\S]{{0,300}}?/merges(?![\w-])"
                      r"|\bpulls/[^\s/]+/(?:merge|ccr/auto_merge)(?![\w-])|\bpulls\.merge\b"
                      r"|\b(?:mergePullRequest|enablePullRequestAutoMerge)\b", re.I)
MERGE_SKIP_DIRS = {"__pycache__"}  # build output only: `.claude` and other hidden folders of the plugin (hook templates) are read
CONTINUATION_RE = re.compile(r"[\\`][ \t\r]*\n")
PUNCTUATION_RE = re.compile(r"[\"',\[\]()]")
SPLICING_RE = re.compile(r"[\"'\\`]")
CONCAT_RE = re.compile(r"[\"']\s*\+\s*[\"']")


def read_for_merge_scan(path: Path) -> str | None:
    """The file's text (UTF-8, or UTF-16 when it starts with a BOM); None when it cannot be decoded."""
    raw = path.read_bytes()
    try:
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            return raw.decode("utf-16")
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def mentions_merge(text: str) -> bool:
    for joined in (CONTINUATION_RE.sub(" ", text), CONTINUATION_RE.sub("", text)):
        for variant in (PUNCTUATION_RE.sub(" ", joined), PUNCTUATION_RE.sub(" ", SPLICING_RE.sub("", CONCAT_RE.sub("", joined)))):
            if MERGE_RE.search(variant):
                return True
    return False


def check_no_merge(kit: Kit) -> list[Finding]:
    out = []
    for path in sorted(kit.plugin.rglob("*")):
        rel = path.relative_to(kit.plugin)
        if MERGE_SKIP_DIRS & set(rel.parts) or not path.is_file():
            continue
        text = read_for_merge_scan(path)
        if text is None:
            out.append(Finding("ERROR", _rel(kit.root, path),
                               "cannot be read as UTF-8 (or UTF-16 with a BOM), so it cannot be checked for a pull request "
                               "merge: save it as UTF-8"))
            continue
        if mentions_merge(text):
            out.append(Finding("ERROR", _rel(kit.root, path),
                               "runs or names a pull request merge (`gh pr merge`, a merge through `gh api`, GraphQL or "
                               "auto-merge); no file of the plugin may merge: skills/vuln-scan/merge_gate.py reports a "
                               "verdict and the owner merges by hand"))
    return out


# R4: Claude Code and Grok Build read the same skills and agents from two manifests. They must not drift. Applies once any
# Grok file exists (the manifest `plugins/kit/.cursor-plugin/plugin.json`, the ship table or `.cursor-plugin/marketplace.json`);
# then all three must exist (none is silently off).
#  (a) the Grok manifest repeats name, version and description of the Claude one (a missing or unreadable Claude manifest is an
#      ERROR, never an empty comparand), and its `skills` is the plugin's skills folder (`./skills/`, `./skills`, `skills/` or
#      `skills`: a leading `./` and a trailing `/` are dropped, case is kept, a backslash is an error);
#  (b) its `agents` field (a manifest field replaces folder discovery in Grok Build, so an agent missing here is not loaded;
#      https://docs.grok.com/build/agents-window/reference/plugins) equals the set `docs/platforms/grok-agents.json` ships:
#      paths are read as `./agents/<name>.md` after dropping a leading `./` (case is kept; a backslash is an error, since
#      POSIX reads it as a file name character), a duplicate, an absolute path or a `..` is an error, a string is one path,
#      and the directory form `./agents/` means every agent, which is an error when any entry is `ship: false`; `skills` is
#      `./skills/` compared as a string, so `./Skills/` fails on every OS;
#  (c) an entry with `ship: false` has a non-empty `reason` and a non-empty `fallback` (what Grok Build does instead);
#  (d) `.cursor-plugin/marketplace.json` is a JSON object with a `plugins` entry named `kit` (exact case) whose `source` is
#      `./plugins/kit`, holding every field the Claude marketplace entry has with the same value (fields only the Grok one
#      has are allowed; a missing or unreadable `.claude-plugin/marketplace.json`, or one with no `kit` entry, is an ERROR),
#      and no `agents` field (it would merge with the manifest's list);
#  (e) no text file under plugins/kit (UTF-8, or UTF-16 with a BOM, read as `check_no_merge` reads; others are skipped) other
#      than the unshipped agents' own names an unshipped agent: as `kit:<name>`, as `<name>` in backticks or as
#      `subagent_type: "<name>"` (a plain word such as builder or critic is ordinary English and is not looked for), unless
#      that entry has a fallback, in which case one Markdown table row of `skills/platforms/references/grok-build.md` (a line
#      starting with `|`, outside HTML comments and code fences) must hold the agent name in one cell and its fallback text in
#      a cell;
#  (f) every agent file holds the pointer sentence that sends a Grok Build session to `kit:platforms` in its body, after the
#      closing `---` (not in the frontmatter or a comment there).
GROK_MANIFEST = Path("plugins/kit/.cursor-plugin/plugin.json")
GROK_MARKETPLACE = Path(".cursor-plugin/marketplace.json")
GROK_TABLE = Path("docs/platforms/grok-agents.json")
GROK_REFERENCE = Path("plugins/kit/skills/platforms/references/grok-build.md")
GROK_POINTER = "In Grok Build (not Claude Code), load the `kit:platforms` skill first"


def _read_json_object(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _grok_path(item: str) -> str | None:
    """`item` as an `agents/<name>.md` style relative path (a leading `./` dropped), or None when it is absolute, climbs out or
    holds a backslash (POSIX reads it as part of a file name, Windows as a separator)."""
    text = item
    if "\\" in text:
        return None
    while text.startswith("./"):
        text = text[2:]
    if not text or text.startswith("/") or re.match(r"^[A-Za-z]:", text) or ".." in text.split("/"):
        return None
    return text


def _plugin_text_files(plugin: Path) -> list[tuple[Path, str]]:
    out = []
    for path in sorted(plugin.rglob("*")) if plugin.exists() else []:
        if path.is_file() and "__pycache__" not in path.parts:
            try:
                text = read_for_merge_scan(path)
            except OSError:
                continue
            if text is not None:  # None: not UTF-8 or UTF-16 text, nothing to scan
                out.append((path, text))
    return out


def _body(text: str) -> str:
    """The text after the closing `---` of the frontmatter; the whole text when there is no frontmatter."""
    front = frontmatter_lines(text)  # the one reader of the bounds
    if front is None:
        return text
    return "\n".join(_split_lines(text)[len(front) + 2:])


BARE_NAME_RES = (
    re.compile(r"`([a-z0-9][a-z0-9-]*)`"),
    re.compile(r"""subagent_type["']?\s*[:=]\s*["']([a-z0-9][a-z0-9-]*)["']"""),
)


def _bare_agent_names(text: str) -> set[str]:
    """Names written as `<name>` in backticks or as `subagent_type: "<name>"`: how Grok Build text calls an agent."""
    return {name for pattern in BARE_NAME_RES for name in pattern.findall(text)}


def _marketplace_findings(kit: Kit, market_path: Path, market_rel: str) -> list[Finding]:
    market = _read_json_object(market_path)
    if market is None:
        return [Finding("ERROR", market_rel, "is not a JSON object; fix the JSON")]
    entries = market.get("plugins")
    ours = [e for e in entries if isinstance(e, dict) and e.get("name") == PLUGIN_NAME] if isinstance(entries, list) else []
    if not ours:
        return [Finding("ERROR", market_rel, f"has no 'plugins' entry named '{PLUGIN_NAME}' (exact case); Grok Build would not find the plugin")]
    out: list[Finding] = []
    entry = ours[0]
    if entry.get("source") != "./plugins/kit":
        out.append(Finding("ERROR", market_rel, f"entry '{PLUGIN_NAME}': 'source' is {entry.get('source')!r}; it must be \"./plugins/kit\""))
    claude_rel = ".claude-plugin/marketplace.json"
    claude_market = _read_json_object(kit.root / claude_rel)
    claude_entries = claude_market.get("plugins") if claude_market is not None else None
    theirs = next((e for e in claude_entries if isinstance(e, dict) and e.get("name") == PLUGIN_NAME), None) if isinstance(claude_entries, list) else None
    if claude_market is None:  # the comparand: no comparison runs against an empty stand-in
        out.append(Finding("ERROR", claude_rel, f"is missing or not a JSON object; {market_rel} is compared with it field by field"))
    elif theirs is None:
        out.append(Finding("ERROR", claude_rel, f"has no 'plugins' entry named '{PLUGIN_NAME}' (exact case); {market_rel} is compared with it field by field"))
    for key, value in (theirs or {}).items():
        if entry.get(key) != value:
            out.append(Finding("ERROR", market_rel, f"entry '{PLUGIN_NAME}': '{key}' is {entry.get(key)!r} but the Claude marketplace has {value!r}; copy it from .claude-plugin/marketplace.json"))
    if "agents" in entry:
        out.append(Finding("ERROR", market_rel, f"marketplace entry '{PLUGIN_NAME}' has an 'agents' field; remove it, it merges with the plugin manifest's list"))
    return out


def _table_rows(text: str) -> list[list[str]]:
    """The cells of each Markdown table row: a line that starts with `|` (up to 3 spaces of indent), outside HTML comments
    and fenced code blocks, split on `|` that is not escaped. A line of prose or a commented-out row is not a row."""
    rows: list[list[str]] = []
    fenced = False
    for line in _split_lines(re.sub(r"<!--.*?-->", "", text, flags=re.S)):
        if re.match(r" {0,3}(```|~~~)", line):
            fenced = not fenced
        elif not fenced and re.match(r" {0,3}\|", line):
            cells = [cell.strip() for cell in re.split(r"(?<!\\)\|", line.strip())]
            rows.append([cell for index, cell in enumerate(cells) if cell or 0 < index < len(cells) - 1])
    return rows


def check_grok_manifest(kit: Kit) -> list[Finding]:
    root = kit.root
    manifest_path, market_path, table_path = root / GROK_MANIFEST, root / GROK_MARKETPLACE, root / GROK_TABLE
    manifest_rel, table_rel, market_rel = GROK_MANIFEST.as_posix(), GROK_TABLE.as_posix(), GROK_MARKETPLACE.as_posix()
    if not manifest_path.exists():
        present = [rel for rel, path in ((table_rel, table_path), (market_rel, market_path)) if path.exists()]
        if present:
            return [Finding("ERROR", manifest_rel, f"is missing but {present[0]} exists; add the Grok Build manifest or remove the Grok files, a rule that silently turns off checks nothing")]
        return []
    out: list[Finding] = []
    manifest = _read_json_object(manifest_path)
    if manifest is None:
        return [Finding("ERROR", manifest_rel, "is not a JSON object; fix the JSON")]
    claude_manifest_rel = (PLUGIN_DIR / ".claude-plugin" / "plugin.json").as_posix()
    claude = _read_json_object(root / claude_manifest_rel)
    if claude is None:  # the comparand: no comparison runs against an empty stand-in
        out.append(Finding("ERROR", claude_manifest_rel, f"is missing or not a JSON object; {manifest_rel} repeats its name, version and description"))
    for key in ("name", "version", "description") if claude is not None else ():
        if manifest.get(key) != claude.get(key):
            out.append(Finding("ERROR", manifest_rel, f"'{key}' is {manifest.get(key)!r} but the Claude manifest has {claude.get(key)!r}; copy it from plugins/kit/.claude-plugin/plugin.json"))
    skills_field = manifest.get("skills")
    skills_path = _grok_path(skills_field) if isinstance(skills_field, str) else None
    if skills_path is None or skills_path.rstrip("/") != "skills":
        out.append(Finding("ERROR", manifest_rel, f"'skills' is {skills_field!r}; it must point to the plugin's skills folder, \"./skills/\""))

    table = _read_json_object(table_path)
    if table is None:
        out.append(Finding("ERROR", table_rel, f"{table_rel} is missing or not a JSON object; add one entry per agent: {{\"<agent>\": {{\"ship\": true}}}} or {{\"ship\": false, \"reason\": \"...\", \"fallback\": \"what Grok Build does instead\"}}"))
        return out
    shipped: set[str] = set()
    fallbacks: dict[str, str] = {}
    for name in sorted(kit.agent_names):
        if name not in table:
            out.append(Finding("ERROR", table_rel, f"agent '{name}' has no entry in {table_rel}; add {{\"ship\": true}} or {{\"ship\": false, \"reason\": \"...\", \"fallback\": \"...\"}}"))
    for name, entry in sorted(table.items()):
        if name not in kit.agent_names:
            out.append(Finding("ERROR", table_rel, f"entry '{name}' has no file in plugins/kit/agents; remove the entry"))
            continue
        if not isinstance(entry, dict):
            out.append(Finding("ERROR", table_rel, f"entry '{name}' is not a JSON object; write {{\"ship\": true}} or {{\"ship\": false, ...}}"))
            continue
        ship = entry.get("ship")
        if ship is True:
            shipped.add(name)
        elif ship is False:
            for key, what in (("reason", "why it is not shipped"), ("fallback", "what Grok Build does instead")):
                value = entry.get(key)
                if not (isinstance(value, str) and value.strip()):
                    out.append(Finding("ERROR", table_rel, f"entry '{name}': ship false needs a non-empty \"{key}\" ({what})"))
            if isinstance(entry.get("fallback"), str) and entry["fallback"].strip():
                fallbacks[name] = entry["fallback"].strip()
        else:
            out.append(Finding("ERROR", table_rel, f"entry '{name}': \"ship\" must be true or false"))
    unshipped = sorted(kit.agent_names - shipped)

    listed = manifest.get("agents")
    listed = [listed] if isinstance(listed, str) else listed
    if not isinstance(listed, list) or not all(isinstance(item, str) for item in listed):
        out.append(Finding("ERROR", manifest_rel, "'agents' must be a list of paths such as \"./agents/<name>.md\", one per shipped agent"))
        listed = []
    expected = {f"agents/{name}.md": name for name in shipped}
    seen: set[str] = set()
    for item in listed:
        path = _grok_path(item)
        if path is None:
            out.append(Finding("ERROR", manifest_rel, f"'agents' path {item!r} is absolute, climbs out of the plugin or holds a backslash; use \"./agents/<name>.md\""))
            continue
        if path.rstrip("/") == "agents":  # the directory form: every agent
            if unshipped:
                out.append(Finding("ERROR", manifest_rel, f"'agents' is the directory {item}, which ships every agent, but {', '.join(unshipped)} has ship false; list the shipped agents one by one"))
            seen |= set(expected)
            continue
        if path in seen:
            out.append(Finding("ERROR", manifest_rel, f"'agents' lists {item} twice; remove the duplicate"))
        seen.add(path)
        name = Path(path).stem
        if path in expected:
            continue
        if path == f"agents/{name}.md" and name in kit.agent_names:
            out.append(Finding("ERROR", manifest_rel, f"'agents' lists {item} but its ship entry is false; remove it from the list or set ship true"))
        elif not (kit.plugin / path).is_file():
            out.append(Finding("ERROR", manifest_rel, f"'agents' path {item} does not exist; remove it or fix the path"))
        else:
            out.append(Finding("ERROR", manifest_rel, f"'agents' lists {item}, which is not an agent file of the kit; the list must equal the shipped agents"))
    for path in sorted(expected):
        if path not in seen:
            out.append(Finding("ERROR", manifest_rel, f"'agents' is missing ./{path}, which {table_rel} ships; add it, since a manifest field replaces folder discovery"))

    if not market_path.exists():
        out.append(Finding("ERROR", market_rel, f"is missing but {manifest_rel} exists; the marketplace file is how Grok Build finds the plugin"))
    else:
        out.extend(_marketplace_findings(kit, market_path, market_rel))

    for agent in kit.agents:
        if GROK_POINTER not in _body(agent.path.read_text(encoding="utf-8")):
            out.append(Finding("ERROR", _rel(root, agent.path), f"lacks the Grok Build pointer sentence in its body (after the closing ---); add: {GROK_POINTER}: ..."))

    if unshipped:
        own = {a.path for a in kit.agents if a.name in unshipped}
        for path, text in _plugin_text_files(kit.plugin):
            if path in own:
                continue
            for name in sorted(set(KIT_REF_RE.findall(text)) & set(unshipped)):
                if name not in fallbacks:
                    out.append(Finding("ERROR", _rel(root, path), f"names {PLUGIN_NAME}:{name}, which is not shipped to Grok Build ({table_rel}); drop the reference, ship the agent or give its entry a \"fallback\""))
            for name in sorted(_bare_agent_names(text) & set(unshipped)):
                if name not in fallbacks:
                    out.append(Finding("ERROR", _rel(root, path), f"names `{name}` (in backticks or as subagent_type), which is not shipped to Grok Build ({table_rel}); drop the reference, ship the agent or give its entry a \"fallback\""))
        reference = root / GROK_REFERENCE
        ref_text = reference.read_text(encoding="utf-8") if reference.is_file() else ""
        rows = _table_rows(ref_text)
        for name, fallback in sorted(fallbacks.items()):
            name_re = re.compile(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])")
            if name in unshipped and not any(any(name_re.search(cell) for cell in row) and any(fallback in cell for cell in row) for row in rows):
                out.append(Finding("ERROR", GROK_REFERENCE.as_posix(), f"does not list the unshipped agent '{name}' with its fallback ({fallback!r}) in one Markdown table row (a line starting with `|`, not inside an HTML comment or a code fence, with the name in one cell and the fallback text in a cell); add a row naming both"))
    return out


def check_one_source(kit: Kit) -> list[Finding]:
    """Rule R10 (owner, 2026-12-22): the kit has one source, plugins/kit. A tracked file outside it at `.../agents/<kit agent>.md`
    or `.../<kit skill>/SKILL.md` is a hand copy (the CURSOR/ tree of PR #16 was one) that drifts from the source.

    Scope: the files `git ls-files` lists (the index, so a staged copy counts, an untracked one does not until `git add`),
    `.claude/` included (a project copy of an agent or skill in `.claude/agents/` or `.claude/skills/` is the same drift, and
    `.claude/worktrees` is never tracked). Limits: the match is by file name and parent folder name, case-sensitive, not by
    content; a copy under another folder name is not found. Outside a git repository the rule cannot run and says so as a WARN."""
    done = run_git("-C", str(kit.root), "ls-files", "-z", capture_output=True)
    if done.returncode != 0:
        return [Finding("WARN", ".", "one source: not a git repository, so the copy check did not run (it reads `git ls-files`)")]
    plugin_rel = kit.plugin.relative_to(kit.root).as_posix() + "/"
    out: list[Finding] = []
    for rel in done.stdout.decode("utf-8", "surrogateescape").split("\0"):
        parts = rel.split("/")
        if not rel or rel.startswith(plugin_rel) or len(parts) < 2:
            continue
        folder, name = parts[-2], parts[-1]
        copy = (folder == "agents" and name.endswith(".md") and name[:-3] in kit.agent_names) or (
            name == "SKILL.md" and folder in kit.skill_names)
        if copy:
            out.append(Finding("ERROR", rel, "one source: delete the copy; Grok Build reads plugins/kit through .cursor-plugin"))
    return out


# One ordered list: adding a rule is one function taking the Kit plus one entry here.
RULES = [
    check_json,
    check_upstream,
    check_skills,
    check_agents,
    check_frontmatter_fields,
    check_references,
    check_leaks,
    check_em_dash,
    check_user_only,
    check_pinned_actions,
    check_roster,
    check_prose_lint,
    check_worktree_checkout,
    check_no_merge,
    check_grok_manifest,
    check_one_source,
]


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1]
    findings = check(root)
    for finding in findings:
        print(finding)
    errors = sum(f.level == "ERROR" for f in findings)
    warns = sum(f.level == "WARN" for f in findings)
    print(f"check_kit: {errors} ERROR, {warns} WARN")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
