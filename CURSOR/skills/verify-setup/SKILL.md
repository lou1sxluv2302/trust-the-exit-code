---
name: verify-setup
description: "Generate a project-local skill that lets any agent launch the real app, drive a feature the way a user does and capture evidence, for any language or surface (web, CLI, API, desktop, data pipeline). Runs it end to end once before handing over; also repairs a drifted one. Use for /verify-setup, or when a repo has no scripted way to prove behaviour. In Cursor the skill lives under .agents/skills/ or .cursor/skills/, never .claude/skills/."
---

# Verify setup

"It works" must mean an agent ran the real thing and captured evidence. This skill writes that procedure once, as a project skill, for agents that will read it cold mid-task.

## Cursor

You run inside Cursor. There is no Skill tool and no `kit:` prefix. Shell is the terminal. On Windows that is PowerShell. Do not rewrite commands as bash.

## Where the project skill goes

Name it `verify-<app>`. Write it under the first directory that already exists:

1. `.agents/skills/verify-<app>/`
2. `.cursor/skills/verify-<app>/`

If neither parent exists, create `.cursor/skills/verify-<app>/`.

Do not create `.claude/` and do not write under it. If `.claude/skills/verify-<app>/` already exists, read it as a source, then write the Cursor copy at the path above. Do not keep editing the `.claude` copy.

If that Cursor skill already exists, run it, then fix only what you proved wrong (one change set), and stop.

## 1. Interview the repo, not the user

Answer from the code; ask only what you cannot observe.

- **Surface**: what does a user touch? Web UI, CLI/TUI, API, desktop, mobile, library, batch job. Pick the primary one; note the rest.
- **Run**: the repo's own documented start command, ports, env vars, seed data, auth.
- **Drive**: existing harnesses first (Playwright/Cypress specs, expect scripts, HTTP fixtures, a debug port), then a generic recipe: browser automation for web, a PTY/tmux session for CLI/TUI, plain HTTP for services, a small input fixture for pipelines.
- **Observe**: screenshots, terminal transcripts, response bodies, logs, exit codes, files written, DB rows.
- **Isolate**: can two instances run side by side (ports, data dirs, profiles)? If not, the skill must refuse to drive a shared instance.

If the checkout does not build or start, fix that first or report it precisely.

## 2. Write the skill

`<chosen-dir>/verify-<app>/SKILL.md` with frontmatter (`name: verify-<app>`, a description naming the app, the surface and when to use it) and these sections, every command real, no placeholders:

- **Launch**: the exact command, how to tell it is ready (usable, not just "a process answers"), from an empty data dir including migrations and seed data. Teardown included.
- **Doctor**: one read-only check that the instance is worth driving: process up, right build, port owned by us, auth valid.
- **Drive**: the recipe with real selectors, routes, commands or fixtures from this repo. Prefer stable handles (ARIA labels, data attributes, route paths, prompt strings) over coordinates.
- **Evidence**: what to capture and where it goes. Proof standards: drive the real user path, not internal setters or test-only endpoints; capture the action and the resulting state; check side effects (files, rows, messages) as well as what is visible; mock only at a boundary production already isolates. Check what a dry-run mode really skips by observing it.
- **Cleanup**: stop only what this run started (never kill by process name); remove scratch state, keep the evidence.
- **Helpers**: any shipped script is executable and its invocation is shown.

## 3. Seed a feature map

`<chosen-dir>/verify-<app>/features/README.md` plus one file per user-facing feature (start with the top 3-5 from routes, commands, menus or docs). Each file has four sections: `Sub-features`, `How to get to it (user POV)`, `Driving it`, `Gotchas`. If seed data lacks a precondition, the journey reports a failure and the reason goes under `Gotchas`; never weaken the journey to make it pass.

## 4. Prove it before handing over

Run the generated skill end to end once: launch, doctor, drive one mapped feature, capture evidence, clean up, then confirm the evidence still exists. Fix and rerun (running cleanup after every failed attempt). A skill that was never executed is a draft. If you proved it in a stand-in (local instead of remote), list the steps the stand-in skipped as unverified.

## Reply

Path of the generated skill, the surface and harness chosen, the feature driven with its evidence path, and anything unverified.

Adapted from pstack `create-verification-skill` and `maintain-verification-skill` (Lauren Tan, MIT).
