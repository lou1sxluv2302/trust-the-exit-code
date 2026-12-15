# trust-the-exit-code

Claude Code plugin marketplace with one plugin, `kit` (`plugins/kit/`): agents and skills that push verification from agent judgment down to deterministic checks. Only `plugins/kit/` is installed into other projects; everything else here is for developing the kit.

## Commands
- Check everything: `python scripts/check_kit.py && python -m unittest discover -s tests && python scripts/check_svg.py` (CI runs the same)
- Validate manifests: `claude plugin validate plugins/kit --strict` and `claude plugin validate . --strict`
- Refresh the frontmatter fixture after editing its case list (needs PyYAML, nothing else does): `python scripts/gen_frontmatter_fixture.py`; try another reader with `KIT_CHECK_PATH=<check_kit.py> python -m unittest tests.test_frontmatter_yaml`
- Upstream drift: `python scripts/sync_upstream.py diff [--source <repo> --ref main] [--show]`
- Try the plugin without installing: `claude --plugin-dir plugins/kit`

## Rules and what enforces them
| Rule | Enforced by |
|---|---|
| Skill `name` equals its folder; agent `name` equals its file | check_kit |
| Every `kit:<name>` reference and relative link resolves | check_kit |
| Agent `skills:` is a YAML block list (other forms are undocumented, may be silently ignored) and only lists kit skills or `plugins/kit/external-skills.txt` | check_kit |
| No `hooks` / `mcpServers` / `permissionMode` in agents (ignored for plugin agents) | check_kit |
| Agents never preload, and skills never tell the model to call, a skill with `disable-model-invocation: true` (it is silently skipped / not callable) | check_kit `check_user_only` |
| An agent whose description says read-only has an explicit `tools` list with no Write, Edit, Bash or PowerShell, and denies Write and Edit in `disallowedTools` | check_kit `READ_ONLY_RE` |
| GitHub Actions (repo workflows and kit CI templates, commented lines too) are pinned to a commit SHA, version in a comment | check_kit `check_pinned_actions` |
| No tool Claude Code disables by default (e.g. `TodoWrite`) in `tools` | check_kit `DISABLED_TOOLS` |
| `orchestrate`, `improve-codebase-architecture`, `pr`, `to-questionnaire` (SKILL.md itself) and `report-writer` reference `kit:prose-lint`, the one source of the prose lint for people-facing text (the forks carry it as a local addition) | check_kit `check_prose_lint` |
| Every agent is in the coordinator's `Agent(...)` allowlist (whole entries) and listed in README.md, README.vi.md and both `docs/workflow*.svg` (whole-token match) | check_kit `check_roster` |
| No agent combines `memory` with `isolation: worktree` (memory lands in the discarded worktree) | check_kit |
| No terms from the project the kit came from | check_kit `check_leaks`; the terms live only in the gitignored `.leaked-terms` and the `KIT_LEAKED_TERMS` CI secret, never in the repo (without them the check warns and skips) |
| No em dash in kit-written files (forked files exempt) | check_kit |
| Forked skills listed in `upstream.json` with a pinned sha | check_kit |
| LF line endings | `.gitattributes` |
| The hand-written frontmatter reader (`frontmatter_lines`, `parse_frontmatter`, `is_block_list`, `tab_indented`) agrees with PyYAML on every case in `tests/fixtures/frontmatter_yaml.json`: same values for the keys a rule reads, and where YAML rejects or reads differently it fails closed; `OPEN_GAPS` (silent disagreements) is empty and must stay so, `DIVERGENCES` and `DIVERGENCE_PATTERNS` list each deliberate one with its reason; the generator holds the case list | `tests/test_frontmatter_yaml.py` (stdlib only; the fixture comes from `scripts/gen_frontmatter_fixture.py`, and the test fails when the two case lists drift) |
| The frontmatter reader takes exactly this: a bare key (`[A-Za-z][\w-]*`) with a space after the colon; a value that fits on the key line, plain or quoted (no multi-line plain or quoted scalar), with `#` comments; a `\|` or `>` block scalar (header with optional chomping and indent digit); a block list of one-line items; and, under a key no rule reads (such as `metadata:`), a nested mapping whose every line is itself one of these. The YAML 1.1 words `null`, `Null`, `NULL`, `~` read as null and `yes/no/on/off/true/false` (as `yes`, `Yes`, `YES`, and so on, as PyYAML resolves them) as booleans, for every key, so `disable-model-invocation: yes` is true; as a list item they are an ERROR. Everything else is an ERROR naming the line and the reason, never a silent drop: a value on the line after the key, a continuation line, a zero-indent `- ` after a plain value, flow lists and mappings, anchors, tags, aliases, a value or item that starts with a YAML indicator, a quoted key, `key:#x`, `a: b: c`, an unclosed quote, bare text, an item before a key, a tab after a dash, a null or boolean item, a control character (C0, DEL, C1, line and paragraph separators), a mapping under a key a rule reads, a broken line inside a nested mapping, and an opener other than exactly `---` | check_kit `frontmatter_problems`, one test per reason in `tests/test_check_kit.py`, the generated per-key cases in the differential test, and `python scripts/gen_frontmatter_fixture.py --fuzz N --seed S` (dev-only property check, not in CI: check_kit's ERRORs must cover the ERRORs its rules give on PyYAML's own reading) |
| Hook template resolves the project root and config the same way in every mode, reports an invalid config (exit 2), blocks protected paths, reports lint failures, never runs a shell, and, when `review_gate` is on, blocks Stop while HEAD has commits not on the base and no `<git common dir>/kit-reviews/<sha>.md` | `tests/test_guard_hook.py` |
| In `docs/**/*.svg`, no text overflows its container rect or the canvas, no text is crossed by a stroked line/path/rect border, no two texts overlap, measured with the bundled Liberation Sans (Arial metrics) | `check_svg.py` |
| Third-party text keeps its licence notice | NOTICE + LICENSES/ (prose: check nested credits, e.g. `pr/CREDITS.md`, when vendoring) |

