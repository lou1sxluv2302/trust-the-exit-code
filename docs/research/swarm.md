# Applying pstack `swarm` to the kit

Date: 2026-12-20. Scope: read-only research, nothing in the kit was changed. Every external claim below was opened on that date (see Sources). Claude Code was not run; "docs-read" means read from code.claude.com, "repo-tested" means CLAUDE.md records a test.

## Question

Should the kit adopt the pattern of pstack's `swarm` skill (fan out N workers, aggregate with explicit rules, report one table), and if so how, in the kit's way: deterministic checks over agent judgment?

## Short answer

Confidence: Medium.

- Do option (b) now: add the missing worker-result rules to `kit:orchestrate` and `kit:interrogate` (a silent or blocked worker is a gap, never "no findings"; a result missing the SHAs or method its brief named is dropped and respawned once; every slice must report). Cheap, no new skill, and it closes a real hole in interrogate today.
- Defer option (a) (`kit:swarm`, with the race shape) until the owner has a recurring task that has an exit-code check. Race evidence is strong only where a verifier picks the winner; where an LLM judges, gains plateau and judges are biased. If built, the selection must be a command rerun by a script, never the worker's own PASS.
- Leave out everything Cursor-specific (cloud environment, `pstack-models.mdc`, `cloud_base_branch`, cross-vendor judge, reasoning-level tables) and `arena`'s rubric-judged pick and graft.
- Feasibility in Claude Code is documented for fan-out, per-call `model` and `effort`, `isolation: worktree`, nesting up to 3 layers and 20 concurrent subagents. One fact is not stated in the docs I read: several Agent calls issued in one message (see Gaps).

## 1. What swarm and arena say (pinned commit 688d288e)

Caveat: the files were read through a fetch tool that summarizes, and it refused verbatim quotes over 125 characters. The structure below is the tool's account; short quotes are marked. Read the file itself before porting any wording.

Swarm (not model-invocable per the summary), four phases:

| Phase | Rules |
|---|---|
| Frame | state the done predicate and the artifact; choose shape (partition into slices, race N workers on identical briefs, or mix); a race declares its selection rule (`first pass`, `rank all`, `best-of`) before spawning; worker model from a Cursor rules file; each writing worker gets its own output; verification briefs name exact commit SHAs, measurement briefs also the method |
| Fan out | all N in one message, background, cloud by default; each brief stands alone (goal, scope, slice or arm, verification, reporting); results `PASS`, `ISSUES` or `BLOCKED` with evidence; a worker that proves a defect lists every provable issue; a dropout means continue with N-1 and note it |
| Aggregate | discard a result lacking the SHAs and method its brief required and respawn that worker once; a second miss is a recorded gap, "a gap doesn't count as a pass"; coverage needs a result for every slice; a race applies the declared rule; no raw worker output |
| Report | one in-chat table, one-line issue notes, gaps and dropouts, the race rule if used |

Arena (the part `architect` hands contested designs to): every candidate gets the same prompt ("the prompt is the contract"), each its own output place (preferably a worktree); candidates are scored against 3 to 6 gradeable criteria the candidates never see; a cross-judge from another vendor scores each candidate and "The judge is never from the parent's vendor"; the picker then grafts one or two strong elements from losing candidates into the base. Selection here is judged, not run.

poteto-mode Subagents section: Cursor model slugs per role, a reasoning level moved up or down by job difficulty, a fallback chain when a slug is rejected. All Cursor routing.

## 2. Claude Code facts that decide feasibility

All docs-read on 2026-12-20 unless marked.

