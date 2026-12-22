# trust-the-exit-code

A Claude Code plugin with a reusable agent team and skills. It is built on one idea: **the more a rule moves from "the agent remembers it" to "a tool fails the build", the more reliable, cheaper and model-independent the result.** Lint, types, tests, CI and hooks do the checking; prose instructions are kept for the few judgment calls no tool can make.

New here? Read [Getting started](docs/getting-started.md): install to a blocked edit in five steps.

Based on [pstack](https://github.com/cursor/plugins/tree/main/pstack) by Lauren Tan (MIT) and [mattpocock/skills](https://github.com/mattpocock/skills) by Matt Pocock (MIT). See [UPSTREAM.md](UPSTREAM.md) and [NOTICE](NOTICE).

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

## Grok Build (in progress)

Grok Build support is being tested. The plugin ships a second manifest for Grok Build, and the skill `platforms` maps the Claude Code tool names, paths and agent fields that kit files use to their Grok Build counterparts. The first port was done by [phgg-trann](https://github.com/phgg-trann) in pull request #16. The test rounds are described in `docs/platforms/`; the raw results of round A go to the owner in private. Only a summary written from them, with no path, user name or log line, will be added there (none exist yet).

### Trying it now (temporary, untested)

These steps come from Grok Build's documentation and have not been run on a real Grok Build yet. Round A tests them, and this section will be rewritten from its results. The Grok Build files are only on the branch `grok/build-support`: `main` and the Claude Code marketplace do not have them yet, so install from a clone of that branch.

1. Remove kit agents and skills you copied by hand, so Grok Build does not load two copies of each. Agents can sit in `.claude/agents/`, `.grok/agents/` and `.cursor/agents/`, skills in `.claude/skills/`, `.agents/skills/`, `.grok/skills/` and `.cursor/skills/`, each in the project and under `~`. List what you find before deleting it.
2. Clone the branch: `git clone -b grok/build-support https://github.com/lou1sxluv2302/trust-the-exit-code.git`. Below, `<clone>` is the absolute path of that folder.
3. Grok Build TUI (`grok`): plugins are off until installed and enabled.

   ```sh
   grok plugin install <clone>/plugins/kit --trust
   grok plugin enable kit
   grok plugin list
   ```

   The TUI also loads Claude Code plugins. If the kit is installed for Claude Code too, disable that copy while you use Grok Build (`claude plugin disable kit@claude-agent-kit`). After a `git pull`, run `grok plugin uninstall kit --confirm` and install again.
4. Grok Build desktop (Agents Window): copy the folder `<clone>/plugins/kit` to `~/.cursor/plugins/local/kit`, then restart Grok Build or run Developer: Reload Window. Customize should list the kit's skills and agents once. After a `git pull`, copy the folder again.
5. On the TUI, `kit:coordinator` starts `kit:adversarial-reviewer`, which starts its own subagents: two levels, and the TUI guide says the default is one. To allow two, add this to `~/.grok/config.toml`:

   ```toml
   [subagents]
   max_depth = 2
   ```

6. Do not set up the kit's hooks (`kit:guardrails-bootstrap`) in a project you open with the Grok TUI. The TUI reads the hooks in `.claude/settings.json` but sends its events in another format, and the kit's `guard.py` exits 2, the block code, on every file edit it sees in that format. Projects that already have the hooks keep working in Claude Code.
7. Each kit agent starts by telling Grok Build to load `kit:platforms`, which maps Claude Code names to Grok's. If an answer uses Claude Code tool names that Grok Build lacks, ask it to load that skill. Send what goes wrong to the owner privately, without paths or user names.

## Developing the kit

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup and the rules a change must pass, and [CLAUDE.md](CLAUDE.md) for every rule with its enforcer. The kit checks itself, and every rule in the checker has a test that must fail:

```bash
python scripts/check_kit.py && python scripts/check_version_bump.py && python scripts/check_commit_trailers.py && python scripts/run_tests.py && python scripts/check_svg.py
```

## License

MIT. Forked and adapted parts keep their original MIT notices in [LICENSES/](LICENSES/).
