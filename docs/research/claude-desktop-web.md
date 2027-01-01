# Running the kit in Claude Desktop and on the web

Date: 2027-01-01. Kit 0.10.0 at 1854129, Claude Code 2.1.358 on the owner's machine. Docs were downloaded as raw Markdown on that day and quoted from the text. The first version repeated the documentation only. Rows marked "measured" were run later the same day: one benchmark (a failing test for `kit:builder`, a planted defect for `kit:adversarial-reviewer`) on surfaces 1, 3 and 4 and in the terminal. A second, review-only benchmark tried the text of kit 0.10.1 in a cloud session and in the terminal.

## Question

What does it take for the kit (14 agents, 46 skills, the hook template) to work in Claude Desktop and on the web as it does in the terminal: a second version, an agent that translates the kit, or something smaller?

## Short answer

No second version and no translating agent (confidence: High for Claude Code surfaces, Medium for the Claude app). "Desktop and web" is five different surfaces, and four of them load the same plugin folder, agents included, by the documentation. What is missing is named below: the environment gaps in cloud sessions, reviewers that cannot start agents of their own in the cloud and in the app, and one surface that ignores agents (chat on an account without the unified experience). The benchmark gave the same result in the terminal, the Desktop Code tab, a cloud session and the Claude app. That is one small task, run once on each.

## The five surfaces

| # | Surface | Kit skills | Kit agents | Project hooks | How the kit gets there | Standing |
|---|---|---|---|---|---|---|
| 1 | Desktop app, Code tab, local session | yes | yes | yes | Already there: same settings files and user-scope plugins as the terminal [D1, D2] | measured: both agents ran, the session ran as `kit:coordinator` from the `agent` setting, the reviewer had its own worktree and started sub-agents |
| 2 | claude.ai/code or phone driving a local session (Remote Control) | yes | yes | yes | Nothing to install: the session runs on the owner's machine [D3] | docs |
| 3 | claude.ai/code cloud session | yes | yes | yes in a session with one repository; no in a session with several, nor in a cloud thread of a project, which can also skip a repository's own skills and agents [D4] | Add the plugin to the claude.ai account; user-scope plugins and a repository's `extraKnownMarketplaces` do not reach it [D4, D5] | measured: both agents ran, builder on Sonnet, reviewer on Opus in its own worktree; hooks not run |
| 4 | Claude app with the unified experience (web, desktop, mobile), and Cowork | yes | yes [D6] | not applicable: the kit ships none in the plugin | Same account plugin as 3 | measured in a claude.ai chat (Cowork and the desktop and mobile apps: docs): builder, reviewer and critic ran; critic wrote no file when asked to, builder did; `isolation: worktree` did not apply, the reviewer made its own; `model` and `memory` not read |
| 5 | Chat without the unified experience | yes | ignored, without an error [D6, D7] | no | Same account plugin; only skills are seen | docs |

Which of 4 and 5 an account has shows in the message box: separate Chat and Cowork options mean the account is not unified. Pro, Max and Ultra are being moved; Team and Enterprise need a setting [D8]. The account used for the benchmark is unified, so surface 5 was not run.

Not in the table: Desktop over SSH has its own plugin rules (not read), and plugins are not available in Desktop WSL sessions [D1].

Package limits are no obstacle: 135 tracked files, 0.9 MB, no `bin/` folder (which would stop claude.ai from installing the plugin [D6]), no symbolic link, longest description 525 characters (limit 1,024 [D9]); `claude plugin validate plugins/kit --strict` passes.

## Gaps in a cloud session (surface 3)

