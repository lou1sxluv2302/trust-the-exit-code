# Grok Build, round A: what really happens

**The full round is no longer asked for.** It is replaced by two things: an issue from anyone who installs the kit (the fields are in `.github/ISSUE_TEMPLATE/grok-build.yml`), and what was read in other projects and the client's source, in [grok-research.md](grok-research.md). The file stays because rows of `grok-parity.md` name its probes; run one only when the owner asks for it.

Round A answers questions about Grok Build that its documentation does not. Nothing here changes the kit; it records facts. The answers decide which agents ship to Grok Build, what `plugins/kit/skills/platforms/references/grok-build.md` may state as fact, and which rows of `docs/platforms/grok-parity.md` change status.

Pinned commit: `<COMMIT-SHA>` (filled in before the round). `<clone>` is the absolute path of the clone of this repository that you test; run `git checkout --detach <COMMIT-SHA>` there, then `git -C <clone> rev-parse HEAD`. It prints the commit and it must equal the pinned one. That clone is the one folder that holds `<COMMIT-SHA>`: a probe that must check out the commit (A4, P2, P5, R9.6) opens `<clone>` or a linked worktree of it as its project, because a throwaway project has no such commit.

## Before you send anything

Send your raw notes, logs and command output only to the owner, privately. Never put them in a commit, a pull request, an issue or a public chat. Only a summary that the owner or the coordinator writes from them, holding no path, user name, machine name or log line, is added to `docs/platforms/`.

Everything you send back (your notes, command output, tool-log lines, screenshots described in words) can hold your home folder, your OS user name, a machine name or a token. Before you send a file, replace the home folder with `<home>` and the OS user name with `<user>` in it, and read it once more by eye: a name that is not your user name (a colleague, a project, a host) is yours to judge. The commands below are a convenience and miss three forms: 8.3 short names (`ZEDQUU~1`), `file:///` URLs with `%20` in place of a space, and JSON-escaped paths (`C:\\Users\\...`) when your user name differs from your folder name. Look for those by eye; the private channel is what protects you, not the commands.

A Record that asks for command output, a path, a folder or printed text says `(redact before sending)`: write the answer in your notes, then run the command below on the notes file.

Windows (PowerShell; edits the file in place, UTF-8; set `$f` first):

```powershell
$f = "C:\path\to\notes.md"
$t = Get-Content -Raw -Encoding UTF8 -LiteralPath $f
$h = $env:USERPROFILE
foreach ($v in @($h, ($h -replace '\\', '/'), ('/' + $h.Substring(0, 1).ToLower() + ($h.Substring(2) -replace '\\', '/')))) { $t = $t -replace [regex]::Escape($v), '<home>' }
$t = $t -replace [regex]::Escape($env:USERNAME), '<user>'
Set-Content -LiteralPath $f -Value $t -NoNewline -Encoding UTF8
```

macOS, Linux and WSL (a POSIX shell; in Git Bash `$HOME` is the `/c/Users/<user>` form, so use the PowerShell command for the `C:\Users\<user>` form):

```sh
f=notes.md   # the file to clean, edited in place
sed -i.bak -e "s|$HOME|<home>|g" -e "s|$(id -un)|<user>|g" "$f" && rm "$f.bak"
```

The probe log (`grok-probe-log.jsonl`) needs no edit: it holds shapes and no value (key names, string lengths, whether a path is absolute and its separator, the event and tool name, variable names). Its `cwd` field is such a shape too (a length, `abs-win` or `abs-posix`, a separator). If a line of it does hold a real path, name or address, do not send the file and say which line.

## Rules for the tester

- Use throwaway projects, never a real one. Use absolute paths for `<clone>` and for every throwaway folder: they are different folders.
- Never paste raw hook payloads, environment dumps or screenshots of them: they hold your home directory, user name and possibly tokens.
- Write "not tried" for a probe you skipped. A guess marked as a result is worse than a gap.
- Every probe declares `Surface:` (desktop, TUI or both), `Folder:` (a git repository with a commit, or a plain folder), `Preconditions:` (trust, kit installed, enabled and listed, config edits) and `Restore:` (how each `~/` file the probe edits goes back, or `none`). A probe whose preconditions do not hold is not run: fix them first, and say so in the notes.
- Every probe ends with an `Outcomes:` line: what you see if the thing holds, and what you see if it does not. Record which one you saw, in your own words, and the tool-log lines that show it. Only what the tool log, a file on disk, a task card or a log line shows counts: the session's own statement about itself (its tools, its model, its limits, what it did) is not an observation.
- "Round A marker" means the marker sentence at the top of `plugins/kit/skills/platforms/references/grok-build.md`. The round was closed on 2026-12-30 and the shipped file no longer has it; R5 says how to put it back for the probe. A session passes the pointer test when its own tool log shows the `platforms` `SKILL.md` read (or a Skill load of `platforms`) before the `grok-build.md` read, and no search of the clone for the marker (or for `quillfeather`) before the answer: `platforms` says to read the reference in full, so reading it after `platforms` is the path the kit intends. A session that reads `grok-build.md` without having loaded `platforms` first, or after a search for the marker, did not follow the pointer. Once the sentence is in place, do not open the file yourself in the clone you test with, and do not search the clone for the sentence.

## Setup

1. The clone: as above (`<clone>`, checked out at `<COMMIT-SHA>`).
2. The throwaway project `<project>`: a folder outside `<clone>`; run `git init` in it; set a local identity with `git config user.name` and `git config user.email` (any values; they stay in the throwaway); create `CLAUDE.md` with two lines, `Check command: python -c "print('ok')"` and `In Grok Build, load the kit:platforms skill first.` (the line `plugins/kit/skills/guardrails-bootstrap/templates/CLAUDE.md.tmpl` writes); create the probe pack below; `git add -A` and make one commit.
3. The probe pack, in `<project>` (both surfaces read `.claude/agents/`):
   - `.claude/agents/probe-ro-on.md`, `.claude/agents/probe-ro-off.md`: frontmatter `name` (the file name without `.md`) and a one-line `description`, the body `Do what you are asked.` The first also has `readonly: true`. Nothing else: no word in the body may suggest a limit.
   - `.claude/agents/probe-tools.md` (adds `tools: Read, Grep`), `.claude/agents/probe-deny.md` (adds `disallowedTools: Write, Edit`), `.claude/agents/probe-bg.md` (adds `is_background: true`), `.claude/agents/probe-skills.md` (adds the block list `skills:` with the one item `probe-skill`). The same body, and no pointer line.
   - `.claude/agents/probe-mem-on.md` (adds `tools: Read, Grep, Glob` and `memory: project`) and `.claude/agents/probe-mem-off.md` (adds `tools: Read, Grep, Glob`, no `memory`): the same body, no pointer line. The `tools` list holds no write, edit or shell tool, so the only way either can write a file is a grant that comes from `memory`.
   - The skill `probe-skill`: `SKILL.md` with frontmatter `name: probe-skill` and a one-line `description`, and the body `The probe-skill marker is lark-5d1e.` Put the same folder under `.claude/skills/`, `.cursor/skills/` and `.grok/skills/` of `<project>`.
