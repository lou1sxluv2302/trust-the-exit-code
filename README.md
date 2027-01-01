# trust-the-exit-code

A Claude Code plugin with a reusable agent team and skills. It is built on one idea: **the more a rule moves from "the agent remembers it" to "a tool fails the build", the more reliable, cheaper and model-independent the result.** Lint, types, tests, CI and hooks do the checking; prose instructions are kept for the few judgment calls no tool can make.

New here? Read [Getting started](docs/getting-started.md): install to a blocked edit in five steps.

Based on [pstack](https://github.com/cursor/plugins/tree/main/pstack) by Lauren Tan (MIT) and [mattpocock/skills](https://github.com/mattpocock/skills) by Matt Pocock (MIT). See [UPSTREAM.md](UPSTREAM.md) and [NOTICE](NOTICE).

## Before you install

You install no packages, because the plugin's scripts use only Python's standard library. They call a few programs that must be on PATH.

| Program | Used for | Without it |
|---|---|---|
| Python 3.11 or later, started as `python` | the hooks and every kit script | the hooks do not run, so protected files can be edited |
| Git | reviews, worktrees, review records | most flows do not work |
| [`osv-scanner`](https://github.com/google/osv-scanner) | `/kit:vuln-scan` | the scan reports "not scanned", never "clean" |
| [`uv`](https://docs.astral.sh/uv/) | the English prose lint | English text is not linted |
| [`gh`](https://cli.github.com/), signed in | pull requests and dependency upgrades | you open and check pull requests by hand |

Python and Git are required. The hooks also need Claude Code 2.1.139 or later, and `python --version`, `git --version` and `claude --version` show what you have.

## Install

```bash
# from GitHub: install once, every project on the machine sees the kit
claude plugin marketplace add lou1sxluv2302/trust-the-exit-code
claude plugin install kit@claude-agent-kit

# from a clone, if you want to change the kit
claude plugin marketplace add /path/to/trust-the-exit-code
claude plugin install kit@claude-agent-kit

# try it without installing
claude --plugin-dir /path/to/trust-the-exit-code/plugins/kit
```

## Update

```bash
claude plugin marketplace update claude-agent-kit   # fetch the new version (installed from GitHub)
claude plugin update kit@claude-agent-kit           # move the kit to it
git pull                                            # installed from a clone: the kit is read in place
claude plugin list                                  # see which version you have
```

Then start a new session: one that is already open keeps the version it started with.

## Pin a version

Each kit version is tagged `kit--v<version>` on main (for example `kit--v0.4.3`). The [tags page](https://github.com/lou1sxluv2302/trust-the-exit-code/tags) lists the versions that exist. To stay on one, add the marketplace with the tag after `#`:

```bash
claude plugin marketplace add lou1sxluv2302/trust-the-exit-code#kit--v0.4.3
claude plugin install kit@claude-agent-kit
```

To go back to the latest version, remove the marketplace and add it again without the `#`. Removing a marketplace uninstalls its plugins, so install `kit` again:

```bash
claude plugin marketplace remove claude-agent-kit
claude plugin marketplace add lou1sxluv2302/trust-the-exit-code
claude plugin install kit@claude-agent-kit
```

These steps were read in Claude Code's documentation and never run; the sources are quoted in [docs/research/github-releases.md](docs/research/github-releases.md).

## Desktop and web

The same kit works in the terminal, in Claude Desktop, in Claude Code on the web and in the Claude app. Pick the one place where you work and follow only that part.

| You work in | Your computer must be on | Go to |
|---|---|---|
| Claude Desktop, **Code** tab | yes | [Claude Desktop](#claude-desktop) |
| a browser, with a project on GitHub | no | [Claude Code on the web](#claude-code-on-the-web) |
| a chat on claude.ai or in the Claude app | no | [Claude app](#claude-app) |

Words used below: a *session* is one working conversation with Claude. An *agent* is a helper Claude with its own task, and a *skill* is a guide Claude loads when it needs one. A *branch* is a separate copy of your code, a *pull request* proposes to put it into the main code, and *merging* does that.

### Claude Desktop

You need a paid Claude plan (Pro or higher) and three things on your computer:

- [Git](https://git-scm.com/downloads)
- [Python](https://www.python.org/downloads/) 3.11 or later
- the `claude` command: you only need **Step 1** of [the Claude Code install page](https://code.claude.com/docs/en/quickstart). The Desktop app does not include this command.

Then, in this order:

1. Open a new terminal window (on Windows: press Start, type `PowerShell`, press Enter). Type `git --version`, `python --version` and `claude --version`; each must print a version number. Then run these two lines:

   ```bash
   claude plugin marketplace add lou1sxluv2302/trust-the-exit-code
   claude plugin install kit@claude-agent-kit
   ```

   Type `claude plugin list` to check: you should see `kit@claude-agent-kit`.
2. Open the Desktop app and go to the **Code** tab. In the row of buttons next to the message box, set two things: where Claude runs (**Local**, your computer) and your project folder (**Open folder…** or **Open a folder**). Which button comes first depends on your app version.
3. Send this sentence, and allow the change when Claude asks:

   ```text
   Create or edit .claude/settings.local.json in this project so it has "agent": "kit:coordinator". Keep everything else in it.
   ```

   If Claude cannot write the file, create it yourself with this content: `{ "agent": "kit:coordinator" }`.
4. Start a new session and describe the work.

Do step 1 once per computer and step 3 once per project. Claude edits the folder you chose directly; select the numbers such as `+12 -1` to see the changes.

From then on the kit's coordinator leads every session in this project. In a new project it may suggest setting the project up first. If your computer has `osv-scanner`, it scans your libraries at the start of a session; when it finds a vulnerability it may push a `deps/…` branch and open a pull request for you to approve.

### Claude Code on the web

You need a Pro, Max, Ultra or Team plan, or an Enterprise seat that includes Claude Code. With a company account, ask your administrator if you cannot add the marketplace or connect GitHub.

Set up once:

1. Open [the Plugins page](https://claude.ai/customize/plugins). Choose **Add**, then **Add marketplace**, and enter `lou1sxluv2302/trust-the-exit-code`.
2. Find **Kit** in the list, open it and choose **Add**. The kit is installed only after this step.
3. Open [claude.ai/code](https://claude.ai/code) and connect GitHub when it asks. For a private repository, also install the [Claude GitHub App](https://github.com/apps/claude/installations/new).
4. Select the first button under the message box. Type `Default` in the search field at the top of the menu. If there is no search field, look under **Cloud**. Point at **Default** and select the settings icon that appears on its right.
5. Open **Setup script**, paste this whole block (below any script that is already there), then select **Save changes**. It tells Claude to give coding work to `kit:builder`, to have `kit:adversarial-reviewer` check it, and never to merge by itself.

   ```bash
   #!/bin/bash
   mkdir -p ~/.claude
   cat > ~/.claude/CLAUDE.md <<'EOF'
   # Coordination of software work

   These rules are for work on a software project. In any other conversation, ignore them. If you were started as an agent with a task of your own, ignore them too and do that task.

   You are the coordinator: you hand work to agents and check what they return. Do this without being asked.

   When the work changes more than a few lines of code:

   1. Call the Skill tool with `kit:orchestrate` before anything else and follow it. Once per session is enough.
   2. Start the agent `kit:builder` to write the code. Do not write it yourself.
   3. Start the agent `kit:adversarial-reviewer` on the result before you call it done.

   Start the agent `kit:critic` on a software plan before you show it to me. Answer questions and make changes of a few lines yourself, without agents. If a skill or an agent named here is missing, say so in one sentence and do the work yourself.

   Ask me before you publish, delete data or spend money. Never merge a pull request.
   EOF
   ```

6. Check it: start a new session and type `/context`. Under **Memory files** you should see `/root/.claude/CLAUDE.md`.

For each piece of work:

1. Start a new session, choose the repository with the button under the message box (it may be under **Repositories**) and describe the work.
2. Claude puts its changes on a separate branch, so your main code is untouched. On the **Changes** card beside the chat, select the numbers (such as `+42 -18`) to read them. If you don't see the card, select **Activity panel** or **Show session rail** in the title bar.
3. When you are happy with them, select **Create PR**, open that pull request on GitHub and select **Merge pull request**.

### Claude app

You need a Pro, Max or Ultra plan, or a Team or Enterprise plan with **Chat and Cowork unified** turned on. If your account still offers **Chat** and **Cowork** as two separate choices, the kit's agents do not run in a chat. Use one of the two parts above instead.

Set up once:

1. Add the kit to your account: steps 1 and 2 of [Claude Code on the web](#claude-code-on-the-web).
2. Select your initials at the bottom left, then **Settings**, then **Your Claude** (older layout: **Account**), and find **Instructions** (or **Instructions for Claude**). Keep any text that is already there and paste this whole block below it. It asks Claude to use the kit for software work only; your other chats stay as they are.

   ```text
   # Coordination of software work

   These rules are for work on a software project. In any other conversation, ignore them. If you were started as an agent with a task of your own, ignore them too and do that task.

   You are the coordinator: you hand work to agents and check what they return. Do this without being asked.

   When the work changes more than a few lines of code:

   1. Call the Skill tool with `kit:orchestrate` before anything else and follow it. Once per session is enough.
   2. Start the agent `kit:builder` to write the code. Do not write it yourself.
   3. Start the agent `kit:adversarial-reviewer` on the result before you call it done.

   Start the agent `kit:critic` on a software plan before you show it to me. Answer questions and make changes of a few lines yourself, without agents. If a skill or an agent named here is missing, say so in one sentence and do the work yourself.

   Ask me before you publish, delete data or spend money. Never merge a pull request.
   ```

3. Check it: open a new chat and type `/kit`. The kit's skills should appear.

For each piece of work:

1. Put the project in a zip file. Leave out passwords, keys, `.env` files and library folders such as `node_modules`. Start a new chat and attach it.
2. Describe the work and ask for the changed files back. Download them, back up your old files, then copy them into the project.

### If something is off

For work of several steps you should see `kit:orchestrate` and then `kit:builder` among Claude's first steps.

| What you see | What to do |
|---|---|
| Claude writes the code itself and starts no agent | For a change of a few lines this is right. Otherwise send: `Load the skill kit:orchestrate and coordinate this work. Use kit:builder for the code and kit:adversarial-reviewer for the review.` Once per session is enough. |
| `/context` does not list `/root/.claude/CLAUDE.md` | The setup script was not saved, or the session is older than the script. Do steps 4 and 5 again, then start a new session. |
| Claude does not know `kit:orchestrate` | The kit is not installed. Web and app: open **Kit** on the Plugins page and choose **Add**. Desktop: run the two commands of step 1 again. Then start a new session. |
| Your repository is not in the list | Install the [Claude GitHub App](https://github.com/apps/claude/installations/new) and give it access to that repository. |
| Claude says "not scanned" | Your libraries were not checked; you can carry on. To check them, install [`osv-scanner`](https://github.com/google/osv-scanner) on your computer and run `/kit:vuln-scan` there. It does not work on the web. |
| You want to turn the kit off | Desktop: delete the `"agent"` entry in `.claude/settings.local.json`. Web: delete the pasted block in **Setup script**. App: delete the pasted block in **Instructions**. Then start a new session. |

### What was tested, and the limits

- On 2027-01-01 one small task passed in the terminal, in Desktop, in Claude Code on the web and in a claude.ai chat, once in each. Larger work was not measured.
- The block you paste was tried in the terminal: on coding work of several steps 6 of 7 sessions started `kit:builder`. It has not been tried on the web or in the app.
- The steps with the branch and **Create PR** come from the Claude documentation and were not run with the kit.
- On the web each reviewer works alone, so the kit has the main session start a second reviewer when the change is more than a few lines.
- Agents use more of your plan than a plain chat.
- Do these on your own computer: `/kit:vuln-scan`, the check of dependency pull requests, and commands only you can type, such as `/kit:grill-with-docs`.

Sources and details: [docs/research/claude-desktop-web.md](docs/research/claude-desktop-web.md).

## Everyday commands

| Command | What it does |
|---|---|
| `claude --agent kit:coordinator` | starts a session where the coordinator plans the work, hands it to the specialist agents and checks their results |
| `/kit:kickoff` | first run in a repo: measures how far along it is and walks you through the matching setup |
| `/kit:ask-matt` | tells you which skill fits what you want to do |
| `/kit:setup-matt-pocock-skills` | once per repo, before the planning skills (`to-spec`, `to-tickets`, `triage`, `wayfinder`, `implement-spec`): sets up the issue tracker |
| `/kit:grill-with-docs` | questions you about a plan until it is clear, and records the decisions (ADRs, glossary) as it goes |
| `/kit:to-spec`, `/kit:to-tickets` | turn the plan into a spec, then into tickets in your tracker |
| `/kit:mistakes-to-checks` | an agent repeated a mistake you already corrected: turns it into a check that fails the build |
| `/kit:vuln-scan` | scans the project for known vulnerable dependencies with `osv-scanner` and lists each finding by advisory |
| `/kit:behaviour-pin` | records what a command prints before a refactor and compares after, with an exit code as the verdict |
| `/kit:interrogate` | tries to break a diff or design before it merges |
| `/kit:layer-audit` | scores an existing repo on the seven layers below and ranks what to fix first |
| `/kit:guardrails-bootstrap` | sets up one check command (lint, types, tests) run the same way by pre-commit, CI and Claude Code hooks |

Skills are called as `/kit:<skill>`, agents as `kit:<agent>`. You can also just ask Claude in plain words; it hands a task to an agent whose description matches.

## Good to know

- Start `claude` from the project root. Started in a subfolder, Claude Code loads none of the project's `.claude/settings.json`: the guardrail hooks and `permissions.deny` rules are off, and nothing warns you.
- A plugin installed or updated mid-session loads at the next session. `claude plugin update` only moves when `version` in `plugin.json` changes.
- Don't run agents headless to work around that: `claude -p --agent kit:adversarial-reviewer --permission-mode plan` with only Read and Grep takes away the shell and worktree it proves findings with. Start a new session instead.
- Each project needs a CLAUDE.md that names its check command and a status file; `/kit:kickoff` helps write one.

Setup details:

- For a team, declare the marketplace and plugin in the project's `.claude/settings.json` (`extraKnownMarketplaces`, `enabledPlugins`); teammates are offered the install when they trust the folder.
- If the same skill is also installed at user level (`~/.claude/skills/tdd` and so on), both copies show up; the kit's agents and skills always call the `kit:` copy.
- The marketplace keeps the repo's earlier name, `claude-agent-kit`, so installs made before the rename keep working.
- Agents tested on Claude Code 2.1.278, hooks and settings on 2.1.347; older versions may lack `disallowedTools` or `isolation: worktree` for agents.
- Ten agents run on `sonnet`; `coordinator`, `critic`, `adversarial-reviewer` and `ui-reviewer` use the session's model.
- `maintainer` preloads `simplify`, `report-writer` preloads `dataviz` and `ui-reviewer` preloads `ui-ux-pro-max`, which the kit does not ship ([external-skills.txt](plugins/kit/external-skills.txt)); without them the agents still work, minus that skill. `prose-lint` lints English with [slop-guard](https://github.com/eric-tramel/slop-guard) through `uvx` (needs [uv](https://docs.astral.sh/uv/); without it the lint is reported as not run) and Vietnamese with the `scan.py` of the forked `viet-nhu-nguoi` skill (Python only).

## Start on a repo

Run `/kit:kickoff` (the coordinator runs it by itself in a repo with no CLAUDE.md or check command). Its [stage.py](plugins/kit/skills/kickoff/stage.py) counts the non-blank lines of code and config-DSL files and picks a flow; **[you]** marks commands you type, the rest the agents do.

| Step | Empty (no code) | Early (under 2,000 lines) | Established |
|---|---|---|---|
| 1 | [you] `/kit:grill-with-docs` (or `/kit:wayfinder` for a big, foggy project) | write CLAUDE.md from the template, unless one exists | `kit:layer-audit`: score seven layers, rank the gaps |
| 2 | [you] `/kit:setup-matt-pocock-skills` once, then `/kit:to-spec`, `/kit:to-tickets` | [you] `/kit:grill-with-docs` on what exists, `/kit:to-spec` for what is next | `kit:guardrails-bootstrap` with a ratchet baseline |
| 3 | [you] choose the stack; then a walking skeleton: entry point, one test | behaviour tests that pin today's behaviour | fix the gaps in the audit's order |
| 4 | `kit:guardrails-bootstrap`, strict, no baseline | `kit:guardrails-bootstrap`, strict, fix every violation now | |
| 5 | tickets under `kit:orchestrate`: builder test first, adversarial-reviewer before merge | same as Empty | |
| 6 | `kit:verify-setup` once the app runs | same | `kit:verify-setup` if missing |
| 7 | `kit:layer-audit` after the first milestone | same | |

Every stage: after a correction you have given before, `/kit:mistakes-to-checks`; before the first publish, `kit:security-auditor`.

## The seven layers and who owns them

| Layer | What it means | Agent | Skills |
|---|---|---|---|
| 1 Codebase shape | strict types, clear module boundaries, one way per task, no dead code to copy | `maintainer`, `guardrail-engineer` | improve-codebase-architecture, codebase-design, domain-modeling, mistakes-to-checks |
| 2 Static analysis | type check, custom lint rules whose errors name the fix, import boundaries, unused exports | `guardrail-engineer` | guardrails-bootstrap, setup-ts-deep-modules, mistakes-to-checks |
| 3 Testing | integration and end-to-end over unit, property-based, snapshot, fuzz, mutation | `test-engineer` | tdd, test-audit, verify-setup |
| 4 Formal methods | TLA+, Lean, Z3, CrossHair where a bug costs most and tests reach least | `test-engineer` | formal-check |
| 5 Runtime | assertions, invariants, observability, feature flags, deterministic simulation | `guardrail-engineer` | runtime-guards |
| 6 Feedback loop | one check command, same locally and in CI, hooks, fast verdicts | `guardrail-engineer` | guardrails-bootstrap, setup-pre-commit, git-guardrails-claude-code |
| 7 Agent judgment | rules, skills, prompts and review, kept small and measured | `maintainer`, `critic`, `adversarial-reviewer` | prose-audit, writing-for-agents, interrogate, code-review |

## Agents

| Agent | Role |
|---|---|
| `coordinator` | main session: reads project state, routes work, verifies and merges results |
| `critic` | attacks a plan (mode `plan`) or a result (mode `result`); read-only |
| `builder` | implements tickets and fixes; "done" means proven on the real artifact |
| `maintainer` | refactors, dead code, codemods, CLAUDE.md and docs hygiene |
| `guardrail-engineer` | turns rules and repeated mistakes into checks |
| `test-engineer` | behaviour tests, test audits, app verification, formal checks |
| `adversarial-reviewer` | tries to break a diff; keeps only findings a command proves |
| `security-auditor` | secrets, licences, privacy, publish-readiness; never edits files |
| `dependency-upgrader` | fixes vulnerable dependencies one package at a time, with supply-chain guards (release-age cooldown, package identity, install scripts) |
| `research-advisor` (optional) | verified sources and method choice |
| `report-writer` (optional) | README, reports, PR bodies from result files only |
| `job-runner` (optional) | long resumable jobs with locks and stop rules |
| `analyst` (optional) | runs an approved analysis plan; generated numbers only |
| `ui-reviewer` (optional) | renders UI and visuals, measures overflow, contrast and size, then reviews hierarchy and copy; reports only |

Agents read the target repo's CLAUDE.md for its commands, status file and constraints, and reply in the language the user writes in.

## Workflow

[![trust-the-exit-code workflow: the owner approves the red gates, the coordinator routes work through start, plan, build, verify and deliver, and the guardrail loop turns repeated mistakes into checks](docs/workflow.svg)](docs/workflow.svg)

- Agents never call each other: the `coordinator` relays every hand-off and checks the result against the real files.
- Red nodes are decisions only the owner makes.
- Nothing starts on its own: Claude hands a task to an agent when it matches the agent's description, when you name the agent, or when the whole session runs as the coordinator. "Use proactively" on critic, adversarial-reviewer and security-auditor is only a hint.
- To make it automatic in a repo, `kit:guardrails-bootstrap` (also in a local mode that commits nothing) can set `"agent": "kit:coordinator"` in local mode, so every session started at the repo root runs as the coordinator, and can add an opt-in `Stop` hook that keeps the session working while the branch has commits with no review record.
- The session that delegates follows `kit:orchestrate`.

## Skills

**Kit skills** (new or adapted from pstack): `layer-audit`, `mistakes-to-checks`, `prose-audit`, `guardrails-bootstrap`, `runtime-guards`, `test-audit`, `verify-setup`, `formal-check`, `interrogate`, `orchestrate`, `kickoff`, `prose-lint`, `vuln-scan`, `behaviour-pin`, `platforms`.

**Forked from mattpocock/skills** (30; `setup-pre-commit` stays at the 2026-12-09 copy because upstream removed it): design and code (`codebase-design`, `improve-codebase-architecture`, `domain-modeling`, `prototype`, `diagnosing-bugs`, `tdd`, `code-review`, `implement`), planning (`to-spec`, `to-tickets`, `triage`, `wayfinder`, `implement-spec`, `setup-matt-pocock-skills`, `ask-matt`), environment (`writing-for-agents`, `software-factory`, `git-guardrails-claude-code`, `setup-pre-commit`, `setup-ts-deep-modules`), conversation (`grilling`, `grill-me`, `grill-with-docs`, `wait-what`, `handoff`, `claude-handoff`, `research`, `teach`, `to-questionnaire`, `pr`).

Some forked skills are **user-invoked** flows that need you in the loop (`grill-me`, `grill-with-docs`, `to-spec`, `to-tickets`, `implement`, `implement-spec`, `triage`, `wayfinder`, `handoff`, `software-factory`, `improve-codebase-architecture`, `setup-ts-deep-modules`, ...). Agents cannot call them; they tell you which `/kit:` command to type.

## Grok Build (experimental)

Grok Build support is experimental: install it from a clone, expect gaps, and report what you see. The plugin ships a second manifest for Grok Build, and the skill `platforms` maps the Claude Code tool names, paths and agent fields that kit files use to their Grok Build counterparts. The first port was done by [phgg-trann](https://github.com/phgg-trann) in pull request #16.

### What is supported

On 2026-12-23 this project ran the kit on the Grok Build CLI 2.0.25 in GitHub Actions, on ubuntu and windows ([run](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51245096772), [run](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51245536954), [run](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51247381032)). The runs used a stub in place of the model, had direct connections blocked (name lookups were not) and had no signed-in account. So we know how Grok Build loads and runs the plugin. On 2026-12-30 a user ran one small task with a real model in the interactive TUI on Windows. His `grok inspect` named the older CLI, 1.0.122, so we have not yet seen a real model run the kit on 2.x. Apart from that run, the maintainer reports that `kit:builder` and `kit:adversarial-reviewer` both run for this user; no output was kept and no version named. Nobody has tried the desktop app. The recorded facts are in [docs/platforms/grok-research.md](docs/platforms/grok-research.md).

| Part | CLI 2.0.25 (`grok -p`) | Interactive TUI (one run) | Desktop (Agents Window) |
|---|---|---|---|
| Install, skills and agents listed | worked: 46 skills, 14 agents | worked: 46 skills, 14 agents | not tested |
| Hand-offs between agents | the main session started four agents as `kit:<name>`; ten did not start (see below) | asked for `kit:builder`, the session handed the task to a subagent | not tested |
| Tool limits of agents | a child agent's `tools` line applied; MCP tools stayed | not tested | not tested |
| Separate working copy (worktree) for a reviewer | ignored | not tested | not tested |
| Hook that blocks edits of protected files | blocks on Linux and Windows since kit 0.9.4 | not tested | not tested |
| Stop and post-edit hooks | not supported, not tested | not supported | not supported |
| A real model following the skills | not tested | one small task: the answer had the parts `orchestrate` asks for | not tested |

### What goes wrong quietly

Project hooks do nothing until you trust the project, with `grok -p --trust` or the trust prompt (only the flag was tested). We saw no warning about the skipped hooks. In a trusted project the hook blocks edits of protected files on Linux and Windows ([run](https://github.com/lou1sxluv2302/trust-the-exit-code/actions/runs/51261443300)). The lint, review and usage hooks have not been tried in Grok Build.

A reviewer gets no separate working copy: `adversarial-reviewer` runs in your folder and sees your uncommitted changes. Commit before you ask for a review. The agent and the helpers it starts through `kit:interrogate` are told to add their own worktree in that case, but no real model has been seen doing it.

The Stop and post-edit hooks are not supported, so the review gate, the prose check and lint after an edit may do nothing or misbehave. From the 1.x documentation: a hook before an edit lets the edit through if it runs longer than its timeout, 5 seconds by default. The hooks in a project are a copy made at setup time, so a later fix in the kit does not change them.

One more thing to watch. Others report that Grok cuts long skill descriptions (on 1.x), which would hit `orchestrate`, `guardrails-bootstrap`, `layer-audit`, `code-review` and `kickoff`, and that some plugin hooks do not run on the desktop.

### What fails with an error

With a custom model setup, the ten agents that set `model: sonnet` do not start, and the error says that `sonnet` is not in the catalog. The other four (`coordinator`, `critic`, `adversarial-reviewer`, `ui-reviewer`) start. In the TUI run of 2026-12-30 the user asked for `builder`, one of the ten: a subagent started, ran on `grok-4.7` and wrote the file. The TUI shows no agent name; that it was `builder` is the session's own word. Whether the ten start on 2.x with a signed-in xAI account is not known. If you have one, please report it with the output of `grok --version`.

### Install in Grok Build

Install from a clone of this repository. The three `grok plugin` commands of step 3 were run on the 2.0.25 CLI; the other steps were not tested.

1. Remove kit agents and skills you copied by hand, so Grok Build does not load two copies of each. Agents can sit in `.claude/agents/`, `.grok/agents/` and `.cursor/agents/`, skills in `.claude/skills/`, `.agents/skills/`, `.grok/skills/` and `.cursor/skills/`, each in the project and under `~`. List what you find before deleting it.
2. Clone the repository: `git clone https://github.com/lou1sxluv2302/trust-the-exit-code.git`. Below, `<clone>` is the absolute path of that folder.
3. Grok Build CLI (`grok`): run `grok --version` first. The new CLI starts with `2.`, and [the vendor's page](https://docs.grok.com/build/whats-new) moves the older one to it with `grok update --channel unified`. Plugins are off until installed and enabled.

   ```sh
   grok plugin install <clone>/plugins/kit --trust
   grok plugin enable kit
   grok plugin list
   ```

   The CLI also loads Claude Code plugins, according to its documentation. If the kit is installed for Claude Code too, disable that copy while you use Grok Build (`claude plugin disable kit@claude-agent-kit`). After a `git pull`, run `grok plugin uninstall kit --confirm` and install again, and do not rely on `grok plugin update`. Type the path the same way each time: on Windows, `D:/...` and `D:\...` count as two installs. If the list shows `kit` twice, uninstall until none is left, then install once.
4. Grok Build desktop (Agents Window): copy the folder `<clone>/plugins/kit` to `~/.cursor/plugins/local/kit`, then restart Grok Build or run Developer: Reload Window. Customize should list the kit's skills and agents once. After a `git pull`, copy the folder again.
5. `kit:coordinator` starts `kit:adversarial-reviewer`, which starts its own subagents: two levels, and the 1.x guide says the default is one. To allow two, add this to `~/.grok/config.toml`:

   ```toml
   [subagents]
   max_depth = 2
   ```

6. If a project got its hooks from a kit older than 0.9.4, run `kit:guardrails-bootstrap` there again. The old entries block nothing in Grok Build on Windows while looking installed.
7. Each kit agent starts by telling Grok Build to load `kit:platforms`, which maps Claude Code names to Grok's. If an answer uses Claude Code tool names that Grok Build lacks, ask it to load that skill.
8. The older CLI 1.0.122 bundles its own `code-review` and `implement` skills; our 2.0.25 runs, which had no account, listed none. In the CLI, type `/kit:code-review` or `/kit:implement` for the kit's. In the permission mode Auto-review Grok may also stop and ask before it starts a kit agent.

### Report a problem

Open a [GitHub issue](https://github.com/lou1sxluv2302/trust-the-exit-code/issues/new) or a pull request. The questions are in [the Grok Build issue form](.github/ISSUE_TEMPLATE/grok-build.yml). Give `grok --version`, TUI or desktop, your operating system, what you ran, what you expected, what you saw, and the output of `grok plugin list` and `grok inspect --json`. Issues are public: first remove home folder paths, user names, machine names and tokens.

## Developing the kit

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup and the rules a change must pass, and [CLAUDE.md](CLAUDE.md) for every rule with its enforcer. The kit checks itself, and every rule in the checker has a test that must fail:

```bash
python scripts/check_kit.py && python scripts/check_version_bump.py && python scripts/check_commit_trailers.py && python scripts/run_tests.py && python scripts/check_svg.py
```

## License

MIT. Forked and adapted parts keep their original MIT notices in [LICENSES/](LICENSES/).
