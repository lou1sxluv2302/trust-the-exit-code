---
name: platforms
description: "Grok Build adaptation for kit: maps the Claude Code tool names, paths and agent fields kit skills and agents use to Grok Build, desktop and TUI. Load first whenever a kit skill or agent runs in Grok Build; never needed in Claude Code."
---

Kit skills and agents are written for Claude Code: they name its tools (Skill, Agent), its paths (`.claude/`, `CLAUDE.md`) and its agent fields (`tools`, `skills`, `memory`). This skill says what each becomes in Grok Build.

## Which harness are you in

Go by what you are told, not by what you can open. Ask first: does your system prompt or harness name Grok Build? If it does, you are in Grok Build, whatever the project files say: the TUI loads `CLAUDE.md`, and a mention of Claude Code there (or in any project file) does not make this Claude Code. Then:

- Claude Code: your system prompt names Claude Code and nothing names Grok Build, or the shell has `CLAUDECODE=1` in its environment. Stop here; nothing in this skill applies.
- Grok desktop (the Agents Window): your system prompt names Grok Build and the project config lives under `.cursor/` (personal config under `~/.cursor/`).
- Grok TUI (the `grok` command): your system prompt names Grok Build and the project config lives under `.grok/` (personal config under `~/.grok/`). It also reads Claude Code's files.

Do not tell them apart by `.claude-plugin/` (the plugin ships both manifests), by having an Agent tool (several kit agents have none), or by a tool name alone.

If you cannot tell, say so and read the rows of the reference that name both surfaces ("Both surfaces" and "Claude Code hooks").

## What to do

Read [references/grok-build.md](references/grok-build.md) in full, then the section for your surface. Where a row there contradicts the kit file you are following, the row wins for tool names, paths and agent fields; the kit file wins for everything else.
