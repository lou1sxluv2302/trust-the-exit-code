---
name: interrogate
description: "Adversarial review: independent subagents try to break a diff, design or small change, and a finding survives only if a command run against the real code proves it. Reports, never fixes. Use for /interrogate, \"stress test this\", \"tear this apart\", \"what could this break\" (blast radius of a small change)."
disable-model-invocation: true
---

# Interrogate

Opinions are cheap; a failing command is not. This review keeps only findings someone ran. For a standards-and-spec review use `kit:code-review`; run both when the change matters.

## 1. Frame

- **Scope**: what the user names; otherwise the branch diff from its merge base with the default branch, plus uncommitted changes.
- **Intent**: one or two sentences restating what the change is meant to do, from the user's message, commits and PR description. Ask if it is unclear; a review against the wrong intent is noise.
- **Mode**: `full` (default) or `small-change` when the diff is a few lines and the question is "what else could this break".

## 2. Fan out (full mode)

Spawn 2-3 adversaries in parallel with the Agent tool, each with `isolation: "worktree"` (copy uncommitted changes into the worktree) and a different angle: (a) inputs and edge cases, (b) state, concurrency, ordering and failure paths, (c) callers, contracts and compatibility. Give each the scope, the intent and this brief:

> Break this change. Prove each finding with a run against the real code: a failing test, a repro script, or command output that shows the wrong behaviour. Keep repros in your worktree. Report each finding with a title, the exact command, the output it printed, and the output the intent requires. Leave out anything you did not run, including style, naming and hypothetical future risks. No findings is a valid result.

## 3. Blast radius (small-change mode)

Do it yourself, no fan-out:
1. List every caller, consumer and config path of what changed (grep, references, generated code, serialized formats, public API).
2. For each, state the one fact that makes it safe ("all callers pass a non-empty list").
3. Prove each fact with a command (a test, a grep with zero hits, a type check, a small script). A fact without a proving command is a finding.

## 4. Verify

Rerun each reported command yourself. Keep a finding when the output shows the failure and the failure breaks the intent. Drop the rest. Merge findings that share a root cause.

## Reply

- **Intent**: the restatement.
- **Findings**: for each verified finding, the command, its output, how it breaks the intent, who found it. Or "no verified findings".
- **Dropped**: per adversary, how many findings were dropped and why.

Adapted from pstack `interrogate` and `blast-radius` (Lauren Tan, MIT).
