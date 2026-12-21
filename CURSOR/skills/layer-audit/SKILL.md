---
name: layer-audit
description: "Score a repository against the seven verification layers (codebase shape, static analysis, testing, formal methods, runtime, feedback loop, agent judgment) with evidence, then rank the gaps by how much agent guessing each one would replace. Read-only. Use on an unfamiliar repo that already has code (an empty or young repo starts with kickoff), when asked how agent-ready or trustworthy a codebase is, or before setting up guardrails."
---

# Layer audit

Every rule an agent must follow lives somewhere between "a tool fails the build" and "the agent remembers a sentence". The lower it sits, the more reliably it holds and the fewer tokens it costs. This audit finds where each of the repo's rules sits today and which ones to push down.

Read-only: report, do not fix. Fixes go to the `guardrails-bootstrap` skill, the `mistakes-to-checks` skill, or the `guardrail-engineer` subagent. In Cursor, follow the Cursor section of those skills.

An empty or young repo is not this skill. Read `kickoff` and run its `stage.py` first. Score here when the stage is `established`, or after the first milestone once there is code to score.

## 1. Find the repo's own commands first

Before judging anything, find what already exists: package scripts, Makefile/justfile/taskfile, `pyproject.toml` tool sections, CI workflows, pre-commit config, `.cursor/hooks.json`, `.cursor/rules/`, `.claude/settings*.json` hooks, CLAUDE.md/AGENTS.md. In Cursor, `.cursor/hooks.json` is the hook file that counts. Run the check, lint, type and test commands you find, once each, and record the exit code and runtime. A check that exists but is broken or not wired into CI is a finding, not a pass.

## 2. Score each layer

For each layer give a score 0-3 (0 absent, 1 present but not enforced, 2 enforced locally, 3 enforced locally and in CI), the evidence (file path or command plus its result) and the single biggest gap.

| Layer | Look for |
|---|---|
| 1 Codebase shape | strict types, clear module boundaries (one supported way per task, internals not importable), dead code and deprecated APIs an agent would copy, codemods for bulk changes |
| 2 Static analysis | type checker in strict mode, linter with project-specific rules, import-boundary rules, unused export / dead code detection; do errors name the fix? |
| 3 Testing | integration and end-to-end tests over unit tests, behaviour assertions (see the `test-audit` skill), property-based, snapshot, fuzz, mutation testing |
| 4 Formal methods | TLA+/Lean/Z3/CrossHair or model-based checks for the few places where a bug costs the most (concurrency, retries, state machines, parsers, money) |
| 5 Runtime | assertions and invariants at boundaries, structured logs/traces, feature flags, canary or staged rollout, deterministic simulation |
| 6 Feedback loop | one command runs every check; same command locally and in CI; reproducible build (lockfile, pinned toolchain); sandboxed runs; time from edit to verdict |
| 7 Agent judgment | CLAUDE.md/AGENTS.md, rules, skills, review prompts. Count rules that a lower layer could enforce; are any prose rules measured by an eval? |

Also note: is an issue tracker configured for planning skills? `setup-matt-pocock-skills` is not installed; record that and do not invent it. Are hooks used for rules that must never break (protected paths, secrets, destructive git)? In Cursor those hooks live in `.cursor/hooks.json`.

## 3. Rank the moves

List the top moves, at most seven. Each move takes one rule or failure mode from a higher layer to a lower one. Rank by (how often agents get it wrong, from git history and the docs) x (cost when wrong) / (effort). For each move: the rule, where it lives now, where it should live, the concrete tool, and the command that will prove it fails on a real past mistake.

## Reply

1. Commands found and their results (table).
2. Layer scorecard (table: layer, score, evidence, biggest gap).
3. Ranked moves.
4. What you could not observe and had to assume.
