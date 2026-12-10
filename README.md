# claude-agent-kit

A Claude Code plugin with a reusable agent team and skills. It is built on one idea: **the more a rule moves from "the agent remembers it" to "a tool fails the build", the more reliable, cheaper and model-independent the result.** Lint, types, tests, CI and hooks do the checking; prose instructions are kept for the few judgment calls no tool can make.

Based on [pstack](https://github.com/cursor/plugins/tree/main/pstack) by Lauren Tan (MIT) and [mattpocock/skills](https://github.com/mattpocock/skills) by Matt Pocock (MIT). See [UPSTREAM.md](UPSTREAM.md) and [NOTICE](NOTICE).

## Install

Install once at user scope and every project on the machine sees the kit.

```bash
# from GitHub, no clone (update later: claude plugin marketplace update claude-agent-kit)
claude plugin marketplace add lou1sxluv2302/claude-agent-kit
claude plugin install kit@claude-agent-kit

# from a clone, to change the kit (read in place: `git pull` and the next session uses it)
claude plugin marketplace add /path/to/claude-agent-kit
claude plugin install kit@claude-agent-kit

# try without installing
claude --plugin-dir /path/to/claude-agent-kit/plugins/kit
```

For a team, declare the marketplace and plugin in the project's `.claude/settings.json` (`extraKnownMarketplaces`, `enabledPlugins`): teammates are offered the install when they trust the folder.

Requirements and caveats:
- Tested on Claude Code 2.1.278; older versions may lack `disallowedTools` or `isolation: worktree` for agents.
- Ten agents run on `sonnet`; `coordinator`, `critic`, `adversarial-reviewer` and `ui-reviewer` use the session's model.
- `maintainer` preloads `simplify`, `report-writer` preloads `dataviz` and `ui-reviewer` preloads `ui-ux-pro-max`, which the kit does not ship ([external-skills.txt](plugins/kit/external-skills.txt)). Without them the agents still work, minus that skill.

In each project, agents work best with a CLAUDE.md that names the check command and a status file; then run the steps in [Start on a new repo](#start-on-a-new-repo).

Everything is namespaced: skills are `/kit:<skill>`, agents are `kit:<agent>`. Run the coordinator as the main session with `claude --agent kit:coordinator`.

Planning skills (`kit:to-spec`, `kit:to-tickets`, `kit:triage`, `kit:wayfinder`, `kit:implement-spec`) need an issue tracker configured once per repo with `/kit:setup-matt-pocock-skills`.

If you also have the same skills installed at user level (`~/.claude/skills/tdd` and so on), both copies show up; the kit's agents and skills always call the `kit:` copy.

## Start on a new repo

1. `/kit:layer-audit` scores the repo on the seven layers below and ranks what to fix.
2. `/kit:guardrails-bootstrap` sets up one check command, run by pre-commit, CI and Claude Code hooks.
3. Every time you correct an agent for something it did before: `/kit:mistakes-to-checks`.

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

```mermaid
flowchart LR
  subgraph PLAN["Plan"]
    CP["critic: plan"]
    RA["research-advisor"]
  end
  G1{{"owner approves plan"}}
  subgraph BUILD["Build"]
    B["builder"]
    TE["test-engineer"]
    M["maintainer"]
    JR["job-runner"] --> AN["analyst"]
    DU["dependency-upgrader"]
  end
  subgraph VERIFY["Verify"]
    AR["adversarial-reviewer"]
    CR["critic: result"]
    SA["security-auditor"]
    UI["ui-reviewer"]
  end
  RW["report-writer"]
  G2{{"owner: cost, delete, push, publish"}}

  CP --> G1 --> BUILD
  B -- diff --> AR
  AR -. findings .-> B
  AN --> CR
  AR & CR & SA & UI --> RW --> G2
  SA -. vulnerable dependency .-> DU

  subgraph LOOP["Guardrail loop"]
    MX["repeated mistake"] --> GE["guardrail-engineer"] --> CC["one check command:<br/>types, lint, CI, hooks"]
  end
  AR -. same defect again .-> MX
  CC -. gates every change .-> BUILD

  classDef gate fill:#e4002b,stroke:#e4002b,color:#fff
  class G1,G2 gate
```

Agents never call each other: the `coordinator` relays every hand-off and checks the result against the real files. Red nodes are decisions only the owner makes. Nothing starts on its own: Claude delegates to an agent when a task matches its description (critic, adversarial-reviewer and security-auditor are marked "use proactively"), you name one, or you run the whole session as the coordinator.

## Skills

**Kit skills** (new or adapted from pstack): `layer-audit`, `mistakes-to-checks`, `prose-audit`, `guardrails-bootstrap`, `runtime-guards`, `test-audit`, `verify-setup`, `formal-check`, `interrogate`.

**Forked from mattpocock/skills** (30): design and code (`codebase-design`, `improve-codebase-architecture`, `domain-modeling`, `prototype`, `diagnosing-bugs`, `tdd`, `code-review`, `implement`), planning (`to-spec`, `to-tickets`, `triage`, `wayfinder`, `implement-spec`, `setup-matt-pocock-skills`, `ask-matt`), environment (`writing-for-agents`, `software-factory`, `git-guardrails-claude-code`, `setup-pre-commit`, `setup-ts-deep-modules`), conversation (`grilling`, `grill-me`, `grill-with-docs`, `wait-what`, `handoff`, `claude-handoff`, `research`, `teach`, `to-questionnaire`, `pr`).

`/kit:ask-matt` is the router: ask it which skill fits.

Some forked skills are **user-invoked** flows that need you in the loop (`grill-me`, `grill-with-docs`, `to-spec`, `to-tickets`, `implement`, `implement-spec`, `triage`, `wayfinder`, `handoff`, `software-factory`, `improve-codebase-architecture`, `setup-ts-deep-modules`, ...). Agents cannot call them; they tell you which `/kit:` command to type.

## Developing the kit

See [CLAUDE.md](CLAUDE.md). The kit checks itself: `python scripts/check_kit.py && python -m unittest discover -s tests`, and every rule in the checker has a test that must fail.

## License

MIT. Forked and adapted parts keep their original MIT notices in [LICENSES/](LICENSES/).