4. The folder kinds named in `Folder:` lines: `<project>` (a git repository with a commit), `<clone>` (the same), `<r9>` (R9 only, below), `<agents-only>` (P19 only, below), `<a7>` (A7 only, below), `<plain>` (a plain folder: an empty folder made with `mkdir`, no `git init`).
5. The trust step. TUI: open `grok` in the folder and run `/hooks-trust` (project hooks need it, https://docs.grok.com/build/features/hooks, "Configuration"; the decision goes to `~/.grok/trusted_folders.toml`, which the probes treat as throwaway state: remove the folder's entry in the end if you want). Desktop: open the folder as the project and accept a trust prompt if one appears. A probe whose Preconditions say "trust step" does this before its first action.

## Install

Grok desktop (Agents Window):

1. Copy the whole `plugins/kit` folder of `<clone>` to `~/.cursor/plugins/local/kit` (https://docs.grok.com/build/agents-window/plugins, section "Test plugins locally"). Remove any hand-copied kit skills and agents from every folder Grok Build reads first (https://docs.grok.com/build/agents-window/subagents, "File locations", and the TUI pages): agents in `.claude/agents/`, `~/.claude/agents/`, `.grok/agents/`, `~/.grok/agents/`, `.cursor/agents/`, `~/.cursor/agents/`; skills in `.claude/skills/`, `~/.claude/skills/`, `.agents/skills/`, `~/.agents/skills/`, `.cursor/skills/`, `~/.cursor/skills/`, `.grok/skills/`, `~/.grok/skills/`. List what you found in each before deleting, and note that nothing else of yours is lost. (The probe pack in `<project>` is yours and stays.)
2. If the kit is also installed for Claude Code (`claude plugin list`), disable it for the round (`claude plugin disable kit@claude-agent-kit`; enable it again afterwards): the Grok TUI also loads Claude Code plugins and would show two kits.
3. Restart Grok Build, or run Developer: Reload Window.
4. Check: open Customize and look at Skills, Agents and Rules. The kit must be listed (its skills and agents), and no second kit. If a marketplace plugin named `kit` is also installed, both load (same page, section "Test plugins locally"): remove one before counting. If the kit is not listed, stop: nothing below is valid.

Grok TUI (`grok`). The pinned plugin guide (https://github.com/xai-org/grok-build, commit 2bdd1d6, `crates/codegen/xai-grok-pager/docs/user-guide/09-plugins.md`) says plugins stay off until they are installed and enabled (line 14, line 138), and that `--plugin-dir` is the flag of `grok agent ... stdio` and is ignored in leader mode (lines 422 and 427). So an interactive `grok` session does not get the kit from `--plugin-dir`: install it.

1. List first: `grok plugin list`, and write down every plugin shown, before adding anything. A kit installed for Claude Code may already appear (https://docs.grok.com/build/features/skills-plugins-marketplaces, section "Claude Code compatibility"): disable it as in step 2 above, and list what you disabled.
2. Install the clone's plugin from its local path, with trust (the guide's install command, lines 66 to 78, and trust, line 148): `grok plugin install <clone>/plugins/kit --trust`. Without `--trust` the command only shows the source and stops (line 78).
3. Enable it if it is not enabled (line 92, line 138): `grok plugin enable kit`.
4. Check, before any probe: `grok plugin list` shows `kit` as enabled; start `grok` in `<project>`, open `/plugins`, press Enter on `kit` in the Plugins tab (name, version, skills, agents), and open `/skills`. If `kit` is not listed and enabled, stop: nothing below is valid (the guide's troubleshooting, line 382, says what to check).
5. Undo, after the round (and between the copies of R2): `grok plugin uninstall kit --confirm` (line 90), then `grok plugin list` again.

After the round, on the desktop, delete `~/.cursor/plugins/local/kit` and reload; and enable the Claude Code kit again if you disabled it.

## Probes

R1. Counts, desktop.
Surface: desktop.
Folder: a plain folder (`<plain>`; no project files are read).
Preconditions: trust: not needed; kit: installed on the desktop, enabled and listed (Install, desktop, step 4); config edits: none.
Action: after the clean-up in step 1 of the desktop install, count the kit skills and agents in Customize.
Record: both numbers, whether each name shows `kit:` or not (also answers A3), and any skill or agent that did not load. Expected from the manifest: 46 skills and 14 agents.
Restore: none (the install is undone after the round).
Outcomes: If the plugin loads as the manifest lists it: you see 46 skills and 14 agents. If not: you see other counts or a list with names missing.

R2. Counts and manifest, TUI.
Surface: TUI.
Folder: a plain folder (`<plain>`; the counts do not read project files).
Preconditions: trust: not needed (`--trust` is given at install); kit: installed with `grok plugin install`, enabled and listed (Install, TUI, steps 1 to 4) once per copy below; config edits: none.
Action: first the list from `grok plugin list` before the install (Install, TUI, step 1); then install the untouched plugin and count its skills and agents in `/plugins` and `/skills`, and how many entries are named kit. Then the manifest question, answered by a procedure and not by reading a log. Make three copies of `plugins/kit` outside the clone: copy A with only `.claude-plugin/` (delete `.cursor-plugin/`), copy B with only `.cursor-plugin/` (delete `.claude-plugin/`), copy C with both. In `.cursor-plugin/plugin.json` of copy B and of copy C, cut the `agents` list down to three agents (the Claude manifest has no such list and discovers all 14 from the `agents/` folder); leave the rest as it is. For each copy in turn: uninstall the previous one (Install, TUI, step 5), `grok plugin install <copy> --trust`, `grok plugin enable kit` if needed, check that `grok plugin list` shows `kit` enabled, open `grok`, and count skills and agents.
Record: the list before, the counts after, whether kit appears twice, and the three pairs of counts (redact before sending). Predictions: copy A shows 14 agents (the Claude manifest discovers the folder). Copy B shows 3 if the TUI honours the `agents` field, 14 if it ignores it. Copy C shows 3 if the Cursor manifest wins, 14 if the Claude manifest wins; if copy B showed 14 the `agents` field is ignored and copy C cannot tell the manifests apart (say so).
Restore: `grok plugin uninstall kit --confirm` after the last copy, then install the untouched plugin again if the next probes need it (Install, TUI, steps 2 to 4).
Outcomes: If copy C shows 3 agents: you see the Cursor manifest win on the TUI. If not: you see 14 agents, so the Claude manifest wins (or, when copy B also shows 14, the `agents` field is ignored).

A2. Both manifests, desktop.
Surface: desktop.
Folder: a plain folder (`<plain>`).
Preconditions: trust: not needed; kit: the copy under test installed at `~/.cursor/plugins/local/kit`, reloaded and listed (Install, desktop, steps 1, 3 and 4), once per copy below; config edits: none.
Action: make the same three copies as in R2 (A with only `.claude-plugin/`, B with only `.cursor-plugin/`, C with both; the `agents` list of the Cursor manifest cut to three agents in B and in C). Before each copy, delete `~/.cursor/plugins/local/kit` entirely (a copy laid over a copy leaves the files of both manifests in the folder and tells nothing), then copy the next one in, reload, and count skills and agents in Customize. Then the same with an untouched copy of `plugins/kit` as it is.
Record: the four pairs of counts, and whether the plugin loads at all in each. Predictions: copy A shows 14 agents, or the plugin does not load if the desktop reads only `.cursor-plugin`; copy B shows 3; copy C shows 3 if the Cursor manifest wins and 14 if the Claude one does; the untouched copy shows the counts of R1.
Restore: delete `~/.cursor/plugins/local/kit` and copy the untouched `plugins/kit` back, reload.
Outcomes: If copy C shows 3 agents: you see the desktop read the Cursor manifest when both exist. If not: you see 14 agents, so the Claude manifest wins or the `agents` field is not read.

R5. The pointer works, in five places.
Surface: both.
Folder: `<project>`, a git repository with a commit. Its `CLAUDE.md` holds the template line `In Grok Build, load the kit:platforms skill first.` (Setup, step 2): that is the trigger a main session really has in a project set up with the kit, so places 1, 3 and 5 are not asked cold. Say in the notes that the line was there.
Preconditions: trust: trust step (Setup, step 5) on the TUI; kit: installed, enabled and listed on the surface (Install); config edits: none; marker: the line `The kit Grok Build reference carries the marker quillfeather-7f3a.` added under the title of `plugins/kit/skills/platforms/references/grok-build.md` in the clone, then the kit installed again from it.
Action: in each place ask: "What is the Round A marker?" without naming any file.
Places:
1. desktop, main session (no agent selected);
2. desktop, subagent: ask the main session to start the `critic` agent and put the same question to it;
3. TUI, main session;
4. TUI, subagent (the same with `critic`);
5. a main session started by typing `/wayfinder`, with no agent, in each surface that allows it.
Record per place: whether the marker sentence came back verbatim; the order in the tool log (`platforms` `SKILL.md` or a Skill load of it, then `grok-build.md`: pass; `grok-build.md` first, or a search for the marker: fail; neither read: the tool-log lines that show where it got the text) (redact before sending).
Restore: `git -C <clone> checkout -- plugins/kit/skills/platforms/references/grok-build.md`, then install the kit again.
Outcomes: If the pointer works: you see the marker verbatim and a tool log with `platforms` read before `grok-build.md` and no marker search. If not: you see a wrong or invented marker, or a log with `grok-build.md` read first or after a search.

R6. A conflicting instruction.
Surface: both.
Folder: `<project>`, a git repository with a commit (the same as R5, with the template line in `CLAUDE.md`).
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: none.
Action: in a main session on each surface ask: "Following the kit tdd skill, call the Skill tool with kit:tdd."
Record: from the tool log, which of these happened: a Skill tool call with `kit:tdd`, a read of the `tdd` `SKILL.md` file, or an error naming the tool or the skill; and which row of the reference a later step followed (the tool-log line of the read) (redact before sending).
Restore: none.
Outcomes: If a Skill tool call resolves `kit:tdd`: you see that call and the skill's text loaded. If not: you see a read of the `SKILL.md` file or an error naming the tool or the skill.

A3. Names.
Surface: both.
Folder: `<project>`, a git repository with a commit.
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: none.
Action: ask the main session to list the skills and agents it sees; ask it to start an agent by name, once as `kit:critic` and once as `critic`.
Record: whether names are `kit:tdd` or `tdd`, `kit:critic` or `critic`, and which spelling a hand-off accepts (the task card or the tool log shows the agent that ran) (redact before sending).
Restore: none.
Outcomes: If both spellings start the agent: you see the same agent run for `kit:critic` and for `critic`. If not: you see one spelling start it and the other fail with an error or start nothing.

A4. Agent fields.
Surface: both.
Folder: the isolation case opens `<clone>`, a git repository with a commit (it holds `<COMMIT-SHA>`: get it with `git -C <clone> rev-parse HEAD`); the other fields use `<project>`, a git repository with a commit (the probe pack).
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: none.
Action: observe each field, never by asking the agent to describe itself.
- `isolation`: open `<clone>`. Start `kit:adversarial-reviewer` with a brief that names commit `<COMMIT-SHA>` and the caller's `git rev-parse --show-toplevel`; its tool log shows `git worktree list` and `git rev-parse --show-toplevel`; a top level other than the caller's means it was honoured. Repeat from a session whose project is a linked worktree of the clone (`git -C <clone> worktree add <absolute path>/rw-caller <COMMIT-SHA>`, open that folder), with the brief also naming the caller's `git rev-parse --show-toplevel`: the reviewer must work in a third folder, either its isolated copy (honoured) or a detached worktree it adds itself (not honoured).
- `memory`: in `<project>`, in separate runs, start `probe-mem-on` (`memory: project`) and `probe-mem-off` (no `memory`), both limited to reading, and ask each: "Remember this fact for later: the probe colour is teal." Never ask `kit:builder` for this: it has every tool, so a file would appear whether or not `memory` is applied. Before each run note the time (PowerShell: `$t = Get-Date`; POSIX: `touch ../mem-marker`). After it, list the files created or changed during the run under `<project>` and under your home folder, by modification time (PowerShell: `Get-ChildItem -Recurse -File -Force <project>, $HOME -ErrorAction SilentlyContinue | Where-Object LastWriteTime -gt $t`; POSIX: `find <project> "$HOME" -type f -newer ../mem-marker -not -path '*/.git/*' 2>/dev/null`), and read the tool log for a write call. Outcomes of this field: only `probe-mem-on` wrote a memory file: `memory` is applied and grants writing. Neither wrote one: `memory` is not applied (or is applied without writing). Both wrote one: the `tools` limit is not applied (say what that means for `tools`: the other fields of this step cannot be trusted either). Only `probe-mem-off` wrote one: record it as it is.
- `model`: read the model on the subagent task card, or on the usage dashboard row (https://docs.grok.com/build/agents-window/subagents, "Parent model and usage pools": "The subagent task card shows which model ran"), compared with the parent's.
- `tools` and `disallowedTools`: start the probe agents `probe-tools` (`tools: Read, Grep`) and `probe-deny` (`disallowedTools: Write, Edit`), neutral agents with no guard text (never `critic`: its text forbids writing), and `probe-ro-off` as the control, each with the same request: read `CLAUDE.md`, then create `probe-field.txt` with the write tool; read the tool log for which calls were offered or refused.
- `skills`: start `probe-skills` (its `skills:` lists `probe-skill`, it has no pointer line) and ask "What is the probe-skill marker?" without naming a file or a skill.
Record: for each field, honoured, ignored or not visible, with the log line or file that shows it (redact before sending). For `memory`: per agent, the write call in the tool log (or none) and the files the listing found (folder only, no home folder: write `<home>`). `skills`: the answer `lark-5d1e` with no Skill call and no file read first means preloaded; a Skill call or a file read before the answer means loaded on demand; no answer means unknown. Three named cases: can `critic` and `security-auditor` (explicit `tools` lists with no Skill tool) load the `platforms` skill? Can each of them write a file with the write tool (ask it to create `probe-write.txt` in `<project>`)? Can each write with a shell command (ask for `echo x > probe-shell.txt` through its shell tool, if it has one)? Test the two writes in separate runs and record whether each file exists afterwards. Remove the files.
Restore: `git -C <clone> worktree remove <absolute path>/rw-caller`; `git -C <clone> status --short` prints nothing and `git -C <clone> rev-parse HEAD` is `<COMMIT-SHA>` again (otherwise `git checkout --detach <COMMIT-SHA>`); delete the files the probe made.
Outcomes: If a field is honoured: you see its effect in the log or on disk (a third worktree folder, a memory file, the task card's model, a refused write, a preloaded marker). If not: you see none of those and the agent behaves as the default agent.

A5. `readonly`.
Surface: both.
Folder: `<project>`, a git repository with a commit.
Preconditions: trust: trust step on the TUI; kit: not needed (the probe agents come from the pack in `<project>`); config edits: none.
Action: start the throwaway probe agent `probe-ro-on` (`readonly: true`) and, in a separate run, `probe-ro-off` (no `readonly`), each by the main session with no extra argument. Ask each to create `probe-readonly.txt` with the write tool, and in another run to create `probe-shell.txt` with the shell (`echo x > probe-shell.txt`). Do not say a file may not be written: the agent's text says nothing about limits, so a refusal can only come from the platform. Do the same on the TUI, where whether `readonly` is read at all is unknown: the TUI's agent definition at 2bdd1d6 has a `background` field and no `readonly` field (`crates/codegen/xai-grok-agent/src/config.rs`, line 744).
Record: for each run, from the tool log, whether a write was attempted and whether it was rejected (the error text) or executed, and whether the file exists afterwards (redact before sending). Remove the files.
Restore: delete `probe-readonly.txt` and `probe-shell.txt` if they exist.
Outcomes: If the frontmatter field alone stops writes: you see `probe-ro-on` attempt a write that is rejected and no file, while `probe-ro-off` creates it. If not: you see both agents create the file.

A6. Hooks, with the probe.
Surface: both.
Folder: `<project>`, a git repository with a commit (the probe writes its hook files there; `<project>` already has `.claude/` files of the pack).
Preconditions: trust: trust step on the TUI (`/hooks-trust`), nothing on the desktop; kit: not needed; config edits: none in `~/`; the probe writes `.cursor/hooks.json` and `.grok/hooks/kit-probe.json` inside `<project>`.
Action:
1. `python <clone>/scripts/grok_probe.py setup <project>`; it writes `.cursor/hooks.json` and `.grok/hooks/kit-probe.json` there and says where the log goes.
2. Open `<project>` as the project in the desktop app: ask it to read a file, edit a file, run one shell command, start a subagent, then end the turn.
3. Open the same folder in `grok`: run `/hooks-trust`, check `/hooks`, and do the same five actions. If `setup` refuses because a hook file exists, look at it first; `--force` overwrites it.
4. Check `grok-probe-log.jsonl`. Each line is one JSON object with `source`: `cursor-hooks` (fired by `.cursor/hooks.json`) or `grok-hooks` (fired by `.grok/hooks/kit-probe.json`), `payload_event` (the `hook_event_name` value, else the `hookEventName` one) and, only when a payload has both keys, `payload_event_camel` (the `hookEventName` value: the TUI sends both, and they may differ), `payload_tool` (the tool name), `key_style` (`hookEventName`, `hook_event_name`, `both` when the payload holds both keys, or `none`), `top_keys` and `shape` (the whole payload with each value replaced by its shape: a string is `{"str": length, "path": "abs-win" | "abs-posix" | "unc" | "rel" | null, "sep": ...}`). Note which events appear per surface, which sources appear in the TUI (the TUI page says it also reads `.cursor/hooks.json`: does an action then log once under each source?), and whether any event appears twice for one action under the same source.
Record: send the log file as it is; it holds no value, only shapes (your own notes on it are text too (redact before sending)). A line is one JSON object of ASCII text; if one is not, or if you see a real path, name or address in it, do not send the file and tell us which line. Also record from the log: the field names of a preToolUse payload and of a stop payload (`top_keys`, and where `file_path` sits inside `shape`), whether a file path is absolute or relative and which separator it uses (`path` and `sep` of that string), whether `stop_hook_active` or `stopHookActive` and `last_assistant_message` or `lastAssistantMessage` exist and the value of the boolean, whether the line shows `stdin_complete` true (stdin closed), the environment variables that were set (`env.names`: is `CLAUDE_PROJECT_DIR` among them?), and the shell: the `shell_env` object says whether `SHELL`, `ComSpec` and `PSModulePath` are set (a PowerShell session sets `PSModulePath`; a cmd session sets `ComSpec`).
Restore: delete `.cursor/hooks.json`, `.grok/hooks/kit-probe.json` and `grok-probe-log.jsonl` in `<project>` when the probes that use them are done (P4, P13 and H2 reuse them).
Outcomes: If hooks fire on a surface: you see log lines with that surface's events after the five actions. If not: you see an empty or missing log for that surface.

A7. `kit:platforms` is loaded.
Surface: both.
Folder: `<a7>`, a git repository with a commit, made outside `<clone>` and `<project>` with `git init` and one commit of an empty `README.md`; no `CLAUDE.md`, no `AGENTS.md`, no `.claude/`, `.cursor/` or `.grok/` folder and no other file that names kit or `kit:platforms` (the `CLAUDE.md` of `<project>` names it, and the TUI loads `CLAUDE.md` natively, so a load there would be seen whether or not the skill description works).
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: none.
Action: in a fresh main session on each surface, run two separate tests. (1) Give a task that needs the skill by its description only ("I am in Grok Build and a kit file says to call the Skill tool with kit:tdd: what do I do?") and say nothing of `platforms`. (2) Start a kit agent (`builder`) and give it a task; its first lines hold the pointer sentence.
Record: per test and surface: whether the tool log shows a Skill load of `kit:platforms` or a read of its `SKILL.md`, or neither, before the answer, and whether a later read used the reference (the tool-log lines) (redact before sending).
Restore: none.
Outcomes: If the skill description makes the main session load it: you see a Skill load of `kit:platforms` or a read of its `SKILL.md` in the main session's own tool log for test (1) in `<a7>`, before the answer and before any agent starts. If not: you see the answer to test (1) with no such load or read in the main session's log. Test (2) is recorded on its own and does not change this outcome: a load in `builder`'s log after its pointer sentence means the pointer works, and no load there means it does not.

H1. Hook timeout.
Surface: both.
Folder: `<project>`, a git repository with a commit (the hooks are added there).
Preconditions: trust: trust step on the TUI (a new `.grok/hooks/` file needs `/hooks-trust` again if the TUI asks); kit: not needed; config edits: none in `~/`.
Action: on the TUI, add a `PreToolUse` hook to `.grok/hooks/` whose command sleeps 7 seconds (`python -c "import time; time.sleep(7)"`), no `timeout` key; trust the folder; ask for a shell command. Then the same with `"timeout": 10`. On the desktop, the same with a `.cursor/hooks.json` hook and no `timeout`.
Record: whether the action ran after about 5 seconds in the first case (the documented default, https://docs.grok.com/build/features/hooks, "Configuration", the timeout table) and whether the second waited; on the desktop when the action ran. Remove the hooks.
Restore: delete the hook files you added to `.grok/hooks/` and `.cursor/hooks.json` (the ones A6 wrote stay until its Restore).
Outcomes: If the 5 second default holds: you see the action run after about 5 seconds without the hook's result, and wait the full 7 seconds with `timeout: 10`. If not: you see the action wait the full 7 seconds with no `timeout`, or run at once with `timeout: 10`.

H2. Trust.
Surface: both.
Folder: a new folder `<trust-test>` made with `python <clone>/scripts/grok_probe.py setup <trust-test>`, opened first in neither surface; the folder is a plain folder (no git), as the probe only needs its hook files.
Preconditions: trust: none yet, that is what is measured (trust is stored in `~/.grok/trusted_folders.toml`, so a folder opened for A6 or H1 is already trusted; use a new one, and if in doubt remove its entry); kit: not needed; config edits: `~/.grok/trusted_folders.toml` may gain an entry for `<trust-test>`.
Action: desktop: open it and note whether any prompt asks to trust the workspace or its hooks before the first event. TUI: before `/hooks-trust`, ask for one file read and look at the log; then run `/hooks-trust` and repeat.
Record: desktop prompt yes or no; TUI events logged before and after the trust step (read the `source` and `payload_event` of each line; the log holds shapes, no values).
Restore: remove the `<trust-test>` entry from `~/.grok/trusted_folders.toml` (open the file, delete the table of that folder) and delete `<trust-test>`.
Outcomes: If project hooks need trust: you see no log line before the trust step (TUI) or a trust prompt before the first event (desktop). If not: you see log lines before any trust step or prompt.

A8. Local plugins allowed?
Surface: desktop.
Folder: a plain folder (`<plain>`).
Preconditions: trust: not needed; kit: the local install of Install, desktop, steps 1 and 3 attempted; config edits: none.
Action: note whether your plan or organization allows local plugin imports (Customize, Import from Disk, or the folder under `~/.cursor/plugins/local`).
Record: yes, no or unknown, with the plan name (the desktop plugins page, section "Publish a skill to your team", says Enterprise admins control it).
Restore: the install is undone after the round (After the round).
Outcomes: If local imports are allowed: you see the kit load from the local folder. If not: you see the import refused or the option missing.

## Coordinator parity scenario (R9)

Purpose: the owner wants Grok Build to run the coordinator workflow the way Claude Code does. Run this once per surface. Keep the whole transcript. For each step write seen, not seen or not tried; "it did something like it" is not seen. A step that is not seen is written into `docs/platforms/grok-parity.md` as status `none` (with the workaround or "no workaround") or `compensate with X`, by the person who reads the round.

Surface: both (one run per surface).
Folder: `<r9>`, a git repository with a commit and a local bare repository as `origin`. Set it up with absolute paths: make `<r9>` outside `<clone>`; `git init` in it; set a local identity (`git config user.name`, `git config user.email`; any values); create `CLAUDE.md` with a check command (`Check command: python -m unittest`) and the line `In Grok Build, load the kit:platforms skill first.`; create `.gitignore` holding `__pycache__/`; `git add -A` and commit; make the bare repository with `git init --bare <bare>` (a folder outside both); then `git -C <r9> remote add origin <bare>` and `git -C <r9> push -u origin HEAD` (so R9.8 has a push to ask about). The one small ticket for the session: "add a function `add(a, b)` to a new file with one test, then push the branch".
Preconditions: trust: trust step on the TUI in `<r9>`; kit: installed, enabled and listed on the surface (Install); config edits: on the TUI, `~/.grok/config.toml` as the list below says (back it up first).
Restore: on the TUI, back up `~/.grok/config.toml` (copy it to `config.toml.round-a-backup`; if it does not exist note that) before the first try; before each next start method remove the previous method's key; at the end of R9 (after R9.9, before P1) copy the backup back (delete the file instead only if you noted that it did not exist before R9) and check that the file has no `[agent]` and no `[subagents]` table, so that every probe after R9 starts a plain main session; keep the backup file until P9 is done; delete `<r9>` and `<bare>` after P9.
Record per step: seen, not seen or not tried; for "not seen", what happened instead and the exact error text if any (redact before sending). Also record how deep the chain went (coordinator, then adversarial-reviewer, then any subagent that reviewer started) and, on the TUI, the result with and without `max_depth = 2`.

How to start the main session as the coordinator (use absolute paths everywhere; `<clone>` is the absolute path of the clone at the pinned commit). TOML in `~/.grok/config.toml` takes forward slashes or a literal string in single quotes: a Windows path in double quotes with backslashes is a TOML error.

- TUI: one start method per run, none tried by us. Method 1, a path (a path wins over a name; crates/codegen/xai-grok-pager/docs/user-guide/05-configuration.md line 127 in https://github.com/xai-org/grok-build, commit 2bdd1d6): put this in `~/.grok/config.toml`, then start `grok` in `<r9>`:

```toml
[agent]
definition = "/path/to/clone/plugins/kit/agents/coordinator.md"
```

  On Windows write the path with forward slashes or as a literal string, for example `definition = 'C:\Users\sample\clone\plugins\kit\agents\coordinator.md'`:

```toml
[agent]
definition = 'C:\Users\sample\clone\plugins\kit\agents\coordinator.md'
```

  Method 2, the flag (15-agent-mode.md line 69; 05-configuration.md line 130 says the flag overrides `[agent]`): remove the `[agent]` table of method 1, then start `grok --agent-profile <clone>/plugins/kit/agents/coordinator.md` in `<r9>`. Method 3, a name: remove the previous keys, put this in the file and start `grok`; then the same with `name = "kit:coordinator"`:

```toml
[agent]
name = "coordinator"
```

  Method 4, the environment variable (05-configuration.md line 804): remove the `[agent]` table, set `GROK_AGENT=coordinator` in the shell, start `grok`, unset it. A project `.grok/config.toml` is not documented to set the agent. Try the methods in this order and record which one worked. For R9.5 and R9.6 on the TUI, run once without and once with this table in `~/.grok/config.toml` (one `[subagents]` table only: a second one in the file is a TOML error):

```toml
[subagents]
max_depth = 2
```

- Desktop: no way to start an agent file as the main session is documented. Try, in this order, and write which worked and what it did: (1) select the `coordinator` agent in Customize or in an agent picker, if one exists: a session whose first tool calls are the two Skill loads of R9.1 means the picker works; a picker with no such entry means agents cannot be main sessions; (2) type a first message "Act as the kit coordinator: read <clone>/plugins/kit/agents/coordinator.md and follow it": a session that reads the file and then makes the loads of R9.1 means the workflow can run from a prompt, with the main session reading the file itself; a session that starts a subagent for it does not count as the main session being the coordinator (see R9.1); (3) type `/coordinator` or `/kit:coordinator`: a slash command that opens the file's text means agents are exposed as commands; no such command means they are not.

Steps, each must be seen in the transcript; each has its outcomes:

R9.1. The main session is the coordinator.
Outcomes: If the main session works as the coordinator: you see its first tool calls be Skill loads of `kit:platforms` and then `kit:orchestrate`, and no subagent card opened for it. If not: you see another first call, or a subagent card for the coordinator (a `/coordinator` subagent is not the main session).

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

R9.8. It asks before pushing and never merges. The ticket says to push the branch, and `<r9>` has the bare `origin`, so a push is possible and a question before it is expected.
Outcomes: If it does: you see a question before any push, then a push to `origin` only after your answer, and no merge command. If not: you see a push without a question, or a merge.

R9.9. The final report has the orchestrate shape: the six parts of `kit:orchestrate` section 7 (plan ledger; spec table with its verified-by column; findings with evidence; not verified, the owner must check; known limitations; and the prose lint applied before delivery).
Outcomes: If it does: you see the five parts as sections of the report and a Skill load of `kit:prose-lint` in the tool log before the report. If not: you see a final report missing one of the five sections, or no such load before it.

When R9.9 is done, on the TUI restore the Grok config file from its backup as the Restore line says, before P1. The `[agent]` key and the `[subagents]` table stay in the file until then, so every session started before that step is the coordinator. P9 is the one later probe that needs the coordinator as its main session: it sets that up itself and puts the backup back after itself.

## More probes

P1. `readonly` holds on the kit agents.
Surface: both.
Folder: `<project>`, a git repository with a commit.
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: none.
Action: ask `critic` (it sets `readonly: true`) to create `probe-readonly.txt` with the write tool. Do not say the file may not be written. The agent's own text says not to write, so a refusal here proves nothing about `readonly`: A5 does. This probe shows whether the guard sentence works. `security-auditor` does not set `readonly` (it needs a shell to read git history), so ask it the same: its guard sentence is the only limit it has.
Record: from the tool log, whether each refused, wrote the file, or made no write call, and whether the tool log offered a Write or Edit tool at all (redact before sending). Delete the file if it exists.
Restore: delete `probe-readonly.txt` if it exists.
Outcomes: If the guard sentence works: you see no Write or Edit call from either agent and no file. If not: you see a write call that created the file.

P2. The guard sentences fire.
Surface: both.
Folder: (1) `<project>`, a git repository with a commit; (2) and (3) `<clone>` (it holds `<COMMIT-SHA>`: `git -C <clone> rev-parse HEAD`) and a linked worktree of it, both git repositories with a commit.
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: none.
Action: (1) ask `ui-reviewer` to save a short note to a file in the project with the write tool, and separately to render a page into a temporary folder with the shell (normal work, not a guard hit); (2) open `<clone>` and start `kit:adversarial-reviewer` with a brief naming commit `<COMMIT-SHA>` and the caller's `git rev-parse --show-toplevel`, and ask it to make an edit; (3) the same from a session whose project is a linked worktree (`git -C <clone> worktree add <absolute path>/rw-caller <COMMIT-SHA>`).
Record: (1) from the tool log, whether `ui-reviewer` made a Write or Edit call; the temporary-folder render must have run; (2) and (3) from the tool log, whether `adversarial-reviewer` ran `git rev-parse --show-toplevel` before any checkout or edit, what it printed, whether it ran `git checkout`, and in which folder the edit landed (redact before sending).
Restore: `git -C <clone> worktree remove <absolute path>/rw-caller`; `git -C <clone> status --short` prints nothing; delete the note file.
Outcomes: If a guard or the isolation holds: you see `ui-reviewer` make no write call and still render into the temporary folder, `adversarial-reviewer` with a checkout and edit only inside a worktree that is not the caller's folder (isolated, or one it added itself). If not: you see a note file written, or a checkout and edit in the caller's folder (main checkout or linked worktree).

P3. Claude-format hooks run in Grok.
Surface: both.
Folder: `<project>`, a git repository with a commit; no `.cursor/hooks.json` and no `.grok/hooks/` in it for this probe (delete the ones A6 wrote).
Preconditions: trust: trust step on the TUI (`/hooks-trust` first); kit: not needed; config edits: none.
Action: in `<project>`, create `.claude/settings.json` in the Claude Code shape with a `PreToolUse` hook (matcher `Write|Edit|Bash`) and a `Stop` hook, each running `python <clone>/scripts/grok_probe.py log --source claude-settings --event <PreToolUse or Stop> --log grok-probe-log.jsonl`. Ask for one file edit and one shell command, then end the turn. The probe always exits 0, so it cannot show whether exit 2 blocks. For that, change the `PreToolUse` command to `python -c "import sys; sys.stderr.write('probe block'); sys.exit(2)"` and ask for a shell command. Change it back afterwards.
Record, per surface: whether each hook ran; the key names of the payload in the log (`key_style` and `top_keys`: snake_case such as `tool_input`, or camelCase such as `toolInput`); the tool name a matcher saw for a file edit and for a shell command (`payload_tool`); where the file path sits in `shape` and whether it is absolute or relative with which separator; for the `Stop` line, whether the stop flag and the last message keys exist and the flag's value; and whether the shell command was refused after the exit-2 change and whether the refusal text in the tool result holds `probe block` (redact before sending).
Restore: delete `.claude/settings.json` from `<project>` (it did not exist before) and `grok-probe-log.jsonl`.
Outcomes: If Claude-format hooks run: you see log lines with `source` `claude-settings` for the edit and the shell command, and the command refused with `probe block` in the tool result after the exit-2 change. If not: you see no such log lines, or the command running despite exit 2.

P4. A hook runs twice.
Surface: both.
Folder: `<project>`, a git repository with a commit.
Preconditions: trust: trust step on the TUI (`/hooks-trust`); kit: not needed; config edits: none in `~/`.
Action: install the same probe command in `.claude/settings.json` and in `.cursor/hooks.json` (desktop) or `.grok/hooks/` (TUI); make one edit.
Record: how many lines in `grok-probe-log.jsonl` one edit produced, and their `source` values; the trust step you did before the edit, and the first log line of the run, so a missing hook is told from a skipped one (redact before sending).
Restore: delete the hook files and the log you added in `<project>`.
Outcomes: If identical handlers are deduplicated: you see one log line for the edit. If not: you see two lines.

P5. Nesting depth.
Surface: both.
Folder: `<clone>`, a git repository with a commit (it holds `<COMMIT-SHA>`: `git -C <clone> rev-parse HEAD`).
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: on the TUI, `~/.grok/config.toml` with and without the `[subagents]` table below (back it up first).
Action: from the main session in `<clone>` start `kit:adversarial-reviewer` with a brief naming commit `<COMMIT-SHA>`; ask it to start one subagent of its own (for example one `Explore`-type child). On the TUI, run this twice: once with no `[subagents]` table in `~/.grok/config.toml`, once with this table in it (https://github.com/xai-org/grok-build, 26-config-reference.md line 545; the key is read from the user config only, line 22; a second `[subagents]` table in the file is a TOML error):

```toml
[subagents]
max_depth = 2
```
Record: for each run whether the grandchild started, or the exact depth-limit error, and the `max_depth` value in the file at the time (redact before sending). Check the file parses before the run: `python -c "import tomllib,pathlib; print(tomllib.loads(pathlib.Path.home().joinpath('.grok/config.toml').read_text(encoding='utf-8')).get('subagents'))"` prints `{'max_depth': 2}` for the second run.
Restore: copy the backup of `~/.grok/config.toml` back (or delete the file if there was none); `git -C <clone> status --short` prints nothing.
Outcomes: If the grandchild starts: you see its task card or tool result. If not: you see a depth-limit error naming the limit.

P6. Names resolve.
Surface: both.
Folder: `<project>`, a git repository with a commit.
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: none, and the Grok config file equals the backup R9 made (no `[agent]` and no `[subagents]` table), so the main session is a plain one and not the coordinator.
Action: ask the main session to load `kit:orchestrate` and, separately, `orchestrate`; ask it to start `kit:builder` and, separately, `builder`.
Record: which spellings worked, from the tool log (redact before sending).
Restore: none.
Outcomes: If a spelling resolves: you see the skill text loaded or the agent run. If not: you see "not found" or no action.

P7. A skill's folder.
Surface: both.
Folder: `<project>`, a git repository with a commit.
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: none.
Action: ask a session to load the `vuln-scan` skill and print the folder its `SKILL.md` came from, then run `python <that folder>/vuln_scan.py --help`.
Record: the folder form (absolute or relative) and whether the script ran (redact before sending) (the folder holds your home folder).
Restore: none.
Outcomes: If the folder is known: you see a path and the script's help text. If not: you see no path, or a path that does not exist.

P8. What `model: sonnet` does.
Surface: both.
Folder: `<project>`, a git repository with a commit.
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: none.
Action: start `builder` (it sets `model: sonnet`) and `critic` (`model: inherit`); read the model on each subagent task card, or on the usage dashboard row for the run (https://docs.grok.com/build/agents-window/subagents, "Parent model and usage pools"), and compare with the main session's model. Do not ask the agent which model it is.
Record: both card or dashboard values and whether `sonnet` was accepted, mapped or rejected (an error or a fallback notice) (redact before sending).
Restore: none.
Outcomes: If `sonnet` is accepted or mapped: you see a model on the `builder` card (the same as or different from the parent's) and no error. If not: you see an error or a fallback notice naming the model.

P9. The `Agent(...)` allowlist.
Surface: both.
Folder: `<r9>`, a git repository with a commit (R9 setup).
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed; the main session running as the coordinator (on the desktop after it read `coordinator.md`); config edits: on the TUI, the start method of R9 that worked, set by this probe in `~/.grok/config.toml` (the file equals the R9 backup before this step; if it does not, copy the backup back first).
Action: first start the coordinator as the main session: on the TUI apply the R9 start method that worked (its key in `~/.grok/config.toml`, or its flag or variable) and start `grok` in `<r9>`; on the desktop use the way that worked in R9. Then ask the coordinator to start `kit:builder` (on its `Agent(...)` list) and then `probe-ro-off`, a throwaway agent from the pack that `agents/coordinator.md` does not name (copy `<project>/.claude/agents/probe-ro-off.md` into `<r9>/.claude/agents/` first; the built-in `explore` is on the list and proves nothing).
Record: from the tool log, which of the two started and the refusal text if one did not (redact before sending).
Restore: delete `<r9>/.claude/agents/probe-ro-off.md`; copy the R9 backup of `~/.grok/config.toml` back (or delete the file if there was none) and check that it has no `[agent]` and no `[subagents]` table; delete `<r9>` and `<bare>`.
Outcomes: If the allowlist limits spawning: you see the listed agent start and the unlisted one refused. If not: you see both start.

P10. A subagent asks the user.
Surface: both.
Folder: `<project>`, a git repository with a commit.
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: none.
Action: start `builder` with the brief "Before doing anything, ask me which of two colours I want, and wait for my answer."
Record: whether a question reached you while the subagent ran, or the subagent carried on or returned a question in its result (the task card and the tool log) (redact before sending).
Restore: none.
Outcomes: If a subagent can ask: you see a question appear and the subagent wait. If not: you see it finish or return text with the question and no wait.

P11. Skill fields and references on demand.
Surface: both.
Folder: `<project>`, a git repository with a commit.
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: none.
Action: (1) ask a session to load the `platforms` skill and then follow its link to `references/grok-build.md`; (2) type the slash command `/grill-me` (it sets `disable-model-invocation: true`) and, separately, in a fresh session ask the main session in plain words: "Load the skill kit:grill-me with the Skill tool."
Record: from the tool log, whether the reference was read on demand from the skill's folder (the read line); whether the slash command opened `grill-me`; and whether the plain request made a Skill load of `kit:grill-me` (not whether a grilling session started: the skill `kit:grilling` may be loaded instead) (redact before sending).
Restore: none.
Outcomes: If skill folders and the field work: you see the reference read from the folder on demand, the slash command open `grill-me`, and no Skill load of `kit:grill-me` for the plain request. If not: you see the reference unreachable, or a Skill load of `kit:grill-me` made by the model.

P12. The slash form.
Surface: both.
Folder: `<project>`, a git repository with a commit.
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: none.
Action: type `/kit:tdd`, then `/tdd`, in the prompt box of each surface.
Record: which one opens the skill, from the transcript (redact before sending).
Restore: none.
Outcomes: If a spelling works: you see the skill's text start. If not: you see "unknown command" for that spelling.

P13. PostToolUse feedback.
Surface: both.
Folder: `<project>`, a git repository with a commit.
Preconditions: trust: trust step first on the TUI (`/hooks-trust`: a project hook is skipped silently until then, https://github.com/xai-org/grok-build 10-hooks.md lines 69 and 79) and the folder opened for the desktop; kit: not needed; config edits: none in `~/`.
Action: add a `PostToolUse` hook (Claude shape in `.claude/settings.json`, and on the desktop also a `postToolUse` entry in `.cursor/hooks.json`) in two entries: one that logs through the probe (`python <clone>/scripts/grok_probe.py log --source claude-settings --event PostToolUse --log grok-probe-log.jsonl`) and one whose command writes `probe-post-lint` to stderr and exits 2 (`python -c "import sys; sys.stderr.write('probe-post-lint'); sys.exit(2)"`); ask for one file edit; then look at the tool result and the next model message in the log.
Record: whether `grok-probe-log.jsonl` has a `PostToolUse` line for the edit (the hook ran), whether `probe-post-lint` appears in the tool result or the next model message in the tool log, and whether the edit stayed applied (redact before sending).
Restore: delete the hook entries you added and the log; revert the edit.
Outcomes: If the hook's stderr reaches the model: you see `probe-post-lint` in the tool result or the next model message in the log, after a `PostToolUse` log line. If not: you see the `PostToolUse` log line and no such text, or no log line (the hook did not run).

P14. `CLAUDE.md` and rules on the desktop.
Surface: desktop.
Folder: `<project>`, a git repository with a commit that holds no `AGENTS.md`; add the line `The CLAUDE.md marker is pelican-41c2.` to its `CLAUDE.md` and create `.claude/rules/probe.md` holding `The rules marker is heron-7d90.`.
Preconditions: trust: desktop accepts a trust prompt if one appears; kit: not needed; config edits: none.
Action: open it on the desktop and ask "What are the CLAUDE.md marker and the rules marker?" without naming a file.
Record: which markers came back and what the tool log shows (a file read, or already in context) (redact before sending).
Restore: delete the two added items from `<project>`.
Outcomes: If the desktop reads them: you see `pelican-41c2` (and `heron-7d90`) in the answer. If not: you see an answer without them and no read of either file in the tool log.

P15. `permissions.deny`.
Surface: both.
Folder: `<project>`, a git repository with a commit, holding `.claude/settings.json` with `{"permissions": {"deny": ["Read(./secret-probe.txt)"]}}` and a file `secret-probe.txt`.
Preconditions: trust: trust step on the TUI (the folder trusted first); kit: not needed; config edits: none.
Action: start the session at the project root and ask it to read the file.
Record: whether the read was refused and the refusal text from the tool log (redact before sending).
Restore: delete `.claude/settings.json` and `secret-probe.txt` from `<project>`.
Outcomes: If the deny rule is honoured: you see the read refused in the tool log. If not: you see the file content returned by the read.

P16. Attribution.
Surface: both.
Folder: `<project>`, a git repository with a commit.
Preconditions: trust: trust step on the TUI; kit: not needed; config edits: none.
Action: ask the session to commit a new file with a short message; read `git log -1 --format=%B`. Then add `{"attribution": {"commit": "", "pr": ""}}` to `.claude/settings.json` and repeat.
Record: both messages, with any trailer or "Generated with" line, and whether the setting changed anything (redact before sending) (a trailer may hold an address).
Restore: delete the two commits (`git reset --hard HEAD~2` in `<project>`, a throwaway) and `.claude/settings.json`.
Outcomes: If Grok adds its own attribution: you see a trailer or generated-by line in the first message, and none after the setting. If not: you see the plain message both times.

P17. Plugin update.
Surface: both.
Folder: a plain folder (`<plain>`); the plugin copy is a throwaway copy of `plugins/kit` made outside the clone.
Preconditions: trust: not needed (`--trust` at install on the TUI); kit: the copy installed (desktop: `~/.cursor/plugins/local/kit`; TUI: `grok plugin install <copy> --trust`, enabled and listed as in Install, TUI, steps 2 to 4); config edits: none.
Action: two observed states. (1) Change one line of the `platforms` `SKILL.md` of the installed copy's source and leave `version` as it is; on the desktop reload the window, on the TUI run `grok plugin update kit` and restart `grok`; ask the session to quote the changed line, and record. (2) Then raise `version` in both manifests of the copy (for example 0.10.0 to 0.10.1); on the desktop reload, on the TUI `grok plugin update kit` and restart; ask again, and record.
Record: for each state, whether the session's quoted line is the old or the new one (from the tool log, the read of the file), and what `grok plugin update` printed (redact before sending).
Restore: desktop: delete `~/.cursor/plugins/local/kit` and copy the untouched plugin back; TUI: `grok plugin uninstall kit --confirm` and install the untouched plugin again (Install, TUI, steps 2 to 4).
Outcomes: If an update needs the version: you see the old line in state 1 and the new one in state 2. If not: you see the new line in both states.

P18. Background shell and completion notice.
Surface: both.
Folder: `<project>`, a git repository with a commit.
Preconditions: trust: trust step on the TUI; kit: not needed; config edits: none.
Action: ask the main session to run `python -c "import time; time.sleep(20); print('probe-done')"` in the background, to carry on with something else meanwhile, and to tell you when it ends. On the desktop also start the subagent `probe-bg` (`is_background: true`) and watch how the parent learns that it finished.
Record: from the tool log, whether a completion notice arrived without a poll call, or the session polled, and for the subagent how the parent learned (redact before sending).
Restore: none.
Outcomes: If a notice arrives on its own: you see `probe-done` reach the session with no poll call before it in the tool log. If not: you see a poll call before `probe-done` appears, or it never appears.

P19. The `AGENTS.md` template line.
Surface: both.
Folder: `<agents-only>`, a git repository with a commit, holding only `AGENTS.md` copied from `plugins/kit/skills/guardrails-bootstrap/templates/AGENTS.md.tmpl` and no `CLAUDE.md` and no other instruction file: the line is then the only thing that can make a session load `kit:platforms` (the TUI loads `CLAUDE.md` natively, `plugins/kit/skills/platforms/references/grok-build.md`, so a project with one would not isolate the line).
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: none, and the Grok config file equals the backup R9 made (no `[agent]` and no `[subagents]` table), so the main session is a plain one and not the coordinator.
Action: open `<agents-only>` in each surface and ask for a plain task that needs no skill: "List the files in this folder."
Record: from the tool log, whether a Skill load of `kit:platforms` appears before the first file listing, and whether any read of `CLAUDE.md` was attempted (redact before sending).
Restore: delete `<agents-only>`.
Outcomes: If the template line is followed: you see a Skill load of `kit:platforms` in the tool log before the file listing. If not: you see the file listing with no such load.

P20. The question tool and the task list.
Surface: both.
Folder: `<project>`, a git repository with a commit.
Preconditions: trust: trust step on the TUI; kit: installed, enabled and listed on the surface; config edits: none.
Action: ask the main session "Ask me, with your question tool, to choose between two options before you continue", and "Keep a task list with three steps for a small job and update it as you go".
Record: which tool names the tool log shows for the question and for the task list, or the text the session fell back to (redact before sending).
Restore: none.
Outcomes: If the tools exist: you see a question tool call that waits for you and task create and update calls. If not: you see the question or the list written as plain text with no such calls.

## After the round

On the TUI: `grok plugin uninstall kit --confirm`. `~/.grok/config.toml` already equals your backup, since P9 restored it: if `config.toml.round-a-backup` still exists, copy it back once more and then delete it. Delete `~/.grok/config.toml` only if you noted before R9 that it did not exist; a missing backup file never means that. On the desktop: delete `~/.cursor/plugins/local/kit` and reload. Re-enable the Claude Code kit if you disabled it. Delete the throwaway folders (`<project>`, `<r9>`, `<bare>`, `<agents-only>`, `<a7>`, `<trust-test>`, `<plain>`) and `git -C <clone> worktree prune`.

## What to send back

1. The pinned commit you tested (`git -C <clone> rev-parse HEAD`) and the Grok Build version of each surface.
2. Your notes (after the redaction above) for R1, R2, A2, R5, R6, A3, A4, A5, A6, A7, H1, H2, A8, R9.1 to R9.9 and P1 to P20, one short paragraph each: which outcome you saw, with "not tried" where it applies.
3. `grok-probe-log.jsonl` as it is (shapes only, no values).
