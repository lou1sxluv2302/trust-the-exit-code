# Kit in Grok Build

Drafted from the Grok Build port by phgg-trann in PR #16 (commit 60f3895).

Round A marker sentence (a test aid, ignore it otherwise): "The kit Grok Build reference carries the marker quillfeather-7f3a."

Kit files are written for Claude Code. This file says what their Claude Code names become in Grok Build (formerly Cursor). Every row has a source in its last column. A source is one of:

- `doc: <key>, "<section>"`: a Grok Build documentation page read raw on 2026-12-22; the key is in the table below and the section is the heading on that page.
- `repo: <file>:<lines>`: the open-source Grok Build TUI, github.com/xai-org/grok-build at commit 2bdd1d6 (Apache-2.0), under `crates/codegen/`.
- `PR #16 port`: the colleague's mapping, written for Cursor and not tested in Grok Build yet.
- `probe in round A`: unknown until the round A checklist (`docs/platforms/grok-round-a.md` in the kit repo) is run; treat as unverified.

A row sourced only from `PR #16 port` or `probe in round A` is a best guess: if it fails, say so, do not insist.

| Key | Page |
|---|---|
| `d-plugins` | https://docs.grok.com/build/agents-window/plugins |
| `d-plugin-ref` | https://docs.grok.com/build/agents-window/reference/plugins |
| `d-subagents` | https://docs.grok.com/build/agents-window/subagents |
| `d-hooks` | https://docs.grok.com/build/agents-window/hooks |
| `d-claude-hooks` | https://docs.grok.com/build/agents-window/reference/third-party-hooks |
| `tui-plugins` | https://docs.grok.com/build/features/skills-plugins-marketplaces |
| `tui-hooks` | https://docs.grok.com/build/features/hooks |
| `tui-subagents` | https://docs.grok.com/build/features/subagents |
| `tui-rules` | https://docs.grok.com/build/features/project-rules |

## Both surfaces

