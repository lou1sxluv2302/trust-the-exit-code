# What is known about Grok Build (read on 2026-12-23)

This developer document stays in the repository and is left out of the plugin. Read on 2026-12-23: the terminal client's source (xai-org/grok-build at commit 2bdd1d6, version 1.0.45), about 32 public repositories in depth, and the vendor's pages. Only findings that matter to the kit are listed. G-44 to G-55 were recorded by this project on the 2.0.25 CLI; nothing else here was run by it. G-56 to G-61 come from a user's run on 2026-12-30; G-62 is a report of the maintainer, apart from that run.

**2.x changed how agents run underneath (G-01).** The user who is trying the kit installed 2.0.25 on 2026-12-22, and his run of 2026-12-30 came from the older CLI, 1.0.122 (G-56). So every fact below that comes from 1.x is a hypothesis on 2.x until someone records it there. Where a recording (G-44 to G-55) settles or contradicts one, the recording wins.

| Standing | Meaning |
|---|---|
| recorded on 2.x by this project | this project ran it on 2.0.25; the link is the public run that printed it |
| recorded on 2.x | another project published an observation made on a 2.x build |
| tested by others on 1.x | another project published an observation made on a 1.x build |
| seen by a user on 1.x | a user of the kit ran it and sent the maintainer screenshots and command output; they hold personal paths and are not published |
| source 1.x | read in the 1.0.45 source or its bundled user guide, not run |
| claimed | a page or report says it, with no terminal version run that we can point to |

## Recorded by this project on 2.0.25 (2026-12-23)

The terminal client ran headless (`grok -p`) in GitHub Actions on ubuntu and windows runners, with direct connections blocked (name lookups were not), no signed-in account and a stub in place of the model ("private inference"). The stub chose each tool call, so nothing here shows what a real model does with the kit's text. The desktop app and the interactive TUI were not run. The [script](https://github.com/lou1sxluv2302/trust-the-exit-code/blob/1e45ffa3ca629b99ca80dd4eb458abb26219d849/spike/grok_spike.py) is on the branch `grok/spike`; the facts are the `MEASURE` lines and the printed requests of the logs, which GitHub keeps for a limited time.

Since 2026-12-23 the workflow `grok-smoke` repeats part of these recordings (G-45, G-49 to G-54) on pull requests that touch the plugin: `python scripts/grok_smoke.py <grok binary>`, on a disposable runner only, since it runs a third-party binary. A red run means Grok Build 2.0.25 now gives another result for this kit than the one recorded (the log names the check, what was expected and what was seen; a known failure that got fixed is red too), or, with exit 2, that the check could not run and says nothing about Grok.

