---
name: guardrails-bootstrap
description: "Set up the deterministic floor of a repo: one check command (lint, strict types, import boundaries, dead code, tests) run identically by a pre-commit hook, CI and Claude Code hooks that block protected paths and lint every edit. Python and TypeScript templates included; a local mode keeps every file out of git when the team will not commit them. Use for /guardrails-bootstrap, when a repo has no lint/type/test gate, or when layer-audit reports layers 2 or 6 below 2."
---

# Guardrails bootstrap

Goal: a fresh agent cannot land a change that breaks the repo's mechanical rules, and finds out within seconds, not at review. Templates live in [templates/](templates/).

Work in this order; each step ends with a command that passes.

## 1. Read what exists

Find the existing commands (package scripts, Makefile, `pyproject.toml`, CI, pre-commit, `.claude/settings*.json`). Extend them; never add a second linter or a second check entry point. Run them and note what fails today.

## 2. One check command

Create or extend a single entry point that runs every fast deterministic check and exits non-zero on any failure:

- Python: [templates/python/check.py](templates/python/check.py) as `tools/check.py` with tool config from [templates/python/pyproject-tools.toml](templates/python/pyproject-tools.toml): ruff (+ banned-api messages that name the fix), pyright strict, import-linter contracts for module boundaries, vulture for dead code, pytest.
- TypeScript: an `npm run check` script chaining `tsc --noEmit` (with [templates/ts/tsconfig.strict.json](templates/ts/tsconfig.strict.json)), eslint ([templates/ts/eslint.config.mjs](templates/ts/eslint.config.mjs), `no-restricted-imports` messages that name the fix), knip for unused exports ([templates/ts/knip.json](templates/ts/knip.json)), vitest. For package boundaries ask the user to run `/kit:setup-ts-deep-modules` (user-invoked).

- Config or DSL repos (dashboards, LookML, YAML pipelines, Terraform): the platform's own validator if it has a CLI, plus a stdlib Python `tools/check.py` that parses the files and checks the project's rules: every referenced field exists, names are unique, conditionals balance, and each row of the impact checklist (step 5) that a parser can decide.

In an empty or early repo (under about 2,000 lines of code; `kit:kickoff` measures it), fix the violations now; keep a baseline only for one the owner agrees to defer. Otherwise, if the repo fails a strict setting today, do not weaken the setting silently: enable it with a baseline or per-file ignores listed in one place, and say how many remain (a ratchet: new code must pass).

## 3. Same command in three places

1. **Pre-commit**: Python [templates/python/pre-commit-config.yaml](templates/python/pre-commit-config.yaml); JS/TS use `kit:setup-pre-commit` (Husky + lint-staged).
2. **CI**: [templates/ci/check.yml](templates/ci/check.yml) runs exactly the local command.
3. **Claude Code hooks**: copy [templates/hooks/guard.py](templates/hooks/guard.py) to `.claude/hooks/guard.py`, merge [templates/settings.json](templates/settings.json) into `.claude/settings.json` (each entry is `"command": "python"` with `"args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/guard.py", "<mode>"]`: no shell runs it, so exit code 2 blocks under Git Bash, PowerShell and in Grok Build alike, and the path survives a `cd`; copy the entries as they are, braces included; it needs Claude Code 2.1.139 or later and a `python` executable on PATH, and without either the hook does not run and protected files can be edited, so on a machine with only `python3` write that name as the `command` and always do the proof in step 5), and write `.claude/guardrails.json` from [templates/guardrails.json](templates/guardrails.json): `protected` globs are blocked before an edit (data, secrets, generated files, pre-registered plans), `lint` runs the per-file linter after each edit and sends failures back to the agent, and the optional `review_gate` (the `Stop` hook) keeps the main session working while the branch has commits nobody reviewed (see `kit:orchestrate`). The template leaves it off: add `"review_gate": {"base": "<default branch>"}` only when the owner asks for it (an agent running this skill takes that from its brief), and in a committed config only when everyone on the team has the kit, since the message sends Claude to `kit:adversarial-reviewer`. The optional `prose_lint` (also the `Stop` hook) runs `kit:prose-lint` on the main agent's last reply and sends the hit list back; the commands, thresholds and what counts as free prose are in that skill, not repeated here. It stays off until the owner asks for it (`"prose_lint": {}` turns it on with the defaults). Keys: `scan`, `vi_max`, `en_min`, `min_words`, `timeout_s` (one budget for all tools, at most 110, under the `Stop` entry's `"timeout": 120`). The hook finds `scan.py` only through `scan` (an absolute path, or one relative to the project root), so the agent that sets it up writes the absolute path of the installed kit's `viet-nhu-nguoi/scripts/scan.py` (the "Base directory for this skill" shown when `kit:viet-nhu-nguoi` loads, plus `/scripts/scan.py`); a missing or wrong path is reported, never passed, and English needs `uv`. A reply that mixes the two languages is linted whole by both tools, and its Vietnamese paragraphs once more alone. Unlike a manual run of `kit:prose-lint`, the gate keeps leading labels. The second `Stop` in a row always passes, so the reply sent after the review gate blocked, or after a lint block, is not linted. The path names a machine's install, so keep it out of a committed config the team shares (local mode, or `.claude/guardrails.json` excluded). A `protected` or `lint` glob that can never match (empty, a space at an end, a backslash, a leading `./`, a trailing `/`) and a key written twice are reported as an invalid config, not ignored: write `data/**` to cover a folder. `protected` covers Claude's file-editing tools only; a shell command can still write there, so also add `permissions.deny` rules for the riskiest paths or keep that data outside the repo. For destructive git commands use `kit:git-guardrails-claude-code`.

