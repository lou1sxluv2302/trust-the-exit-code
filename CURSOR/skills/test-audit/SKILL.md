---
name: test-audit
description: "Audit an existing test suite: find tests that still pass when behaviour breaks or fail when only internals change, measure it with mutation testing, and say where property-based, snapshot or fuzz tests would catch more. Use when asked whether tests can be trusted, after an escaped bug, or before relying on a suite as an agent's safety net. For writing new tests test-first, Read the `tdd` skill."
---

# Test audit

A test suite is an agent's safety net only if it fails when behaviour breaks. Coverage does not tell you that; these checks do.

Scope: the tests the user names, else the suite for the area being changed, else the whole suite (sample if large and say so).

## Cursor

You run inside Cursor. There is no Skill tool and no `kit:` prefix. Shell is the terminal. On Windows that is PowerShell. Do not rewrite commands as bash.

To follow another skill, Read its `SKILL.md`. Use the first file that exists:

1. The user Agent Store, `skills/<name>/SKILL.md` (the personal store path is in the session context).
2. `~/.cursor/skills/<name>/SKILL.md`.
3. The project's `.agents/skills/<name>/SKILL.md`, then `.cursor/skills/<name>/SKILL.md`.

New tests, test-first, are the `tdd` skill. A race, retry, state machine, parser, or money path tests cannot reach is the `formal-check` skill.

## 1. Two imagined edits per test

A test is a claim about what users of the code can observe through its interface: return values, errors, state they can read back, effects on outside systems. For each test imagine:

- **Break the behaviour** (wrong value, skipped or doubled effect). Does the test still pass? Then it proves nothing. Usual causes: loose assertion, expected value computed by the code under test, assertion on data the test built itself, mocks that return what the assertion expects.
- **Change the internals** and keep every observable result. Does the test fail? Then it is pinned to the implementation (mocks internal collaborators, asserts call order, reads private state).

Keep tests that catch the first and survive the second. Rewrite or delete the rest. Assert the error type callers branch on, not the message. Pair "this never happens" with a case where it does.

## 2. Measure it

Turn step 1 from opinion into a number with mutation testing on the area in scope: mutmut or cosmic-ray (Python), Stryker (JS/TS), cargo-mutants (Rust), PIT (Java), go-mutesting (Go). Report the mutation score and the surviving mutants grouped by function: each survivor is a behaviour no test checks. Run it on the changed area, not the whole repo, unless the user asks.

## 3. Where other test kinds pay off

- **Integration and end-to-end** over unit tests for anything crossing a boundary (DB, network, file system, UI): fewer mocks, real failures.
- **Property-based** (Hypothesis, fast-check, proptest) for parsers, serializers, round trips, invariants ("sorted output is a permutation of input"), and any function with a big input space.
- **Snapshot / golden files** for large structured outputs (reports, rendered UI, generated code), with a reviewed update command.
- **Fuzzing** for parsers and anything taking untrusted input.
- **Formal checks** when tests cannot reach the failing interleaving or input: Read `formal-check` and follow it.

## Reply

Table: test (or group), verdict (keep / rewrite / delete), the imagined edit that exposes it, the fix. Then the mutation score with the top surviving mutants, and the 1-3 highest-value tests to add.

Adapted from pstack `principle-test-behavior-not-implementation` (Lauren Tan, MIT).
