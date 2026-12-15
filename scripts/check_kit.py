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


def parse_frontmatter(text: str) -> dict[str, object] | None:
    """Parse the YAML subset used by agents and skills: scalars, quoted scalars, block lists."""
    if not text.startswith("---"):
        return None
    lines = text.splitlines()
    try:
        end = lines[1:].index("---") + 1
    except ValueError:
        return None
    data: dict[str, object] = {}
    key: str | None = None
    for raw in lines[1:end]:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        item = re.match(r"^\s+-\s+(.*)$", raw)
        if item and key is not None:
            current = data.get(key)
            if not isinstance(current, list):
                current = []
                data[key] = current
            current.append(_unquote(item.group(1)))
            continue
        pair = re.match(r"^([A-Za-z][\w-]*):\s*(.*)$", raw)
        if pair:
            key = pair.group(1)
            data[key] = _unquote(pair.group(2)) if pair.group(2) else []
        # nested mappings (e.g. metadata:) are kept as raw keys only
    return data


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix()


def load_upstream(root: Path) -> dict:
    path = root / "upstream.json"
    if not path.exists():
        return {"sources": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def forked_skill_names(upstream: dict) -> set[str]:
    names: set[str] = set()
    for source in upstream.get("sources", {}).values():
        names.update(source.get("skills", {}).keys())
    return names


def check(root: Path) -> list[Finding]:
    root = root.resolve()
    findings: list[Finding] = []
    plugin = root / PLUGIN_DIR
    skills_dir = plugin / "skills"
    agents_dir = plugin / "agents"

    skill_names = {p.name for p in skills_dir.iterdir() if p.is_dir()} if skills_dir.exists() else set()
    agent_names = {p.stem for p in agents_dir.glob("*.md")} if agents_dir.exists() else set()
    external = set()
    ext_file = plugin / "external-skills.txt"
    if ext_file.exists():
        external = {
            line.strip() for line in ext_file.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")
        }

    findings += check_json(root)
    upstream = load_upstream(root)
    forked = forked_skill_names(upstream)
    findings += check_upstream(root, upstream, skill_names)
    findings += check_skills(root, skills_dir)
    findings += check_agents(root, agents_dir, skill_names, external)
    findings += check_references(root, plugin, skill_names, agent_names)
    findings += check_leaks(root)
    findings += check_em_dash(root, forked)
    findings += check_user_only(root, plugin, user_only_skills(skills_dir))
    findings += check_pinned_actions(root)
    findings += check_roster(root, agents_dir, agent_names)
    findings += check_prose_lint(root, plugin)
    return findings


ROSTER_DOCS = ("README.md", "README.vi.md")
ROSTER_DIAGRAMS = ("docs/workflow.svg", "docs/workflow.vi.svg")


def check_roster(root: Path, agents_dir: Path, agent_names: set[str]) -> list[Finding]:
    """Every agent is reachable from the coordinator and shown in each README and workflow diagram."""
    out = []
    coordinator = agents_dir / "coordinator.md"
    if coordinator.exists():
        fm = parse_frontmatter(coordinator.read_text(encoding="utf-8")) or {}
        tools = str(fm.get("tools", ""))
        for name in sorted(agent_names - {"coordinator"}):
            if f"kit:{name}" not in tools:
                out.append(Finding("ERROR", _rel(root, coordinator), f"tools Agent(...) allowlist is missing kit:{name}"))
    for doc in ROSTER_DOCS:
        path = root / doc
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for name in sorted(agent_names):
            if f"`{name}`" not in text:
                out.append(Finding("ERROR", doc, f"agent '{name}' is not listed (as `{name}`)"))
    for diagram in ROSTER_DIAGRAMS:
        path = root / diagram
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for name in sorted(agent_names):
            if name not in text:
                out.append(Finding("ERROR", diagram, f"agent '{name}' is missing from the workflow diagram"))
    return out


def user_only_skills(skills_dir: Path) -> set[str]:
    """Skills with disable-model-invocation: true. Claude Code neither preloads them into
    agents nor lets the model call them (verified 2026-12-10, Claude Code 2.1.278)."""
    names = set()
    if not skills_dir.exists():
        return names
    for skill_md in skills_dir.glob("*/SKILL.md"):
        fm = parse_frontmatter(skill_md.read_text(encoding="utf-8")) or {}
        if str(fm.get("disable-model-invocation", "")).lower() == "true":
            names.add(skill_md.parent.name)
    return names


def check_user_only(root: Path, plugin: Path, user_only: set[str]) -> list[Finding]:
    out = []
    agents_dir = plugin / "agents"
    for path in sorted(agents_dir.glob("*.md")) if agents_dir.exists() else []:
        fm = parse_frontmatter(path.read_text(encoding="utf-8")) or {}
        skills = fm.get("skills") or []
        for skill in skills if isinstance(skills, list) else []:
            bare = skill.split(":", 1)[-1]
            if bare in user_only:
                out.append(Finding("ERROR", _rel(root, path), f"preloads '{skill}', which has disable-model-invocation: true and is silently skipped; drop it or tell the user to run /{PLUGIN_NAME}:{bare}"))
    for path in sorted(plugin.rglob("*.md")) if plugin.exists() else []:
        text = path.read_text(encoding="utf-8")
        for clause in re.findall(r"Skill tool(?:[^.;:\n]|:(?=\S))*", text):
            for name in re.findall(PLUGIN_NAME + r":([a-z0-9-]+)", clause):
                if name in user_only:
                    out.append(Finding("ERROR", _rel(root, path), f"tells the model to call '{PLUGIN_NAME}:{name}' with the Skill tool, but it is user-only (disable-model-invocation)"))
    return out


def check_json(root: Path) -> list[Finding]:
    out = []
    for path in root.rglob("*.json"):
        if SKIP_DIRS & set(path.relative_to(root).parts):
            continue
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            out.append(Finding("ERROR", _rel(root, path), f"invalid JSON: {exc}"))
    return out


def check_upstream(root: Path, upstream: dict, skill_names: set[str]) -> list[Finding]:
    out = []
    for repo, source in upstream.get("sources", {}).items():
        if not re.fullmatch(r"[0-9a-f]{7,40}", source.get("sha", "")):
            out.append(Finding("ERROR", "upstream.json", f"{repo}: missing or malformed sha"))
        for name in source.get("skills", {}):
            if name not in skill_names:
                out.append(Finding("ERROR", "upstream.json", f"forked skill '{name}' not found in {PLUGIN_DIR.as_posix()}/skills"))
    return out


def check_skills(root: Path, skills_dir: Path) -> list[Finding]:
    out = []
    if not skills_dir.exists():
        return out
    for folder in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
        skill_md = folder / "SKILL.md"
        rel = _rel(root, skill_md)
        if not skill_md.exists():
            out.append(Finding("ERROR", _rel(root, folder), "skill folder has no SKILL.md"))
            continue
        fm = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
        if fm is None:
            out.append(Finding("ERROR", rel, "missing YAML frontmatter"))
            continue
        if fm.get("name") != folder.name:
            out.append(Finding("ERROR", rel, f"name '{fm.get('name')}' must equal folder name '{folder.name}'"))
        if not fm.get("description"):
            out.append(Finding("ERROR", rel, "description is empty"))
    return out


def check_agents(root: Path, agents_dir: Path, skill_names: set[str], external: set[str]) -> list[Finding]:
    out = []
    if not agents_dir.exists():
        return out
    for path in sorted(agents_dir.glob("*.md")):
        rel = _rel(root, path)
        fm = parse_frontmatter(path.read_text(encoding="utf-8"))
        if fm is None:
            out.append(Finding("ERROR", rel, "missing YAML frontmatter"))
            continue
        if fm.get("name") != path.stem:
            out.append(Finding("ERROR", rel, f"name '{fm.get('name')}' must equal file name '{path.stem}'"))
        if not fm.get("description"):
            out.append(Finding("ERROR", rel, "description is empty"))
        for field in sorted(PLUGIN_AGENT_IGNORED_FIELDS & fm.keys()):
            out.append(Finding("ERROR", rel, f"field '{field}' is ignored for plugin agents; enforce it another way"))
        tools = _tool_names(fm.get("tools"))
        denied = _tool_names(fm.get("disallowedTools"))
        for field, names in (("tools", tools), ("disallowedTools", denied)):
            for base in names:
                if base in DISABLED_TOOLS:
                    out.append(Finding("ERROR", rel, f"{field}: '{base}' is {DISABLED_TOOLS[base]}"))
                elif base not in KNOWN_TOOLS and not base.startswith("mcp__"):
                    out.append(Finding("WARN", rel, f"{field}: unknown tool '{base}'"))
        if READ_ONLY_RE.search(str(fm.get("description", ""))):
            for tool in sorted((WRITE_TOOLS | SHELL_TOOLS) & set(tools)):
                out.append(Finding("ERROR", rel, f"description says read-only but tools lists '{tool}'"))
            if not tools:
                out.append(Finding("ERROR", rel, "description says read-only but has no tools list, so it inherits a shell"))
            missing = sorted(WRITE_TOOLS - set(denied))
            if missing:
                out.append(Finding("ERROR", rel, f"description says read-only but disallowedTools does not deny {', '.join(missing)} (memory and inherited tools re-add them)"))
        if fm.get("memory") and fm.get("isolation") == "worktree":
            out.append(Finding("ERROR", rel, "memory with isolation: worktree writes memory into the temporary worktree, which is discarded; drop one"))
        skills = fm.get("skills") or []
        if isinstance(skills, str):
            skills = [s.strip() for s in skills.split(",") if s.strip()]
        if len(skills) > MAX_PRELOADED_SKILLS:
            out.append(Finding("ERROR", rel, f"{len(skills)} preloaded skills; max is {MAX_PRELOADED_SKILLS}"))
        for skill in skills:
            bare = skill.split(":", 1)[1] if skill.startswith(PLUGIN_NAME + ":") else skill
            if bare in skill_names:
                continue
            if skill in external:
                continue
            out.append(Finding("ERROR", rel, f"skill '{skill}' is neither in the kit nor in external-skills.txt"))
    return out


def _tool_names(value: object) -> list[str]:
    """Base tool names from a `tools`-style field: 'Agent(x, y), Read' -> ['Agent', 'Read']."""
    if isinstance(value, list):
        value = ", ".join(value)
    if not isinstance(value, str) or not value:
        return []
    return [tool.split("(", 1)[0].strip() for tool in _split_tools(value)]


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


def _link_exists(base: Path, file_part: str) -> bool:
    """Exists on every OS: Windows strips trailing dots and spaces from names, so it alone
    would accept "ref.md." or "..../x" that Linux CI rejects."""
    for seg in file_part.split("/"):
        if seg not in ("", ".", "..") and seg != seg.rstrip(". "):
            return False
    return (base / file_part).exists()


def check_references(root: Path, plugin: Path, skill_names: set[str], agent_names: set[str]) -> list[Finding]:
    out = []
    if not plugin.exists():
        return out
    known = skill_names | agent_names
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


def check_pinned_actions(root: Path) -> list[Finding]:
    """Every third-party action, also in commented template lines, is pinned to a full commit SHA:
    a tag can be moved to malicious code after review."""
    out = []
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


def check_leaks(root: Path) -> list[Finding]:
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


def check_em_dash(root: Path, forked: set[str]) -> list[Finding]:
    out = []
    forked_dirs = {root / PLUGIN_DIR / "skills" / name for name in forked}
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


def check_prose_lint(root: Path, plugin: Path) -> list[Finding]:
    out = []
    required = (plugin / "skills" / "prose-lint").exists()  # minimal fixtures without the skill skip the list
    for rel in PROSE_LINT_FILES:
        path = plugin / rel
        if not path.exists():
            if required:
                out.append(Finding("ERROR", _rel(root, path), "listed in PROSE_LINT_FILES but missing; fix the list"))
            continue
        if "kit:prose-lint" not in path.read_text(encoding="utf-8"):
            out.append(Finding("ERROR", _rel(root, path),
                               "delivers prose for people: must reference kit:prose-lint"))
    return out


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