## Judgment calls
- Forked skills (`upstream.json`): never edit them by hand except for an appended block marked `<!-- kit: local addition -->`; record it in UPSTREAM.md. Refresh with `sync_upstream.py vendor --source <repo> --ref <sha>` after reading `diff --show`, then re-apply the local additions.
- Kit skills and agents: English, no project-specific details; agents reply in the user's or CLAUDE.md's language.
- Reference other skills as `kit:<name>`, never bare: user-level copies with the same name may exist (bare names resolve when only one copy exists; tested 2026-12-10, Claude Code 2.1.278).
- A skill with `disable-model-invocation: true` is user-only: not preloaded into agents and not callable by the model (tested 2026-12-10). Kit skills that agents need must not set it; Matt Pocock's user-driven flows keep it, and agents suggest the `/kit:` command instead.
- `memory: project` works for plugin agents (memory dir `.claude/agent-memory/kit-<agent>/`); `skills:` accepts both bare and `kit:` names (tested 2026-12-10).
- `memory:` silently adds Read, Write and Edit, and they work outside the memory dir; a read-only agent gives up memory (docs, read 2026-12-10).
- Bash cannot be limited per command in agent frontmatter: `tools: Bash(git status*)` still gives full Bash, and `disallowedTools: Bash(echo *)` removes Bash entirely (tested 2026-12-10). An agent that needs a shell is not read-only and must not say so (security-auditor); one that must be read-only has no shell (critic).
- Subagents never get AskUserQuestion, so a preloaded skill must not depend on asking the user; the caller's brief supplies what the skill would ask for.
- `isolation: worktree` branches from the default branch, not the caller's HEAD: the agent checks out the commit its brief names first (adversarial-reviewer). Its memory would be written inside that worktree and deleted with it (seen in a smoke test, 2026-12-10), so such an agent has no `memory`.
- Models: agents whose judgment decides the outcome (`coordinator`, `critic`, `adversarial-reviewer`, `ui-reviewer`) use `inherit`; agents that execute a detailed brief whose result is verified afterwards use `sonnet`. A smoke test with every agent on Opus spent 96% of its estimated cost there (2026-12-10).
- Subagents nest at most three layers below the main session; `Agent(a, b)` allowlists apply only to the main session (`claude --agent`), so the coordinator is main-session only.
- SVG text is measured with the bundled Liberation Sans, not system Arial: Windows renders Arial at weight 800 as Arial Black, about 16% wider, so a Windows-only check flagged overflow that macOS and Linux readers never see (measured 2026-12-10).
- slop-guard (0.5.0) lints only English prose for people: README.md scores 85, while agent files and skills score 5 to 74 because lists, colons and bold count as tells, and it passes Vietnamese silently (README.vi.md 92), so pick the lint by language (measured 2026-12-14); `kit:prose-lint` holds the choice, the commands and what to leave out. Never point it at agent-facing prose. Vietnamese prose uses the forked `viet-nhu-nguoi` `scan.py` (README.vi.md 10, an LLM-style sample 55, agent files 5 to 11; threshold 30).
- Hooks are never shipped in the plugin (they would always fire); they live as templates in `guardrails-bootstrap/templates/`.
- The repo was renamed from `claude-agent-kit` to `trust-the-exit-code` (2026-12-11); the marketplace keeps the name `claude-agent-kit` so existing installs (`kit@claude-agent-kit`) keep working. Do not rename it: every install would have to re-add the marketplace.
- Claude Code loads project settings, hooks included, only from the directory where `claude` starts: a session started in a subfolder of a repo with guardrails gets no hooks and no warning (`/hooks` shows "no hooks yet"), while one started at the root blocks a protected path through `"$CLAUDE_PROJECT_DIR"` on Windows (tested 2026-12-15, Claude Code 2.1.347). guardrails-bootstrap and its CLAUDE.md template therefore tell the owner to start from the root.
- Before merging any change to the frontmatter reader in `check_kit.py`, run `python scripts/gen_frontmatter_fixture.py --fuzz 3000 --seed 7` (about a minute, needs PyYAML) and require `failures 0`; for a reader change also try one new seed. CI cannot run it, and a reader that accepted what YAML rejects came back four times in one review (2026-12-15) while the fixture stayed green; the fuzz, added for the third, caught the fourth.
- A local marketplace is read in place: every project sees edits at its next session. Develop on a branch; keep `main` working.
- Bump `version` in `plugins/kit/.claude-plugin/plugin.json` when a change reaches `main`: `claude plugin update` compares versions only, so an unchanged version leaves installs on their old cached copy (seen 2026-12-11, cache 10 commits behind, Claude Code 2.1.278).
- `"agent": "kit:coordinator"` in `.claude/settings.local.json` starts every session in that repo as the coordinator (tested 2026-12-11). A Stop hook exiting 2 sends its stderr back and keeps the turn going; the next Stop has `stop_hook_active` and is let through (tested 2026-12-11).
