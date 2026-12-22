---
name: formal-check
description: "Formally check the one place in a repo where a bug costs the most and tests reach the least (races, retries, state machines, parsers, money, unsafe code) with the tool that fits (TLA+, Z3, CrossHair, Hypothesis stateful, Lean), and leave a project skill that rechecks it on every change. Use for /formal-check, \"prove this invariant\", \"model-check this race\". In Cursor the recheck skill lives under .agents/skills/ or .cursor/skills/, never .claude/skills/."
---

# Formal check

A test checks the cases someone wrote. A formal check covers every case in a stated scope: every interleaving in a model, every input up to a bound, or every input. Use it where that difference matters, and keep the result usable by people who do not read the verification language.

## Cursor

You run inside Cursor. There is no Skill tool and no `kit:` prefix. Shell is the terminal. On Windows that is PowerShell. Do not rewrite commands as bash.

To follow another skill, Read its `SKILL.md`. Use the first file that exists:

1. The user Agent Store, `skills/<name>/SKILL.md` (the personal store path is in the session context).
2. `~/.cursor/skills/<name>/SKILL.md`.
3. The project's `.agents/skills/<name>/SKILL.md`, then `.cursor/skills/<name>/SKILL.md`.

A deterministic simulation of concurrent code is the `runtime-guards` skill. Read it. Do not call `kit:runtime-guards`.

## 1. Choose the target from the code

Start where the user points; otherwise find the strongest target: a promise the code makes, where a break harms users and tests rarely reach the breaking case. Not the easiest one to verify. State the property in one plain sentence ("a job is never run twice", "balance never goes negative", "parse(print(x)) == x").

## 2. Let the question choose the tool

| Question | Tool |
|---|---|
| Can events happen in a bad order? (concurrency, retries, distributed state) | TLA+ model of the design (default in any language), or a deterministic simulation (Read `runtime-guards`, section 4) |
| Does this function hold for every input up to a bound? | Z3 / SMT, CrossHair (Python), Kani (Rust), CBMC (C) |
| No verifier for this language? | property-based or stateful testing of the real code (Hypothesis, fast-check, proptest) |
| Must hold at every size, a bound is not enough | proof assistant (Lean 4, Coq), only if the team can maintain it |

Prefer a tool the repo's developers can install and run; say why you chose it.

## 3. What makes it trustworthy

- **True to the code**: every action, state or assumption points to code a reviewer can open (file:line). What the model treats as one atomic step is atomic in the code. Names come from the repo.
- **Able to fail**: before trusting a pass, break the code or model on purpose (remove a lock, drop a check) and show the checker finding the bug with a concrete trace. A check that cannot fail proves nothing.
- **Scope stated**: the bounds (actors, queue length, input size) and what is assumed (fair scheduler, reliable disk). Say what is outside the scope.

## 4. Leave a recheck skill

Name it `check-<property>`. Write it under the first directory that already exists:

1. `.agents/skills/check-<property>/`
2. `.cursor/skills/check-<property>/`

If neither parent exists, create `.cursor/skills/check-<property>/`.

Do not create `.claude/` and do not write under it.

`SKILL.md` states: what property, which code it covers (paths), how to install the tool, the one command to run it, how long it takes, how to read a counterexample, and the rule "if the covered code changed, update the model before trusting a pass; a failure is either drift in the model or a bug in the code, decide which". Add the command to CI if it runs in minutes.

## Reply

The property in plain words, the tool and why, the scope and assumptions, the deliberate-bug run (trace), the real result (pass, or counterexample as a numbered sequence of steps with file references), and the path of the recheck skill.

Adapted from pstack `create-formal-verification-skill` (Lauren Tan, MIT).
