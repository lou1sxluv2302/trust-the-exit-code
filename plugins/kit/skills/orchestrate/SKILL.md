---
name: orchestrate
description: "Rules for the session that delegates work to subagents and reports to the owner: a spec table before any code, every plan step tracked to Done/Skipped/Changed, complete review briefs, settling disagreements between agents with a command, recording reviews, and a report that separates what was verified from what the owner must check. Use whenever a session plans work and hands parts of it to kit agents (critic, builder, adversarial-reviewer, ui-reviewer), with or without the coordinator."
---

# Orchestrate

The session that delegates owns the result. A subagent knows only its brief and sees only its scope; what it returns is a claim to check, not a conclusion. These rules close the gaps a retro found when they were missing: reviewers briefed on a fixed file list missed cross-dashboard effects, a critic's uncited claim reached a commit message, two reviewers contradicted each other in the report, a planned review step was skipped silently, and a fix was proposed for a defect nobody had reproduced.

## 1. Spec table before any code

From the ticket, issue or owner's message, write one row per requirement: requirement (quoted or linked), planned change, how it will be verified (a command, a test, or a manual step the owner runs). Anything the source says is out of scope gets its own row marked out of scope.

Then one row per assumption the plan rests on, with how it is settled: a command or file read (run it before the plan reaches the owner and record the result), or the owner's answer. A requirement with two plausible readings that lead to different changes gets both readings and your recommendation; the owner picks, not an agent. Ask about intent only: never ask the owner a fact a command can settle. When a subagent returns readings instead of a change, ask the owner the same way before briefing it again.

The table goes into every brief (section 3) and comes back in the final report (section 7). When the source is a screenshot or table, copy it into the brief as text; never describe it from memory.

## 2. Track every plan step

When the owner approves a plan, create one task per step (TaskCreate) and update it as work moves (TaskUpdate). Without task tools, keep the same list in the status file CLAUDE.md names. A step ends as **Done**, **Skipped (why)** or **Changed (why)**; a reviewer approving early does not close the steps after it.

## 3. Briefs

Every brief to a subagent names:
- the goal and the spec table;
- the scope as **everything the change can affect**: callers, consumers, config, links in and out, shared state, other screens or reports built on the same thing. Never only a list of changed files;
- the project's impact checklist and check command, if CLAUDE.md has them;
- the evidence format: each finding cites the command and its output, or file:line with the quoted code; anything else is labelled Inference;
- that the result opens with a status line, `PASS`, `ISSUES` or `BLOCKED` (section 4);
- for `kit:adversarial-reviewer`: the commit to check out (commit to a branch first, if the owner has agreed to commits) and `small-change` mode of `kit:interrogate` when the diff is a few lines, so it lists and proves every caller and consumer. The brief also names your `git rev-parse --show-toplevel`, so the reviewer can tell its own worktree from your folder.

Where agents cannot start agents, one `kit:adversarial-reviewer` does every part of its review alone and nothing in it is independent. Reviewers reported this in a Claude Code cloud session and in the Claude app (2027-01-01); there `CLAUDE_CODE_REMOTE` is set in the shell. Before a review that is not `small-change`, run `printenv CLAUDE_CODE_REMOTE`. When it prints a value, start two reviewers yourself in one turn on the same commit: one brief asks only for `kit:interrogate` in `full` mode, the other only for `kit:code-review`, and both say to do each angle itself if it has no tool to start agents. Neither brief mentions the other reviewer. When you learn it only from the result of such a review, start one more reviewer with the same brief and do not tell it about the first. A `small-change` review stays with one reviewer. Merge findings that share a root cause, and name both reviewers in the record.

Route any change to what people see, including UI declared in config (dashboard files, form or report definitions), to `kit:ui-reviewer`.

## 4. Settle facts before reporting

- A finding without evidence is a lead, not a fact. Run the search or command that settles it before it reaches the owner, a commit message or a PR.
- Every worker result opens with a status: `PASS` (done, nothing wrong, with the commit or files it checked), `ISSUES` (every problem it can prove, not only the first) or `BLOCKED` (what stopped it). A result with no status (section 3 has the brief ask for it), or missing what its brief required (the commit, the evidence format), is dropped and the worker is briefed again once. A second miss is a **gap**: it goes into the final report under Not verified, and a gap is never a pass. When work was split into parts, every part needs a valid result before the whole counts as done.
- When two agents disagree on a fact, run the command that settles it. Report the resolved fact, its evidence, and which agent was wrong. Never pass both versions to the owner.
- The author of a change (the builder, or the session that wrote it) may contest a finding only with a command and its output, or a quoted file:line. "I disagree" is not evidence, and the author never changes a finding's severity: the reviewer's stands, and only the owner accepts a finding without a fix.

## 5. Scope

Never propose a fix for a defect nobody has reproduced. An effect outside the spec table goes to **Known limitations** with the step that would confirm it; changing it is the owner's call, asked with a recommendation.

## 6. Review record

After you have checked a review of the branch's last commit against the real files, write `<git common dir>/kit-reviews/<full sha>.md`, where `git rev-parse --path-format=absolute --git-common-dir` gives the folder (in a linked worktree `.git` is a file, so never build the path by hand). Create `kit-reviews` if missing; it sits inside git's own folder, so it is never committed. Write UTF-8 with: reviewer, commit, verdict, findings and what was done about each. If the owner waives review, write the record with `waived by owner:` and their reason. Where the owner turned on the review gate (`guard.py stop`, from `kit:guardrails-bootstrap`), ending the turn is blocked while the branch has commits with no record.

