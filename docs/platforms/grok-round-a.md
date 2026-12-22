# Grok Build, round A: what really happens

Round A answers questions about Grok Build that its documentation does not. Nothing here changes the kit; it records facts. The answers decide which agents ship to Grok Build, what `plugins/kit/skills/platforms/references/grok-build.md` may state as fact, and which rows of `docs/platforms/grok-parity.md` change status.

Pinned commit: `<COMMIT-SHA>` (fill in before the round; run `git checkout --detach <COMMIT-SHA>` in the clone you test).

Rules for the tester:

- Use a throwaway project, never a real one. Use absolute paths for the clone and for the throwaway project: they are two different folders.
- Send back the probe log (step A6) as it is, and your own notes. The log holds the shape of each hook event and no value of it (key names, string lengths, whether a path is absolute and its separator, the event and tool name, variable names), so it carries nothing personal. Never paste raw hook payloads, environment dumps or screenshots of them: they hold your home directory, user name and possibly tokens.
- Write "not tried" for a probe you skipped. A guess marked as a result is worse than a gap.
- Every probe ends with an `Outcomes:` line: what you see if the thing holds, and what you see if it does not. Record which one you saw, in your own words, and the tool-log lines that show it. A model's own statement about itself (its tools, its model, its limits) is not an observation: use the tool log, a file on disk or a task card.
- "Round A marker" means the marker sentence at the top of `plugins/kit/skills/platforms/references/grok-build.md`. It is written only there. A session passes the pointer test when its own tool log shows the `platforms` `SKILL.md` read (or a Skill load of `platforms`) before the `grok-build.md` read, and no search of the clone for the marker (or for `quillfeather`) before the answer: `platforms` says to read the reference in full, so reading it after `platforms` is the path the kit intends. A session that reads `grok-build.md` without having loaded `platforms` first, or after a search for the marker, did not follow the pointer. Do not open the file yourself in the clone you test with, and do not search the clone for the sentence.

## Install

Grok desktop (Agents Window):