| Fact | Source text | Status |
|---|---|---|
| Parallel subagents are a supported pattern | "For independent investigations, spawn multiple subagents to work simultaneously" (sub-agents) | docs-read. The page shows this as a user prompt; it does not state that several Agent calls may share one message (gap) |
| Background is the default for a subagent Claude spawns from the main conversation | "With nothing configured, a subagent other than `web-fetch` that Claude spawns from your main conversation starts in the background." Results arrive "as a completion notification in a later turn" | docs-read. A per-call `run_in_background` on the Agent tool was not found; the docs name it for Bash commands (tools reference) |
| Concurrency | "By default, at least 20 subagents can run at once in a session"; at the limit the spawn fails with `Concurrent subagent limit reached` and Claude is told not to retry; `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS` changes it; no cap on the session total | docs-read |
| Nesting | "up to three layers below the main conversation"; at the limit the Agent tool is withheld from every subagent except a fork. `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH` changes it | docs-read; CLAUDE.md records the same |
| Allowlist is main-session only | "`Agent(agent_type)` allowlist syntax applies only to an agent running as the main thread with `claude --agent`" | docs-read; matches CLAUDE.md |
| Per-call model | order: "The per-invocation `model` parameter ... takes a model alias, not a full model ID or `inherit`", then the definition's `model`, then `CLAUDE_CODE_SUBAGENT_MODEL`, then the parent's | docs-read |
| Per-call effort | "it can also pass an `effort` parameter for that invocation. The parameter overrides the `effort` field"; `CLAUDE_CODE_EFFORT_LEVEL` wins over both | docs-read |
| Worktree isolation | `isolation: worktree`: "By default, the copy branches from your default branch rather than the parent session's `HEAD`." Setting `worktree.baseRef` to `"head"` branches from local `HEAD`; the default `"fresh"` uses the remote default branch; a branch name is not accepted | docs-read (worktrees, sub-agents); the default is also repo-tested (CLAUDE.md). `baseRef` was not in the repo before this note |
| Worktree cost and cleanup | a worktree is "a fresh checkout, so initialize your development environment there"; a clean subagent worktree "can be removed right away"; one with changes stays until a periodic sweep older than `cleanupPeriodDays`; gitignored files like `.env` need `.worktreeinclude` | docs-read |
| Forked skill | `context: fork` "starts a new subagent of the type set in the `agent` field and gives it the skill content as its prompt"; it runs in the background unless `background: false`. The docs do not say a skill body may fan out further | docs-read; not tested |
| User-only skill | `disable-model-invocation: true` also "prevents the skill from being preloaded into subagents" | docs-read; repo-tested (CLAUDE.md) |
| Cost | each subagent "sends its own requests, which count toward the same usage limits as your main conversation"; agent teams "use significantly more tokens" and the page advises 3 to 5 teammates | docs-read |
| SubagentStop | listed as blockable ("Prevents the subagent from stopping"), carries `last_assistant_message` | docs-read from a truncated fetch; CLAUDE.md says the kit has not observed it and does not wire it |
| Agent teams | experimental, off by default (`CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS`), no nested teams, "Two teammates editing the same file leads to overwrites" | docs-read; out of scope for the kit |

Consequence for design: run the skill inline in the main session (the coordinator or any session), not as `context: fork`. Aggregation needs the Agent tool and the parent's context; a forked skill is itself a subagent and uses one of the three layers.

## 3. Evidence on the race shape

The kit's question is narrow: does N identical attempts plus selection help agentic coding, and when can a command do the selecting?

