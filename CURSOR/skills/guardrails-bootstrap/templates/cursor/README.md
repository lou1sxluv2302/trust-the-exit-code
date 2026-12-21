# Cursor mapping for guardrails

Use this when the session is Cursor. Skip every step that writes `.claude/settings.json`, `.claude/hooks/`, or a new `CLAUDE.md`.

| Claude Code | Cursor |
|---|---|
| `Skill` tool, `kit:<name>`, `/kit:<name>` | Read `skills/<name>/SKILL.md` with the Read tool. No `kit:` prefix. |
| `.claude/settings.json` `PreToolUse` / `PostToolUse` / `Stop` | `.cursor/hooks.json` `preToolUse` / `postToolUse` / `stop` |
| `.claude/hooks/` | `.cursor/hooks/` |
| `.claude/guardrails.json` | `.cursor/guardrails.json` (same keys: `protected`, `lint`, optional `review_gate`) |
| Hook exits 2 and prints to stderr | Stdout is one JSON object. Deny with `{"permission":"deny","user_message":"...","agent_message":"..."}`. Lint failures use `postToolUse` `{"additional_context":"..."}`. The review gate uses `stop` `{"followup_message":"..."}` and `"loop_limit": 1`. |
| `Bash` tool, matcher `Edit\|Write\|MultiEdit` | `Shell` tool. Block edits on `preToolUse` for write, strreplace, and delete tools. `beforeShellExecution` reads `command`. |
| `CLAUDE.md` rule table | `AGENTS.md` (start from `AGENTS.md.tmpl`). Path-scoped judgment goes in `.cursor/rules/*.mdc`. |
| `.claude/skills/`, `.claude/rules/`, `.claude/agents/` | `.cursor/skills/` or `.agents/skills/`, `.cursor/rules/`, `~/.cursor/agents/` |
| User hooks in `~/.claude/settings.json` | `~/.cursor/hooks.json`, commands relative to `~/.cursor/` such as `python ./hooks/block-dangerous-git.py` |

Project hook commands are relative to the repo root, for example `python .cursor/hooks/guard.py pre`. Confirm the interpreter prints a version first. If `python` is the Windows Store alias and exits 9009, use `python3` or the full path in `hooks.json`. Hooks are Python so they run on Windows without bash or jq. Read the create-hook skill before writing `hooks.json`. If `hooks.json` already exists, show the diff and ask before merging.

`beforeShellExecution` input includes `command` and `cwd`. `preToolUse` input includes `tool_name` and `tool_input` (`path` or `file_path`). `postToolUse` may return `additional_context`. `stop` input includes `status` and `loop_count`; return `{}` when `loop_count` is already 1 or `status` is `aborted` or `error`.

Protected globs do not see shell redirects. Say that when you install them.

The optional review record stays `<git-common-dir>/kit-reviews/<sha>.md`. Add `review_gate` only when the owner asks.

Destructive git (`push`, `reset --hard`, `clean -f`, `branch -D`, `checkout .`, `restore .`) is a `beforeShellExecution` hook with `failClosed: true`. Ask whether it is this project or `~/.cursor/hooks.json`. The pattern list is the one in `git-guardrails-claude-code/scripts/block-dangerous-git.sh`; the bash script itself does not run here, because it reads `tool_input.command` and exits 2.

Prove a hook by piping one JSON event to the script. Denied and allowed fixtures both belong in the reply. Then revert the fixture.
