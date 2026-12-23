---
name: interrogate
description: "Adversarial review: independent subagents try to break a diff, design or small change, and a finding survives only if a command run against the real code proves it. Reports, never fixes. Use for /interrogate, \"stress test this\", \"tear this apart\", \"what could this break\" (blast radius of a small change)."
---

# Interrogate

Opinions are cheap; a failing command is not. This review keeps only findings someone ran. For a standards-and-spec review use `kit:code-review`; run both when the change matters.

## 1. Frame

- **Scope**: what the user names; otherwise the branch diff from its merge base with the default branch, plus uncommitted changes.
- **Commit**: the sha the adversaries check out and name in their status line: HEAD, or, when the scope has uncommitted changes, the sha `git stash create` prints (a commit of the working tree that touches neither the stash list nor the files; untracked files are not in it, so list them in the brief).
- **Intent**: one or two sentences restating what the change is meant to do, from the user's message, commits and PR description. Ask if it is unclear; a review against the wrong intent is noise.
- **Mode**: `full` (default) or `small-change` when the diff is a few lines and the question is "what else could this break".

## 2. Fan out (full mode)

Spawn 2-3 adversaries in parallel with the Agent tool, each with `isolation: "worktree"` and a different angle: (a) inputs and edge cases, (b) state, concurrency, ordering and failure paths, (c) callers, contracts and compatibility. Give each the scope, the intent, the commit, the folders that are not theirs (`git rev-parse --show-toplevel` where you work now and where your session started, not `pwd`, and every folder your own brief names as someone else's), and this brief:

> First prove this folder is yours: run `git rev-parse --path-format=absolute --git-dir --git-common-dir --show-toplevel` and `git status --porcelain`. It is yours only if that prints exactly three absolute paths, the first two differ, the third is none of the folders named as not yours, and the status is empty; it then starts on the default branch, so run `git checkout --detach <commit>`. Otherwise change nothing here: `git worktree add --detach <new temp folder outside the repo> <commit>`, work there, and at the end delete the files you added, restore the tracked files you changed, leave the folder and run `git worktree remove <folder>`, never with `--force`; if git refuses, name the folder in your report. Break this change. Prove each finding with a run against the real code: a failing test, a repro script, or command output that shows the wrong behaviour. Keep repros in your worktree. Report each finding with a title, the exact command, the output it printed, and the output the intent requires. Leave out anything you did not run, including style, naming and hypothetical future risks. Start your report with one status line: `PASS <commit>` when you found nothing after trying, `ISSUES <commit>` with every finding you can prove, or `BLOCKED` with what stopped you. No findings is a valid result only as `PASS` with the commit you checked.

## 3. Blast radius (small-change mode)

Do it yourself, no fan-out:
1. List every caller, consumer and config path of what changed (grep, references, generated code, serialized formats, public API).
2. For each, state the one fact that makes it safe ("all callers pass a non-empty list").
3. Prove each fact with a command (a test, a grep with zero hits, a type check, a small script). A fact without a proving command is a finding.

## 4. Verify

An adversary that returned nothing, no status line, or a commit other than the one in scope is not a clean review: brief it again once; a second miss is a **gap** for its angle. Rerun each reported command yourself. Keep a finding when the output shows the failure and the failure breaks the intent. Drop the rest. Merge findings that share a root cause.

A finding the brief lists as settled (accepted by the owner, or contested with evidence in an earlier round) is not raised again at the same scope and issue; a finding listed as fixed that still reproduces is reported as a failed fix (`kit:orchestrate`, review loop).

## Reply

- **Intent**: the restatement.
- **Findings**: for each verified finding, the command, its output, how it breaks the intent, who found it. Or "no verified findings", only when every adversary returned `PASS` or `ISSUES` for the commit in scope.
- **Gaps**: each angle with no valid result after one retry. A gap is not a pass; say so.
- **Left behind**: every temporary folder git refused to remove. Leave the line out when there is none.
- **Dropped**: per adversary, how many findings were dropped and why.

Adapted from pstack `interrogate` and `blast-radius`; the status lines and gap rule from pstack `swarm` (Lauren Tan, MIT).