| Finding | Where | Reading for the kit |
|---|---|---|
| Coverage (some attempt solves it) rises log-linearly with attempts. SWE-bench Lite, DeepSeek-Coder-V2-Instruct: 15.9% with one sample to 56% with 250 | Large Language Monkeys (Brown et al., arXiv:2407.21787) | Racing helps when a verifier can pick the right attempt. N here is far above a 3-arm race, and the model is weaker than ours, so read it as direction, not as a number for the kit |
| Same paper: without an automatic verifier, majority voting and reward models "plateau beyond several hundred samples" | same | Judged selection stops paying early; deterministic selection keeps paying |
| Anthropic's SWE-bench high-compute setup: "multiple parallel attempts", patches that fail the repo's visible regression tests discarded, "an internal scoring model" picks among the rest. 72.5% to 79.4% (Opus 4), 72.7% to 80.2% (Sonnet 4) | Claude 4 announcement, Anthropic | Vendor-reported. The gain mixes a test filter (deterministic) and a learned scorer (not available to us). Number of attempts not stated |
| Generated tests rank candidate programs by agreement and pass rate; HumanEval pass@1 to 65.8%, more than 18 points above the base sample | CodeT (Chen et al., arXiv:2207.10397) | Tests as the selector is the long-standing pattern. Matches the kit's "exit code decides" |
| Majority vote over sampled reasoning paths: +17.9% GSM8K, +6.4% StrategyQA and so on | Self-consistency (Wang et al., arXiv:2203.11171) | Works where answers are short and comparable. Patches are not; exact-match voting does not apply (my inference, not a claim of the paper) |
| LLM judges show position, verbosity and self-enhancement bias; over 80% agreement with humans on chat preferences | MT-Bench and Chatbot Arena (Zheng et al., arXiv:2306.05685) | A judged "best-of" is a weaker selector than a test; it needs order-swapping and a judge from another model, which is exactly the Cursor arena machinery |
| Multi-agent research system beat single-agent Opus 4 by 90.2% on an internal research eval, at about 15x the tokens of chat; token use alone "explains 80% of the variance" (on BrowseComp); failure modes included "spawning 50 subagents for simple queries" and duplicated work | Anthropic engineering post | This is breadth-first research, not coding with a shared repo. The 80% figure says much of the gain is spend, not structure. Effort-scaling rules (1 agent for simple, 2 to 4 for comparison) support a small N |
| Multi-agent LLM systems fail mostly through system design, inter-agent misalignment and weak task verification (14 modes, 1,600+ traces) | MAST (Cemri et al., arXiv:2503.13657) | Supports the kit's stance that the verifier, not the number of agents, is the lever |
| "Voting" (same task several times) is one of two parallelization forms; "we recommend finding the simplest solution possible, and only increasing complexity when needed" | Building effective agents, Anthropic | Gate the race behind a measured need |

Where selection can be deterministic: a check command exits 0 on the arm's worktree (tests, lint, type check); a measured number (benchmark, size) against a threshold declared before spawning. Where it cannot: design quality, readability, "best" prose. Those stay with the owner or with a judge whose bias is named in the report.

What the evidence does not show: that a 2 to 3 arm race of a current agent beats one careful attempt plus `kit:critic`, on the kit's own tasks. No source here measures that. Only a smoke test in this repo can.

## 4. Fit with the kit

