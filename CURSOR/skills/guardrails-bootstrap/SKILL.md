---
name: guardrails-bootstrap
description: "Set up the deterministic floor of a repo: one check command (lint, strict types, import boundaries, dead code, tests) run identically by a pre-commit hook, CI, and Cursor hooks (.cursor/hooks.json) that block protected paths and lint every edit. Python and TypeScript templates included; a local mode keeps every file out of git when the team will not commit them. Use for /guardrails-bootstrap, when a repo has no lint/type/test gate, or when layer-audit reports layers 2 or 6 below 2."
---

# Guardrails bootstrap

Goal: a fresh agent cannot land a change that breaks the repo's mechanical rules, and finds out within seconds, not at review. Templates live in [templates/](templates/).

## Cursor

When this skill runs in Cursor, read [templates/cursor/README.md](templates/cursor/README.md) before installing hooks or an agent instruction file. That file replaces `.claude/settings.json`, `.claude/hooks/`, and a new `CLAUDE.md`.

- Do steps 1, 2, 4, and 5 as written.
- In step 3, install Cursor hooks from that README. Skip the Claude Code hook bullet.
- Copy [templates/cursor/guardrails.json](templates/cursor/guardrails.json) to `.cursor/guardrails.json`.
- Record the rule table in `AGENTS.md`, starting from [templates/cursor/AGENTS.md.tmpl](templates/cursor/AGENTS.md.tmpl) when the repo has none.
- Skip `permissions.deny`, `"agent": "kit:coordinator"`, and any write under `.claude/`.

Work in this order; each step ends with a command that passes.

## 1. Read what exists

Find the existing commands (package scripts, Makefile, `pyproject.toml`, CI, pre-commit, `.cursor/hooks.json`, `.claude/settings*.json`). Extend them; never add a second linter or a second check entry point. Run them and note what fails today.

## 2. One check command

Create or extend a single entry point that runs every fast deterministic check and exits non-zero on any failure:

- Python: [templates/python/check.py](templates/python/check.py) as `tools/check.py` with tool config from [templates/python/pyproject-tools.toml](templates/python/pyproject-tools.toml): ruff (+ banned-api messages that name the fix), pyright strict, import-linter contracts for module boundaries, vulture for dead code, pytest.
- TypeScript: an `npm run check` script chaining `tsc --noEmit` (with [templates/ts/tsconfig.strict.json](templates/ts/tsconfig.strict.json)), eslint ([templates/ts/eslint.config.mjs](templates/ts/eslint.config.mjs), `no-restricted-imports` messages that name the fix), knip for unused exports ([templates/ts/knip.json](templates/ts/knip.json)), vitest. Package boundaries use that same `no-restricted-imports` rule. There is no separate deep-modules installer in this environment.

- Config or DSL repos (dashboards, LookML, YAML pipelines, Terraform): the platform's own validator if it has a CLI, plus a stdlib Python `tools/check.py` that parses the files and checks the project's rules: every referenced field exists, names are unique, conditionals balance, and each row of the impact checklist (step 5) that a parser can decide.

If the repo fails a strict setting today, do not weaken the setting silently: enable it with a baseline or per-file ignores listed in one place, and say how many remain (a ratchet: new code must pass).

## 3. Same command in three places

1. **Pre-commit**: Python [templates/python/pre-commit-config.yaml](templates/python/pre-commit-config.yaml); JS/TS: read the `setup-pre-commit` skill (Husky + lint-staged).
2. **CI**: [templates/ci/check.yml](templates/ci/check.yml) runs exactly the local command.
3. **Claude Code only (skip in Cursor):** copy [templates/hooks/guard.py](templates/hooks/guard.py) to `.claude/hooks/guard.py`, merge [templates/settings.json](templates/settings.json) into `.claude/settings.json`, and write `.claude/guardrails.json` from [templates/guardrails.json](templates/guardrails.json). In Cursor, use [templates/cursor/README.md](templates/cursor/README.md) instead. `protected` globs block edit tools (data, secrets, generated files, pre-registered plans), `lint` runs the per-file linter after each edit and sends failures back to the agent, and the optional `review_gate` keeps the session working while the branch has commits nobody reviewed. The template leaves it off: add `"review_gate": {"base": "<default branch>"}` only when the owner asks. A shell command can still write a protected path; keep that data outside the repo. For destructive git commands, read `git-guardrails-claude-code` and install the Cursor `beforeShellExecution` hook.

Hooks are Python so they run on Windows too. Ask before writing `.cursor/hooks.json` or `.claude/settings.json` if that file already has hooks.

### Local mode

When the team will not have these files in the repo, install the same pieces without committing any of them. In Cursor that is `AGENTS.md`, `tools/check.py`, `.cursor/hooks/`, `.cursor/guardrails.json`, and `.cursor/hooks.json`, each path listed in `.git/info/exclude`. Use `.git/hooks/pre-commit` running the check command instead of a committed pre-commit config, and skip CI. Prove it: `git status --porcelain` lists none of them. The Claude Code local path (`.claude/settings.local.json` and `.claude/hooks/guard.py`) is only for Claude Code.

## 4. Optional heavier gates

Add when the code base earns them, as separate slower commands (nightly or pre-release), not in the fast path:
- mutation testing: mutmut (Python), Stryker ([templates/ts/stryker.config.json](templates/ts/stryker.config.json)); read the `test-audit` skill for the score;
- property-based tests: Hypothesis, fast-check;
- formal checks: read the `formal-check` skill.

## 5. Prove it

For each new gate, make one deliberate violation (banned import, type error, edit to a protected path), show the gate failing with a message that names the fix, then revert. In Cursor, record each rule in the `AGENTS.md` table ([templates/cursor/AGENTS.md.tmpl](templates/cursor/AGENTS.md.tmpl)). In Claude Code, use [templates/CLAUDE.md.tmpl](templates/CLAUDE.md.tmpl). If the review gate is on, prove it too: a commit on a branch, then a session that tries to finish is sent back to review.

Fill the template's impact checklist: what a change in this repo can affect beyond the files it touches (callers, other screens or reports on the same data, links in and out, shared filters or state), each with the command that checks it. Reviewers get it in their brief; rows a parser can decide go into the check command.

## Reply

The check command, what each gate enforces, the proof (command + failing output) per gate, the ratchet baselines left, and anything you did not install and why.
