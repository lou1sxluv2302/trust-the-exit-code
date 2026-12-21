---
name: orchestrate
description: "Rules for the session that delegates work to subagents and reports to the owner: a spec table before any code, every plan step tracked to Done/Skipped/Changed, complete review briefs, settling disagreements between agents with a command, recording reviews, and a report that separates what was verified from what the owner must check. Use whenever a session plans work and hands parts of it to subagents (critic, builder, adversarial-reviewer), with or without the coordinator."
---

# Orchestrate

The session that delegates owns the result. A subagent knows only its brief and sees only its scope; what it returns is a claim to check, not a conclusion. These rules close the gaps a retro found when they were missing: reviewers briefed on a fixed file list missed cross-dashboard effects, a critic's uncited claim reached a commit message, two reviewers contradicted each other in the report, a planned review step was skipped silently, and a fix was proposed for a defect nobody had reproduced.

## Cursor

You run inside Cursor. There is no Agent tool, no Skill tool, and no `kit:` prefix. Shell is the terminal. On Windows that is PowerShell. Do not rewrite commands as bash.

To follow another skill, Read its `SKILL.md`. Use the first file that exists:

1. The user Agent Store, `skills/<name>/SKILL.md` (the personal store path is in the session context).
2. `~/.cursor/skills/<name>/SKILL.md`.
3. The project's `.agents/skills/<name>/SKILL.md`, then `.cursor/skills/<name>/SKILL.md`.

Read `AGENTS.md` for the check command, the impact checklist, and the status file. If the repo has no `AGENTS.md` and `CLAUDE.md` already exists, read that file instead. Do not create `CLAUDE.md` or anything under `.claude/`.

A step that says "spawn" or names a subagent means the Task tool. Set `subagent_type` to the name in this file (`critic`, `builder`, `adversarial-reviewer`, `guardrail-engineer`). One message for independent work. Each prompt stands alone. The subagent has not seen this conversation.

Not installed. Do not invent it: `ui-reviewer`. `prose-lint` is installed: Read it and follow it for people-facing prose. `kickoff` is installed: Read it and run its `stage.py` when the repo is new, young, or has no instruction file and no check command. `prose-audit` audits agent instructions. Do not run it on a final report, a PR description, or a README.

## 1. Spec table before any code

From the ticket, issue or owner's message, write one row per requirement: requirement (quoted or linked), planned change, how it will be verified (a command, a test, or a manual step the owner runs). Anything the source says is out of scope gets its own row marked out of scope.

Then one row per assumption the plan rests on, with how it is settled: a command or file read (run it before the plan reaches the owner and record the result), or the owner's answer. A requirement with two plausible readings that lead to different changes gets both readings and your recommendation; the owner picks, not an agent. Ask about intent only: never ask the owner a fact a command can settle. When a subagent returns readings instead of a change, ask the owner the same way before briefing it again.

The table goes into every brief (section 3) and comes back in the final report (section 7). When the source is a screenshot or table, copy it into the brief as text; never describe it from memory.

## 2. Track every plan step

When the owner approves a plan with two or more steps, create one todo per step with the TodoWrite tool (`merge: false` the first time, `merge: true` when a status changes). Status map: **Done** -> `completed`; **Skipped (why)** -> `cancelled`, with the why in `content`; **Changed (why)** -> keep the todo, write the why in `content`, leave it `pending` or `in_progress` until the replacement step is done. A reviewer approving early does not close the steps after it.

TodoWrite requires at least two todos. A one-step task is not this skill's job. Without the tool, keep the same list in the status file `AGENTS.md` names (or the one an existing `CLAUDE.md` names).

## 3. Briefs

Every brief to a subagent names:

- the goal and the spec table;
- the scope as **everything the change can affect**: callers, consumers, config, links in and out, shared state, other screens or reports built on the same thing. Never only a list of changed files;
- the project's impact checklist and check command, if `AGENTS.md` (or an existing `CLAUDE.md`) has them;
- the evidence format: each finding cites the command and its output, or file:line with the quoted code; anything else is labelled Inference;
- that the result opens with a status line, `PASS`, `ISSUES` or `BLOCKED` (section 4);
- for `adversarial-reviewer`: the commit to check out (commit to a branch first, if the owner has agreed to commits) and `small-change` mode of `interrogate` when the diff is a few lines, so it lists and proves every caller and consumer. Name the spec path or "no spec".

There is no `ui-reviewer` subagent. A change to what people see, including UI declared in config (dashboard files, form or report definitions), goes in section 7 as **Not verified: owner must check**, each screen as an exact action and what to look at.

## 4. Settle facts before reporting

- A finding without evidence is a lead, not a fact. Run the search or command that settles it before it reaches the owner, a commit message or a PR.
- Every worker result opens with a status: `PASS` (done, nothing wrong, with the commit or files it checked), `ISSUES` (every problem it can prove, not only the first) or `BLOCKED` (what stopped it). A result with no status (section 3 has the brief ask for it), or missing what its brief required (the commit, the evidence format), is dropped and the worker is briefed again once. A second miss is a **gap**: it goes into the final report under Not verified, and a gap is never a pass. When work was split into parts, every part needs a valid result before the whole counts as done.
- When two agents disagree on a fact, run the command that settles it. Report the resolved fact, its evidence, and which agent was wrong. Never pass both versions to the owner.

## 5. Scope

Never propose a fix for a defect nobody has reproduced. An effect outside the spec table goes to **Known limitations** with the step that would confirm it; changing it is the owner's call, asked with a recommendation.

## 6. Review record

After you have checked a review of the branch's last commit against the real files, write `<git common dir>/kit-reviews/<full sha>.md`, where `git rev-parse --path-format=absolute --git-common-dir` gives the folder (in a linked worktree `.git` is a file, so never build the path by hand). Create `kit-reviews` if missing; it sits inside git's own folder, so it is never committed. Write UTF-8 with: reviewer, commit, verdict, findings and what was done about each. If the owner waives review, write the record with `waived by owner:` and their reason.

The review gate, when the owner turned it on, is the Cursor `stop` hook from `guardrails-bootstrap` (`templates/cursor/README.md`): `review_gate` in `.cursor/guardrails.json`. The record path stays `<git common dir>/kit-reviews/<full sha>.md`. Ending the turn is blocked while the branch has commits with no record. Do not install `guard.py` under `.claude/`.

## 7. Final report

1. **Plan ledger**: every step, Done / Skipped (why) / Changed (why).
2. **Spec table** with a filled "verified by" column, including each assumption and how it was settled.
3. **Findings** from agents, each with evidence, and how disagreements were settled.
4. **Not verified: owner must check**: steps no agent could run (render in the real product, the platform's validator, production data, a screen with no `ui-reviewer`), each as an exact action and what to look at. Say "reviewed statically" when nothing was rendered or run.
5. **Known limitations** outside the spec.
6. **People-facing prose.** The author lints the final report, a PR description, and an HTML or README report with `prose-lint`. Read that skill and follow it. Do not run `prose-audit` on those files. Briefs, subagent reports, and review records are not linted.

The worker-result rule in section 4 is adapted from pstack `swarm` (Lauren Tan, MIT).
