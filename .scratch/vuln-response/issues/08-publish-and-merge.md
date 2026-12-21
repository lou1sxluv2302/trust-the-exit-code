# 08: Pushing, pull requests, merge_gate and majors

Spec: docs/specs/vuln-response.md (glossary: Advisory, Finding, Accepted finding; ADR 0001).

**What to build:** On a GitHub remote with `gh` logged in, the upgrader pushes each `deps/` branch, opens its pull request and runs `merge_gate` from its worktree in the shell's background mode, reporting the result. An urgent Finding fixable only by a major becomes a draft pull request with breaking changes and the check result; the coordinator runs `kit:adversarial-reviewer` on it and marks it ready only when the review passes. Other majors are reported deferred. When a Dependabot or Renovate PR for the package exists, the agent works on it with the same cooldown and identity checks. The coordinator's "Never decided alone" gains the named exception for this work and nothing else; the session's final report lists merged, opened, prepared, deferred and not-pushed items.

**Blocked by:** Ticket 06, Ticket 07

**Status:** ready-for-agent

- [ ] Agent and coordinator prompts updated, old "a major upgrade goes back to the caller" line replaced; `check_kit` green
- [ ] Smoke test (c), optional and only with the owner's yes (it uses a GitHub repository): a patch PR opens and merges through merge_gate only after its checks pass
- [ ] Plugin version bumped; full check green
