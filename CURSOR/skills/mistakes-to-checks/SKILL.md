---
name: mistakes-to-checks
description: "Find the mistakes agents keep repeating and make each one impossible: architecture first, then types, then a lint or CI check whose error names the fix, then a test, docs last. Proves every new check fails on a real past mistake and keeps a rule-to-enforcer table. Use after a correction you have given before, at the end of a session (retro), or for /mistakes-to-checks session|history."
---

# Mistakes to checks

Assume every contributor is an agent that sees only the files it opened, copies the nearest example and takes the shortest path that compiles. Change the repo so the change that looks right from one file is right for the whole repo.

## Cursor

You run inside Cursor. There is no Skill tool and no `kit:` prefix. Shell is the terminal. On Windows that is PowerShell.

To follow another skill, Read its `SKILL.md`. Use the first file that exists:

1. The user Agent Store, `skills/<name>/SKILL.md` (the personal store path is in the session context).
2. `~/.cursor/skills/<name>/SKILL.md`.
3. The project's `.agents/skills/<name>/SKILL.md`, then `.cursor/skills/<name>/SKILL.md`.

The rule table goes in `AGENTS.md`. Use `CLAUDE.md` only if it already exists. Never create `CLAUDE.md` or anything under `.claude/`. Rules may also go in `.cursor/rules/`, only when the repo already uses them.

For "session logs on this machine", use the agent transcripts named in the session context.

Source: `session` (default when the argument is missing and the conversation has corrections) or `history`.

## 1. Collect mistakes

- **session** (a retrospective): read this session, or the one the user names (session logs on this machine). Note every correction, retry, wrong file opened, and check that failed late. Sort each into: **navigation** (the agent could not find the right file: hidden coupling, missing pointer), **automated checks** (a tool could have caught it), **coding standards** (a reviewer should have caught it), **instruction bloat** (CLAUDE.md/AGENTS.md text that belongs in a check).
- **history**: read recent commits, reverts, review comments, agent instruction files and comments that explain workarounds.

Group mistakes into classes. A class counts once it has happened twice, or once if it cost a revert or data loss.

## 2. Fix each class at the highest level that works

1. **Architecture.** One owner per piece of state, one supported way per task. Hide internals so the wrong import fails. Replace hand-synced lists with one source of truth. Delete the old way and the dead code an agent would copy.
2. **Types.** Make the bad state unrepresentable; parse external data at the boundary.
3. **Lint or CI check.** If bad code still compiles, add a rule whose error message names the file, type or function to use instead. Prefer a rule the ecosystem's linter already ships (ruff `T201` bans `print`, `banned-api` bans imports; eslint `no-console`, `no-restricted-imports`) over a custom script; write a custom rule only when none fits. If the pattern is already common, fail only on new occurrences (ratchet).
4. **Test.** Assert the behaviour; fix or delete a test that passes when the behaviour breaks (see the `test-audit` skill).
5. **Docs or agent rules, last,** only for real judgment calls. Nothing fails when an agent skips them.

Read the repo's own check command and CI first: a check that exists but is unwired or broken is the finding, not a reason to build a second one. A repo with no guardrail at all (no pre-commit, no CI running lint/type/test) is itself a finding. Read the `guardrails-bootstrap` skill and, in Cursor, follow its Cursor section.

## 3. Prove and land

- One commit per class. Show the new check failing on the real past mistake (check out the old commit or replay the bad edit), then passing on the fix.
- Run the same command locally and in CI.
- Exceptions go on the offending line with a reason, an expiry date and who approved it.

## 4. Keep the rule table

Keep one table in the agent instruction file (CLAUDE.md or AGENTS.md):

| Rule | Enforced by | Proven on |
|---|---|---|
| no direct DB access outside `db/` | import-linter contract `db-boundary` | commit abc123 |

When the user corrects you: fix the mistake and add the row. If the rule was already in the table but only as prose, it is a repeat: move it to a higher level in the same change. Drop a row once its mistake can no longer happen.

## Reply

Each class: evidence (commits, transcript lines), the level chosen, why no higher level worked, and the command that shows the check failing then passing. Then the updated rule table.

Adapted from pstack `correct` (Lauren Tan, MIT), with the categories of Matt Pocock's `retro`.
