---
name: prose-lint
description: "Lint prose written for human readers (final report, PR body, README, HTML report, release note, email) with the tool for its language: slop-guard for English, the scan.py of kit:viet-nhu-nguoi for Vietnamese. Says which text to lint, which to leave out, the exact commands, and how to report a hit that required structure causes. Use before delivering any such text. Never for text agents read."
---

# Prose lint

The single source for linting prose that people read. Other skills and agents point here instead of repeating it.

## Cursor

You run inside Cursor. There is no Agent tool, no Skill tool, and no `kit:` prefix. Shell is the terminal. On Windows that is PowerShell. Do not rewrite commands as bash.

To follow another skill, Read its `SKILL.md`. Use the first file that exists:

1. The user Agent Store, `skills/<name>/SKILL.md` (the personal store path is in the session context).
2. `~/.cursor/skills/<name>/SKILL.md`.
3. The project's `.agents/skills/<name>/SKILL.md`, then `.cursor/skills/<name>/SKILL.md`.

The `kit:viet-nhu-nguoi` and `kit:pr` lines below stay as written. If that skill's `SKILL.md` is not on disk yet, say `not installed` and do not invent it.

## What is linted

Only prose for human readers: final report to the owner, PR description, README, results or HTML report, release note, email, slide text. Never agent-facing text (briefs, subagent reports, review records, CLAUDE.md, skills, agent files): slop-guard scores lists, colons and bold as tells, and agent files and skills score 5 to 74 for that reason alone.

## Pick the lint by language

- English: slop-guard.
- Vietnamese: `scan.py` of `kit:viet-nhu-nguoi`.
- Any other language: no lint exists. Say so in the delivery; read the text once for the tells a lint would flag (stock openers, inflated adjectives, "not just X but Y").

slop-guard passes Vietnamese silently, so never use it there.

## Lint only the free prose

A required template makes the whole document fail by design (a filled `kit:pr` body scores 3/100 from its own `**Door:**` labels). Copy only the free prose into a temporary file in the scratchpad or OS temp directory and lint that. Leave out:

- headings, labels and field names a template fixes (`**Door:**`, `Problem:`, table headers)
- tables, code blocks, diffs, diagrams, tree sketches, HTML and CSS markup
- terms the template you are filling, or an ADR, explicitly requires (for example the "Use exactly" list in [HTML-REPORT.md](../improve-codebase-architecture/assets/HTML-REPORT.md): `leverage`, `seam`). A required term that opens a list item goes together with its colon ("leverage: one interface" keeps "one interface"). A word that `GLOSSARY.md` merely defines is not excluded.

Keep sentences and list items you wrote yourself.

## Commands

English, from any folder (`-` reads stdin; needs `uv`, and without it say the lint was not run):

```
uvx --from slop-guard==0.5.0 sg -v -t 80 <file>
```

On Windows run that in PowerShell. Do not rewrite it as bash. Exit 0 passes (score at least 80 of 100; higher is cleaner). Exit 1 lists each tell with advice.

Vietnamese: call the Skill tool with `kit:viet-nhu-nguoi` and follow it, then run:

```
python -I <scan.py> --max 30 <absolute path of the file>
```

`<scan.py>` is `scripts/scan.py` in the folder named by "Base directory for this skill" when `kit:viet-nhu-nguoi` loaded, or `../viet-nhu-nguoi/scripts/scan.py` from the base directory shown when this skill loaded. Use that absolute path, so the command works from any session and folder. Run it as `python3` where that exists; on Windows `python3` can be a Store stub that exits 49, so use `python`. Pass the file by absolute path too: a relative path does not resolve, and a missing file also exits 1. Exit 0 passes; exit 1 means a score above 30, and higher means more tells.

## Fix and report

Fix what a hit flags without changing a fact, number, quotation, name or the strength of a claim. Re-run until it passes.

A hit you keep, because a required term, a quotation or a contrast the reader needs causes it, is not rewritten away. Name it in the delivery with its reason and its score. Write what was linted in one line: the file or section, the tool, the score before and after, the kept hits.
