"""Deterministic checks for trust-the-exit-code. Stdlib only.

Usage: python scripts/check_kit.py [repo_root]
Exit code 1 if any ERROR. WARN lines do not fail the run.
Each rule has a must-fail test in tests/test_check_kit.py.
"""
from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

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


def frontmatter_lines(text: str) -> list[str] | None:
    """The lines between the opening `---` and the closing `---` line, or None if there is no
    frontmatter. Both lines are exactly `---` (a `----` or `--- ` opener is not accepted: YAML
    tools disagree on it). The one reader of the bounds: every frontmatter parser here goes through it."""
    if not text.startswith("---"):
        return None
    lines = text.splitlines()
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
    first = text.splitlines()[0]
    if first != "---":
        return [f"frontmatter line 1: {first!r} is not supported (the opener must be exactly ---)"]
    lines = frontmatter_lines(text)
    return [] if lines is None else _read(lines)[1]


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
RULE_KEYS = frozenset({
    "name", "description", "tools", "disallowedTools", "skills", "memory", "isolation",
    "disable-model-invocation",
}) | frozenset(PLUGIN_AGENT_IGNORED_FIELDS)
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
                for sub_idx, sub_line in sub:
                    if MAP_LINE_RE.match(sub_line) or COLON_SPACE_RE.search(_plain(sub_line.strip())):
                        bad(sub_idx, "a mapping under a value")
    else:
        for n, (idx, line) in enumerate(rows):
            why = _value_problem(line) if n == 0 else None
            if why or (n and COLON_SPACE_RE.search(_plain(line.strip()))):
                bad(idx, why or "a colon followed by a space inside a plain value; quote the value")


def _read(lines: list[str]) -> tuple[dict[str, object], list[str]]:
    """(data, problems) for the frontmatter lines (the opener is file line 1)."""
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
        return text

    def fold_continuation(parts: list[str], ended: bool, body: list[str], first_idx: int) -> str:
        """Fold the lines that continue a plain scalar: a line break is a space, a blank line a newline."""
        blanks = 0
        for m, line in enumerate(body, first_idx):
            if tabbed(line):
                continue
            stripped = line.strip()
            if not stripped:
                blanks += 1
            elif stripped.startswith("#"):
                ended = True
            elif ended:
                bad(m, "text after a comment ends the value")
            elif MAP_LINE_RE.match(line) or COLON_SPACE_RE.search(_plain(stripped)):
                bad(m, "a mapping under a value")
            else:
                parts += ["\n" * blanks if blanks else "", _plain(stripped)]
                blanks = 0
                ended = _plain(stripped) != stripped
        return _fold(parts)

    i = 0
    while i < n:
        raw = lines[i]
        if not raw.strip() or raw.lstrip().startswith("#") or tabbed(raw):
            i += 1
            continue
        pair = TOP_KEY_RE.match(raw)
        if not pair:
            bad(i, "an item with no key before it" if ITEM_RE.match(raw) else "a key is bare letters, digits, - or _ followed by a colon")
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
        commented = False
        if not quoted:
            commented = _plain(head) != head
            head = _plain(head)
        j = i  # the lines that belong to this key: blank, indented, and (for an empty value) zero-indent items
        while j < n:
            line = lines[j]
            if not line.strip() or line[0] in " \t" or (not head and (ITEM_RE.match(line) or line.startswith("#"))):
                j += 1
            else:
                break
        body = lines[i:j]
        body_start = i
        content = [(k, l) for k, l in enumerate(body, i) if l.strip() and not l.strip().startswith("#") and not tabbed(l)]
        if BLOCK_HEADER_RE.match(head):
            k = i
            while k < n and (not lines[k].strip() or lines[k][0] == " "):
                k += 1
            value, ok = _block_scalar(head, lines[i:k])
            if not ok:
                bad(start, "a block scalar line is indented less than its first line")
            data[key] = value
            i = k
            continue
        i = j
        if quoted:
            quote, cur, parts, m = head[0], head[1:], [], start
            consumed = start
            while True:
                end = _quote_end(cur, quote, 0)
                if end >= 0:
                    parts.append(cur[:end])
                    if _plain(cur[end + 1:]):
                        bad(start, "text after the closing quote")
                    consumed = m
                    break
                parts.append(cur.rstrip() if m == start else cur)
                blanks, m2 = 0, m + 1
                while m2 < j and not lines[m2].strip():
                    m2 += 1
                    blanks += 1
                if m2 >= j:
                    bad(start, "an unclosed quote")
                    consumed = m
                    break
                parts.append("\n" * blanks if blanks else "")
                m, cur = m2, lines[m2].strip()
            value = _unescape(_fold(parts), quote)
            if value is None:
                bad(start, "this escape in a double-quoted value; use single quotes")
            data[key] = value if value is not None else _fold(parts)
            for m in range(consumed + 1, j):
                if lines[m].strip() and not lines[m].strip().startswith("#") and not tabbed(lines[m]):
                    bad(m, "text after a quoted value")
            continue
        if head:
            why = _value_problem(head)
            if why:
                bad(start, why)
                data[key] = head
                continue
            value = fold_continuation([head], commented, body, body_start)
            data[key] = [] if value in NULLS else value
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
        else:
            why = _value_problem(first)
            if why:
                bad(content[0][0], why)
            value = fold_continuation([], False, body, body_start)
            data[key] = [] if value in NULLS else value
    return data, problems


def _fold(parts: list[str]) -> str:
    """Join plain-scalar lines the YAML way: a line break becomes one space, a blank line one newline."""
    out = ""
    for part in parts:
        if part.startswith("\n") or part == "":
            out += part
        else:
            out += (" " if out and not out.endswith("\n") else "") + part
    return out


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
            for base in names:
                if base in DISABLED_TOOLS:
                    out.append(Finding("ERROR", rel, f"{field}: '{base}' is {DISABLED_TOOLS[base]}"))
                elif base not in KNOWN_TOOLS and not base.startswith("mcp__"):
                    out.append(Finding("WARN", rel, f"{field}: unknown tool '{base}'"))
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


# One ordered list: adding a rule is one function taking the Kit plus one entry here.
RULES = [
    check_json,
    check_upstream,
    check_skills,
    check_agents,
    check_references,
    check_leaks,
    check_em_dash,
    check_user_only,
    check_pinned_actions,
    check_roster,
    check_prose_lint,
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