| Id | Finding | Standing | Link |
|---|---|---|---|
| G-44 | `grok 2.0.25 (d45bc0d81417, public 1.0.116) [unified]` on an ubuntu and a windows runner: `plugin install <folder> --trust`, `plugin enable kit`, `plugin list`, `inspect --json` and `grok -p` with `streaming-json` output all work | recorded on 2.x by this project | [run 1](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51245096772) |
| G-45 | `inspect` lists one plugin, 46 skills by bare name (no `kit:` prefix) and 14 agents as `kit:<name>`, beside `general-purpose`, `explore` and `plan` | recorded on 2.x by this project | [run 1](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51245096772) |
| G-46 | The main session's model is offered `AskQuestion`, `Await`, `CallMcpTool`, `CreateGoal`, `Delete`, `EditNotebook`, `Execute`, `FetchMcpResource`, `GetMcpTools`, `Glob`, `Grep`, `ListMcpResources`, `Read`, `SendFeedback`, `Shell`, `StrReplace`, `SwitchMode`, `Task`, `TodoWrite`, `UpdateGoal`, `Write`. No `Skill` tool, no web search or fetch tool. The stub called only `Write` and `Task` here; `Shell` was called by child agents only, in run 3 | recorded on 2.x by this project | [run 1](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51245096772), [run 3](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51247381032) |
| G-47 | The event stream names the same session's tools `run_terminal_command`, `read_file`, `search_replace`, `list_dir`, `grep`, `glob`, `write`, `todo_write`, `spawn_subagent`, `ask_user_question`, `web_search` and others; a hook on a write gets `toolName` `write` | recorded on 2.x by this project | [run 1](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51245096772), [run 3](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51247381032) |
| G-48 | `Task` with `subagent_type: kit:critic` starts that agent, and its text holds the `kit:platforms` pointer. The call the stub sent carried no `background` key, because the offered schema had none | recorded on 2.x by this project | [run 1](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51245096772) |
| G-49 | A child agent's `tools:` line limits it, and the two MCP tools (`CallMcpTool`, `GetMcpTools`) stay. `critic`: `Read`, `Glob`, `Grep`. `ui-reviewer`: those and `Shell`. `adversarial-reviewer`: those, `Shell` and `Task`. `coordinator` started as a child: `Read`, `Glob`, `Grep`, `Shell`, `Write`, `StrReplace`, `EditNotebook`, no `Task`, although its line also names `TaskCreate` and others. Those with `Shell` also get `Await`. No child is offered `AskQuestion`, and none a `Skill` tool | recorded on 2.x by this project | [run 2](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51245536954) |
| G-50 | Same, for copies whose `model: sonnet` was changed to `inherit`: `security-auditor` gets `Read`, `Glob`, `Grep`, `Shell`, `Await` and no write tool; `research-advisor` gets write tools and no `Shell`; an agent with no `tools:` line gets `Task`, `Shell` and the write tools | recorded on 2.x by this project | [run 3](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51247381032) |
| G-51 | The ten agents with `model: sonnet` do not start: `The requested model "sonnet" is not in the private inference catalog`. The four with `inherit` start, and a copy of the plugin with only that line changed starts all ten. Not known with a signed-in xAI account | recorded on 2.x by this project | [run 3](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51247381032); the message for each of the ten: [run 4](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51246126561), ubuntu job (its windows job was cancelled, we think by our own firewall rule) |
| G-52 | `isolation: worktree` of `adversarial-reviewer` is ignored: its shell ran in the caller's folder and read the uncommitted change, and `git worktree list` shows the one checkout | recorded on 2.x by this project | [run 3](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51247381032) |
| G-53 | Hooks in a project's `.claude/settings.json` are not loaded while the project is untrusted (`inspect`: `hooks []`, `projectTrusted false`; run 2 made edits in untrusted projects: no hook ran, nothing was blocked and stderr was empty, stdout was not kept) and are loaded after one `grok -p --trust`. The interactive trust prompt was not run | recorded on 2.x by this project | [run 2](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51245536954), [run 3](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51247381032) |
| G-54 | `PreToolUse` protecting `data/**`, a `Write` call, trusted project. Linux: the command of kit 0.9.3 `python "$CLAUDE_PROJECT_DIR"/.claude/hooks/guard.py pre`, the whole path quoted and a relative path all block. Windows: that command never starts the script; the other two start it and the edit still goes through; the whole path quoted plus `; exit $LASTEXITCODE` blocks. That suffix also blocks on Linux. The entry since kit 0.9.4, `"command": "python"` with `args`, blocks on both. An unprotected file is written in every case | recorded on 2.x by this project | [run 3](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51247381032), [hook forms](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51261443300) |
| G-55 | The hook's stdin carries both spellings (`hookEventName` `pre_tool_use` and `hook_event_name` `PreToolUse`, `toolName` and `tool_name` `write`, `toolInput.file_path` and `tool_input.file_path`), the environment has `CLAUDE_PROJECT_DIR` and `GROK_WORKSPACE_ROOT`, and the matcher `Edit\|Write\|MultiEdit\|NotebookEdit` matched the `write` tool | recorded on 2.x by this project | [run 3](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51247381032) |

## Seen by a user on the older CLI 1.0.122 (2026-12-30)

One small task (write one line to a new file) in the interactive TUI on Windows, with a real model, in an empty folder that is no git repository. The maintainer got three screenshots of the run and the output of `grok plugin list` and `grok inspect --json`. The screenshots show no version. That the TUI was the same CLI as `inspect` is an Inference: same folder, four minutes apart.