Hooks are Python so they run on Windows too. Ask before writing `.claude/settings.json` if it already has hooks. On a repo that already has `.claude/hooks/guard.py`, replace it with the template and replace every old guard.py entry in both `.claude/settings.json` and `.claude/settings.local.json` with the form above, never add one beside it (both would run), so re-running this skill repairs an old setup. In local mode, when the committed settings still hold the old entries, ask the owner before changing them. The hook finds the project root through git (a worktree without its own `.claude/guardrails.json` uses the main checkout's, when git can name one), checks a file edit against the session's config and the config of every repo that encloses the edited file (a nested `.git` can add rules, never remove one), and reports an invalid config instead of ignoring it.

Claude Code loads `.claude/settings.json` and `.claude/settings.local.json` only from the directory where `claude` was started, not from a parent: a session started in a subfolder of the repo runs none of these hooks and none of their `permissions.deny` rules, so the shell fallback above is gone too, and nothing says so (`/hooks` shows "no hooks yet", and a file denied by `Read(...)` reads normally; tested 2026-12-15, Claude Code 2.1.347). Claude Code does read a parent folder's CLAUDE.md from a subfolder, so the template's start-from-root line still reaches such a session. Tell the owner to start `claude` from the project root, and keep the line in the CLAUDE.md template that says so. A `cd` inside a session started at the root is fine: that is what `${CLAUDE_PROJECT_DIR}` in the entries is for.

### Usage log (opt-in)

The settings template carries a `PreToolUse` entry for `Skill|Agent` that runs `guard.py usage`; with no `usage_log` key it does nothing. To see which skills and agents are never used (input for `kit:prose-audit`), add `"usage_log": true` to `.claude/guardrails.json` when the owner asks for it (an agent running this skill takes that from its brief). Each Skill or Agent call, from subagents too, then appends one JSON line (`ts`, `tool`, `name`, `session_id`, and `agent_id` for a subagent) to `<git common dir>/kit-usage.jsonl`: inside `.git`, so never committed and shared by worktrees. `python .claude/hooks/guard.py usage-report [--since YYYY-MM-DD]` prints `count`, tool and name, most used first; a skill that never appears was not called in that period. Appends are serialized by a lock, so parallel calls lose nothing. This mode never blocks: any failure, an invalid `guardrails.json` included, is one line on stderr and exit 1 (other modes exit 2 on an invalid config); a malformed line in the log makes the report exit 1 and name the line, blank lines are skipped. Local mode: the entry goes in `.claude/settings.local.json` like the others.

### No Claude attribution (opt-in, off by default)

Claude Code adds a `Co-Authored-By: Claude` trailer to commits it makes and a "Generated with Claude Code" line to PRs. When the owner says they want neither (the caller's brief says so; a subagent cannot ask), add `"attribution": {"commit": "", "pr": "", "sessionUrl": false}` to `.claude/settings.json` (`settings.local.json` in local mode). `sessionUrl` covers the `Claude-Session:` trailer and the link in pull requests that cloud and Remote Control sessions add (documentation, read 2027-01-01, not run). It is not in the template. Tested 2026-12-19, Claude Code 2.1.353, with `commit` and `pr`: `claude -p` commits carried the `Co-Authored-By` trailer 2 of 2 times without the setting and 0 of 2 with it. Like every project setting it applies only to sessions started at the project root.

### Local mode

When the team will not have these files in the repo, install the same pieces without committing any of them: CLAUDE.md and AGENTS.md (Claude Code reads CLAUDE.md tracked or not), `tools/check.py`, `.claude/hooks/guard.py`, `.claude/guardrails.json`, and the hooks in `.claude/settings.local.json` instead of `.claude/settings.json` (same entries). Add each path to `.git/info/exclude` (local to this clone, never pushed), use `.git/hooks/pre-commit` running the check command instead of a committed pre-commit config, and skip CI (the weekly scan workflow too; `tools/vuln_scan.py` is installed and excluded like the rest). Prove it: `git status --porcelain` lists none of them (a file git already tracks, such as an existing AGENTS.md, cannot be hidden by `.git/info/exclude`: say so and leave it unedited instead of claiming it is listed by none).

To make every session started at the repo root run as the coordinator, add `"agent": "kit:coordinator"` to the same settings file. Check it once: a new session there should answer as the coordinator and list its routing table.

### Weekly vulnerability scan

Install the dependency watch of `kit:vuln-scan`, so a project nobody opens for weeks is still scanned:

- Copy `vuln_scan.py` from the `kit:vuln-scan` skill folder (its "Base directory for this skill") to `tools/vuln_scan.py`. Copy it again when the kit's copy changes: a session reports a project copy that differs.
- `osv-scanner.toml` is already in the `protected` list of [templates/guardrails.json](templates/guardrails.json) (accepted risks are signed by a person, never by an agent's edit); keep it there when merging an existing config.
- Copy [templates/ci/vuln-scan.yml](templates/ci/vuln-scan.yml) to `.github/workflows/vuln-scan.yml`. It runs weekly and by hand with `contents: read` and `issues: write`, installs a pinned `osv-scanner` release after checking its SHA-256, runs `tools/vuln_scan.py --force --issue-body <previous body>`, keeps one issue open while there are Findings or broken accepted findings, closes it when clean and fails the job when the scan cannot run. No Claude, no API key. Tell the owner two things the template says: GitHub disables scheduled workflows on a public repository after 60 days without activity, and `issues: write` should be confirmed with one manual run (Actions tab, "Run workflow") on the real repository.
- Do not add Dependabot or Renovate configuration. A project that already has one keeps it.
- Local mode: install the script and the protection, not the workflow, and say "no weekly CI scan in local mode" in the reply. The session notice says the same.

## 4. Optional heavier gates

Add when the code base earns them, as separate slower commands (nightly or pre-release), not in the fast path:
- mutation testing: mutmut (Python), Stryker ([templates/ts/stryker.config.json](templates/ts/stryker.config.json)); see `kit:test-audit` for reading the score;
- property-based tests: Hypothesis, fast-check;
- formal checks: `kit:formal-check`.

## 5. Prove it

For each new gate, make one deliberate violation (banned import, type error, edit to a protected path), show the gate failing with a message that names the fix, then revert. In a repo with no code yet, make the violation in a throwaway file and delete it afterwards. Record each rule in the CLAUDE.md rule table ([templates/CLAUDE.md.tmpl](templates/CLAUDE.md.tmpl)). Write AGENTS.md beside CLAUDE.md from [templates/AGENTS.md.tmpl](templates/AGENTS.md.tmpl) (a pointer to CLAUDE.md, which stays the one source): the Grok Build desktop reads AGENTS.md, the Grok Build TUI reads CLAUDE.md. Never replace an existing AGENTS.md, with the care this skill takes with an existing CLAUDE.md and settings: add the template's pointer line at its top, or leave it and report. If the review gate is on, prove it too: a commit on a branch, then a session that tries to finish is sent back to review.

Fill the template's impact checklist: what a change in this repo can affect beyond the files it touches (callers, other screens or reports on the same data, links in and out, shared filters or state), each with the command that checks it. Reviewers get it in their brief; rows a parser can decide go into the check command.

## Reply

The check command, what each gate enforces, whether the weekly scan was installed (or why not), the proof (command + failing output) per gate, the ratchet baselines left, and anything you did not install and why.