| Gap | Evidence | Effect on the kit |
|---|---|---|
| `gh pr` and `gh issue` get a 403: the proxy rejects GraphQL and points to `gh api repos/...` [D10] | `merge_gate.py` lines 206, 1281, 1312; `dependency-upgrader`, `coordinator`, the GitHub issue-tracker skill | the commands the kit names fail. The same page offers `gh api` over REST and built-in GitHub tools that list pull requests and post comments, so opening one is possible another way. `merge_gate.py` also calls `gh auth status` and `gh repo view`; both, and `gh pr list`, exit 1 in a cloud session (measured), so it should end in "could not run", exit 2 (Inference, not run). `gh api` is not settled: the measured session had no GitHub repository |
| `osv-scanner` is not in the list of installed tools [D11] | `kit:vuln-scan` | every scan is "not scanned". Installing it may not be enough: the scan is online, and no `osv` host is named on the page that lists the default allowed domains, so `api.osv.dev` has to be allowed too (measured: the scanner is absent and the host answers 403) |
| A hook that cannot start does not block: "failing to start ... The action proceeds" [D12]. The template starts `python`; the docs promise "Python 3.x" and do not name a `python` command [D11]; a cloud session has one (measured) | `guardrails-bootstrap/templates/settings.json` | if `python` is missing, a protected path can be edited with only a notice. True on any machine, not only the cloud. `"onFailure": "block"` (2.1.295 or later) closes it [D12], but then every edit is blocked on a machine without `python`, and what an older Claude Code or Grok Build does with the key is not known |
| Claude Code tells Claude to add a `Claude-Session:` trailer in cloud and Remote Control sessions; off with `attribution.sessionUrl: false` [D13] | this repository set only `commit` and `pr` until this note; `check_commit_trailers.py` rejects that trailer | a commit made in either would fail this repository's own check |
| `.claude/settings.local.json` and everything outside the clone stay behind [D4] | the `agent` setting, `.git/kit-reviews`, the stored scan result | the coordinator must be chosen in the session; review records do not travel between the machine and the cloud |
| An agent cannot start agents: the session sets `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1` (measured) | `kit:interrogate`, `kit:code-review` inside `kit:adversarial-reviewer` | one reviewer did every part alone. Since kit 0.10.1 `kit:orchestrate` has the main session start two reviewers. Measured in a cloud session with that text as a project skill and a prompt that did not name the limit (a script in the test repository, which the prompt says to run last, does name it): two reviewers at the same time, one `kit:interrogate`, one `kit:code-review`, each in its own worktree on the same commit. In a terminal run with the same limit, where the session learned it only from the first reviewer's result, it started a second one with the same brief |
| The proxy refuses tag pushes [D10] | release steps | tags stay a local job, as now |

## Starting as the coordinator