### Review loop

When a change is reviewed in several rounds, write a ledger in the review records, as plain lines the coordinator writes. Pick one short loop name per review loop (the branch name will do) and write `loop: <name>` in every ledger record: the folder holds the records of every branch and loop, and the script reads only the loop you name. One record (one commit) may hold several rounds, for example two clean rounds on the same commit: each `round: <n>` line starts a round, and the finding, status and not-run lines after it belong to it until the next round line. Ledger lines are append-only: never edit a line you wrote, add a new one.

```
loop: <name>
round: 2
finding <key> | <severity> | <status> | <evidence>
status <key> | <status> | <evidence>
not-run: <reviewer>
```

`<key>` is a short stable key for the scope and the issue, the same in every round. Severity is `blocker`, `major`, `minor` or `nit`. A `finding` line means the key was raised in that round, with the status it had when raised: `open`, or `settled-accepted` / `settled-contested` when it was settled in that same round. A `status` line records a change that took effect after that round's review: `fixed`, `settled-accepted`, `settled-contested`, or `open` (you re-open it); a status line for a key never raised up to that round is an error. `not-run` names a reviewer that returned no valid result (no status, `BLOCKED`, a gap). Round numbers in a loop run 1, 2, 3 without a gap and none is used twice, across all its records. Write ledger lines in the plain form, as in the block above and in UTF-8 (PowerShell 5.1 `>` writes UTF-16): `- [x] Round: 2` and a quoted or numbered line are read, but anything ambiguous is an error, not a guess (`• round: 2`, `## Round: 2`, a ledger line inside a code fence, a prose line holding `round:` or `finding ... |`). A malformed ledger line is an error, as is a ledger line before the first round line; other text (`finding the cause took two runs`) is free text and ignored. A round value is plain digits from 1 (`round: 0` is an error). Run `python <this skill's folder>/review_ledger.py --loop <name>` before each new round (without `--loop` it lists the loop names found and their round counts); it reads only the loop's records (a malformed record of another loop is skipped with a note on stderr and never changes the exit code; a record with ledger lines and no `loop:` line is exit 2 with or without `--loop`; a record that is not UTF-8 text or holds an ambiguous line is exit 2 whatever its loop), prints the history per key and exits 0 to continue, 1 at the cap, 2 when a record of that loop cannot be read (a gap in the round numbers, a malformed ledger line, an unexpected error).

- **Settled**: a finding is settled when the owner accepted it without a fix (`settled-accepted`) or the author contested it with evidence (`settled-contested`, evidence as in section 4). Keep the settled list across rounds and put it in the next reviewer's brief. A reviewer who raises a settled finding again (same scope, same issue) does not reopen it; the script flags it `reopened-settled` every time, and the finding stays settled for the loop. Only a later `status` line for that key (`fixed`, `settled-*` or `open`) changes that, as your explicit decision.
- **A fix does not settle**: an applied fix is written as a `status <key> | fixed | ...` line in the round after whose review it landed, and nothing more. The same issue at the same scope in a later round means the fix failed or a later edit undid it: reopen the finding and say so (`fix-failed`).
- **Raised, then changed**: a `finding` line sits in the round whose reviewer raised it and is never edited. When the state changes (the fix lands, the owner accepts, the author contests with evidence), append a `status` line in the round after whose review the change took effect, so the script knows when it happened; editing the earlier line would make a later round look settled or fixed too early. A `finding` line in a later round is always a new raise.
- **Clean round**: no `blocker` or `major` finding was raised in it, whatever happens to the key afterwards (a fix, an acceptance or a contest in the same round still counts against it; they take effect for later rounds only), except a raise of a key settled in an earlier round, and no reviewer that did not run. **Converged**: two clean rounds in a row. A round whose blockers were all fixed is not clean: only a later round in which the reviewers raise nothing blocking shows the fixes held.
- **Stop**: at the cap of 5 rounds (the number is borrowed from the elephant-goldfish-model review loop, Google, Apache 2.0, and unmeasured here; the script's `--cap` changes it), or on churn: a new finding sits at the scope of an applied fix and reverting that fix would resolve it. Only the cap is checked by the script; churn is your judgment. On either, list the open findings by severity and ask the owner one question: accept and proceed, continue past the cap, or go back to the plan.

## 7. Final report

1. **Plan ledger**: every step, Done / Skipped (why) / Changed (why).
2. **Spec table** with a filled "verified by" column, including each assumption and how it was settled.
3. **Findings** from agents, each with evidence, and how disagreements were settled.
4. **Not verified: owner must check**: steps no agent could run (render in the real product, the platform's validator, production data), each as an exact action and what to look at. Say "reviewed statically" when nothing was rendered or run.
5. **Known limitations** outside the spec.
6. **Lint the prose for people before delivering it.** The final report, a PR description and an HTML or README report go through `kit:prose-lint` (call the Skill tool with it): it picks the lint by language, lists what to leave out and how to name a kept hit. In a repo with `prose_lint` on, the Stop hook enforces this on every long reply. Briefs, subagent reports and review records are not linted.

The worker-result rule in section 4 is adapted from pstack `swarm` (Lauren Tan, MIT).
