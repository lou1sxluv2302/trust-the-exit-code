# trust-the-exit-code

A Claude Code plugin with a reusable agent team and skills. It is built on one idea: **the more a rule moves from "the agent remembers it" to "a tool fails the build", the more reliable, cheaper and model-independent the result.** Lint, types, tests, CI and hooks do the checking; prose instructions are kept for the few judgment calls no tool can make.

Based on [pstack](https://github.com/cursor/plugins/tree/main/pstack) by Lauren Tan (MIT) and [mattpocock/skills](https://github.com/mattpocock/skills) by Matt Pocock (MIT). See [UPSTREAM.md](UPSTREAM.md) and [NOTICE](NOTICE).

## Install

Install once at user scope and every project on the machine sees the kit.

```bash
# from GitHub, no clone
claude plugin marketplace add lou1sxluv2302/trust-the-exit-code
claude plugin install kit@claude-agent-kit

# from a clone, to change the kit (read in place: `git pull` and the next session uses it)
claude plugin marketplace add /path/to/trust-the-exit-code
claude plugin install kit@claude-agent-kit

# try without installing
claude --plugin-dir /path/to/trust-the-exit-code/plugins/kit
```

### Update

```bash
# installed from GitHub
claude plugin marketplace update claude-agent-kit
claude plugin update kit@claude-agent-kit

# installed from a clone: the kit is read in place
git pull

# see which version you have
claude plugin list
```

Start a new session after updating. A session that is already open keeps the version it started with.

The marketplace keeps the repo's earlier name, `claude-agent-kit`, so installs made before the rename keep working.

For a team, declare the marketplace and plugin in the project's `.claude/settings.json` (`extraKnownMarketplaces`, `enabledPlugins`): teammates are offered the install when they trust the folder.

Requirements and caveats:
- Start `claude` from the project root. Started in a subfolder, Claude Code loads none of the project's `.claude/settings.json`, so the guardrail hooks and the `permissions.deny` rules are off, and nothing warns you.
- Tested on Claude Code 2.1.278 to 2.1.347; older versions may lack `disallowedTools` or `isolation: worktree` for agents.
- Ten agents run on `sonnet`; `coordinator`, `critic`, `adversarial-reviewer` and `ui-reviewer` use the session's model.
- `maintainer` preloads `simplify`, `report-writer` preloads `dataviz` and `ui-reviewer` preloads `ui-ux-pro-max`, which the kit does not ship ([external-skills.txt](plugins/kit/external-skills.txt)). Without them the agents still work, minus that skill. Prose for people goes through `prose-lint` (used by `report-writer`, `orchestrate`, `pr`): it lints English with [slop-guard](https://github.com/eric-tramel/slop-guard) through `uvx` (needs [uv](https://docs.astral.sh/uv/)); without uv it reports the lint as not run. Vietnamese goes through the forked `viet-nhu-nguoi` skill and its `scan.py` instead (Python only).

In each project, agents work best with a CLAUDE.md that names the check command and a status file; then follow [Start on a repo](#start-on-a-repo).

Everything is namespaced: skills are `/kit:<skill>`, agents are `kit:<agent>`. Run the coordinator as the main session with `claude --agent kit:coordinator`.

A plugin installed or updated during a session loads at the next session; `claude plugin update` only moves to a new `version` in `plugin.json`. Do not run agents headless to work around it: `claude -p --agent kit:adversarial-reviewer --permission-mode plan` with only Read and Grep takes away the shell and worktree it proves findings with. Start a new session and delegate there.

Planning skills (`kit:to-spec`, `kit:to-tickets`, `kit:triage`, `kit:wayfinder`, `kit:implement-spec`) need an issue tracker configured once per repo with `/kit:setup-matt-pocock-skills`.

If you also have the same skills installed at user level (`~/.claude/skills/tdd` and so on), both copies show up; the kit's agents and skills always call the `kit:` copy.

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

Agents never call each other: the `coordinator` relays every hand-off and checks the result against the real files. Red nodes are decisions only the owner makes. Nothing starts on its own: Claude delegates to an agent when a task matches its description (critic, adversarial-reviewer and security-auditor are marked "use proactively", which is a hint, not a guarantee), you name one, or you run the whole session as the coordinator. To make it automatic in a repo, `kit:guardrails-bootstrap` (also in a local mode that commits nothing) can set `"agent": "kit:coordinator"` in local mode so every session started at the repo root runs as the coordinator, and can add an opt-in `Stop` hook that keeps the session working while the branch has commits with no review record. The session that delegates follows `kit:orchestrate`.

## Skills

**Kit skills** (new or adapted from pstack): `layer-audit`, `mistakes-to-checks`, `prose-audit`, `guardrails-bootstrap`, `runtime-guards`, `test-audit`, `verify-setup`, `formal-check`, `interrogate`, `orchestrate`, `kickoff`, `prose-lint`.

**Forked from mattpocock/skills** (30): design and code (`codebase-design`, `improve-codebase-architecture`, `domain-modeling`, `prototype`, `diagnosing-bugs`, `tdd`, `code-review`, `implement`), planning (`to-spec`, `to-tickets`, `triage`, `wayfinder`, `implement-spec`, `setup-matt-pocock-skills`, `ask-matt`), environment (`writing-for-agents`, `software-factory`, `git-guardrails-claude-code`, `setup-pre-commit`, `setup-ts-deep-modules`), conversation (`grilling`, `grill-me`, `grill-with-docs`, `wait-what`, `handoff`, `claude-handoff`, `research`, `teach`, `to-questionnaire`, `pr`).

`/kit:ask-matt` is the router: ask it which skill fits.

Some forked skills are **user-invoked** flows that need you in the loop (`grill-me`, `grill-with-docs`, `to-spec`, `to-tickets`, `implement`, `implement-spec`, `triage`, `wayfinder`, `handoff`, `software-factory`, `improve-codebase-architecture`, `setup-ts-deep-modules`, ...). Agents cannot call them; they tell you which `/kit:` command to type.

## Developing the kit

See [CLAUDE.md](CLAUDE.md). The kit checks itself: `python scripts/check_kit.py && python -m unittest discover -s tests && python scripts/check_svg.py`, and every rule in the checker has a test that must fail.

## License

MIT. Forked and adapted parts keep their original MIT notices in [LICENSES/](LICENSES/).
