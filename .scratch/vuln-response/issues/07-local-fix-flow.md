# 07: Fixing Findings locally: coordinator starts the upgrader, which fixes on its own branch

Spec: docs/specs/vuln-response.md (glossary: Advisory, Finding, Accepted finding; ADR 0001).

**What to build:** When the scan exits 1, the coordinator starts `kit:dependency-upgrader` as a background agent with the Findings, after checking no `deps/` pull request, branch or worktree exists for the same package and any alias. The agent (keeping its memory, never run with worktree isolation) fetches, creates its own worktree in the system temp directory with `deps/<canonical id>-<package>` from the remote default branch (skipping as in progress if such a branch exists), confirms the Finding exists on the default branch (else reports it), fixes one package per branch across every lockfile in urgency order, rescans with force after each upgrade, and removes its worktree (reporting, never forcing, when git refuses). With no remote, no `gh` login or a non-GitHub host it stops at a committed local branch and reports "not pushed: <reason>". It never adds or edits an Accepted finding.

**Blocked by:** Ticket 02, Ticket 03, Ticket 05

**Status:** ready-for-agent

- [ ] `dependency-upgrader` preloads `kit:vuln-scan`; its rules updated as in the spec; `check_kit` green
- [ ] Smoke test (b): throwaway repo with no remote and a known vulnerable pin, `claude -p` with the coordinator: one upgrader starts, a local `deps/` branch with the fix exists, the report says "not pushed: no remote"; evidence in the review record
- [ ] Plugin version bumped; full check green
