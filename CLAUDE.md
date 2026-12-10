# claude-agent-kit

Claude Code plugin marketplace with one plugin, `kit` (`plugins/kit/`): agents and skills that push verification from agent judgment down to deterministic checks. Only `plugins/kit/` is installed into other projects; everything else here is for developing the kit.

## Commands
- Check everything: `python scripts/check_kit.py && python -m unittest discover -s tests` (CI runs the same)
- Validate manifests: `claude plugin validate plugins/kit --strict` and `claude plugin validate . --strict`
- Upstream drift: `python scripts/sync_upstream.py diff [--ref main] [--show]`
- Try the plugin without installing: `claude --plugin-dir plugins/kit`

## Rules and what enforces them
| Rule | Enforced by |
|---|---|
| Skill `name` equals its folder; agent `name` equals its file | check_kit |
| Every `kit:<name>` reference and relative link resolves | check_kit |
| Agent `skills:` only lists kit skills or `plugins/kit/external-skills.txt` | check_kit |
| No `hooks` / `mcpServers` / `permissionMode` in agents (ignored for plugin agents) | check_kit |
| Agents never preload, and skills never tell the model to call, a skill with `disable-model-invocation: true` (it is silently skipped / not callable) | check_kit `check_user_only` |
| No terms from the project the kit came from | check_kit `LEAKED_TERMS` |
| No em dash in kit-written files (forked files exempt) | check_kit |
| Forked skills listed in `upstream.json` with a pinned sha | check_kit |
| LF line endings | `.gitattributes` |
| Hook template blocks protected paths, reports lint failures, never runs a shell | `tests/test_guard_hook.py` |
| Third-party text keeps its licence notice | NOTICE + LICENSES/ (prose: check nested credits, e.g. `pr/CREDITS.md`, when vendoring) |

## Judgment calls
- Forked skills (`upstream.json`): never edit them by hand except for an appended block marked `<!-- kit: local addition -->`; record it in UPSTREAM.md. Refresh with `sync_upstream.py vendor --ref <sha>` after reading `diff --show`, then re-apply the local additions.
- Kit skills and agents: English, no project-specific details; agents reply in the user's or CLAUDE.md's language.
- Reference other skills as `kit:<name>`, never bare: user-level copies with the same name may exist (bare names resolve when only one copy exists; tested 2026-12-10, Claude Code 2.1.278).
- A skill with `disable-model-invocation: true` is user-only: not preloaded into agents and not callable by the model (tested 2026-12-10). Kit skills that agents need must not set it; Matt Pocock's user-driven flows keep it, and agents suggest the `/kit:` command instead.
- `memory: project` works for plugin agents (memory dir `.claude/agent-memory/kit-<agent>/`); `skills:` accepts both bare and `kit:` names (tested 2026-12-10).
- Hooks are never shipped in the plugin (they would always fire); they live as templates in `guardrails-bootstrap/templates/`.
- A local marketplace is read in place: every project sees edits at its next session. Develop on a branch; keep `main` working.
