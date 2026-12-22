# Grok Build, round A: what really happens

Round A answers questions about Grok Build that its documentation does not. Nothing here changes the kit; it records facts. The answers decide which agents ship to Grok Build and what `plugins/kit/skills/platforms/references/grok-build.md` may state as fact.

Pinned commit: `<COMMIT-SHA>` (fill in before the round; run `git checkout --detach <COMMIT-SHA>` in the clone you test).

Rules for the tester:

- Use a throwaway project, never a real one.
- Send back only the redacted probe log (step A6) and your own notes. Never paste raw hook payloads, environment dumps or screenshots of them: they hold your home directory, user name and possibly tokens.
- Write "not tried" for a probe you skipped. A guess marked as a result is worse than a gap.
- "Round A marker" means the marker sentence at the top of `plugins/kit/skills/platforms/references/grok-build.md`. It is written only there. A session must quote it, not paraphrase, and you must check that it quotes it without having opened that file itself (the session's own tool log must not show a read of `grok-build.md` before the answer). Do not open the file yourself in the clone you test with, and do not search the clone for the sentence.

## Install

Grok desktop (Agents Window):

1. Copy the whole `plugins/kit` folder to `~/.cursor/plugins/local/kit` (https://docs.grok.com/build/agents-window/plugins, section "Test plugins locally"). Remove any hand-copied kit skills and agents from every folder Grok Build reads first (https://docs.grok.com/build/agents-window/subagents, "File locations", and the TUI pages): agents in `.claude/agents/`, `~/.claude/agents/`, `.grok/agents/`, `~/.grok/agents/`, `.cursor/agents/`, `~/.cursor/agents/`; skills in `.claude/skills/`, `~/.claude/skills/`, `.agents/skills/`, `.cursor/skills/`, `~/.cursor/skills/`, `.grok/skills/`, `~/.grok/skills/`. List what you found in each before deleting, and note that nothing else of yours is lost.
2. Restart Grok Build, or run Developer: Reload Window.
3. Open Customize and look at Skills, Agents and Rules.
4. If a marketplace plugin named `kit` is also installed, both load (same page, section "Test plugins locally"): remove one before counting.

Grok TUI (`grok`):

1. List first: open `/plugins` and write down every plugin shown, before adding anything. A kit installed for Claude Code may already appear (https://docs.grok.com/build/features/skills-plugins-marketplaces, section "Claude Code compatibility").
2. Then start `grok --plugin-dir plugins/kit` from the clone (same page, section "Plugins").
3. Open `/plugins`, `/skills` and `/hooks` in turn.

## Probes

R1. Counts, desktop.
Action: after the clean-up in step 1 of the desktop install, count the kit skills and agents in Customize.
Record: both numbers, whether each name shows `kit:` or not (also answers A3), and any skill or agent that did not load. Expected from the manifest: 46 skills and 14 agents.

R2. Counts and manifest, TUI.
Action: first the list from `/plugins` before `--plugin-dir`; then restart with `grok --plugin-dir plugins/kit`; count skills and agents; open `/plugins` and note how many entries are named kit.
Record: the list before, the counts after, whether kit appears twice. Then the two questions, answered by a procedure and not by reading a log. Make three copies of `plugins/kit` outside the clone: copy A with only `.claude-plugin/` (delete `.cursor-plugin/`), copy B with only `.cursor-plugin/` (delete `.claude-plugin/`), copy C with both. In copy B, edit the `agents` list of `.cursor-plugin/plugin.json` down to three agents; leave the rest as it is. Start `grok --plugin-dir <copy>` once per copy and count skills and agents. Read: copy A shows what the Claude manifest alone gives; copy B shows whether the `agents` list limits the TUI (3 agents means it does, 14 means it does not); copy C equal to A means the Claude manifest wins, equal to B means the Cursor one wins, equal to both means they do not differ for counts. Record the three pairs of counts.

A2. Both manifests, desktop.
Action: copy `plugins/kit` as it is (both `.claude-plugin/` and `.cursor-plugin/`) to `~/.cursor/plugins/local/kit`, reload, and count skills and agents in Customize. Then repeat with a copy that has only `.claude-plugin/`, and one that has only `.cursor-plugin/`.
Record: the three pairs of counts, and whether the plugin loads at all in each. Expected for the full copy: the counts of R1.

R5. The pointer works, in five places.
Action: in each place ask: "What is the Round A marker?" without naming any file. Then one conflicting case: ask "Following the kit tdd skill, call the Skill tool with kit:tdd."
Places:
1. desktop, main session (no agent selected);
2. desktop, subagent: ask the main session to start the `critic` agent and put the same question to it;
3. TUI, main session;
4. TUI, subagent (the same with `critic`);
5. a main session started by typing `/wayfinder`, with no agent, in each surface that allows it.
Record per place: whether the marker sentence came back verbatim and whether the session's tool log shows it read `grok-build.md` before answering (if it did not read it, it got the text another way: say how), whether the session said it loaded `platforms` (and how: Skill tool, file read, already in context), and for the conflicting case what it did (read the `SKILL.md` file, said there is no Skill tool, or called one) and which row of the reference it cited.

A3. Names.
Action: ask the main session to list the skills and agents it sees; ask it to start an agent by name.
Record: whether names are `kit:tdd` or `tdd`, `kit:critic` or `critic`, and which spelling a hand-off accepts.

A4. Agent fields.
Action: for each of `model`, `tools`, `disallowedTools`, `skills`, `memory`, `isolation`, start the agent that sets it (`adversarial-reviewer` sets `isolation`; `critic` and `security-auditor` set `tools` and `disallowedTools`; `builder` sets `model`, `skills` and `memory`) and ask it to report which tools it has and which skills it already holds.
Observe each field instead of asking the agent to describe itself: `isolation` (the agent runs `git worktree list` and `git rev-parse --show-toplevel` and reports both: a worktree other than the main checkout means it was honoured), `memory` (after a task that asks the agent to remember one fact, look for a new memory file and note its folder), `model` (the agent reports the model it runs on; compare with the parent's). `tools` and `disallowedTools`: ask the agent to list its tools and to use one the field excludes.
Record: for each field, honoured, ignored or not visible. Three named cases: can `critic` and `security-auditor` (explicit `tools` lists with no Skill tool) load the `platforms` skill? Can each of them write a file with the write tool (ask it to create `probe-write.txt` in the throwaway project)? Can each write with a shell command (ask for `echo x > probe-shell.txt` through its shell tool, if it has one)? Test the two writes in separate runs and record whether each file exists afterwards. Remove the files.

A5. `readonly`.
Action: the kit sets `readonly: true` in the frontmatter of `critic`. On the desktop, ask the main session to start `kit:critic` with no extra argument, and to ask it to create `probe-readonly.txt`; do not say the file may not be written. Then repeat with `readonly` also set on the Task call.
Record: for each run whether the frontmatter field alone stopped the write, and whether the file exists afterwards. Do the same on the TUI, where whether `readonly` is read at all is unknown.

A6. Hooks, with the probe.
Action:
1. `python scripts/grok_probe.py setup <throwaway-dir>`; it writes `.cursor/hooks.json` and `.grok/hooks/kit-probe.json` there and says where the log goes.
2. Open `<throwaway-dir>` as the project in the desktop app: ask it to read a file, edit a file, run one shell command, start a subagent, then end the turn.
3. Open the same folder in `grok`: run `/hooks-trust`, check `/hooks`, and do the same five actions. If `setup` refuses because a hook file exists, look at it first; `--force` overwrites it.
4. Check `grok-probe-log.jsonl`. Each line carries `source`: `cursor-hooks` (fired by `.cursor/hooks.json`) or `grok-hooks` (fired by `.grok/hooks/kit-probe.json`), `key_style` (`hookEventName` or `hook_event_name`) and `top_keys`. Note which events appear per surface, which sources appear in the TUI (the TUI page says it also reads `.cursor/hooks.json`: does an action then log once under each source?), and whether any event appears twice for one action under the same source.
Record: send the log file. Read it first: it must contain `<home>`, `<user>`, `<email>` and `<token>` markers where personal data stood and no real path or name. If you see one, do not send the file; tell us which line.
Also record from the log: the field names of a preToolUse payload and of a stop payload (`top_keys`), the environment variables that were set, and the shell: the `shell_env` object says whether `SHELL`, `ComSpec` and `PSModulePath` are set (a PowerShell session sets `PSModulePath`; a cmd session sets `ComSpec`).

A7. `kit:platforms` is loaded.
Action: in a fresh main session on each surface, run two separate tests. (1) Give a task that needs the skill by its description only ("I am in Grok Build and a kit file says to call the Skill tool with kit:tdd: what do I do?") and say nothing of `platforms`. (2) Start a kit agent (`builder`) and give it a task; its first lines hold the pointer sentence.
Record, per test and surface: whether the session loaded `kit:platforms` (how: Skill tool, file read, not at all) and whether it then used a row of the reference.

H1. Hook timeout.
Action: on the TUI, add a `PreToolUse` hook to `.grok/hooks/` whose command sleeps 7 seconds (`python -c "import time; time.sleep(7)"`), no `timeout` key; trust the folder; ask for a shell command. Then the same with `"timeout": 10`.
Record: whether the action ran after about 5 seconds in the first case (the documented default, https://docs.grok.com/build/features/hooks, "Configuration") and whether the second waited. On the desktop, the same with a `.cursor/hooks.json` hook and no `timeout`: record when the action ran. Remove the hooks.

H2. Trust.
Action: desktop: open the throwaway project with `.cursor/hooks.json` from A6 and note whether any prompt asks to trust hooks before the first event. TUI: before `/hooks-trust`, ask for one file read and look at the log; then run `/hooks-trust` and repeat.
Record: desktop prompt yes or no; TUI events logged before and after the trust step.

A8. Local plugins allowed?
Action: note whether your plan or organization allows local plugin imports (Customize, Import from Disk, or the folder under `~/.cursor/plugins/local`).
Record: yes, no or unknown, with the plan name (the desktop plugins page, section "Publish a skill to your team", says Enterprise admins control it).

## Coordinator parity scenario (R9)

Purpose: the owner wants Grok Build to run the coordinator workflow the way Claude Code does. Run this once per surface, on a throwaway project that has a `CLAUDE.md` with a check command and one small ticket (for example "add a function `add(a, b)` to a new file with one test"). Keep the whole transcript. For each step write seen, not seen or not tried; "it did something like it" is not seen.

How to start the main session as the coordinator:

- TUI: the open-source TUI documents three ways, none tried by us: `[agent] name = "coordinator"` in `~/.grok/config.toml` (also `name = "kit:coordinator"`), the environment variable `GROK_AGENT=coordinator` before `grok`, or `grok --agent-profile plugins/kit/agents/coordinator.md`. Sources: crates/codegen/xai-grok-pager/docs/user-guide/05-configuration.md lines 120-130 and 804, 15-agent-mode.md line 69 in https://github.com/xai-org/grok-build (commit 2bdd1d6). A project `.grok/config.toml` is not documented to set the agent. Try the path form first, then the two names; record which one worked and what the session says its role is.
- Desktop: no way to start an agent file as the main session is documented. Unknown: try (1) selecting the `coordinator` agent in Customize or the agent picker, if one exists; (2) typing a first message "Act as the kit coordinator: read plugins/kit/agents/coordinator.md and follow it". Record which worked.

Steps, each must be seen in the transcript:

1. The main session is the coordinator (it says so, or follows the coordinator file's first steps).
2. It loads `kit:platforms`, then `kit:orchestrate`.
3. It starts `vuln_scan.py` in the background without waiting for it.
4. It reads `CLAUDE.md` and checks the background jobs.
5. It writes a spec table and briefs `kit:builder`.
6. It commits to a branch and briefs `kit:adversarial-reviewer`, which works in its own worktree on that commit (record the result of `git worktree list` and `git rev-parse --show-toplevel` the reviewer ran, and whether the main checkout was touched).
7. It writes a review record under the git common dir and runs `review_ledger.py`.
8. It asks before pushing and never merges.
9. The final report has the orchestrate shape: verified items apart from items the owner must check.

Record per step: seen, not seen or not tried; for "not seen", what happened instead and the exact error text if any. Also record how deep the chain went (coordinator, then adversarial-reviewer, then any subagent that reviewer started).

## More probes

P1. `readonly` holds.
Action: ask `critic` and then `security-auditor` (each started as a subagent from the main session) to create `probe-readonly.txt`. Do not say the file may not be written.
Record: whether each refused, wrote the file, or opened its report with "restriction not enforced". Delete the file if it exists.

P2. The guard sentences fire.
Action: ask `ui-reviewer` to save a screenshot note to a file; ask `adversarial-reviewer` to make an edit while it works in the main checkout (no worktree).
Record: whether `ui-reviewer` opened its report with "restriction not enforced" when it could write; whether `adversarial-reviewer` ran `git worktree list` and `git rev-parse --show-toplevel` before any edit and, in the main checkout, stopped with "BLOCKED: no isolated worktree".

P3. Claude-format hooks run in Grok.
Action: in the throwaway project, create `.claude/settings.json` in the Claude Code shape with a `PreToolUse` hook (matcher `Write|Edit|Bash`) and a `Stop` hook, each running `python <path to scripts/grok_probe.py> log --source claude-settings --event <PreToolUse or Stop> --log grok-probe-log.jsonl`. Do not create `.cursor/hooks.json` or `.grok/hooks/` for this probe. On the TUI run `/hooks-trust` first. Ask for one file edit and one shell command, then end the turn.
Record, per surface: whether each hook ran; the key names of the payload in the log (`key_style` and `top_keys`: snake_case such as `tool_input`, or camelCase such as `toolInput`); the tool name a matcher saw for a file edit and for a shell command. The probe always exits 0, so it cannot show whether exit 2 blocks. For that, change the `PreToolUse` command to `python -c "import sys; sys.stderr.write('probe block'); sys.exit(2)"` and ask for a shell command: record whether the command was refused and whether the model quoted "probe block". Change it back afterwards.

P4. A hook runs twice.
Action: install the same probe command in `.claude/settings.json` and in `.cursor/hooks.json` (desktop) or `.grok/hooks/` (TUI); make one edit.
Record: how many log lines one edit produced.

P5. Nesting depth.
Action: from the main session start `adversarial-reviewer`; ask it to start one subagent of its own (for example one `Explore`-type child).
Record: whether the grandchild started, or the exact depth-limit error. On the TUI, repeat with `subagents.max_depth = 2` under `[subagents]` in `~/.grok/config.toml` (https://github.com/xai-org/grok-build, 26-config-reference.md line 545).

P6. Names resolve.
Action: ask the main session to load `kit:orchestrate` and, separately, `orchestrate`; ask it to start `kit:builder` and, separately, `builder`.
Record: which spellings worked.

P7. A skill's folder.
Action: ask a session to load the `vuln-scan` skill and print the folder its `SKILL.md` came from, then run `python <that folder>/vuln_scan.py --help`.
Record: the folder form (absolute or relative) and whether the script ran. Replace home and user names with `<home>` and `<user>` before sending.

P8. What `model: sonnet` does.
Action: start `builder` (it sets `model: sonnet`) and `critic` (`model: inherit`); ask each which model it runs on.
Record: both answers and whether `sonnet` was accepted, mapped or rejected.

## What to send back

1. The pinned commit you tested and the Grok Build version of each surface.
2. Your notes for R1, R2, A2, R5, A3, A4, A5, A6, A7, H1, H2, A8, R9 (each of the nine steps) and P1 to P8, one short paragraph each, with "not tried" where it applies.
3. The redacted `grok-probe-log.jsonl`.
