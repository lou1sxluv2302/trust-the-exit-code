---
name: prose-audit
description: "Audit agent-facing prose (CLAUDE.md, AGENTS.md, rules, skills, agent prompts): delete what restates code, turn what can be enforced into types, lints or tests, and keep only judgment calls, optionally proven by a small eval. Use for /prose-audit, when CLAUDE.md feels long, or when agents ignore written rules."
---

# Prose audit

Prose is the weakest layer: nothing fails when an agent skips it, and every always-on line costs tokens on every turn. Keep only what no check can catch.

Scope: the repo root, or the files the user names. Run in Cursor. Do not create `CLAUDE.md` or any path under `.claude/`. Those paths enter the inventory only when they already exist.

## 1. Inventory and classify

List every agent-facing text file in scope with its byte size: `AGENTS.md`, `.cursor/rules/**`, `.cursor/skills/**`, `.agents/skills/**`, `~/.cursor/agents/**`, plus `CLAUDE.md`, `.claude/rules/**`, `.claude/skills/**`, and `.claude/agents/**` when those already exist, and architecture or spec docs that agents are pointed to. Classify each claim, not each file:

- **restates**: repeats code, types, scripts, or a rule an existing linter or compiler already enforces.
- **enforceable**: a mechanical rule (banned API, import shape, file location, naming, required call) a tool could check.
- **judgment**: needs reading intent or context; no tool could substitute.
- **operational**: a safety, security, cost or policy guardrail (protected data, paid APIs, irreversible actions).

## 2. Enforce, then delete

1. Delete every **restates** claim.
2. For each **enforceable** claim: add the check (type, lint rule whose error names the fix, test, hook), show it failing on a real violation, then delete the prose. Never leave the prose beside the check. Hand bigger jobs to the `mistakes-to-checks` skill.
3. Never delete an **operational** rule until a real check enforces it and passes. In Cursor the enforcer is a hook in `.cursor/hooks.json`. In Claude Code it is `.claude/settings.json`.
4. Shrink always-on files (CLAUDE.md, AGENTS.md) to the survivors. Move task-specific judgment into an on-demand skill or a path-scoped rule.

Stop here when nothing but short operational or judgment lines remain.

## 3. Optional: prove the survivors earn their place

Costs tokens: ask the user first and state the estimate (runs x tasks).

1. Pick one surviving rule or block and 3-5 small real tasks where it should matter, each with an objective pass/fail check.
2. Pre-register the keep rule before running, e.g. "keep only if the with-text arm passes at least 2 more tasks than the without-text arm".
3. Run each task in a fresh worktree twice: with the text and without it. Same model, same prompt, nothing else different.
4. Grade the diffs blind (strip branch names and notes). Read each transcript to confirm the agent actually opened the file under test.
5. Apply the pre-registered rule. Never argue for keeping text that missed the bar.

## Reply

Bytes before and after per file, each deleted or converted claim with its new enforcer, the survivors with their class, and eval results if run.

Adapted from pstack `no-prose` (Lauren Tan, MIT).
