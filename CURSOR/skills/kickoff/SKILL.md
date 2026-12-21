---
name: kickoff
description: "Start the kit on a project by its stage: measure it with stage.py (empty, early or established, plus whether it has tests, CI, lint config and an agent instruction file), then run the matching flow step by step, marking which steps the owner types and which agents do. Use at the first session in a repo, when asked how to start or set up a new or young project, or when the coordinator finds no AGENTS.md or check command."
---

# Kickoff

Which first steps pay off depends on how much code exists. An empty repo has nothing to audit, so guardrails come first, at their cheapest. A small codebase can meet strict settings now with a few fixes; a large one needs an audit first and a ratchet. Measure the stage; do not guess it.

## Cursor

You run inside Cursor. There is no Agent tool, no Skill tool, and no `kit:` prefix. Shell is the terminal. On Windows that is PowerShell. Do not rewrite commands as bash.

To follow another skill, Read its `SKILL.md`. Use the first file that exists:

1. The user Agent Store, `skills/<name>/SKILL.md` (the personal store path is in the session context).
2. `~/.cursor/skills/<name>/SKILL.md`.
3. The project's `.agents/skills/<name>/SKILL.md`, then `.cursor/skills/<name>/SKILL.md`.

Do not create `CLAUDE.md` or anything under `.claude/`. The instruction file is `AGENTS.md`. If `CLAUDE.md` already exists, read it. Do not add a second copy. `has.claude_md` from `stage.py` is true when `AGENTS.md` or `CLAUDE.md` exists.

A step that says `TaskCreate` means TodoWrite. TodoWrite needs at least two todos. Track the list the way `orchestrate` says. A one-step flow stays a list in the reply.

Not installed. Do not invent them, and do not tell the owner to type them: `grill-with-docs`, `wayfinder`, `setup-matt-pocock-skills`, `to-spec`, `to-tickets`, `implement-spec`. Where a step below names one, say `not installed` and use the substitute in that step.

A step marked **[agent]** that names a subagent means the Task tool. Set `subagent_type` to that name. Each prompt stands alone. The subagent has not seen this conversation.

## 1. Measure

Run [stage.py](stage.py) from this skill's folder with the repo root as its argument: `python <skill folder>/stage.py <repo root>`. It prints JSON: `stage` (`empty`: no source lines; `early`: under `threshold`, default 2000 non-blank lines; `established`), the counts, and `has` (`tests`, `ci`, `lint_config`, `claude_md`). Source means code, markup, style, build-script and config-DSL files (LookML, Terraform, SQL, YAML pipelines, notebook code cells); docs, CI config, lockfiles, dependencies, binaries and gitignored files do not count. Pass `--threshold N` only when the owner or the brief asks. When `warnings` is not empty (`listed_by: walk`), the count may include ignored or generated files: say so and confirm the stage with the owner before following the flow.

Show the owner the stage and the counts in one line, then the flow below. Create one todo per step and track it as `orchestrate` says. Skip Early step 1 when `has.claude_md` is true, and say so. `has.ci` and `has.lint_config` do not mean the bootstrap is done: run it anyway, extending what exists. Steps marked **[owner]** need a decision from the owner. Ask, then wait. Run as a subagent, which cannot ask or wait: return the measured stage, the flow and the owner's open decisions to the caller instead. Steps marked **[agent]** are delegated or done by the session. When the team will not commit kit files, run every bootstrap step in the local mode of `guardrails-bootstrap`. Read that skill.

## 2. Flow by stage

### Empty

1. **[owner]** `grill-with-docs` and `wayfinder` are not installed. Sharpen the idea with the owner in this session. Read `grilling`. Record terms and decisions with `domain-modeling` when a glossary or an ADR is needed.
2. **[owner]** `setup-matt-pocock-skills`, `to-spec` and `to-tickets` are not installed. Ask the owner for the spec. It feeds the spec table of `orchestrate`. Read `orchestrate`.
3. **[owner]** Choose the stack (language, framework, package manager); in a brief, the caller names it.
4. **[agent]** Build a walking skeleton in that stack: one entry point, one behaviour test, the run command.
5. **[agent]** Read `guardrails-bootstrap`, every strict setting on and no baseline. Prove each gate on a throwaway file that breaks it, then delete the file.
6. **[agent]** Work the tickets under `orchestrate`. Task `subagent_type` `builder`. The brief says Read `tdd` and test first. Before each merge, Task `subagent_type` `adversarial-reviewer`.
7. **[agent]** Read `verify-setup` as soon as the app runs.
8. **[agent]** Read `layer-audit` after the first milestone, when there is code to score.

### Early

1. **[agent]** Read what exists and write `AGENTS.md` from the `guardrails-bootstrap` template `templates/cursor/AGENTS.md.tmpl`: what it is, how to run it, what is decided. Skip when `has.claude_md`. Do not create `CLAUDE.md`.
2. **[owner]** `grill-with-docs`, `to-spec` and `setup-matt-pocock-skills` are not installed. Grill the existing code and the intent in this session. Read `grilling`. Ask the owner for the spec for the next piece of work.
3. **[agent]** Pin today's behaviour with a few behaviour tests at the seams the next changes will touch. Read `tdd`, before refactoring anything.
4. **[agent]** Read `guardrails-bootstrap` with strict settings and **no baseline**: fix every violation now, in small commits, while it is cheap. A baseline is allowed only for a violation the owner agrees to defer, listed in one place.
5. **[agent]** Continue as steps 6 to 8 of Empty.

### Established

1. **[agent]** Read `layer-audit`: score the seven layers and rank the gaps.
2. **[agent]** Read `guardrails-bootstrap` with a ratchet: new code must pass, existing violations are listed in one place and only go down.
3. **[agent]** Work the gaps in the order the audit ranked them. Read `verify-setup` if the repo has no scripted way to drive the app.

### Every stage

- After a correction the owner has given before: Read `mistakes-to-checks`.
- Before anything is committed, shared or published for the first time: Task `subagent_type` `security-auditor`. It is a subagent, not a skill.

## Reply

The stage with its counts and `has`, the flow as a task list with each step's owner, and the first step: the question for the owner, or the brief for the agent that starts.