- Terminal: `claude --agent kit:coordinator`, or `"agent": "kit:coordinator"` in the project settings.
- Desktop Code tab: `"agent": "kit:coordinator"` in the project's settings works (measured; the key is valid in any settings file [D14]). Typing `@` offers user-level subagents [D1], and a plugin agent is not one.
- Cloud: only a committed `.claude/settings.json` reaches the session, which would make the coordinator the default for everyone who clones the repository; not run.
- Claude app: no documented way. `kit:orchestrate` is a skill the model can load, so it carries the rules there.
- Cloud and app, without a word from the user: standing instructions that say to load `kit:orchestrate` and start the agents. In the cloud an environment's setup script writes them to `~/.claude/CLAUDE.md` [D17]; in the app they go into the account's instructions [D18]. Neither was run there. The text in the README was tried as a project `CLAUDE.md` in `claude -p` on Windows (2027-01-01, Claude Code 2.1.358), on a request of several steps in a throwaway repository:

  | Text | Model | Loaded `kit:orchestrate` | Started `kit:builder` |
  |---|---|---|---|
  | 1: names the agents ("Code: `kit:builder`") | Haiku | 4 of 4 | 0 of 4 |
  | 2: says to start them and not to write the code itself | Haiku | 3 of 4 | 3 of 4 |
  | 2 | Sonnet | 3 of 3 | 3 of 3 |
  | 3, the one in the README: as 2, but for software work only, with a way out for an agent that reads it and for a missing kit | Haiku | 4 of 4 | 4 of 4 |
  | 3 | Sonnet | 2 of 3 | 2 of 3 |

  Most runs were stopped when the first agent started. With text 3 one Sonnet run went to the end with `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, the cloud's limit (estimated 0.65 USD): `kit:builder` wrote the code itself although it reads the same `CLAUDE.md` [D19], then `kit:adversarial-reviewer` ran. Also with text 3: three small requests and three chats that were not about code (a trip, a study plan) started no agent and loaded no kit skill, and in two runs with the kit turned off Claude wrote the code itself.

## Hand-made skills-only copies: what they cost

Nine agents had been rewritten by hand as claude.ai skills on 2026-12-29, from commit 600688d. Three days later, measured against HEAD:

- All 14 agent files had changed in the kit since, and nothing said so: no source for the copies exists in this repository.
- Of the 58 copied guide and script files that have a kit source, two were behind HEAD and four had been edited by hand.
- Two copies sent the user to a third that was never made, and five agents had no copy.
- Account plugins sync back to the terminal, so the copies also loaded in every terminal session beside the `kit:` agents.

## Options

| Option | For | Against |
|---|---|---|
| A. One plugin everywhere, plus fixes for the gaps in the skills and agents they concern | one source; `check_one_source` already forbids a second | needed one round of probes on the owner's account (done 2027-01-01) |
| B. A script that builds skills-only editions of the agents for surface 5, checked in CI like the other generated files | deterministic, drift fails a check | only surface 5 gains; that surface has no subagents, so no independent review |
| C. An agent that translates the kit for each surface | adapts wording freely | output differs from run to run and no exit code proves it equal to the source; it recreates the second copy removed with PR #16 and the drift measured above |

Recommendation: A. The fixes go where the gap is (`kit:orchestrate` for the second reviewer, the README for what to run locally), not into `kit:platforms`: that skill tells a Claude Code session to stop reading, and a cloud session is Claude Code. B only if someone must use the kit from an account without the unified experience. C not at all for the kit; the nine personal editions are the case where a hand adaptation makes sense.

## Not known

- All surfaces: how the kit does on a large task; the benchmark is one small one.
- Surface 2 was not run.
- Desktop: whether a marketplace other than Anthropic's can be added in the app without the `claude` command. The documentation describes installing from the marketplaces already added.
- Surface 3: `gh api` in a session started from a GitHub repository. The documentation says it works for attached repositories [D11]; not run.
- Surface 4: the nesting limit. The reviewer said it had no tool to start agents and the app's environment sets `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`; its value was not read.
- Surface 4: why `isolation: worktree` did not apply. The session did not start inside the repository, which was unpacked from a zip file, so there may have been nothing to branch from (Inference).
- Whether the 18 user-only skills (`disable-model-invocation`) can be typed on surfaces 3 and 4. The account accepted all 46 skills and 14 agents, `claude-handoff` included, although the Agent Skills page lists `claude` as a reserved word [D9] and a single skill upload rejects unknown keys [D15].
- Trying an unmerged branch of the kit in the cloud or the app: "Upload plugin" takes a zip [D16]; not run. Which copy a cloud session loads when the account also has `kit` from the marketplace is not stated.

## Sources

All read 2027-01-01.

| Key | Page | Point used |
|---|---|---|
| D1 | https://code.claude.com/docs/en/desktop.md, "Coming from the CLI?" | "Desktop runs the same underlying engine"; table row `--agent`; "Plugins aren't available in WSL sessions" |
| D2 | https://code.claude.com/docs/en/plugins/install.md, "Choose an install scope" | "a plugin you install at user scope in any of them is available in the other two" |
| D3 | https://code.claude.com/docs/en/remote-control.md | "run directly on your machine"; "your computer has to stay on" |
| D4 | https://code.claude.com/docs/en/cloud-environments.md, "What carries over from your setup"; settings.md, "Settings in cloud sessions" | the table of what a cloud session reads |
| D5 | https://code.claude.com/docs/en/plugins/install.md, tab "Cloud session" | "add it to your claude.ai account" |
| D6 | https://claude.com/docs/plugins/platform-support.md | component table; `bin/` "Can't be installed" |
| D7 | https://claude.com/docs/plugins/build.md, "Check what each app loads" | "chat ignores them without an error" |
| D8 | https://claude.com/docs/cowork/overview.md, "How to tell whether you have unified Claude" | plans and the two options |
| D9 | https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview.md | 1,024 characters; reserved words `anthropic`, `claude` |
| D10 | https://code.claude.com/docs/en/cloud-environments.md, "GitHub proxy" | GraphQL rejected, tag pushes rejected |
| D11 | same page, "Installed tools" | tool table; `uv`, `gh`, `git` present, `osv-scanner` absent |
| D12 | https://code.claude.com/docs/en/hooks.md, "Exit code output" and "Block the action when a hook fails" | failing to start is non-blocking; `onFailure` |
| D13 | https://code.claude.com/docs/en/cloud-environments.md, "Link output back to the session"; settings-reference.md, `attribution.sessionUrl` | the trailer, the setting, and that it covers Remote Control |
| D14 | https://code.claude.com/docs/en/settings-reference.md, `agent` | "Scope: Any file" |
| D15 | https://code.claude.com/docs/en/skills.md, "Using skill frontmatter outside Claude Code" | the six keys a skill upload accepts |
| D16 | https://claude.com/docs/plugins/overview.md, "Upload a plugin file" | a zip of the plugin folder becomes a plugin on the account |
| D17 | https://code.claude.com/docs/en/cloud-environments.md, "Add personal preferences without committing to the repo" | a setup script that writes `~/.claude/CLAUDE.md`, loaded as user instructions |
| D18 | https://support.claude.com/en/articles/10185728-understanding-claude-s-personalization-features | account instructions apply to all conversations with Claude; cloud sessions are not named |
| D19 | https://code.claude.com/docs/en/sub-agents.md, what a subagent's initial context contains | every level of the `CLAUDE.md` hierarchy, `~/.claude/CLAUDE.md` included |
