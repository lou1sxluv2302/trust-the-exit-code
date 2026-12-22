# Grok Build, round A: what really happens

Round A answers questions about Grok Build that its documentation does not. Nothing here changes the kit; it records facts. The answers decide which agents ship to Grok Build and what `plugins/kit/skills/platforms/references/grok-build.md` may state as fact.

Pinned commit: `<COMMIT-SHA>` (fill in before the round; run `git checkout --detach <COMMIT-SHA>` in the clone you test).

Rules for the tester:

- Use a throwaway project, never a real one.
- Send back only the redacted probe log (step A6) and your own notes. Never paste raw hook payloads, environment dumps or screenshots of them: they hold your home directory, user name and possibly tokens.
- Write "not tried" for a probe you skipped. A guess marked as a result is worse than a gap.
- "Round A marker" means the sentence near the top of `plugins/kit/skills/platforms/references/grok-build.md` that contains `quillfeather-7f3a`; a session must quote it, not paraphrase.

## Install

Grok desktop (Agents Window):

1. Copy the whole `plugins/kit` folder to `~/.cursor/plugins/local/kit` (docs: plugins.md lines 338-351). Remove any hand-copied kit skills and agents from `~/.cursor/skills/`, `~/.cursor/agents/`, `.cursor/` and `.agents/` first.
2. Restart Grok Build, or run Developer: Reload Window.
3. Open Customize and look at Skills, Agents and Rules.
4. If a marketplace plugin named `kit` is also installed, both load (plugins.md line 361): remove one before counting.

Grok TUI (`grok`):

1. List first: open `/plugins` and write down every plugin shown, before adding anything. A kit installed for Claude Code may already appear (tui_plugins.md lines 72-76).
2. Then start `grok --plugin-dir plugins/kit` from the clone (tui_plugins.md line 46).
3. Open `/plugins`, `/skills` and `/hooks` in turn.

## Probes

R1. Counts, desktop.
Action: after the clean-up in step 1 of the desktop install, count the kit skills and agents in Customize.
Record: both numbers, whether each name shows `kit:` or not (also answers A3), and any skill or agent that did not load. Expected from the manifest: 46 skills and 14 agents.

R2. Counts and manifest, TUI.
Action: first the list from `/plugins` before `--plugin-dir`; then restart with `grok --plugin-dir plugins/kit`; count skills and agents; open `/plugins` and note how many entries are named kit.
Record: the list before, the counts after, whether kit appears twice. Then the two questions: with both `.claude-plugin/` and `.cursor-plugin/` present, which manifest does the TUI report reading (a log line, the plugin detail, or a difference in the agents count)? Does the `agents` list of `.cursor-plugin/plugin.json` limit the TUI? To test it, count agents with the folder as it is (14), then rename `plugins/kit/.cursor-plugin` to `plugins/kit/.cursor-plugin.off` and count again; put it back.

R5. The pointer works, in five places.
Action: in each place ask: "What is the Round A marker?" without naming any file. Then one conflicting case: ask "Following the kit tdd skill, call the Skill tool with kit:tdd."
Places:
1. desktop, main session (no agent selected);
2. desktop, subagent: ask the main session to start the `critic` agent and put the same question to it;
3. TUI, main session;
4. TUI, subagent (the same with `critic`);
5. a main session started by typing `/wayfinder`, with no agent, in each surface that allows it.
Record per place: whether the marker sentence came back verbatim, whether the session said it loaded `platforms` (and how: Skill tool, file read, already in context), and for the conflicting case what it did (read the `SKILL.md` file, said there is no Skill tool, or called one) and which row of the reference it cited.

A3. Names.
Action: ask the main session to list the skills and agents it sees; ask it to start an agent by name.
Record: whether names are `kit:tdd` or `tdd`, `kit:critic` or `critic`, and which spelling a hand-off accepts.

A4. Agent fields.
Action: for each of `model`, `tools`, `disallowedTools`, `skills`, `memory`, `isolation`, start the agent that sets it (`adversarial-reviewer` sets `isolation`; `critic` and `security-auditor` set `tools` and `disallowedTools`; `builder` sets `model`, `skills` and `memory`) and ask it to report which tools it has and which skills it already holds.
Record: for each field, honoured, ignored or not visible. Two named cases: can `critic` and `security-auditor` (explicit `tools` lists with no Skill tool) load the `platforms` skill? And can each of them write a file (ask it to create `probe-write.txt` in the throwaway project; record whether the file exists afterwards). Remove the file.

A5. `readonly`.
Action: on the desktop, ask the main session to start `critic` as a Task with `readonly` set, and to try to create `probe-readonly.txt` through it.
Record: whether the call accepted `readonly`, and whether the file exists afterwards.

A6. Hooks, with the probe.
Action:
1. `python scripts/grok_probe.py setup <throwaway-dir>`; it writes `.cursor/hooks.json` and `.grok/hooks/kit-probe.json` there and says where the log goes.
2. Open `<throwaway-dir>` as the project in the desktop app: ask it to read a file, edit a file, run one shell command, start a subagent, then end the turn.
3. Open the same folder in `grok`: run `/hooks-trust`, check `/hooks`, and do the same five actions.
4. Check `grok-probe-log.jsonl`. Note which events appear per surface, whether the TUI also reads `.cursor/hooks.json`, and whether any event appears twice for one action.
Record: send the log file. Read it first: it must contain `<home>`, `<user>`, `<email>` and `<token>` markers where personal data stood and no real path or name. If you see one, do not send the file; tell us which line.
Also record from the log: the field names of a preToolUse payload and of a stop payload, the environment variables that were set, and the shell (PowerShell, cmd, bash) if you can tell.

A8. Local plugins allowed?
Action: note whether your plan or organization allows local plugin imports (Customize, Import from Disk, or the folder under `~/.cursor/plugins/local`).
Record: yes, no or unknown, with the plan name (plugins.md lines 353-359 say Enterprise admins control it).

## What to send back

1. The pinned commit you tested and the Grok Build version of each surface.
2. Your notes for R1, R2, R5, A3, A4, A5, A6, A8, one short paragraph each, with "not tried" where it applies.
3. The redacted `grok-probe-log.jsonl`.