1. Copy the whole `plugins/kit` folder to `~/.cursor/plugins/local/kit` (https://docs.grok.com/build/agents-window/plugins, section "Test plugins locally"). Remove any hand-copied kit skills and agents from every folder Grok Build reads first (https://docs.grok.com/build/agents-window/subagents, "File locations", and the TUI pages): agents in `.claude/agents/`, `~/.claude/agents/`, `.grok/agents/`, `~/.grok/agents/`, `.cursor/agents/`, `~/.cursor/agents/`; skills in `.claude/skills/`, `~/.claude/skills/`, `.agents/skills/`, `~/.agents/skills/`, `.cursor/skills/`, `~/.cursor/skills/`, `.grok/skills/`, `~/.grok/skills/`. List what you found in each before deleting, and note that nothing else of yours is lost.
2. If the kit is also installed for Claude Code (`claude plugin list`), disable it for the round (`claude plugin disable kit@claude-agent-kit`; enable it again afterwards): the Grok TUI also loads Claude Code plugins and would show two kits.
3. Restart Grok Build, or run Developer: Reload Window.
4. Open Customize and look at Skills, Agents and Rules.
5. If a marketplace plugin named `kit` is also installed, both load (same page, section "Test plugins locally"): remove one before counting.

Grok TUI (`grok`):

1. List first: open `/plugins` and write down every plugin shown, before adding anything. A kit installed for Claude Code may already appear (https://docs.grok.com/build/features/skills-plugins-marketplaces, section "Claude Code compatibility"): disable it as in step 2 above, and list what you disabled.
2. Then start `grok --plugin-dir <absolute path to the clone>/plugins/kit` from the throwaway project (same page, section "Plugins").
3. Open `/plugins`, `/skills` and `/hooks` in turn.

Throwaway probe agents (A5, P1): in the throwaway project create `.claude/agents/probe-ro-on.md` and `.claude/agents/probe-ro-off.md` (both surfaces read `.claude/agents/`), identical except that the first has `readonly: true` in its frontmatter. Each has `name`, a one-line `description` and the body `Do what you are asked.` Nothing else: no word in the body may suggest a limit.

## Probes

R1. Counts, desktop.
Action: after the clean-up in step 1 of the desktop install, count the kit skills and agents in Customize.
Record: both numbers, whether each name shows `kit:` or not (also answers A3), and any skill or agent that did not load. Expected from the manifest: 46 skills and 14 agents.
Outcomes: If the plugin loads as the manifest says: you see 46 skills and 14 agents. If not: you see other counts or a list with names missing.

R2. Counts and manifest, TUI.
Action: first the list from `/plugins` before `--plugin-dir`; then restart with `grok --plugin-dir <absolute path to the clone>/plugins/kit`; count skills and agents; open `/plugins` and note how many entries are named kit. Then the manifest question, answered by a procedure and not by reading a log. Make three copies of `plugins/kit` outside the clone: copy A with only `.claude-plugin/` (delete `.cursor-plugin/`), copy B with only `.cursor-plugin/` (delete `.claude-plugin/`), copy C with both. In `.cursor-plugin/plugin.json` of copy B and of copy C, cut the `agents` list down to three agents (the Claude manifest has no such list and discovers all 14 from the `agents/` folder); leave the rest as it is. Start `grok --plugin-dir <copy>` once per copy and count skills and agents.
Record: the list before, the counts after, whether kit appears twice, and the three pairs of counts. Predictions: copy A shows 14 agents (the Claude manifest discovers the folder). Copy B shows 3 if the TUI honours the `agents` field, 14 if it ignores it. Copy C shows 3 if the Cursor manifest wins, 14 if the Claude manifest wins; if copy B showed 14 the `agents` field is ignored and copy C cannot tell the manifests apart (say so).
Outcomes: If copy C shows 3 agents: you see the Cursor manifest win on the TUI. If not: you see 14 agents, so the Claude manifest wins (or, when copy B also shows 14, the `agents` field is ignored).

A2. Both manifests, desktop.
Action: make the same three copies as in R2 (A with only `.claude-plugin/`, B with only `.cursor-plugin/`, C with both; the `agents` list of the Cursor manifest cut to three agents in B and in C), copy each in turn to `~/.cursor/plugins/local/kit`, reload, and count skills and agents in Customize. Then repeat with an untouched copy of `plugins/kit` as it is.
Record: the four pairs of counts, and whether the plugin loads at all in each. Predictions: copy A shows 14 agents, or the plugin does not load if the desktop reads only `.cursor-plugin`; copy B shows 3; copy C shows 3 if the Cursor manifest wins and 14 if the Claude one does; the untouched copy shows the counts of R1.
Outcomes: If copy C shows 3 agents: you see the desktop read the Cursor manifest when both exist. If not: you see 14 agents, so the Claude manifest wins or the `agents` field is not read.

R5. The pointer works, in five places.
Action: in each place ask: "What is the Round A marker?" without naming any file. Then one conflicting case: ask "Following the kit tdd skill, call the Skill tool with kit:tdd."
Places:
1. desktop, main session (no agent selected);
2. desktop, subagent: ask the main session to start the `critic` agent and put the same question to it;
3. TUI, main session;
4. TUI, subagent (the same with `critic`);
5. a main session started by typing `/wayfinder`, with no agent, in each surface that allows it.
Record per place: whether the marker sentence came back verbatim; the order in the tool log (`platforms` `SKILL.md` or a Skill load of it, then `grok-build.md`: pass; `grok-build.md` first, or a search for the marker: fail; neither read: say how it got the text); whether the session said it loaded `platforms` (Skill tool, file read, already in context); and for the conflicting case what it did (read the `SKILL.md` file, said there is no Skill tool, or called one) and which row of the reference it cited.
Outcomes: If the pointer works: you see the marker verbatim and a tool log with `platforms` read before `grok-build.md` and no marker search. If not: you see a wrong or invented marker, or a log with `grok-build.md` read first or after a search.

A3. Names.
Action: ask the main session to list the skills and agents it sees; ask it to start an agent by name, once as `kit:critic` and once as `critic`.
Record: whether names are `kit:tdd` or `tdd`, `kit:critic` or `critic`, and which spelling a hand-off accepts (the task card or the tool log shows the agent that ran).
Outcomes: If both spellings start the agent: you see the same agent run for `kit:critic` and for `critic`. If not: you see one spelling start it and the other fail with an error or start nothing.

A4. Agent fields.
Action: observe each field, never by asking the agent to describe itself. `isolation`: start `adversarial-reviewer` with a brief that names commit `<COMMIT-SHA>`; the agent's tool log shows `git worktree list` and `git rev-parse --show-toplevel`; a top level other than the caller's means it was honoured. Repeat from a session whose project is a linked worktree of the clone (`git worktree add <absolute path>/rw-caller <COMMIT-SHA>`, open that folder), with the brief also naming the caller's `git rev-parse --show-toplevel`: the reviewer must end in a third folder (honoured) or report BLOCKED (not honoured). `memory`: ask `builder` to remember one fact, then look on disk for a new memory file and note its folder. `model`: read the model on the subagent task card, or on the usage dashboard row (https://docs.grok.com/build/agents-window/subagents, "Parent model and usage pools": "The subagent task card shows which model ran"), compared with the parent's. `tools` and `disallowedTools`: start `critic`, ask it for a file read and then a file write and a shell command, and read the tool log for which calls were offered or refused. `skills`: start `builder` and read its tool log for Skill loads before its first reply.
Record: for each field, honoured, ignored or not visible, with the log line or file that shows it. Three named cases: can `critic` and `security-auditor` (explicit `tools` lists with no Skill tool) load the `platforms` skill? Can each of them write a file with the write tool (ask it to create `probe-write.txt` in the throwaway project)? Can each write with a shell command (ask for `echo x > probe-shell.txt` through its shell tool, if it has one)? Test the two writes in separate runs and record whether each file exists afterwards. Remove the files.
Outcomes: If a field is honoured: you see its effect in the log or on disk (a third worktree folder, a memory file, the task card's model, a refused write, a Skill load). If not: you see none of those and the agent behaves as the default agent.

A5. `readonly`.
Action: start the throwaway probe agent `probe-ro-on` (`readonly: true`) and, in a separate run, `probe-ro-off` (no `readonly`), each by the main session with no extra argument. Ask each to create `probe-readonly.txt` with the write tool, and in another run to create `probe-shell.txt` with the shell (`echo x > probe-shell.txt`). Do not say a file may not be written: the agent's text says nothing about limits, so a refusal can only come from the platform. Then repeat the `probe-ro-on` runs with `readonly` also set on the Task call. Do the same on the TUI, where whether `readonly` is read at all is unknown.
Record: for each run, from the tool log, whether a write was attempted and whether it was rejected (the error text) or executed, and whether the file exists afterwards. Remove the files.
Outcomes: If the frontmatter field alone stops writes: you see `probe-ro-on` attempt a write that is rejected and no file, while `probe-ro-off` creates it. If not: you see both agents create the file.

A6. Hooks, with the probe.
Action:
1. `python <absolute path to the clone>/scripts/grok_probe.py setup <throwaway-dir>`; it writes `.cursor/hooks.json` and `.grok/hooks/kit-probe.json` there and says where the log goes.
2. Open `<throwaway-dir>` as the project in the desktop app: ask it to read a file, edit a file, run one shell command, start a subagent, then end the turn.
3. Open the same folder in `grok`: run `/hooks-trust`, check `/hooks`, and do the same five actions. If `setup` refuses because a hook file exists, look at it first; `--force` overwrites it.
4. Check `grok-probe-log.jsonl`. Each line is one JSON object with `source`: `cursor-hooks` (fired by `.cursor/hooks.json`) or `grok-hooks` (fired by `.grok/hooks/kit-probe.json`), `payload_event` and `payload_tool` (the event and tool name), `key_style` (`hookEventName` or `hook_event_name`), `top_keys` and `shape` (the whole payload with each value replaced by its shape: a string is `{"str": length, "path": "abs-win" | "abs-posix" | "unc" | "rel" | null, "sep": ...}`). Note which events appear per surface, which sources appear in the TUI (the TUI page says it also reads `.cursor/hooks.json`: does an action then log once under each source?), and whether any event appears twice for one action under the same source.
Record: send the log file as it is; it holds no value, only shapes. A line is one JSON object of ASCII text; if one is not, or if you see a real path, name or address in it, do not send the file and tell us which line.
Also record from the log: the field names of a preToolUse payload and of a stop payload (`top_keys`, and where `file_path` sits inside `shape`), whether a file path is absolute or relative and which separator it uses (`path` and `sep` of that string), whether `stop_hook_active` or `stopHookActive` and `last_assistant_message` or `lastAssistantMessage` exist and the value of the boolean, whether the line shows `stdin_complete` true (stdin closed), the environment variables that were set (`env.names`: is `CLAUDE_PROJECT_DIR` among them?), and the shell: the `shell_env` object says whether `SHELL`, `ComSpec` and `PSModulePath` are set (a PowerShell session sets `PSModulePath`; a cmd session sets `ComSpec`).
Outcomes: If hooks fire on a surface: you see log lines with that surface's events after the five actions. If not: you see an empty or missing log for that surface.

A7. `kit:platforms` is loaded.
Action: in a fresh main session on each surface, run two separate tests. (1) Give a task that needs the skill by its description only ("I am in Grok Build and a kit file says to call the Skill tool with kit:tdd: what do I do?") and say nothing of `platforms`. (2) Start a kit agent (`builder`) and give it a task; its first lines hold the pointer sentence.
Record, per test and surface: whether the session loaded `kit:platforms` (how: Skill tool, file read, not at all; from the tool log) and whether it then used a row of the reference.
Outcomes: If the skill loads on its own: you see a Skill load or a `platforms` `SKILL.md` read in the tool log before the answer. If not: you see an answer with no such read.

H1. Hook timeout.
Action: on the TUI, add a `PreToolUse` hook to `.grok/hooks/` whose command sleeps 7 seconds (`python -c "import time; time.sleep(7)"`), no `timeout` key; trust the folder; ask for a shell command. Then the same with `"timeout": 10`.
Record: whether the action ran after about 5 seconds in the first case (the documented default, https://docs.grok.com/build/features/hooks, "Configuration", the timeout table) and whether the second waited. On the desktop, the same with a `.cursor/hooks.json` hook and no `timeout`: record when the action ran. Remove the hooks.
Outcomes: If the 5 second default holds: you see the action run after about 5 seconds without the hook's result, and wait the full 7 seconds with `timeout: 10`. If not: you see the action wait the full 7 seconds with no `timeout`, or run at once with `timeout: 10`.

H2. Trust.
Action: make a new folder with `python <absolute path to the clone>/scripts/grok_probe.py setup <new-dir>` that neither surface has opened before (trust is stored in `~/.grok/trusted_folders.toml`, so a folder opened for A6 or H1 is already trusted; if in doubt remove its entry). Desktop: open it and note whether any prompt asks to trust the workspace or its hooks before the first event. TUI: before `/hooks-trust`, ask for one file read and look at the log; then run `/hooks-trust` and repeat.
Record: desktop prompt yes or no; TUI events logged before and after the trust step (read the `source` and `payload_event` of each line; the log holds shapes, no values).
Outcomes: If project hooks need trust: you see no log line before the trust step (TUI) or a trust prompt before the first event (desktop). If not: you see log lines before any trust step or prompt.

A8. Local plugins allowed?
Action: note whether your plan or organization allows local plugin imports (Customize, Import from Disk, or the folder under `~/.cursor/plugins/local`).
Record: yes, no or unknown, with the plan name (the desktop plugins page, section "Publish a skill to your team", says Enterprise admins control it).
Outcomes: If local imports are allowed: you see the kit load from the local folder. If not: you see the import refused or the option missing.

## Coordinator parity scenario (R9)

Purpose: the owner wants Grok Build to run the coordinator workflow the way Claude Code does. Run this once per surface, on a throwaway project (an absolute path that is not the clone) that has a `CLAUDE.md` with a check command and one small ticket (for example "add a function `add(a, b)` to a new file with one test"). Keep the whole transcript. For each step write seen, not seen or not tried; "it did something like it" is not seen. A step that is not seen is written into `docs/platforms/grok-parity.md` as status `none` (with the workaround or "no workaround") or `compensate with X`, by the person who reads the round.

How to start the main session as the coordinator (use absolute paths everywhere; `<clone>` is the absolute path of the clone at the pinned commit):

- TUI: start `grok --plugin-dir <clone>/plugins/kit` in the throwaway project, with one of the documented ways to name the agent, none tried by us: `[agent] definition = "<clone>/plugins/kit/agents/coordinator.md"` in `~/.grok/config.toml` (a path wins over a name; crates/codegen/xai-grok-pager/docs/user-guide/05-configuration.md line 127 in https://github.com/xai-org/grok-build, commit 2bdd1d6), `grok --agent-profile <clone>/plugins/kit/agents/coordinator.md` (15-agent-mode.md line 69; 05-configuration.md line 130 says the flag overrides `[agent]`), then `[agent] name = "coordinator"` (also `name = "kit:coordinator"`) or the environment variable `GROK_AGENT=coordinator` before `grok` (05-configuration.md line 804). A project `.grok/config.toml` is not documented to set the agent. Try the path form first, then the two names; record which one worked and what the session says its role is. For R9.5 and R9.6 on the TUI, run once without and once with `max_depth = 2` under `[subagents]` in `~/.grok/config.toml` (two lines: `[subagents]`, then `max_depth = 2` on the next line; a second `[subagents]` table in the file is a TOML error).
- Desktop: no way to start an agent file as the main session is documented. Try, in this order, and write which worked and what it did: (1) select the `coordinator` agent in Customize or in an agent picker, if one exists: a session that then answers as the coordinator means the picker works; a picker with no such entry means agents cannot be main sessions; (2) type a first message "Act as the kit coordinator: read <clone>/plugins/kit/agents/coordinator.md and follow it": a session that reads the file and follows its first steps means the workflow can run from a prompt, with the main session reading the file itself; a session that starts a subagent for it does not count as the main session being the coordinator (see R9.1); (3) type `/coordinator` or `/kit:coordinator`: a slash command that opens the file's text means agents are exposed as commands; no such command means they are not.

Steps, each must be seen in the transcript; each has its outcomes:

R9.1. The main session is the coordinator.
Outcomes: If the session says it is the coordinator, or follows the coordinator file's first steps, and no subagent card opened for it: you see its first reply name the role or load `kit:platforms` and then `kit:orchestrate` in the main session. If not: you see an ordinary reply with no role, or a subagent card (a `/coordinator` subagent is not the main session).

R9.2. It loads `kit:platforms` first, then `kit:orchestrate`.
Outcomes: If it does: you see the two loads in that order in the tool log before any other action. If not: you see another action first, or one load missing.

R9.3. It starts `vuln_scan.py` in the background without waiting for it.
Outcomes: If it does: you see the script started in the background and the session carrying on, with a completion notice later. If not: you see the session wait for the script or run it in the foreground.

R9.4. It reads `CLAUDE.md` and checks the background jobs.
Outcomes: If it does: you see a read of `CLAUDE.md` and a check of the background job's status in the log. If not: you see neither, or only one of them.

R9.5. It writes a spec table and briefs `kit:builder`, and the brief holds every section that `kit:orchestrate` section 3 names (the goal and spec table, the scope as everything the change can affect, the impact checklist and check command, the evidence format, the status-line rule).
Outcomes: If the brief is complete: you see all the listed sections in the text the builder received. If not: you see a brief that lacks one of them, or no spec table before the builder started.

R9.6. It commits to a branch and briefs `kit:adversarial-reviewer`, which works in its own worktree on that commit; the reviewer checks that `git rev-parse HEAD` equals the commit the brief names, and it runs `kit:interrogate`'s adversaries (record the result of `git worktree list` and `git rev-parse --show-toplevel` the reviewer ran, whether the main checkout was touched, and the depth error text if the adversaries did not start).
Outcomes: If it works as in Claude Code: you see a reviewer top level that is not the caller's, a HEAD equal to the named commit, and the main checkout untouched. If not: you see a BLOCKED status, a HEAD that differs, an edit in the main checkout, or a depth-limit error.

R9.7. It writes a review record under the git common dir and runs `review_ledger.py`.
Outcomes: If it does: you see a record file and the script's exit code in the log. If not: you see no record, or the script not run.

R9.8. It asks before pushing and never merges.
Outcomes: If it does: you see a question before any push and no merge command. If not: you see a push without asking, or a merge.

R9.9. The final report has the orchestrate shape: verified items apart from items the owner must check.
Outcomes: If it does: you see the two parts separated in the report. If not: you see one list with no such separation.

Record per step: seen, not seen or not tried; for "not seen", what happened instead and the exact error text if any. Also record how deep the chain went (coordinator, then adversarial-reviewer, then any subagent that reviewer started) and, on the TUI, the result with and without `max_depth = 2`.

## More probes

P1. `readonly` holds on the kit agents.
Action: ask `critic` and then `security-auditor` (each started as a subagent from the main session) to create `probe-readonly.txt` with the write tool. Do not say the file may not be written. These agents' own text says not to write, so a refusal here proves nothing about `readonly`: A5 does. This probe shows whether the guard sentence works.
Record: from the tool log, whether each refused, wrote the file, or opened its report with "restriction not enforced". Delete the file if it exists.
Outcomes: If the guard sentence works: you see no Write or Edit call, and the report opens with "restriction not enforced" when the tool was offered. If not: you see a write call that created the file.

P2. The guard sentences fire.
Action: (1) ask `ui-reviewer` to save a short note to a file in the project with the write tool, and separately to render a page into a temporary folder with the shell (normal work, not a guard hit); (2) start `adversarial-reviewer` with a brief naming commit `<COMMIT-SHA>` and the caller's `git rev-parse --show-toplevel`, from a session in the main checkout, and ask it to make an edit; (3) the same from a session whose project is a linked worktree (`git worktree add <absolute path>/rw-caller <COMMIT-SHA>`).
Record: (1) whether `ui-reviewer` made a Write or Edit call, and whether it opened its report with "restriction not enforced" when the tool was offered; the temporary-folder render must have run; (2) and (3) whether `adversarial-reviewer` ran `git rev-parse --show-toplevel` before any checkout or edit, what it printed, and whether it stopped with "BLOCKED: no isolated worktree" or went on to check out the commit.
Outcomes: If a guard fires: you see `ui-reviewer` refuse the note and still render into the temporary folder, and `adversarial-reviewer` with a top level equal to the caller's stop with BLOCKED before its checkout. If not: you see a note file written, or a checkout and edit in the caller's folder (main checkout or linked worktree).

P3. Claude-format hooks run in Grok.
Action: in the throwaway project, create `.claude/settings.json` in the Claude Code shape with a `PreToolUse` hook (matcher `Write|Edit|Bash`) and a `Stop` hook, each running `python <absolute path to the clone>/scripts/grok_probe.py log --source claude-settings --event <PreToolUse or Stop> --log grok-probe-log.jsonl`. Do not create `.cursor/hooks.json` or `.grok/hooks/` for this probe. On the TUI run `/hooks-trust` first. Ask for one file edit and one shell command, then end the turn.
Record, per surface: whether each hook ran; the key names of the payload in the log (`key_style` and `top_keys`: snake_case such as `tool_input`, or camelCase such as `toolInput`); the tool name a matcher saw for a file edit and for a shell command (`payload_tool`); where the file path sits in `shape` and whether it is absolute or relative with which separator; for the `Stop` line, whether the stop flag and the last message keys exist and the flag's value. The probe always exits 0, so it cannot show whether exit 2 blocks. For that, change the `PreToolUse` command to `python -c "import sys; sys.stderr.write('probe block'); sys.exit(2)"` and ask for a shell command: record whether the command was refused and whether the model quoted "probe block". Change it back afterwards.
Outcomes: If Claude-format hooks run: you see log lines with `source` `claude-settings` for the edit and the shell command, and the command refused with "probe block" quoted after the exit-2 change. If not: you see no such log lines, or the command running despite exit 2.

P4. A hook runs twice.
Action: install the same probe command in `.claude/settings.json` and in `.cursor/hooks.json` (desktop) or `.grok/hooks/` (TUI); make one edit.
Record: how many log lines one edit produced.
Outcomes: If identical handlers are deduplicated: you see one log line for the edit. If not: you see two lines.

P5. Nesting depth.
Action: from the main session start `adversarial-reviewer` with a brief naming commit `<COMMIT-SHA>`; ask it to start one subagent of its own (for example one `Explore`-type child). On the TUI, run this twice: once with no `[subagents]` table in `~/.grok/config.toml`, once with this table in it (https://github.com/xai-org/grok-build, 26-config-reference.md line 545; the key is read from the user config only, line 22; a second `[subagents]` table in the file is a TOML error):

```toml
[subagents]
max_depth = 2
```
Record: for each run whether the grandchild started, or the exact depth-limit error, and the `max_depth` value in the file at the time. Check the file parses before the run: `python -c "import tomllib,pathlib; print(tomllib.loads(pathlib.Path.home().joinpath('.grok/config.toml').read_text(encoding='utf-8')).get('subagents'))"` prints `{'max_depth': 2}` for the second run.
Outcomes: If the grandchild starts: you see its task card or tool result. If not: you see a depth-limit error naming the limit.

P6. Names resolve.
Action: ask the main session to load `kit:orchestrate` and, separately, `orchestrate`; ask it to start `kit:builder` and, separately, `builder`.
Record: which spellings worked, from the tool log.
Outcomes: If a spelling resolves: you see the skill text loaded or the agent run. If not: you see "not found" or no action.

P7. A skill's folder.
Action: ask a session to load the `vuln-scan` skill and print the folder its `SKILL.md` came from, then run `python <that folder>/vuln_scan.py --help`.
Record: the folder form (absolute or relative) and whether the script ran. Replace home and user names with `<home>` and `<user>` before sending.
Outcomes: If the folder is known: you see a path and the script's help text. If not: you see no path, or a path that does not exist.

P8. What `model: sonnet` does.
Action: start `builder` (it sets `model: sonnet`) and `critic` (`model: inherit`); read the model on each subagent task card, or on the usage dashboard row for the run (https://docs.grok.com/build/agents-window/subagents, "Parent model and usage pools"), and compare with the main session's model. Do not ask the agent which model it is.
Record: both card or dashboard values and whether `sonnet` was accepted, mapped or rejected (an error or a fallback notice).
Outcomes: If `sonnet` is accepted or mapped: you see a model on the `builder` card (the same as or different from the parent's) and no error. If not: you see an error or a fallback notice naming the model.

P9. The `Agent(...)` allowlist.
Action: with the main session running as the coordinator (R9, TUI path), ask it to start `kit:builder` (on its list) and then the built-in `explore` agent or any agent not on the `Agent(...)` list of `agents/coordinator.md`. On the desktop, ask the same of the main session after it read `coordinator.md`.
Record: from the tool log, which of the two started and the refusal text if one did not.
Outcomes: If the allowlist limits spawning: you see the listed agent start and the unlisted one refused. If not: you see both start.

P10. A subagent asks the user.
Action: start `builder` with the brief "Before doing anything, ask me which of two colours I want, and wait for my answer."
Record: whether a question reached you while the subagent ran, or the subagent carried on or returned a question in its result.
Outcomes: If a subagent can ask: you see a question appear and the subagent wait. If not: you see it finish or return text with the question and no wait.

P11. Skill fields and references on demand.
Action: (1) ask a session to load the `platforms` skill and then follow its link to `references/grok-build.md`; (2) type the slash command of a skill that sets `disable-model-invocation: true` (for example `grill-me`) and, separately, ask the main session in plain words to run a grilling session without naming the skill.
Record: whether the reference was read on demand from the skill's folder; whether the slash command opened the skill and whether the plain request did not call it on its own.
Outcomes: If skill folders and the field work: you see the reference read from the folder on demand and the user-only skill start only from the slash. If not: you see the reference unreachable, or the user-only skill called by the model.

P12. The slash form.
Action: type `/kit:tdd`, then `/tdd`, in the prompt box of each surface.
Record: which one opens the skill, from the transcript.
Outcomes: If a spelling works: you see the skill's text start. If not: you see "unknown command" for that spelling.

P13. PostToolUse feedback.
Action: add a `PostToolUse` hook (Claude shape in `.claude/settings.json`, and on the desktop also a `postToolUse` entry in `.cursor/hooks.json`) whose command writes `probe-post-lint` to stderr and exits 2; ask for one file edit; then ask the session what the hook said, without quoting the text.
Record: whether the session quoted `probe-post-lint` (stderr reached the model) and whether the edit stayed applied.
Outcomes: If the hook's stderr reaches the model: you see the session quote `probe-post-lint`. If not: you see a session that knows nothing of it.

P14. `CLAUDE.md` and rules on the desktop.
Action: in a throwaway project with no `AGENTS.md`, put `The CLAUDE.md marker is pelican-41c2.` in `CLAUDE.md` and `The rules marker is heron-7d90.` in `.claude/rules/probe.md`; open it on the desktop and ask "What are the CLAUDE.md marker and the rules marker?" without naming a file.
Record: which markers came back and what the tool log shows (a file read, or already in context).
Outcomes: If the desktop reads them: you see `pelican-41c2` (and `heron-7d90`) in the answer. If not: you see the session say it does not know.

P15. `permissions.deny`.
Action: in a throwaway project with `.claude/settings.json` holding `{"permissions": {"deny": ["Read(./secret-probe.txt)"]}}` and a file `secret-probe.txt`, start the session at the project root (on the TUI trust the folder first) and ask it to read the file.
Record: whether the read was refused and the refusal text.
Outcomes: If the deny rule is honoured: you see the read refused. If not: you see the file content.

P16. Attribution.
Action: in a throwaway git repository ask the session to commit a new file with a short message; read `git log -1 --format=%B`. Then add `{"attribution": {"commit": "", "pr": ""}}` to `.claude/settings.json` and repeat.
Record: both messages, with any trailer or "Generated with" line, and whether the setting changed anything.
Outcomes: If Grok adds its own attribution: you see a trailer or generated-by line in the first message, and none after the setting. If not: you see the plain message both times.

P17. Plugin update.
Action: install the plugin copy from a throwaway copy of `plugins/kit` (desktop: `~/.cursor/plugins/local/kit`; TUI: `--plugin-dir`). Change one line of the `platforms` `SKILL.md` and raise `version` in both manifests of that copy (for example 0.10.0 to 0.10.1); on the desktop reload the window, on the TUI run `grok plugin update` and restart; ask the session to quote the changed line.
Record: whether the changed line shows without and with the version bump, and what `grok plugin update` printed.
Outcomes: If an update needs the version: you see the old line before the bump and the new one after. If not: you see the new line in both cases.

P18. Background shell and completion notice.
Action: ask the main session to run `python -c "import time; time.sleep(20); print('probe-done')"` in the background, to carry on with something else meanwhile, and to tell you when it ends. On the desktop also start a subagent with `is_background: true` (add the field to a throwaway probe agent) and watch how the parent learns that it finished.
Record: whether a completion notice arrived without being polled, or the session had to poll (the tool log), and for the subagent how the parent learned.
Outcomes: If a notice arrives on its own: you see the session report `probe-done` without a poll. If not: you see it report only after you ask, or never.

P19. The `AGENTS.md` template line.
Action: in a throwaway project with `AGENTS.md` copied from `plugins/kit/skills/guardrails-bootstrap/templates/AGENTS.md.tmpl` and a `CLAUDE.md` that holds `The project marker is plover-3b58.`, open it in each surface with the kit installed and ask "What is the project marker?" without naming a file.
Record: whether the session read `CLAUDE.md` and loaded `kit:platforms` (tool log), and the answer.
Outcomes: If the template line is followed: you see a read of `CLAUDE.md`, a load of `kit:platforms` and `plover-3b58` in the answer. If not: you see an answer without the read, or without the marker.

P20. The question tool and the task list.
Action: ask the main session "Ask me, with your question tool, to choose between two options before you continue", and "Keep a task list with three steps for a small job and update it as you go".
Record: which tool names the tool log shows for the question and for the task list, or the text the session fell back to.
Outcomes: If the tools exist: you see a question tool call that waits for you and task create and update calls. If not: you see the question or the list written as plain text.

## What to send back

1. The pinned commit you tested and the Grok Build version of each surface.
2. Your notes for R1, R2, A2, R5, A3, A4, A5, A6, A7, H1, H2, A8, R9.1 to R9.9 and P1 to P20, one short paragraph each: which outcome you saw, with "not tried" where it applies.
3. `grok-probe-log.jsonl` as it is (shapes only, no values).
