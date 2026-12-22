---
name: git-guardrails-claude-code
description: Block dangerous git commands (push, reset --hard, clean, branch -D, checkout ., restore .) before they execute. In Cursor, install a beforeShellExecution hook as guardrails-bootstrap/templates/cursor/README.md describes. The .claude/settings.json steps are for Claude Code only. Use when the user wants to prevent destructive git operations or block git push and reset.
---

# Setup Git Guardrails

## Cursor

In Cursor, do not write `.claude/settings.json` and do not install `scripts/block-dangerous-git.sh`. That script reads Claude's `tool_input.command` and exits 2, which Cursor does not treat as a deny.

Read [../guardrails-bootstrap/templates/cursor/README.md](../guardrails-bootstrap/templates/cursor/README.md). Ask whether the hook is for this project (`.cursor/hooks.json`) or all projects (`~/.cursor/hooks.json`). Copy the blocked commands below into a Python `beforeShellExecution` hook that prints `{"permission":"deny",...}` and exits 0. Set `failClosed` to true. Prove it with stdin: `{"command":"git push origin main"}` denies, `{"command":"git status"}` allows.

The steps under "Claude Code" are for Claude Code only.

## Claude Code

Sets up a PreToolUse hook that intercepts and blocks dangerous git commands before Claude executes them.

## What Gets Blocked

- `git push` (all variants including `--force`)
- `git reset --hard`
- `git clean -f` / `git clean -fd`
- `git branch -D`
- `git checkout .` / `git restore .`

When blocked, the agent is told it does not have authority to run that command. In Cursor that is a `permission: deny` JSON object on stdout. In Claude Code the hook exits 2.

## Claude Code steps

### 1. Ask scope

Ask the user: install for **this project only** (`.claude/settings.json`) or **all projects** (`~/.claude/settings.json`)?

### 2. Copy the hook script

The bundled script is at: [scripts/block-dangerous-git.sh](scripts/block-dangerous-git.sh)

Copy it to the target location based on scope:

- **Project**: `.claude/hooks/block-dangerous-git.sh`
- **Global**: `~/.claude/hooks/block-dangerous-git.sh`

Make it executable with `chmod +x`.

### 3. Add hook to settings

Add to the appropriate settings file:

**Project** (`.claude/settings.json`):

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "\"$CLAUDE_PROJECT_DIR\"/.claude/hooks/block-dangerous-git.sh"
          }
        ]
      }
    ]
  }
}
```

**Global** (`~/.claude/settings.json`):

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "~/.claude/hooks/block-dangerous-git.sh"
          }
        ]
      }
    ]
  }
}
```

If the settings file already exists, merge the hook into the existing `hooks.PreToolUse` array. Don't overwrite other settings.

### 4. Ask about customization

Ask if user wants to add or remove any patterns from the blocked list. Edit the copied script accordingly.

### 5. Verify

Run a quick test:

```bash
echo '{"tool_input":{"command":"git push origin main"}}' | <path-to-script>
```

Should exit with code 2 and print a BLOCKED message to stderr.
