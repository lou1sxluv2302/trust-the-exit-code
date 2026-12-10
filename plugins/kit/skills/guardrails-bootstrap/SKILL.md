---
name: guardrails-bootstrap
description: "Set up the deterministic floor of a repo: one check command (lint, strict types, import boundaries, dead code, tests) run identically by a pre-commit hook, CI and Claude Code hooks that block protected paths and lint every edit. Python and TypeScript templates included. Use for /guardrails-bootstrap, when a repo has no lint/type/test gate, or when layer-audit reports layers 2 or 6 below 2."
---

# Guardrails bootstrap

Goal: a fresh agent cannot land a change that breaks the repo's mechanical rules, and finds out within seconds, not at review. Templates live in [templates/](templates/).

Work in this order; each step ends with a command that passes.

## 1. Read what exists

Find the existing commands (package scripts, Makefile, `pyproject.toml`, CI, pre-commit, `.claude/settings*.json`). Extend them; never add a second linter or a second check entry point. Run them and note what fails today.

## 2. One check command

Create or extend a single entry point that runs every fast deterministic check and exits non-zero on any failure:

- Python: [templates/python/check.py](templates/python/check.py) as `tools/check.py` with tool config from [templates/python/pyproject-tools.toml](templates/python/pyproject-tools.toml): ruff (+ banned-api messages that name the fix), pyright strict, import-linter contracts for module boundaries, vulture for dead code, pytest.
- TypeScript: an `npm run check` script chaining `tsc --noEmit` (with [templates/ts/tsconfig.strict.json](templates/ts/tsconfig.strict.json)), eslint ([templates/ts/eslint.config.mjs](templates/ts/eslint.config.mjs), `no-restricted-imports` messages that name the fix), knip for unused exports ([templates/ts/knip.json](templates/ts/knip.json)), vitest. For package boundaries ask the user to run `/kit:setup-ts-deep-modules` (user-invoked).

If the repo fails a strict setting today, do not weaken the setting silently: enable it with a baseline or per-file ignores listed in one place, and say how many remain (a ratchet: new code must pass).

## 3. Same command in three places

1. **Pre-commit**: Python [templates/python/pre-commit-config.yaml](templates/python/pre-commit-config.yaml); JS/TS use `kit:setup-pre-commit` (Husky + lint-staged).
2. **CI**: [templates/ci/check.yml](templates/ci/check.yml) runs exactly the local command.
3. **Claude Code hooks**: copy [templates/hooks/guard.py](templates/hooks/guard.py) to `.claude/hooks/guard.py`, merge [templates/settings.json](templates/settings.json) into `.claude/settings.json`, and write `.claude/guardrails.json` from [templates/guardrails.json](templates/guardrails.json): `protected` globs are blocked before an edit (data, secrets, generated files, pre-registered plans), `lint` runs the per-file linter after each edit and sends failures back to the agent. `protected` covers Claude's file-editing tools only; a shell command can still write there, so also add `permissions.deny` rules for the riskiest paths or keep that data outside the repo. For destructive git commands use `kit:git-guardrails-claude-code`.

Hooks are Python so they run on Windows too. Ask before writing `.claude/settings.json` if it already has hooks.

## 4. Optional heavier gates

Add when the code base earns them, as separate slower commands (nightly or pre-release), not in the fast path:
- mutation testing: mutmut (Python), Stryker ([templates/ts/stryker.config.json](templates/ts/stryker.config.json)); see `kit:test-audit` for reading the score;
- property-based tests: Hypothesis, fast-check;
- formal checks: `kit:formal-check`.

## 5. Prove it

For each new gate, make one deliberate violation (banned import, type error, edit to a protected path), show the gate failing with a message that names the fix, then revert. Record each rule in the CLAUDE.md rule table ([templates/CLAUDE.md.tmpl](templates/CLAUDE.md.tmpl)).

## Reply

The check command, what each gate enforces, the proof (command + failing output) per gate, the ratchet baselines left, and anything you did not install and why.