| Claude Code | Grok Build | Source |
|---|---|---|
| Skill tool, `/kit:<name>`, "call the Skill tool with `kit:tdd`" | Read that skill's `SKILL.md` and follow it. Skills are also slash commands: `/<skill-name>`. Whether `kit:<name>` resolves: unknown | PR #16 port; doc: tui-plugins, "Skills"; probe in round A |
| `kit:<agent>` as a hand-off target | The subagent of that name. A plugin agent appears as `<plugin>:<agent>` in the TUI's `spawn_subagent` types, for example `my-plugin:reviewer` | repo: 16-subagents.md (crates/codegen/xai-grok-pager/docs/user-guide), section "Built-in Agent Types"; the desktop spelling: probe in round A |
| Agent tool, "spawn a subagent" | A subagent task. Subagents are independent child sessions that run in parallel. Desktop vocabulary: the Task tool | doc: tui-plugins, "Subagents"; doc: d-subagents, "How subagents work" |
| "Base directory for this skill" | The folder the `SKILL.md` was read from | PR #16 port; probe in round A |
| Skill frontmatter `allowed-tools` | Does not grant or restrict tools | doc: tui-plugins, "Skills" (field table) |
| Skill frontmatter `model`, `effort` | Accepted, not applied | doc: tui-plugins, "Skills" |
| Skill frontmatter `disable-model-invocation: true` | Slash command only, no automatic invocation | doc: tui-plugins, "Skills" (field table) |
| Agent frontmatter `tools`, `disallowedTools`, `skills`, `memory`, `color`, `isolation` | Plugin agents document `name` and `description` only. Do not rely on a tool limit or a skill preload: load what the file names yourself, and keep to the limits its text states | doc: d-plugin-ref, "Agent frontmatter fields"; whether the rest limit anything: probe in round A |
| Agent frontmatter `model: inherit` | `inherit` is the default on the desktop; the TUI treats `inherit` or no value as the parent's model | doc: d-subagents, "Model configuration"; repo: xai-grok-agent/src/config.rs:540 and :564-565 (`inherit`, empty or omitted all mean the parent's model) |
| Agent frontmatter `model: sonnet`, `opus`, `haiku` | The desktop takes a model ID such as `claude-opus-5`; an alias is not documented. The port wrote `claude-sonnet-5-5-medium`, `claude-opus-5-5-high`, `claude-sonnet-5-5-low` | doc: d-subagents, "Model configuration"; PR #16 port; probe in round A |
| Agent frontmatter `readonly: true` (kit sets it on `critic` and `security-auditor`) | Desktop: "the subagent runs with restricted write permissions (no file edits, no state-changing shell commands)". Whether a plugin agent's `readonly` is honoured, and whether the TUI reads it: probe in round A. Until then keep to the limit the agent's text states | doc: d-subagents, "Configuration fields"; probe in round A |
| Agent frontmatter `is_background: true` | Desktop: the subagent runs in the background without blocking the parent | doc: d-subagents, "Configuration fields" |
| Subagent depth (coordinator, adversarial-reviewer, interrogate's adversaries) | Desktop: the main agent and its direct subagents can launch subagents; a subagent launched by another subagent cannot. TUI user guide: only the top-level session spawns, "the maximum nesting depth is one", while `subagents.max_depth` exists in the config reference | doc: d-subagents, "FAQ"; repo: 16-subagents.md:399-401, section "Depth Limits"; repo: 26-config-reference.md:545, `subagents.max_depth`; which holds: probe in round A |
| Subagent waits and background | TUI: `spawn_subagent` has `run_in_background`, which "defaults to `true`" (Claude Code's default is to wait); read the result with `get_command_or_subagent_output`. Say `run_in_background: false` when a step needs the result at once | repo: 16-subagents.md:154 and :159, section "Spawning Subagents" |
| `CLAUDE.md` | The kit keeps `CLAUDE.md` as the one source and an `AGENTS.md` that only points to it. The TUI reads both: `CLAUDE.md`, `Claude.md`, `CLAUDE.local.md`, `.claude/rules/`, and the `AGENTS.md` family, from the repo root down to the working directory. The desktop reads `AGENTS.md` (and rules); read CLAUDE.md when AGENTS.md points to it | doc: tui-rules, "Discovery"; doc: tui-plugins, "Claude Code compatibility"; AGENTS.md on the desktop: PR #16 port, probe in round A |
| Shell commands in a skill | Keep them. On Windows the shell may be PowerShell, so do not rewrite `.sh` scripts as bash from memory: check which shell you have | PR #16 port; probe in round A |

## Claude Code hooks (guard.py and the settings the kit installs)

| Topic | Grok Build | Source |
|---|---|---|
| Does Grok read `.claude/settings.json` hooks? | Desktop: yes, from `.claude/settings.local.json`, `.claude/settings.json` and `~/.claude/settings.json`, when "Include Third-Party Plugins, Skills, and Other Configs" is on (it is by default). TUI: yes, Claude and desktop hook files are read as well | doc: d-claude-hooks, "Configuration locations"; doc: tui-hooks, "Configuration" |
| Event names | `PreToolUse` becomes `preToolUse`, `PostToolUse` `postToolUse`, `Stop` `stop`, `SubagentStop` `subagentStop`, `SessionStart` `sessionStart`, `SessionEnd` `sessionEnd`, `PreCompact` `preCompact`, `UserPromptSubmit` `beforeSubmitPrompt`. `Notification` and `PermissionRequest` are not supported | doc: d-claude-hooks, "Hook step mapping" and "Supported features" |
| Matcher tool names | Desktop mapping: `Bash` to `Shell`, `Edit` to `Write`, `Read`, `Write`, `Grep`, `Task`, `WebFetch`, `WebSearch` map to themselves, `Glob` is not supported. TUI: "Claude tool names such as `Bash`, `Read`, and `Edit` are mapped to Grok's automatically" | doc: d-claude-hooks, "Tool name mapping"; doc: tui-hooks, "Configuration" |
| Exit codes | Exit 2 blocks (equal to `permission: "deny"`); any other non-zero exit fails open, the action proceeds. In the TUI a timeout, crash or malformed output is also fail-open unless `failClosed` is set | doc: d-claude-hooks, "Exit code behavior"; doc: tui-hooks, "The script contract" |
| Stop hook | `decision: "block"` with a `reason` is an automatic follow-up (the desktop's `followup_message`). Default `loop_limit` is 5 for Grok hooks and null (no limit) for Claude Code hooks. TUI: exit 2 on Stop blocks and its stderr goes to the model | doc: d-claude-hooks, "`Stop` / `SubagentStop` response formats"; doc: d-hooks, "Configuration", "Per-script configuration options"; repo: 10-hooks.md:352 (exit 2 blocks with stderr as feedback when stdout has no usable JSON) and :369 (after 8 continuations in one turn the turn ends) |
| Several sources | "All matching hooks from every source run." Install the guard once, in `.claude/settings.json`, and do not also write `.cursor/hooks.json` or `.grok/hooks/` with the same command, or it may run twice | doc: d-claude-hooks, "Priority order"; whether an identical handler runs twice on the desktop: probe in round A |
| Hook stdin (TUI) | camelCase: `hookEventName`, `sessionId`, `cwd`, `workspaceRoot`, and for tool events `toolName` and `toolInput`. Claude Code sends snake_case (`tool_input`, `stop_hook_active`), so a guard written for Claude Code can see different keys here: the TUI guide says a script reading `.stop_hook_active` must switch to `.stopHookActive` | doc: tui-hooks, "The script contract"; repo: 10-hooks.md:473 |
| Hook stdin (desktop) | Its own format uses snake_case keys such as `conversation_id` and `hook_event_name`. What a Claude-sourced hook receives on the desktop: probe in round A | doc: d-hooks, "Input (all hooks)"; probe in round A |
| Project hooks and trust | Desktop: project hooks run without a separate trust step. TUI: project hooks, a project `.claude/settings.json` included, need `/hooks-trust` or `--trust` and are skipped silently until then; `~/.claude/settings.json` hooks are always trusted | doc: d-hooks, "How hooks differ on the two surfaces"; repo: 10-hooks.md:64-79 |

The guard and the Stop prose gate are not changed for Grok Build. Treat any of the rows above that a hook depends on as a probe result, not a promise.

## Grok desktop (Agents Window, `.cursor/`)

| Topic | Grok desktop | Source |
|---|---|---|
| Manifest | `.cursor-plugin/plugin.json`. A manifest field such as `agents` or `skills` replaces folder discovery for that component | doc: d-plugin-ref, "Grok Build plugin manifest" and "component discovery" |
| Install a plugin | Customize, then install into a project or user scope. Local testing: copy the plugin to `~/.cursor/plugins/local/<name>`, restart or run Developer: Reload Window. Enterprise admins may disable local imports | doc: d-plugins, "Installing plugins", "Test plugins locally" |
| Skill folders | Personal `~/.cursor/skills/` and installed plugins. Project `.cursor/skills/` and `.agents/skills/`: only in the port | doc: d-plugins, "Publish a skill to your team"; PR #16 port |
| `.claude/skills/` | Whether the desktop reads it: unknown | probe in round A |
| Agent folders | Plugin `agents/*.md`; project `.cursor/agents/`, `.claude/agents/`, `.grok/agents/`; user `~/.cursor/agents/`, `~/.claude/agents/`, `~/.grok/agents/`. `.cursor/` wins on a name clash | doc: d-subagents, "File locations"; doc: d-plugin-ref, "component discovery" |
| Subagent call | Task tool with `subagent_type`; state `readonly` on the call when the agent must not write | PR #16 port; doc: d-subagents, "Configuration fields" |
| Hooks of its own | Plugin `hooks/hooks.json`, or project `.cursor/hooks.json`, shape `{"version": 1, "hooks": {"<event>": [{"command": "..."}]}}` with camelCase events such as `sessionStart`, `preToolUse`, `postToolUse`, `subagentStart`, `subagentStop`, `beforeShellExecution`, `afterFileEdit`, `stop` | doc: d-plugin-ref, "Hooks format" |
| Tool names in matchers | `Shell`, `Read`, `Write`, `Grep`, `Task`, `Delete`, `WebFetch`, `WebSearch`, `MCP:<tool>` | doc: d-claude-hooks, "Tool name mapping"; doc: d-hooks, "Matcher configuration" (`Delete`, `MCP:<tool_name>`) |

## Grok TUI (`grok`, `.grok/`)

| Topic | Grok TUI | Source |
|---|---|---|
| Install a plugin | Plugins load from `./.grok/plugins/`, `~/.grok/plugins/`, marketplace installs under `~/.grok/plugins/marketplaces/`, paths in `[plugins] paths` of `~/.grok/config.toml`, and `--plugin-dir <PATH>`. Manage them with `/plugins`, `/hooks`, `/skills` or `/mcps` | doc: tui-plugins, "Plugins" |
| Claude Code plugins | Read as they are: Claude Code marketplaces, plugins, skills, agents, hooks and instruction files, alongside `.grok/` | doc: tui-plugins, "Claude Code compatibility" |
| Which manifest wins when a plugin has both `.claude-plugin/` and `.cursor-plugin/` | Unknown | probe in round A |
| Skill folders | `./.grok/skills/` (walked up to the repo root), `~/.grok/skills/`, enabled plugins' `skills/`, `[skills] paths` in `config.toml` | doc: tui-plugins, "Skills" |
| Hooks | `~/.grok/hooks/`, project `.grok/hooks/` (needs `/hooks-trust`), and enabled plugins; plugin hooks get `GROK_PLUGIN_ROOT` and `GROK_PLUGIN_DATA` | doc: tui-plugins, "Hooks" |
| Start a session as a named agent | `[agent] name = "<agent>"` in `~/.grok/config.toml`, the environment variable `GROK_AGENT`, or the flag `--agent-profile <PATH>`. A project `.grok/config.toml` is not documented to set it. Whether a plugin agent is addressed as `coordinator` or `kit:coordinator`: unknown | repo: 05-configuration.md:120-130 and :804; repo: 15-agent-mode.md:69; the plugin agent name: probe in round A |
| Subagent call and tool names | `spawn_subagent` (`subagent_type`, `run_in_background`, `isolation` (none or a git worktree)), `get_command_or_subagent_output` (a worktree starts from the current HEAD: not in the pages read, probe in round A) | repo: 16-subagents.md, sections "How Subagents Work", "Spawning Subagents", "Worktree Mode" under isolation |
