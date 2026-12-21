---
name: interrogate
description: "Adversarial review: independent subagents try to break a diff, design or small change, and a finding survives only if a command run against the real code proves it. Reports, never fixes. Use for /interrogate, \"stress test this\", \"tear this apart\", \"what could this break\" (blast radius of a small change)."
---

# Interrogate

Opinions are cheap; a failing command is not. This review keeps only findings someone ran. For a standards-and-spec review, Read `code-review` and follow it. Run both when the change matters.

## Cursor

You run inside Cursor. There is no Agent tool, no Skill tool, and no `kit:` prefix. `isolation: worktree` does nothing. Shell is the terminal. On Windows that is PowerShell. Do not rewrite commands as bash.

A step that says "spawn" means the Task tool. Issue the calls in one message so they run in parallel. Each prompt stands alone. The subagent has not seen this conversation.

If the caller said you cannot ask the user, do not ask. A missing intent, commit, or patch is a stop: report what the brief must name.

## 1. Frame

- **Scope**: what the user names; otherwise the branch diff from its merge base with the default branch, plus uncommitted changes.
- **Commit**: the sha the adversaries check out and name in their status line: HEAD, or, when the scope has uncommitted changes, the sha `git stash create` prints (a commit of the working tree that touches neither the stash list nor the files; untracked files are not in it, so list them in the brief).
- **Intent**: one or two sentences restating what the change is meant to do, from the user's message, commits and PR description. Ask if it is unclear, unless the caller said you cannot ask. A review against the wrong intent is noise.
- **Mode**: `full` (default) or `small-change` when the diff is a few lines and the question is "what else could this break".

## 2. Fan out (full mode)

Spawn 2-3 adversaries in parallel with the Task tool. Set `subagent_type` to `best-of-n-runner` so each one gets its own git worktree. Do not pass `isolation`. Do not use an Agent tool.

Give each the scope, the intent, the commit (or the patch the brief names) and one angle: (a) inputs and edge cases, (b) state, concurrency, ordering and failure paths, (c) callers, contracts and compatibility. Paste this brief into every prompt:

> Break this change. Your worktree is not the user's checkout and may start on the default branch, not on the change: first run `git checkout --detach <commit>`, or apply the patch the prompt names, inside your worktree only. Do not commit. Do not push. Do not edit the main checkout. Prove each finding with a run against the real code: a failing test, a repro script, or command output that shows the wrong behaviour. Keep repros in your worktree. Report each finding with a title, the exact command, the output it printed, and the output the intent requires. Leave out anything you did not run, including style, naming and hypothetical future risks. Start your report with one status line: `PASS <commit>` when you found nothing after trying, `ISSUES <commit>` with every finding you can prove, or `BLOCKED` with what stopped you. No findings is a valid result only as `PASS` with the commit you checked.

## 3. Blast radius (small-change mode)

Do it yourself, no fan-out. Run commands in your worktree, not in the main checkout. When the session has no worktree, create one at the commit: `git worktree add --detach <tmp> <commit>`. Run the commands there. Then `git worktree remove <tmp>`. Do not use `--force`. If git refuses, report the leftover files. Never edit the main checkout.

1. List every caller, consumer and config path of what changed (Grep, references, generated code, serialized formats, public API).
2. For each, state the one fact that makes it safe ("all callers pass a non-empty list").
3. Prove each fact with a command (a test, a Grep with zero hits, a type check, a small script). A fact without a proving command is a finding.

## 4. Verify

An adversary that returned nothing, no status line, or a commit other than the one in scope is not a clean review: brief it again once; a second miss is a **gap** for its angle. Rerun each reported command yourself, in your worktree. When the session has no worktree, create one at the commit: `git worktree add --detach <tmp> <commit>`. Run the commands there. Then `git worktree remove <tmp>`. Do not use `--force`. If git refuses, report the leftover files. Never edit the main checkout. Keep a finding when the output shows the failure and the failure breaks the intent. Drop the rest. Merge findings that share a root cause.

## Reply

- **Intent**: the restatement.
- **Findings**: for each verified finding, the command, its output, how it breaks the intent, who found it. Or "no verified findings", only when every adversary returned `PASS` or `ISSUES` for the commit in scope.
- **Gaps**: each angle with no valid result after one retry. A gap is not a pass; say so.
- **Dropped**: per adversary, how many findings were dropped and why.

Adapted from pstack `interrogate` and `blast-radius`; the status lines and gap rule from pstack `swarm` (Lauren Tan, MIT).
