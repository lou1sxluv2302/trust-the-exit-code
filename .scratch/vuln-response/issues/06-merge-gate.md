# 06: merge_gate: the only path to merging a dependency pull request

Spec: docs/specs/vuln-response.md (glossary: Advisory, Finding, Accepted finding; ADR 0001).

**What to build:** A tested script that decides whether a dependency pull request may merge, computing every condition itself. It refuses unless: CLAUDE.md on the default branch exists (else "local mode: no auto-merge"), has no exact `Dependency PRs: no auto-merge` line and has a `Check everything:` command; local HEAD equals the PR head; every changed file is on the dependency-file allowlist; the check command passes (bash, else `cmd /c`); PR checks all pass within 30 minutes; the version step computed from all-packages scans of the base tree (temporary detached worktree, removed after) and head tree is acceptable (patch or minor; below 1.0 minor is major; below 0.1 any step is major; non-semver is major; new packages without a Finding accepted; removed accepted). It merges with the first allowed method, `--match-head-commit` and `--delete-branch`, never `--admin`. Exit 0 merged, 1 refused (reason printed), 2 could not run.

**Blocked by:** Ticket 04

**Status:** ready-for-agent

- [ ] Seam 2 tests with `gh` and `osv-scanner` stubbed cover every condition in the spec's Testing Decisions, including the stored scan result being unchanged afterwards
- [ ] A new `check_kit` rule allows the text `gh pr merge` in plugin files only inside this script, with a test that fails on another file
- [ ] Plugin version bumped; full check green
