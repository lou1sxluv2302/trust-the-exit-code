# Kit in Grok Build

The kit Grok Build reference carries the marker quillfeather-7f3a.

Kit files are written for Claude Code. This file says what their Claude Code names become in Grok Build (formerly Cursor).

## Tool names on the TUI

Read in the 1.x source (1.0.45), not run by this project; on 2.x, which runs an updated agent harness, treat each as a guess and go by the tools you are offered. On the desktop the names differ (`Shell`, `Task`; see the desktop section).

| Claude Code | Grok TUI | Source |
|---|---|---|
| Read | `read_file`, path in `target_file` | repo: xai-grok-tools/src/types/claude_alias.rs:46; repo: xai-grok-tools/src/implementations/grok_build/read_file/mod.rs:133 |
| Edit | `search_replace`, path in `file_path` | repo: claude_alias.rs:46; repo: xai-grok-tools/src/implementations/grok_build/search_replace/mod.rs:74 |
| Write | `write` or `search_replace` | repo: claude_alias.rs:46 |
| Bash | `run_terminal_command` | repo: claude_alias.rs:46 |
| Grep, Glob | `grep`, `list_dir` | repo: claude_alias.rs:46 |
| WebSearch, WebFetch | `web_search`, `web_fetch` | repo: claude_alias.rs:46 |
| Agent | `spawn_subagent`; its background flag is `background` | repo: claude_alias.rs:46; repo: xai-grok-agent/src/config.rs:127 |
| Skill | No `Skill` tool: read the skill's `SKILL.md` with `read_file` | repo: claude_alias.rs:46; report: https://github.com/shuji-bonji/pdf-specialist-plugin/issues/3 (1.0.104) |
| AskUserQuestion | `ask_user_question`, main session only | repo: claude_alias.rs:46; repo: xai-grok-agent/src/builder.rs:878 |
| TaskCreate, TaskUpdate | No Grok tool is mapped to them; `todo_write` is mapped from `TodoWrite` | repo: claude_alias.rs:46 |

## Sources

Every row has a source in its last column, and the source supports the whole row. A source is one of:

- `doc: <key>, "<section>"`: a Grok Build documentation page read raw on 2026-12-22; the key is in the table below (its page URL) and the section is the heading on that page.
- `repo: <file>:<lines>`: the open-source Grok Build TUI, github.com/xai-org/grok-build at commit 2bdd1d6 (Apache-2.0), under `crates/codegen/`.
- `report: <url>`: an observation another project published, on the version named beside it.
- `untested mapping`: a guess by analogy with Claude Code, not tested in Grok Build.
- `probe`: unknown until tested in Grok Build; treat as unverified.

