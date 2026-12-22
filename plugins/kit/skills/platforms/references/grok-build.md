# Kit in Grok Build

Drafted from the Grok Build port by phgg-trann in PR #16.

Round A marker sentence (a test aid, ignore it otherwise): "The kit Grok Build reference carries the marker quillfeather-7f3a."

Kit files are written for Claude Code. This file says what their Claude Code names become in Grok Build (formerly Cursor). Every row has a source in its last column:

- `doc: <file>:<line>`: Grok Build documentation read 2026-12-22 (`plugins.md` desktop, `ref_plugins.md` manifest reference, `tui_plugins.md` TUI).
- `PR #16 port`: the colleague's mapping, written for Cursor and not tested in Grok Build yet.
- `probe in round A`: unknown until the round A checklist is run; treat as unverified.

A row sourced only from `PR #16 port` or `probe in round A` is a best guess: if it fails, say so, do not insist.

## Both surfaces

| Claude Code | Grok Build | Source |
|---|---|---|
| Skill tool, `/kit:<name>`, "call the Skill tool with `kit:tdd`" | Read that skill's `SKILL.md` and follow it. Skills are also slash commands: `/<skill-name>` | PR #16 port; doc: tui_plugins.md:18 |
| `kit:<agent>` as a hand-off target | The subagent of that name | PR #16 port; whether the name carries a `kit:` prefix: probe in round A |
| Agent tool, "spawn a subagent" | A subagent task. Subagents are independent child sessions that run in parallel | doc: tui_plugins.md:68-70 |
| "Base directory for this skill" | The folder the `SKILL.md` was read from | PR #16 port |
| Skill frontmatter `allowed-tools` | Does not grant or restrict tools | doc: tui_plugins.md:28 |
| Skill frontmatter `model`, `effort` | Accepted, not applied | doc: tui_plugins.md:34 |
| Skill frontmatter `disable-model-invocation: true` | Slash command only, no automatic invocation | doc: tui_plugins.md:31 |
| Agent frontmatter `tools`, `disallowedTools`, `skills`, `memory`, `color`, `isolation` | The documented agent fields are `name` and `description` only; whether the others limit anything is unknown. Do not rely on a tool limit or a skill preload: load what the file names yourself, and keep to the limits its text states | doc: ref_plugins.md:276-281; the rest: probe in round A |
| Agent `model: sonnet` or `opus` or `haiku` | Not mapped yet. The port wrote `claude-sonnet-5-5-medium`, `claude-opus-5-5-high`, `claude-sonnet-5-5-low` and omitted `inherit` | PR #16 port; probe in round A |
| `CLAUDE.md` | Pending owner decision. Facts only: the TUI reads `CLAUDE.md`, `CLAUDE.local.md` and `.claude/rules/` as well as the `AGENTS.md` family; the desktop surface reads rules (`.mdc`, `alwaysApply`) and, per the port, `AGENTS.md` | doc: tui_plugins.md:76, :80; doc: ref_plugins.md:181-203; PR #16 port |
| Shell commands in a skill | Keep them. On Windows the shell may be PowerShell, so do not rewrite `.sh` scripts as bash from memory: check which shell you have | PR #16 port; shell per surface: probe in round A |

## Grok desktop (Agents Window, `.cursor/`)

| Topic | Grok desktop | Source |
|---|---|---|
| Manifest | `.cursor-plugin/plugin.json`. A manifest field such as `agents` or `skills` replaces folder discovery for that component | doc: ref_plugins.md:72, :177 |
| Install a plugin | Customize, Install, then a project or user scope. Local testing: copy the plugin to `~/.cursor/plugins/local/<name>` and reload the window. Enterprise admins may disable local imports | doc: plugins.md:225-240, :338-361 |
| Skill folders | Personal `~/.cursor/skills/`; project `.cursor/skills/` and `.agents/skills/`; installed plugins. The port's lookup order was Agent Store, `~/.cursor/skills/`, then `.agents/skills/`, then `.cursor/skills/`; it omitted plugin installs | doc: plugins.md:207; PR #16 port |
| `.claude/skills/` | The port never used it. Whether the desktop reads it: unknown | PR #16 port; probe in round A |
| Agent folders | Plugin `agents/*.md`; personal `~/.cursor/agents/`; project `.cursor/agents/` | doc: ref_plugins.md:56, :171; PR #16 port |
| Subagent call | Task tool with `subagent_type`; state `readonly` on the call when the agent must not write. This is desktop vocabulary | PR #16 port |
| Hooks | Plugin `hooks/hooks.json`, or project `.cursor/hooks.json`, shape `{"version": 1, "hooks": {"<event>": [{"command": "..."}]}}` with camelCase events: `sessionStart`, `sessionEnd`, `preToolUse`, `postToolUse`, `postToolUseFailure`, `subagentStart`, `subagentStop`, `beforeShellExecution`, `afterShellExecution`, `beforeMCPExecution`, `afterMCPExecution`, `beforeReadFile`, `afterFileEdit`, `beforeSubmitPrompt`, `preCompact`, `stop`, `afterAgentResponse`, `afterAgentThought`, plus Tab and `workspaceOpen` events | doc: ref_plugins.md:314-345; project path and `version`: PR #16 port |
| Hook payloads, exit codes, environment variables | Not documented in the pages read. Never assume a Claude Code payload or exit code 2 blocks | probe in round A |
| Tool names (Read, Grep, Glob, Shell, Write, StrReplace) | The port lists these for the desktop agent | PR #16 port |

## Grok TUI (`grok`, `.grok/`)

| Topic | Grok TUI | Source |
|---|---|---|
| Install a plugin | Plugins load from `./.grok/plugins/`, `~/.grok/plugins/`, marketplace installs under `~/.grok/plugins/marketplaces/`, paths in `[plugins] paths` of `~/.grok/config.toml`, and `--plugin-dir <PATH>`. Manage them with `/plugins`, `/hooks`, `/skills` or `/mcps` | doc: tui_plugins.md:40-48 |
| Claude Code plugins | Read as they are: Claude Code marketplaces, plugins, skills, agents, hooks and instruction files, alongside `.grok/` | doc: tui_plugins.md:72-76 |
| Which manifest wins when a plugin has both `.claude-plugin/` and `.cursor-plugin/` | Unknown | probe in round A |
| Skill folders | `./.grok/skills/` (walked up to the repo root), `~/.grok/skills/`, enabled plugins' `skills/`, `[skills] paths` in `config.toml`, and `~/.agents/skills/` | doc: tui_plugins.md:11-16, :80-83 |
| Hooks | `~/.grok/hooks/` (more roots in `~/.grok/hooks-paths`), project `.grok/hooks/` (needs `/hooks-trust`), and enabled plugins; plugin hooks get `GROK_PLUGIN_ROOT` and `GROK_PLUGIN_DATA`. Not `.cursor/hooks.json` | doc: tui_plugins.md:54-60 |
| Hook payloads, event names, exit codes | The format is on a page not read yet ("Hooks" under build/features) | probe in round A |
| Instruction files | `CLAUDE.md`, `Claude.md`, `CLAUDE.local.md`, `.claude/rules/`, and `AGENTS.md`, `Agents.md`, `AGENT.md` walked from the working directory to the repo root | doc: tui_plugins.md:76, :80 |
| Subagent call and tool names | Not documented in the page read | probe in round A |