| Id | Finding | Standing | Link |
|---|---|---|---|
| G-56 | `inspect` says `grokVersion` 1.0.122, `channel` `stable`. The 2.0.25 CLI says 2.0.25 and `unified`, and the vendor says the new CLI's version starts with `2.`, so this run says nothing about 2.x. On 2026-12-30 the feeds named 1.0.122 (stable) and 2.0.31 (unified) | seen by a user on 1.x | [2.0.25 for comparison](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51245096772), [version rule](https://docs.grok.com/build/whats-new), [stable feed](https://x.ai/cli/stable), [2.x feed](https://x.ai/cli/unified/latest) |
| G-57 | The user asked for `kit:builder`, which has `model: sonnet`. A subagent ran: the TUI reports it completed in 42 s on `grok-4.7`. The TUI names no agent type, so that it was `kit:builder` is the session's own word (G-43). The file held the text asked for, by the byte dump in the session's answer. If it was `builder`, this fits G-14 (a model outside the catalog falls back to the parent's). One agent, one run. On 2.x with a signed-in account: not known | seen by a user on 1.x | not published |
| G-58 | In the permission mode Auto-review, Grok stopped and asked before it started the subagent ("The task payload is unspecified, so it cannot be confirmed as ordinary local work and must wait") and before the session deleted a temporary file of its own | seen by a user on 1.x | not published |
| G-59 | The final answer had the parts `kit:orchestrate` asks for (plan ledger, requirements with how each was verified, what is not verified, limits) and says its text went through the `scan.py` of `viet-nhu-nguoi`. Read from the answer, so G-43 applies. Whether the session ran as `kit:coordinator` is not visible | seen by a user on 1.x | not published |
| G-60 | `plugin list` shows the kit twice, one folder under two spellings: `D:/...` as `kit-<hash>` and `D:\...` with the whole path as its id. `inspect` loads one of them. The id is the part of the path after the last `/` plus a hash of the path as typed, so the two spellings count as two installs | seen by a user on 1.x; the cause: source 1.x | [install_registry.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-agent/src/plugins/install_registry.rs#L264) |
| G-61 | Grok bundles its own `code-review` and `implement`. `inspect` marks the kit's as `invocableAs` `kit:code-review` and `kit:implement`, and the same for `grilling` where the user had another copy in `~/.claude/skills`. The guide says a plugin skill does not override a native one of the same name. This project's 2.0.25 runs, with no account and no open network, listed the kit's 46 skills and no other | seen by a user on 1.x; the rule: source 1.x; the last sentence: recorded on 2.x by this project | [skill guide](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-pager/docs/user-guide/08-skills.md#L170), [run](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51278962417) |

## Reported by the maintainer (2026-12-30)

| Id | Finding | Standing | Link |
|---|---|---|---|
| G-62 | The maintainer reports, for the same user, that `kit:builder` and `kit:adversarial-reviewer` both run. No output was kept and no version named, so it does not show which folder the reviewer worked in | claimed | not published |

The maintainer decided on 2026-12-30 not to ask for a run on 2.x with a real account. What that leaves open stays marked as not known.

## Versions

| Id | Finding | Standing | Link |
|---|---|---|---|
| G-01 | xAI's new CLI "combines the best of the two CLIs" and "runs a new, improved version of Grok Build's agent harness underneath"; its version starts with `2.` | claimed | [what's new](https://docs.grok.com/build/whats-new) |
| G-02 | npm's latest is 1.0.116; the feed of the 2.x line says 2.0.25 | claimed | [npm](https://registry.npmjs.org/@xai-official/grok), [2.x feed](https://x.ai/cli/unified/latest) |
| G-03 | The public source is the terminal client at version 1.0.45. It has no desktop code | source 1.x | [version file](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-version/Cargo.toml) |

## Loading the plugin

| Id | Finding | Standing | Link |
|---|---|---|---|
| G-04 | Manifest order is `plugin.json`, `.grok-plugin/`, `.claude-plugin/`. `.cursor-plugin/` is not in the list, so the kit's Grok manifest and its ship list are not read | source 1.x | [manifest.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-agent/src/plugins/manifest.rs#L261) |
| G-05 | A plugin stays off until installed and enabled; the agents of an untrusted plugin are listed with frontmatter only | source 1.x | [plugin guide](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-pager/docs/user-guide/09-plugins.md#L148) |
| G-06 | An install from a folder is a copy, re-copied at session start when the source is under the home folder or trusted | source 1.x | [local_refresh.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-agent/src/plugins/local_refresh.rs#L1) |
| G-07 | Grok rejects a marketplace entry whose source is `./` | claimed | [ECC #2856](https://github.com/affaan-m/ECC/pull/2856) |
| G-08 | The skill list cuts a description at about 400 bytes. Five kit skills are longer: `orchestrate`, `guardrails-bootstrap`, `layer-audit`, `code-review`, `kickoff` | tested by others on 1.x (1.0.104) | [pdf-agent-stack G-61](https://github.com/shuji-bonji/pdf-agent-stack/blob/4f6a10e11eaa6baf6ae68735d081186e4f2e0745/eval/hosts/grok-build/reports/2026-12/FINDINGS.md) |

## Agents and subagents

| Id | Finding | Standing | Link |
|---|---|---|---|
| G-09 | One name in `tools:` that Grok does not know keeps the whole toolset. `TaskCreate`, `TaskGet`, `TaskList` and `TaskUpdate` have no mapping, so only the kit's `coordinator` is affected | source 1.x | [tool_list.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-agent/src/tool_list.rs#L102), [name table](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-tools/src/types/claude_alias.rs#L46), another project's [fix](https://github.com/first-fluke/oh-my-agent/commit/e316c95ade5b7f59e8822135a21300153e4b360a) |
| G-10 | `disallowedTools:` matches Grok tool ids only, so `Write`, `Edit` and `Read` deny nothing | source 1.x | [test](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-agent/src/tool_list_tests.rs#L19) |
| G-11 | The agent definition has no `readonly` field | source 1.x | [config.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-agent/src/config.rs#L696) |
| G-12 | A `tools:` list limits built-in tools only: the two meta-tools that reach MCP servers are kept | source 1.x | [tool_list.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-agent/src/tool_list.rs#L107) |
| G-13 | A plugin agent is spawned as `<plugin>:<agent>` | source 1.x | [discovery.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-agent/src/discovery.rs#L352) |
| G-14 | A subagent model that is not in the catalog falls back to the parent's model | source 1.x | [handle_request.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-shell/src/agent/subagent/handle_request.rs#L844) |
| G-15 | Nesting depth is 1 by default; `subagents.max_depth` or `GROK_SUBAGENTS_MAX_DEPTH` raises it | source 1.x | [default](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-shell/src/config/mod.rs#L249), [guide](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-pager/docs/user-guide/16-subagents.md#L399) |
| G-16 | The model calls the spawn parameter `background`; the bundled guide still says `run_in_background` | source 1.x | [config.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-agent/src/config.rs#L127) |
| G-17 | Requests recorded on 1.0.70 carry `background`, default `true`, and no `run_in_background` | tested by others on 1.x | [pstack #676](https://github.com/michael-denyer/pstack-claude/pull/676) |
| G-18 | A subagent does not get the ask-the-user tool | source 1.x | [builder.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-agent/src/builder.rs#L878) |
| G-19 | A worktree starts from the caller's working tree, uncommitted files included; if it cannot be made, the subagent runs in the caller's folder with only a log warning | source 1.x | [handle_request.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-shell/src/agent/subagent/handle_request.rs#L678), [fallback](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-shell/src/agent/subagent/handle_request.rs#L716) |
| G-20 | `Skill` in `tools:` maps to reading files | source 1.x | [test](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-agent/src/builder.rs#L3046) |
| G-21 | A subagent had no `Skill` tool and searched the folders for `SKILL.md` | tested by others on 1.x (1.0.104) | [pdf-specialist-plugin #3](https://github.com/shuji-bonji/pdf-specialist-plugin/issues/3) |
| G-22 | Headless `grok -p --agent` is refused: "background service does not support --agent yet" | recorded on 2.x (2.0.15) | [grok-build-plugin-cc #76](https://github.com/xai-org/grok-build-plugin-cc/issues/76) |

## Hooks

| Id | Finding | Standing | Link |
|---|---|---|---|
| G-23 | Tool events carry `toolName`, `toolInput` and `toolResult` and also `tool_name`, `tool_input` and `tool_response` | source 1.x | [event.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-hooks/src/event.rs#L378) |
| G-24 | A 2.0.21 payload has both spellings | recorded on 2.x (2.0.21) | [ggshield fixture](https://github.com/GitGuardian/ggshield/blob/834b3d64e02388319219dd755c0eafdda4e32bb5/rust/src/subcommands/secret/scan/ai_hook/payload.rs#L1147) |
| G-25 | `search_replace` takes `file_path`; `read_file` takes `target_file` | source 1.x | [search_replace](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-tools/src/implementations/grok_build/search_replace/mod.rs#L74), [read_file](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-tools/src/implementations/grok_build/read_file/mod.rs#L133) |
| G-26 | A hook blocked a shell command and a file read end to end on Linux; Windows, macOS and desktop were not tested | recorded on 2.x (2.0.21) | [ggshield #1791](https://github.com/GitGuardian/ggshield/pull/1791) |
| G-27 | `Stop` sends only `stopHookActive` and `lastAssistantMessage` | source 1.x | [event.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-hooks/src/event.rs#L431), [hook guide](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-pager/docs/user-guide/10-hooks.md#L473) |
| G-28 | Live on 1.0.34, `Stop` carried `stopHookActive`, and an extra `Stop` fired at shutdown | tested by others on 1.x | [ruvnet-brain #301](https://github.com/stuinfla/ruvnet-brain/issues/301) |
| G-29 | A hook that times out or crashes lets the call through; the default timeout is 5 s for `PreToolUse` | source 1.x | [hook guide](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-pager/docs/user-guide/10-hooks.md#L166) |
| G-30 | A JSON `deny` on stdout blocks `PreToolUse` whatever the exit code | source 1.x | [hook guide](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-pager/docs/user-guide/10-hooks.md#L352) |
| G-31 | Project hooks are skipped silently until the folder is trusted, and are looked for at a git root | source 1.x | [guide](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-pager/docs/user-guide/10-hooks.md#L79), [discovery.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-hooks/src/discovery.rs#L386) |
| G-32 | On Windows, hook commands go to PowerShell before Git Bash, and `$CLAUDE_PROJECT_DIR` is rewritten to `$env:CLAUDE_PROJECT_DIR` | source 1.x | [shell.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-config/src/shell.rs#L66), [command.rs](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-hooks/src/runner/command.rs#L365) |
| G-33 | Another plugin's POSIX hook commands failed under Grok Build on Windows, which ran them in PowerShell | tested by others on 1.x | [claude-mem #4282](https://github.com/thedotmack/claude-mem/pull/4282) |
| G-34 | `SessionStart` and `UserPromptSubmit` output does not reach the model | tested by others on 1.x (1.0.41) | [deja-vu #4588](https://github.com/vshulcz/deja-vu/issues/4588) |
| G-35 | Plugin-bundled hooks did not run on 1.0.40 | tested by others on 1.x | [ai-craftsman-superpowers #105](https://github.com/BULDEE/ai-craftsman-superpowers/pull/105) |
| G-36 | On 1.0.62 the Claude Code plugin's hooks did run, so a hook also installed for Grok ran twice | tested by others on 1.x | [changelog](https://github.com/BULDEE/ai-craftsman-superpowers/blob/dd3a049e7932a1f701da00b8e1406d5ba2df7c68/CHANGELOG.md#L1715) |
| G-37 | Flat Cursor entries in `.cursor/hooks.json` are skipped unless `[features] cursor_hook_entries` is on; matcher groups written to Claude Code's settings file do load | tested by others on 1.x (1.0.116) | [vouchd #786](https://github.com/SorriSystems/vouchd/issues/786) |
| G-38 | The same default holds on 2.0.21 | recorded on 2.x | [ggshield #1791](https://github.com/GitGuardian/ggshield/pull/1791) |

## Desktop

| Id | Finding | Standing | Link |
|---|---|---|---|
| G-39 | The desktop on Windows never ran a plugin's `SessionStart` hook and reported nothing | claimed (one user's desktop log, 2026-12-01) | [superpowers #2763](https://github.com/obra/superpowers/issues/2763) |
| G-40 | Desktop plugin hooks load only with "Include Third-Party Plugins, Skills, and Other Configs" on, as relayed from the vendor's staff; their headless CLI skipped `beforeSubmitPrompt` | claimed | [fusion-skills #121](https://github.com/CrowdStrike/fusion-skills/issues/121) |

## How others test

| Id | Finding | Standing | Link |
|---|---|---|---|
| G-41 | A script drives the real CLI against a model stub on localhost, with no key | tested by others on 1.x | [pstack grok-smoke.py](https://github.com/michael-denyer/pstack-claude/blob/3e3a9cb01fa805011d72b286a79ea873c415ed16/tests/grok-smoke.py) |
| G-42 | CI downloads a pinned binary (1.0.41), checks its hash, turns auto-update off and checks `grok inspect` | tested by others on 1.x | [soleur ci.yml](https://github.com/jikig-ai/soleur/blob/4e09dd722d3d7679e902dd8a3faa91a9ceb3b159/.github/workflows/ci.yml) |
| G-43 | Grok can report a file as changed without calling the edit tool, so judge a run from disk and tool events | claimed (1.0.5) | [grok-build-plugin-cc #33](https://github.com/xai-org/grok-build-plugin-cc/issues/33) |

## Reproduced by this project, outside Grok

Written before the recording; G-54 has since shown the same result inside Grok Build 2.0.25.


The hook command kit 0.9.3 wrote, `python "$CLAUDE_PROJECT_DIR"/.claude/hooks/guard.py pre`, was run through Windows PowerShell 5.1 in the rewritten form of G-32, with a stand-in `guard.py` that exits 2. As written it gave two arguments to Python and exited 1. With the whole path quoted it still exited 1, since `-Command` does not pass the script's exit code on. In both cases Grok's rule (G-29) would let the edit through. No Grok Build was involved.

## Not found

No project showed the kit's kind of use on the desktop or a recorded `Stop` payload from 2.x, and this project recorded neither.
