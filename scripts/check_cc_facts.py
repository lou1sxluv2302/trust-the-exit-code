"""List the Claude Code facts in CLAUDE.md marked "tested <date>" and which may be stale. Local only: CI has no Claude Code.

  python scripts/check_cc_facts.py [--installed X.Y.Z] [--strict] [--file CLAUDE.md]

A fact is OLDER when the Claude Code version recorded in the same clause is below the installed one,
UNKNOWN when it records none. Default exit 0 (a report); --strict exits 1 on any OLDER or UNKNOWN.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTED_RE = re.compile(r"tested (\d{4}-\d{2}-\d{2})")
VERSION_RE = re.compile(r"Claude Code (\d+\.\d+\.\d+)")
SEMVER_RE = re.compile(r"\d+\.\d+\.\d+")


def as_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def find_facts(text: str) -> list[dict]:
    """Every "tested <date>" with its line number, the version in the same clause (up to `)` or `;`) and an excerpt."""
    facts = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in TESTED_RE.finditer(line):
            clause = re.split(r"[);]", line[match.end():], maxsplit=1)[0]
            version = VERSION_RE.search(clause)
            start = max(0, match.start() - 50)
            excerpt = ("..." if start else "") + line[start:match.end() + 40].strip()
            facts.append({"line": number, "date": match.group(1),
                          "version": version.group(1) if version else None, "excerpt": excerpt})
    return facts


def installed_version() -> str | None:
    if not shutil.which("claude"):
        return None
    done = subprocess.run(["claude", "--version"], capture_output=True, text=True, encoding="utf-8")
    found = re.search(r"\d+\.\d+\.\d+", done.stdout)
    return found.group(0) if found else None


def status(fact: dict, installed: str) -> str:
    if fact["version"] is None:
        return "UNKNOWN"
    return "OLDER" if as_tuple(fact["version"]) < as_tuple(installed) else "ok"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--installed", help="Claude Code version to compare against (default: from `claude --version`)")
    parser.add_argument("--strict", action="store_true", help="exit 1 when any fact is OLDER or UNKNOWN")
    parser.add_argument("--file", default=str(ROOT / "CLAUDE.md"))
    args = parser.parse_args()
    if args.installed is not None and not SEMVER_RE.fullmatch(args.installed):
        parser.error("--installed must look like 2.1.353")
    installed = args.installed or installed_version()
    if installed is None:
        print("cc_facts: no `claude` on PATH and no --installed given; nothing to compare")
        return 0
    facts = find_facts(Path(args.file).read_text(encoding="utf-8"))
    older = unknown = 0
    for fact in facts:
        state = status(fact, installed)
        older += state == "OLDER"
        unknown += state == "UNKNOWN"
        recorded = f"Claude Code {fact['version']}" if fact["version"] else "no version recorded"
        print(f"{state:7} line {fact['line']}: tested {fact['date']}, {recorded}: {fact['excerpt']}")
    print(f"cc_facts: {len(facts)} tested, {older} older, {unknown} unknown (installed {installed})")
    return 1 if args.strict and (older or unknown) else 0


if __name__ == "__main__":
    sys.exit(main())
