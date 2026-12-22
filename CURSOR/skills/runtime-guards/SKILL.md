---
name: runtime-guards
description: "Add the runtime layer of verification: assertions and invariants at boundaries, structured logs and traces an agent can read, feature flags and staged rollout for risky changes, and deterministic simulation for concurrent code. Use when a bug only shows in production or under load, when a change is risky to ship at once, or when layer-audit scores layer 5 low."
---

# Runtime guards

Static checks and tests cover what someone thought of. Runtime guards catch the rest where it happens, and give the next agent evidence instead of guesses.

Apply only where the code earns it: boundaries, money, data integrity, concurrency, anything that is expensive to get wrong.

## Cursor

You run inside Cursor. There is no Skill tool and no `kit:` prefix. Shell is the terminal. On Windows that is PowerShell. Do not rewrite commands as bash.

To follow another skill, Read its `SKILL.md`. Use the first file that exists:

1. The user Agent Store, `skills/<name>/SKILL.md` (the personal store path is in the session context).
2. `~/.cursor/skills/<name>/SKILL.md`.
3. The project's `.agents/skills/<name>/SKILL.md`, then `.cursor/skills/<name>/SKILL.md`.

The project's verify skill is the one `verify-setup` writes. It lives under `.agents/skills/` if that directory exists, else `.cursor/skills/`. Do not look under `.claude/skills/` and do not create it.

When a model is cheaper than driving the code, Read `formal-check`.

## 1. Fail loudly at boundaries

- Parse, do not validate: turn external input (HTTP, CLI, files, env, queues, LLM output) into typed values at the edge with a schema library (pydantic, zod, serde). Inside, trust the types.
- Assert invariants that types cannot express (balance never negative, list sorted, exactly one owner) at the point the state changes, with a message that names the invariant and the values.
- Never swallow an error to make a symptom go away; a guard is a fix only when the state it handles is legitimate.

## 2. Make behaviour observable

- Structured logs (key=value or JSON) with a stable event name, ids and the decision taken, so an agent can grep one event across runs.
- One trace or correlation id per request or job.
- Counters for the outcomes that matter (processed, skipped, failed, retried); a run summary at the end of every job.
- Document where logs land and the one command to read them in the project's verify skill (`verify-setup`). That skill lives under `.agents/skills/` if that directory exists, else `.cursor/skills/`. Not `.claude/skills/`.

## 3. Ship risky changes in stages

- Feature flag around new behaviour, default off, with the flag name in the PR.
- Roll out by percentage or cohort; compare the counters between flag on and off.
- Kill switch that does not need a deploy. Delete the flag and the old path once it is fully on (do not keep both).

## 4. Deterministic simulation for concurrency

For code with retries, queues, timeouts or several actors: inject the clock, randomness, network and scheduler, then drive many seeded runs that interleave events and check invariants after each step. A failing seed is a reproducible bug. When a model is cheaper than the code, Read the `formal-check` skill.

## 5. Prove it

For each guard, trigger the bad state once (bad input, violated invariant, flag off) and show the error, log line or counter it produces.

## Reply

Each guard: where it sits, what it catches, the trigger you ran and the evidence it produced.
