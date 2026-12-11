---
name: kickoff
description: "Start the kit on a project by its stage: measure it with stage.py (empty, early or established, plus whether it has tests, CI, lint config and CLAUDE.md), then run the matching flow step by step, marking which steps the owner types and which agents do. Use at the first session in a repo, when asked how to start or set up a new or young project, or when the coordinator finds no CLAUDE.md or check command."
---

# Kickoff

Which first steps pay off depends on how much code exists. An empty repo has nothing to audit, so guardrails come first, at their cheapest. A small codebase can meet strict settings now with a few fixes; a large one needs an audit first and a ratchet. Measure the stage; do not guess it.

## 1. Measure

Run [stage.py](stage.py) from this skill's folder with the repo root as its argument: `python <skill folder>/stage.py <repo root>`. It prints JSON: `stage` (`empty`: no source lines; `early`: under `threshold`, default 2000 non-blank lines; `established`), the counts, and `has` (`tests`, `ci`, `lint_config`, `claude_md`). Source means code and config-DSL files (LookML, Terraform, SQL included); docs, lockfiles, dependencies, build output and gitignored files do not count. Pass `--threshold N` only when the owner asks.

Show the owner the stage and the counts in one line, then the flow below. Create one task per step (TaskCreate) and track it as `kit:orchestrate` says. Skip a step whose result `has` already shows, and say why. Steps marked **[owner]** run skills that need the owner in the loop: agents cannot call them, so give the exact command to type and wait for its result. Steps marked **[agent]** are delegated or done by the session. When the team will not commit kit files, run every bootstrap step in the local mode of `kit:guardrails-bootstrap`.

## 2. Flow by stage

### Empty

1. **[owner]** `/kit:grill-with-docs` to sharpen the idea and record terms and decisions; `/kit:wayfinder` instead when the project is too big or foggy for one session.
2. **[owner]** `/kit:setup-matt-pocock-skills` once, then `/kit:to-spec` and `/kit:to-tickets`. The spec feeds the spec table of `kit:orchestrate`.
3. **[agent]** Pick the stack with the owner, then build a walking skeleton: one entry point, one behaviour test, the run command.
4. **[agent]** `kit:guardrails-bootstrap`, every strict setting on and no baseline. Prove each gate on a throwaway file that breaks it, then delete the file.
5. **[agent]** Work the tickets under `kit:orchestrate`: `kit:builder` test first (`kit:tdd`), `kit:adversarial-reviewer` before each merge.
6. **[agent]** `kit:verify-setup` as soon as the app runs.
7. **[agent]** `kit:layer-audit` after the first milestone, when there is code to score.

### Early

1. **[agent]** Read what exists and write CLAUDE.md from the `kit:guardrails-bootstrap` template: what it is, how to run it, what is decided. Skip when `has.claude_md`.
2. **[owner]** `/kit:grill-with-docs` on the existing code and the intent, then `/kit:to-spec` (after `/kit:setup-matt-pocock-skills` once) for the next piece of work.
3. **[agent]** Pin today's behaviour with a few behaviour tests at the seams the next changes will touch (`kit:tdd`), before refactoring anything.
4. **[agent]** `kit:guardrails-bootstrap` with strict settings and **no baseline**: fix every violation now, in small commits, while it is cheap. A baseline is allowed only for a violation the owner agrees to defer, listed in one place.
5. **[agent]** Continue as steps 5 to 7 of Empty.

### Established

1. **[agent]** `kit:layer-audit`: score the seven layers and rank the gaps.
2. **[agent]** `kit:guardrails-bootstrap` with a ratchet: new code must pass, existing violations are listed in one place and only go down.
3. **[agent]** Work the gaps in the order the audit ranked them; `kit:verify-setup` if the repo has no scripted way to drive the app.

### Every stage

- After a correction the owner has given before: `kit:mistakes-to-checks`.
- Before anything is committed, shared or published for the first time: `kit:security-auditor`.

## Reply

The stage with its counts and `has`, the flow as a task list with each step's owner, and the first step: the command for the owner to type, or the brief for the agent that starts.