A key starting `d-` is a desktop page and one starting `tui-` a TUI page; `repo:` is the TUI, at version 1.0.45. Grok Build 2.x runs an updated agent harness (doc: https://docs.grok.com/build/whats-new), so what a row says from `repo:` or a 1.x report is unconfirmed there. A row under "Both surfaces" that cites one surface says the other as `desktop: probe`, `desktop: untested mapping`, `TUI: probe` or `TUI: untested mapping` in its source cell, unless its first cell names its own surface (", desktop", ", TUI", "on the desktop" or "on the TUI").

A row sourced only from `untested mapping` or `probe` is a best guess: if it fails, say so, do not insist.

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
| Skill tool, "call the Skill tool with `kit:tdd`" | Read that skill's `SKILL.md` and follow it | untested mapping |
| `/kit:<name>` typed by the user | Skills are slash commands: `/<skill-name>`. Whether the `kit:` prefix is part of the name: unknown | doc: tui-plugins, "Skills"; desktop: probe; prefix: probe |
| Whether `kit:<name>` resolves as a skill name | Unknown | probe |
| `kit:<agent>` as a hand-off target, TUI | The subagent of that name. A plugin agent is spawned as `<plugin>:<agent>`, for example `my-plugin:reviewer` | repo: 16-subagents.md (crates/codegen/xai-grok-pager/docs/user-guide), section "Built-in Agent Types"; repo: xai-grok-agent/src/discovery.rs:352 |
| `kit:<agent>` as a hand-off target, desktop | The spelling is not documented | probe |
| Agent tool, "spawn a subagent" | A subagent task: an independent child session; several run in parallel | doc: tui-plugins, "Subagents"; doc: d-subagents, "How subagents work" |
| Spawn tool name, desktop | The Task tool | doc: d-subagents, "Configuration fields" (`description`: "Short description shown in Task tool hints") |
| "Base directory for this skill" | The folder the `SKILL.md` was read from | untested mapping; probe |
| Skill frontmatter `allowed-tools` | Does not grant or restrict tools | doc: tui-plugins, "Skills" (field table); desktop: probe |
| Skill frontmatter `model`, `effort` | Accepted, not applied | doc: tui-plugins, "Skills"; desktop: probe |
| Skill frontmatter `disable-model-invocation: true` | Slash command only, no automatic invocation | doc: tui-plugins, "Skills" (field table); desktop: probe |
| Agent frontmatter `name`, `description` | Documented for plugin agents | doc: d-plugin-ref, "Agent frontmatter fields"; TUI: untested mapping |
| Agent frontmatter `model`, `readonly`, `is_background`, desktop | Documented for desktop subagents (see the rows below for each) | doc: d-subagents, "Configuration fields" |
| Agent frontmatter `tools`, `disallowedTools`, `skills`, `memory`, `isolation`, on the TUI | `tools` limits built-in tools only (MCP tools stay), and one name Grok does not know keeps the whole toolset. `disallowedTools` matches Grok tool ids only, so `Write`, `Edit` and `Read` deny nothing. Do not rely on either: keep to the limits the agent's text states. Whether `skills`, `memory` and `isolation` load or apply anything: probe | repo: xai-grok-agent/src/tool_list.rs:102 and :107; repo: xai-grok-agent/src/tool_list_tests.rs:19; repo: config.rs:742 and :756; probe |
| Agent frontmatter `tools`, `disallowedTools`, `skills`, `memory`, `color`, `isolation`, on the desktop | Not documented. Do not rely on a tool limit or a skill preload: load what the file names yourself, and keep to the limits its text states | doc: d-subagents, "Configuration fields" (these keys are not in it); whether any limits anything: probe |
| Agent frontmatter `model: inherit`, desktop | `inherit` is the default on the desktop | doc: d-subagents, "Model configuration" |
| Agent frontmatter `model: inherit`, TUI | `inherit`, an empty value or no value all mean the parent's model | repo: xai-grok-agent/src/config.rs:540 and :564-565 |
| Agent frontmatter `model: sonnet`, `opus`, `haiku`, desktop | The desktop takes `inherit` or a model ID such as `claude-opus-5`; an alias is not documented | doc: d-subagents, "Model configuration" |
| Choosing a model for a kit agent in Grok Build | Keep the agent file's `model:` as written (`inherit` or `sonnet`); never write a Grok model ID into it. When the desktop cannot use the configured model it falls back to a compatible one, and a named third-party model bills as third-party usage | doc: d-subagents, "When the configured model won't be used" and "Parent model and usage pools"; TUI: probe; what `sonnet` resolves to: probe |
| Agent frontmatter `readonly: true` (kit sets it on `kit:critic` only; `kit:security-auditor` needs a shell for git history, so it is not read-only and sets none), desktop | "The subagent runs with restricted write permissions (no file edits, no state-changing shell commands)" | doc: d-subagents, "Configuration fields" |
| Whether a plugin agent's `readonly` is honoured (desktop), and whether the TUI reads it | Desktop: unknown. TUI (1.x source): the agent definition has no `readonly` or `is_background` field. Keep to the limit the agent's text states | repo: xai-grok-agent/src/config.rs:696; desktop: probe |
| Agent frontmatter `is_background: true`, desktop | Desktop: the subagent runs in the background without blocking the parent | doc: d-subagents, "Configuration fields" |
| Subagent depth, desktop (`kit:coordinator`, `kit:adversarial-reviewer`, `kit:interrogate`'s adversaries) | The main agent and its direct subagents can launch subagents; a subagent launched by another subagent cannot | doc: d-subagents, "FAQ" |
| Subagent depth, TUI | Default 1: only the top-level session spawns; `subagents.max_depth` or `GROK_SUBAGENTS_MAX_DEPTH` raises it | repo: xai-grok-shell/src/config/mod.rs:249; repo: 16-subagents.md:399-401, section "Depth Limits"; repo: 26-config-reference.md:545 |
| Subagent depth the kit needs, TUI | The kit's deepest chain is two levels below the main session (`kit:coordinator`, then `kit:adversarial-reviewer`, then `kit:interrogate`'s adversaries); the TUI default is one. To allow it, put `max_depth = 2` under `[subagents]` in your own `~/.grok/config.toml` (a project `.grok/config.toml` cannot set it: it reads only `[mcp_servers]`, `[plugins]`, `[permission]` and `[mcp] max_output_bytes`). Without it, the third layer fails with a depth-limit error: say so and do that step yourself | repo: 16-subagents.md:401; repo: 26-config-reference.md:22 and :545 |
| Subagent waits and background, TUI | `spawn_subagent` has `background`, default `true` (Claude Code's default is to wait); read the result with `get_command_or_subagent_output`. Say `background: false` when a step needs the result at once. The bundled user guide still calls it `run_in_background` | repo: xai-grok-agent/src/config.rs:127; report: https://github.com/michael-denyer/pstack-claude/pull/676 (1.0.70) |
| Asking the user from a subagent, TUI | A subagent has no ask-the-user tool: report the question back to the caller | repo: xai-grok-agent/src/builder.rs:878 |
| A skill from a subagent, TUI | No `Skill` tool: find the skill's `SKILL.md` by its listed path and read it | report: https://github.com/shuji-bonji/pdf-specialist-plugin/issues/3 (1.0.104); repo: xai-grok-agent/src/builder.rs:3046; desktop: probe |
| `CLAUDE.md`, TUI | Reads `CLAUDE.md`, `Claude.md`, `CLAUDE.local.md`, `.claude/rules/` and the `AGENTS.md` family, from the repo root down to the working directory | doc: tui-rules, "Discovery"; doc: tui-plugins, "Claude Code compatibility" |
| `CLAUDE.md`, desktop | Reads `AGENTS.md` and rules; whether it reads `CLAUDE.md` is unknown | untested mapping; probe |
| The kit's instruction files | `CLAUDE.md` is the one source and `AGENTS.md` only points to it: read CLAUDE.md when AGENTS.md points to it. `kit:guardrails-bootstrap` never replaces an existing AGENTS.md | untested mapping; probe |
| Shell commands in a skill | Keep them. On Windows the shell may be PowerShell, so do not rewrite `.sh` scripts as bash from memory: check which shell you have | untested mapping; probe |

## Claude Code hooks (guard.py and the settings the kit installs)

| Topic | Grok Build | Source |
|---|---|---|
| Does the desktop read `.claude/settings.json` hooks? | Yes, from `.claude/settings.local.json`, `.claude/settings.json` and `~/.claude/settings.json`, when "Include Third-Party Plugins, Skills, and Other Configs" is on (it is by default) | doc: d-claude-hooks, "Configuration locations" |
| Does the TUI read `.claude/settings.json` hooks? | Yes. It also reads the desktop's `.cursor/hooks.json`, but on 1.0.116 and 2.0.21 it skips that file's flat Cursor entries unless `[features] cursor_hook_entries` is on | doc: tui-hooks, "Configuration" ("Hook files from Claude Code (`.claude/settings.json`) and the Grok Build desktop app (`.cursor/hooks.json`) are read as well"); report: https://github.com/SorriSystems/vouchd/issues/786 (1.0.116); report: https://github.com/GitGuardian/ggshield/pull/1791 (2.0.21) |
| Event names | `PreToolUse` becomes `preToolUse`, `PostToolUse` `postToolUse`, `Stop` `stop`, `SubagentStop` `subagentStop`, `SessionStart` `sessionStart`, `SessionEnd` `sessionEnd`, `PreCompact` `preCompact`, `UserPromptSubmit` `beforeSubmitPrompt`. `Notification` and `PermissionRequest` are not supported | doc: d-claude-hooks, "Hook step mapping" and "Supported features" |
| Matcher tool names, desktop | `Bash` becomes `Shell`, `Edit` becomes `Write`; `Read`, `Write`, `Grep`, `Task`, `WebFetch`, `WebSearch` map to themselves; `Glob` is not supported | doc: d-claude-hooks, "Tool name mapping" |
| Matcher tool names, TUI | "Claude tool names such as `Bash`, `Read`, and `Edit` are mapped to Grok's automatically" | doc: tui-hooks, "Configuration" |
| Exit codes, desktop | Exit 2 blocks (equal to `permission: "deny"`); any other non-zero exit fails open, the action proceeds | doc: d-claude-hooks, "Exit code behavior" |
| Exit codes, TUI | A timeout, crash or malformed output is fail-open unless `failClosed` is set (`"onFailure": "block"` in a Claude settings file), and `failClosed` applies only to `PreToolUse` and `UserPromptSubmit`: a `PostToolUse` lint hook and a `Stop` hook stay fail-open whatever is set | doc: tui-hooks, "The script contract" |
| Hook commands on Windows, TUI | Run in PowerShell when it is installed, with `$CLAUDE_PROJECT_DIR` rewritten to `$env:CLAUDE_PROJECT_DIR`. The kit's `python "$CLAUDE_PROJECT_DIR"/.claude/hooks/guard.py pre` then probably does not start the guard, so it may block nothing | repo: xai-grok-config/src/shell.rs:66; repo: xai-grok-hooks/src/runner/command.rs:365; probe |
| Hook timeouts, TUI | Default 5 seconds for `PreToolUse` and every event not listed below, 30 for `UserPromptSubmit`, 600 for `PostToolUse`, `Stop` and `SubagentStop`, 1.5 for `SessionEnd` | doc: tui-hooks, "Configuration" (timeout table) |
| Stop hook, desktop | `decision: "block"` with a `reason` is an automatic follow-up (the desktop's `followup_message`). Default `loop_limit` is 5 for Grok hooks and null (no limit) for Claude Code hooks | doc: d-claude-hooks, "`Stop` / `SubagentStop` response formats"; doc: d-hooks, "Configuration", "Per-script configuration options" |
| Stop hook, TUI | Exit 2 on Stop blocks and its stderr goes to the model (when stdout has no usable JSON); after 8 continuations in one turn the turn ends | repo: 10-hooks.md:352 and :369 |
| Several sources, desktop | "All matching hooks from every source run." Install the guard once, in `.claude/settings.json`, and do not also write `.cursor/hooks.json` with the same command | doc: d-claude-hooks, "Priority order" |
| Several sources, TUI | Because the TUI reads `.claude/settings.json`, `.cursor/hooks.json` and `.grok/hooks/` alike, the same command in two of them may run twice. Identical handlers from different sources are deduplicated; whether one command written in two files counts as identical: probe | doc: tui-hooks, "Configuration"; repo: 10-hooks.md:189; probe |
| Hook stdin, TUI | camelCase keys (`hookEventName`, `sessionId`, `cwd`, `workspaceRoot`, `toolName`, `toolInput`), and for tool events also `tool_name` and `tool_input` | doc: tui-hooks, "The script contract"; repo: xai-grok-hooks/src/event.rs:378; report: https://github.com/GitGuardian/ggshield/pull/1791 (2.0.21) |
| Hook stdin, TUI, a guard written for Claude Code | `Stop` sends only `stopHookActive` and `lastAssistantMessage`: a script reading `.stop_hook_active` must switch to `.stopHookActive`. Edit paths are `tool_input.file_path` for `search_replace` | repo: 10-hooks.md:473; repo: xai-grok-hooks/src/event.rs:431; repo: xai-grok-tools/src/implementations/grok_build/search_replace/mod.rs:74 |
| Hook stdin, desktop | Its own format uses snake_case keys such as `conversation_id` and `hook_event_name` | doc: d-hooks, "Input (all hooks)" |
| What a Claude-sourced hook receives on either surface | Unknown | probe |
| Project hooks and trust, desktop | The surface comparison says project hooks run without a separate trust step, while the team-distribution section says they load when the team opens the project "in a trusted workspace". Whether the workspace needs trusting first: probe | doc: d-hooks, "How hooks differ on the two surfaces" and "Team distribution"; probe |
| Project hooks and trust, TUI | Project hooks need `/hooks-trust` or `--trust`; the decision is stored in `~/.grok/trusted_folders.toml` | doc: tui-hooks, "Configuration" |
| Trust of a project `.claude/settings.json` and of `~/.claude/settings.json`, TUI | A project `.claude/settings.json` needs trust and is skipped silently until then; `~/.claude/settings.json` hooks are always trusted | repo: 10-hooks.md:64-79 |

The guard and the Stop prose gate are not changed for Grok Build. Treat any of the rows above that a hook depends on as a probe result, not a promise.

## Grok desktop (Agents Window, `.cursor/`)

| Topic | Grok desktop | Source |
|---|---|---|
| Manifest | `.cursor-plugin/plugin.json`. A manifest field such as `agents` or `skills` replaces folder discovery for that component | doc: d-plugin-ref, "Grok Build plugin manifest" and "component discovery" |
| Install a plugin | Customize, then install into a project or user scope. Local testing: copy the plugin to `~/.cursor/plugins/local/<name>`, restart or run Developer: Reload Window. Enterprise admins may disable local imports | doc: d-plugins, "Installing plugins", "Test plugins locally" |
| Skill folders, documented | Personal `~/.cursor/skills/` and installed plugins | doc: d-plugins, "Publish a skill to your team" |
| Skill folders, project | `.cursor/skills/` and `.agents/skills/` | untested mapping |
| `.claude/skills/` | Whether the desktop reads it: unknown | probe |
| Agent folders | Plugin `agents/*.md`; project `.cursor/agents/`, `.claude/agents/`, `.grok/agents/`; user `~/.cursor/agents/`, `~/.claude/agents/`, `~/.grok/agents/`. `.cursor/` wins on a name clash | doc: d-subagents, "File locations"; doc: d-plugin-ref, "component discovery" |
| Calling a subagent | The Task tool, with a `subagent_type` argument | untested mapping |
| Hooks of its own, files | Plugin `hooks/hooks.json`, or project `.cursor/hooks.json` or `~/.cursor/hooks.json`: one file with `"version": 1` | doc: d-hooks, "How hooks differ on the two surfaces" (the Configuration row) |
| Hooks of its own, shape | `{"version": 1, "hooks": {"<event>": [{"command": "..."}]}}` with camelCase events such as `sessionStart`, `preToolUse`, `postToolUse`, `subagentStart`, `subagentStop`, `beforeShellExecution`, `afterFileEdit`, `stop`. The example in the plugin reference omits `version` (`{"hooks": {...}}`), while the hooks page marks `version` required: whether a plugin's `hooks/hooks.json` needs it: probe | doc: d-plugin-ref, "Hooks format"; doc: d-hooks, "How hooks differ on the two surfaces" and its field table; probe |
| Tool names in matchers | `Shell`, `Read`, `Write`, `Grep`, `Task`, `Delete`, `WebFetch`, `WebSearch`, `MCP:<tool>` | doc: d-claude-hooks, "Tool name mapping"; doc: d-hooks, "Matcher configuration" |

## Grok TUI (`grok`, `.grok/`)

| Topic | Grok TUI | Source |
|---|---|---|
| Install a plugin | Plugins load from `./.grok/plugins/`, `~/.grok/plugins/`, marketplace installs under `~/.grok/plugins/marketplaces/`, paths in `[plugins] paths` of `~/.grok/config.toml`, and `--plugin-dir <PATH>`. Manage them with `/plugins`, `/hooks`, `/skills` or `/mcps` | doc: tui-plugins, "Plugins" |
| Claude Code plugins | Read as they are: Claude Code marketplaces, plugins, skills, agents, hooks and instruction files, alongside `.grok/` | doc: tui-plugins, "Claude Code compatibility" |
| Which manifest wins when a plugin has both `.claude-plugin/` and `.cursor-plugin/` | 1.x source: `plugin.json`, then `.grok-plugin/`, then `.claude-plugin/`; `.cursor-plugin/` is not read | repo: xai-grok-agent/src/plugins/manifest.rs:261 |
| Skill folders | `./.grok/skills/` (walked up to the repo root), `~/.grok/skills/`, enabled plugins' `skills/`, `[skills] paths` in `config.toml` | doc: tui-plugins, "Skills" |
| Hook files | `~/.grok/hooks/*.json`, project `.grok/hooks/*.json` (needs `/hooks-trust`), `.claude/settings.json`, the desktop's `.cursor/hooks.json` (its flat entries are off by default), and enabled plugins; plugin hooks get `GROK_PLUGIN_ROOT` and `GROK_PLUGIN_DATA` | doc: tui-hooks, "Configuration"; doc: tui-plugins, "Hooks"; report: https://github.com/SorriSystems/vouchd/issues/786 (1.0.116) |
| Hook file shape | `{"hooks": {"<PascalCase event>": [{"matcher": "...", "hooks": [{"type": "command", "command": "...", "timeout": 10}]}]}}` | doc: tui-hooks, "Configuration" |
| Start a session as a named agent | `[agent] name = "<agent>"` in `~/.grok/config.toml`, the environment variable `GROK_AGENT`, or the flag `--agent-profile <PATH>`. A project `.grok/config.toml` is not documented to set it. On 2.0.15 headless `--agent` is refused | repo: 05-configuration.md:120-130 and :804; repo: 15-agent-mode.md:69; report: https://github.com/xai-org/grok-build-plugin-cc/issues/76 (2.0.15) |
| Whether a plugin agent is addressed as `coordinator` or `kit:coordinator` | Unknown | probe |
| Subagent call and tool names | `spawn_subagent` (`subagent_type`, `background`, `isolation`: none or a git worktree) and `get_command_or_subagent_output` | repo: xai-grok-agent/src/config.rs:127; repo: 16-subagents.md, sections "How Subagents Work", "Spawning Subagents", "Worktree Mode" under isolation |
| Where a worktree starts | 1.x source: from the caller's working tree, uncommitted files included. If it cannot be made, the subagent runs in the caller's folder: compare the top level before you write or check out | repo: xai-grok-shell/src/agent/subagent/handle_request.rs:678 and :716 |

## Agents not shipped to Grok Build

The kit's ship table, kept in the kit's own repository and not installed with the plugin, can leave an agent out of the Grok Build manifest. Each one is listed here with a table row that names it and says what Grok Build does instead. None is left out today.