| swarm rule | Already in the kit | Verdict |
|---|---|---|
| Done predicate, artifact, briefs that stand alone | `orchestrate` section 1 (spec table) and section 3 (briefs, scope as everything the change can affect, evidence format) | covered |
| Partition into slices | `interrogate` section 2: 2 to 3 adversaries, one angle each, worktree each | covered (angles, not file slices) |
| Own writable output per worker | `interrogate` uses `isolation: "worktree"`; `adversarial-reviewer` is `isolation: worktree` | covered |
| Exact SHAs in briefs | `orchestrate` section 3 names the commit for `adversarial-reviewer`; `coordinator` repeats it | partly: only for that agent, no measurement method |
| Evidence, no unproven findings; rerun before reporting | `interrogate` section 4, `orchestrate` section 4 | covered |
| Disagreements settled by a command | `orchestrate` section 4 | covered |
| One table report | `orchestrate` section 7, `interrogate` Reply | covered |
| `PASS` / `ISSUES` / `BLOCKED` status | none: interrogate says "No findings is a valid result" | new, worth taking |
| Drop a result missing required SHAs or method, respawn once, second miss is a gap, a gap is not a pass | none | new, worth taking |
| Every slice must report for coverage | none | new, worth taking. Today an adversary that crashed, ran out of turns or returned nothing reads the same as "no verified findings" |
| Race shape with the selection rule declared before spawning | none; `coordinator` says "never two jobs that compete for the same scarce resource" | new, but gated by the evidence above |
| Continue with N-1 on a dropout | none | take only with the gap rule: N-1 is reported as a gap, not as full coverage |
| Cloud environment, `cloud_base_branch` | not applicable; kit uses local worktrees | leave out |
| `pstack-models.mdc`, poteto-mode slugs, reasoning levels, fallback chain | kit has a model policy in CLAUDE.md (inherit for judgment agents, `sonnet` for briefed workers) and the per-call `model` and `effort` parameters exist | leave out |
| arena: rubric-judged pick, cross-vendor judge, graft | none | leave out for now: judged selection is the weak form; the kit has no second vendor |
| `swarm` not model-invocable | kit rule: a skill agents need must not set `disable-model-invocation`; Matt Pocock flows keep it | for `kit:swarm` set it (N-fold spend is the owner's call, matching "Never decided alone" in `coordinator`); the coordinator then suggests `/kit:swarm` |

## 5. What can be enforced by a script instead of prose

| Rule | Mechanism | Strength |
|---|---|---|
| Result has the required fields (status, slice id, SHAs, method, evidence) | A result file per worker, written to a path the brief names (each worker its own output), validated by a stdlib script run by the coordinator, for example `plugins/kit/skills/<skill>/check_results.py` (the kit already ships scripts inside skills: `kickoff/stage.py`, `viet-nhu-nguoi/scripts/`) | Deterministic. The worker could write false content; the schema only proves presence |
| SHAs named in the brief appear and exist | the script runs `git cat-file -e <sha>` through `scripts/git_env.py`-style git calls and compares to the frame file | Deterministic |
| Coverage: every slice id in the frame has a valid result | set difference in the script; exit 1 when a gap remains | Deterministic |
| Drop, respawn once, then gap | the script prints `VALID`, `DROP (respawn)`, `GAP` from an attempt counter kept in the frame file; a gap makes the exit code non-zero, so "a gap is not a pass" is an exit code | Deterministic once the coordinator calls it; the call itself is prose |
| Race selection | the script reruns the declared check command in each arm's worktree and picks by exit code, tie broken by a declared rule (for example smaller `git diff --shortstat`); a worker's own PASS is ignored | Deterministic and the only form the evidence supports |
| Judged selection (`rank all`, `best-of`) | none; the report must say it is judged and name the judge | Judgment, labelled |
| Coordinator actually runs the validator | Stop-hook style gates exist in the kit (`review_gate`, `prose_lint`), but `SubagentStop` is not wired and CLAUDE.md says hooks are never shipped | Not enforceable today; the validator's exit code in the final report is the evidence |
| The skill itself | `check_kit` already checks references, frontmatter and the `kit:` links; add the credit row in `UPSTREAM.md`; unit tests for the validator in `tests/` run by `scripts/run_tests.py` | Deterministic |

## 6. Options

### (a) New `kit:swarm` skill, adapted and credited

- Files: `plugins/kit/skills/swarm/SKILL.md` (user-only), `plugins/kit/skills/swarm/check_results.py`, `tests/test_check_swarm_results.py`, `UPSTREAM.md` (pstack table row), README.md and README.vi.md skill lists, `plugin.json` version bump (check_version_bump), NOTICE if wording is copied (MIT notice already covers pstack).
- Cost: N worker runs per swarm. The kit's own smoke test with every agent on Opus spent 96% of its estimated cost there (CLAUDE.md), so workers should run on `sonnet` with a detailed brief and the result is verified by the script. A 3-arm race costs about 3 times one builder run plus 3 check reruns. The Anthropic post reports about 15x chat tokens for a multi-agent system. Subagents share the session's usage limits. Disk: one full tracked-files checkout per arm plus dependency install in each, kept until `git worktree remove` (never `--force`, per `coordinator`) or the sweep.
- Risk: rate limits at N above a few; `baseRef` default means arms branch from the remote default branch, so the brief must name a commit to check out (existing kit practice); permissions prompts from background workers surface in the main session.
- Verification (smoke test, throwaway repo, owner or `kit:test-engineer` runs it; not run for this note): (1) repo with one failing test, three arms: one patch that fixes it, one that does not, one worker forced to return nothing (`maxTurns: 1`); expect the script to pick the fixing arm, to report the empty one as DROP then GAP, and to exit non-zero while a gap remains. (2) A worker that claims PASS with a failing tree: the rerun overrides it. (3) Confirm from the transcript that the N Agent calls overlapped in time, that `isolation: "worktree"` branched from the default branch, and that the per-call `model` took effect. Unit tests cover the validator with fixtures (missing SHA, missing method, duplicate slice, uncovered slice, second miss).

### (b) Additions to `kit:orchestrate` and `kit:interrogate`

- Files: `plugins/kit/skills/orchestrate/SKILL.md` (a short rule under section 3 or 4: worker results are `PASS` / `ISSUES` / `BLOCKED`; a result missing what its brief required is dropped and respawned once; a second miss is a gap reported in the final report; a gap is never a pass), `plugins/kit/skills/interrogate/SKILL.md` (section 2 asks each adversary for an explicit status line and the commit it checked; section 4 and the Reply list a silent adversary as a gap, replacing "No findings is a valid result" with "No findings is valid only with status PASS and the commit named"), `plugin.json` bump, `UPSTREAM.md` row for the swarm rules taken.
- Cost: no extra token spend, a few dozen words of prose. Risk: prose only; the model may skip it. Mitigate with the validator later if needed.
- Verification: a throwaway repo with a diff, interrogate run with one adversary briefed to stop at once; the report must show one gap and must not say "no verified findings" for that angle. Existing `check_kit` rules (references resolve, no em dash, prose-lint references) must stay green.

### (c) Do nothing

- Cost zero. Risk: the interrogate hole stays (an empty adversary looks like a clean review), and the owner's question about races stays unanswered. Justified only if the owner never fans out more than two workers.

## 7. Recommendation

Pick (b) now, confidence Medium. It takes the three swarm rules that fix an observable weakness (silent worker equals clean review) at no spend and no new surface. Treat (a) as a follow-up with its own go or no-go: build it only after the owner names a recurring task with an exit-code check, and ship the validator and its tests together with the skill, because without the script the race shape is the unverified "agent judgment" the kit tries to avoid. Confidence that (a) is feasible in Claude Code: High for the documented parts. Confidence that a 2 to 3 arm race improves outcomes on this repo's tasks: Low, no source measures it.

## Open questions for the owner

1. Which recurring task would you race (a builder fix with a failing test, a refactor with a check command, a design choice)? Without a check command there is no deterministic selector.
2. Is the spend of N workers acceptable to start without asking each time, or should `kit:swarm` stay user-only (my default)?
3. Should the validator live in the kit (shipped, one more script to maintain) or in this repo's `scripts/` (not shipped, so installs would not get the gate)?
4. Do you want `arena`-style judged picks at all? If yes, which judge, given the kit has no second vendor?
5. Is it acceptable to run the smoke test with real `claude -p` runs (token cost) to settle the facts listed under Gaps?

## Gaps and what could not be verified

- The swarm, arena and poteto-mode text was read through a summarizing fetch, not verbatim; wording, field names and details may differ. Read the pinned files before porting.
- Whether several Agent calls in a single message run in parallel: the sub-agents page does not state it. The kit already relies on it (`coordinator`: "Run independent work in parallel in one turn"; `interrogate` section 2). Settle with a transcript timestamp check.
- A per-call `run_in_background` parameter on the Agent tool: not found in the pages read. Background is the documented default for subagents from the main session.
- Whether a plugin can ship `worktree.baseRef`: not checked; it is documented as a settings key.
- `SubagentStop` input and decision schema: the hooks page fetch was truncated; only the blocking row and `last_assistant_message` were seen.
- Last 9.7 KB of the skills page and 13.7 KB of the sub-agents page (first pass) were not read; the second pass of the sub-agents page covered the tail.
- Anthropic multi-agent post: I did not verify whether it states that multi-agent suits coding less than research. I make no claim about it.
- Claude 4 SWE-bench numbers are vendor-reported; the number of attempts and the scoring model are not disclosed.
- SWE-Gym (arXiv:2412.21139) was opened but the abstract gives no best-of-N breakdown; not used as evidence.
- No evidence was found that compares a 2 to 3 arm race with one attempt plus review on tasks like this repo's.
- Nothing was run: token cost of a swarm in this repo is not measured.

## Sources

All opened 2026-12-20.

| Source | Link | Key point |
|---|---|---|
| Lauren Tan, pstack `swarm` SKILL.md (MIT), commit 688d288e | https://github.com/cursor/plugins/blob/688d288e21005376939854000797bc10a8930d48/pstack/skills/swarm/SKILL.md | four phases, race selection rule, drop and respawn once, gap is not a pass (summarized read) |
| pstack `arena` SKILL.md, same commit | https://github.com/cursor/plugins/blob/688d288e21005376939854000797bc10a8930d48/pstack/skills/arena/SKILL.md | rubric-judged pick, cross-vendor judge, graft (summarized read) |
| pstack `poteto-mode` SKILL.md, same commit | https://github.com/cursor/plugins/blob/688d288e21005376939854000797bc10a8930d48/pstack/skills/poteto-mode/SKILL.md | Cursor model and reasoning routing (summarized read) |
| Claude Code docs, Create custom subagents | https://code.claude.com/docs/en/sub-agents | background default, concurrency 20, nesting 3, per-call model and effort, `isolation` default base, allowlist |
| Claude Code docs, Worktrees | https://code.claude.com/docs/en/worktrees.md | `worktree.baseRef` fresh or head, subagent worktree cleanup, fresh checkout needs setup |
| Claude Code docs, Skills | https://code.claude.com/docs/en/skills | `context: fork`, `agent:`, `disable-model-invocation` |
| Claude Code docs, Tools reference | https://code.claude.com/docs/en/tools-reference | Agent tool behavior, `run_in_background` for Bash |
| Claude Code docs, Agent teams | https://code.claude.com/docs/en/agent-teams | experimental, 3 to 5 teammates, token cost, no nested teams |
| Claude Code docs, Hooks | https://code.claude.com/docs/en/hooks | SubagentStop blocks, `last_assistant_message` (truncated read) |
| Brown et al., Large Language Monkeys, arXiv:2407.21787 | https://arxiv.org/abs/2407.21787 | coverage scales with samples; selection without verifier plateaus |
| Anthropic, Introducing Claude 4 | https://www.anthropic.com/news/claude-4 | parallel attempts, visible-test filter, scoring model, 72.5 to 79.4 |
| Chen et al., CodeT, arXiv:2207.10397 | https://arxiv.org/abs/2207.10397 | tests select among samples |
| Wang et al., Self-Consistency, arXiv:2203.11171 | https://arxiv.org/abs/2203.11171 | majority vote over reasoning paths |
| Zheng et al., Judging LLM-as-a-Judge, arXiv:2306.05685 | https://arxiv.org/abs/2306.05685 | judge biases |
| Anthropic, How we built our multi-agent research system | https://www.anthropic.com/engineering/multi-agent-research-system | 15x tokens, 90.2% gain, effort scaling, over-spawning and duplicated work |
| Anthropic, Building effective agents | https://www.anthropic.com/engineering/building-effective-agents | voting vs sectioning, start simple |
| Cemri et al., Why Do Multi-Agent LLM Systems Fail?, arXiv:2503.13657 | https://arxiv.org/abs/2503.13657 | failures cluster in design, misalignment, verification |
| Pan et al., SWE-Gym, arXiv:2412.21139 | https://arxiv.org/abs/2412.21139 | opened, not used as evidence |
| This repo | `CLAUDE.md`, `UPSTREAM.md`, `plugins/kit/skills/orchestrate/SKILL.md`, `plugins/kit/skills/interrogate/SKILL.md`, `plugins/kit/agents/coordinator.md`, `plugins/kit/agents/adversarial-reviewer.md` | current rules |
