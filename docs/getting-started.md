# Getting started: from install to a blocked edit

The kit has 14 agents and about 45 skills. You need none of that today. Today you do five things, and at the end you watch a hook refuse a bad edit. Nothing in the kit is clever about this: the hook is a small Python script that exits with code 2.

Think of a guardrail on a mountain road. You can tell every driver to be careful, or you can build the rail. The kit builds the rail.

```text
 install        start at root        kickoff          one ticket        guardrails
[you] ------->  [you] ----------->  [you] -------->  [you] -------->   [you] ----> hook blocks .env
 plugin         claude --agent       /kit:kickoff     coordinator        /kit:guardrails-bootstrap
                kit:coordinator      (agents work)    + builder          (agent writes the hook)
```

Each step below says who acts: [you] types it, [agent] means an agent does it.

## 1. Install the plugin

[you] Run these once per machine:

```bash
claude plugin marketplace add lou1sxluv2302/trust-the-exit-code
claude plugin install kit@claude-agent-kit
```

Check with `claude plugin list`. A session that was already open keeps the old plugins, so start a fresh one in the next step.

## 2. Start at the project root

[you] Open a terminal in the root of a small repo, the folder that holds `.git`, and run:

```bash
claude --agent kit:coordinator
```

The coordinator plans the work, hands parts of it to specialist agents and checks what they return.

Always start at the root. Claude Code reads `.claude/settings.json` only from the folder where it starts. From a subfolder, the guardrail hooks and `permissions.deny` rules are silently off, and nothing warns you. You will rely on that in step 5.

## 3. Run kickoff

[you] Type `/kit:kickoff`.

[agent] It measures the repo with a script (`stage.py`, which counts lines of code) and calls it empty, early or established. It then lists the matching steps, with each one marked as yours or an agent's. A script produces the stage, so the model's impression plays no part.

Look for one line with the stage and the line counts, then a task list. If the repo has no CLAUDE.md, kickoff will propose writing one. Let it.

## 4. Give it one small ticket

[you] Pick something you could do in ten minutes: rename a function, fix a typo in an error message, add one missing test. Tell the coordinator in plain words.

[agent] The coordinator writes a spec table, hands the work to `kit:builder`, and checks the result against the real files.

When the report comes back, look for four things:

- A spec table where each row says how it was verified, ideally with a command.
- A line that separates what was verified from what you must check yourself.
- The repo's own check command, actually run, with a passing result.
- Findings that cite evidence. A claim with no command behind it is a claim to question.

## 5. Add the guardrails and watch one fire

[you] Type `/kit:guardrails-bootstrap`.

[agent] It reads your existing lint, test and CI setup and builds one check command on top. It also copies the hook script to `.claude/hooks/guard.py`, merges the hook entries into `.claude/settings.json` and writes `.claude/guardrails.json`. The template config protects `.env`, `.env.*`, `**/secrets/**` and `data/raw/**`. It asks before touching settings that already have hooks.

If the new hooks do not fire, quit and start Claude Code again from the root, as in step 2.

[you] Now ask Claude to add a line to `.env`. Before the edit happens, the hook receives the tool call and refuses it, and Claude gets the refusal back. A paid session is not needed to see the mechanism. This is the real hook, run directly against a temporary project that has the template `guardrails.json`:

```text
$ echo '{"cwd": "<project>", "tool_name": "Edit",
         "tool_input": {"file_path": "<project>/.env"}}' \
    | python .claude/hooks/guard.py pre
Blocked: '.env' matches protected pattern '.env' in .claude/guardrails.json. Ask the user before changing it, or change the config if the rule is wrong.
exit code: 2
```

The same payload naming `src/app.py` exits 0 with no output. Exit code 2 is what tells Claude Code to stop the edit and send the message back to the model. In the real session, look for Claude reporting that the edit was blocked and asking you what to do.

One limit to know: `protected` covers Claude's file-editing tools. A shell command can still write to those paths, so for your riskiest files also add `permissions.deny` rules, or keep them outside the repo.

## Stop here for now

You have installed the kit, started it in the right folder, seen a measured stage, run one ticket under review and watched a rule enforced by a tool. That is enough to start. Leave the other agents and skills alone until a real need shows up.

Read next, in this order:

1. [README: Start on a repo](../README.md#start-on-a-repo) for the full flow per stage.
2. [README: The seven layers](../README.md#the-seven-layers-and-who-owns-them) to see what else guardrails can cover.
3. [README: Everyday commands](../README.md#everyday-commands), when an agent repeats a mistake you already corrected and `/kit:mistakes-to-checks` fits.
