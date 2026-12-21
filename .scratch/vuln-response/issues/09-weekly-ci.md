# 09: Weekly CI scan and bootstrap

Spec: docs/specs/vuln-response.md (glossary: Advisory, Finding, Accepted finding; ADR 0001).

**What to build:** A project bootstrapped with `kit:guardrails-bootstrap` gets the scan script copied as `tools/vuln_scan.py`, `osv-scanner.toml` added to the protected paths, and a weekly workflow (also runnable by hand, read contents and write issues, actions pinned by SHA) that downloads a pinned `osv-scanner` binary and checks its SHA-256, runs the script with force, and keeps one issue in sync: created or updated on exit 1 or 3 with the body from the script's issue-body mode, closed on exit 0, job failed on exit 2. Local mode installs the script and protection but not the workflow, and says so.

**Blocked by:** Ticket 02, Ticket 03, Ticket 04

**Status:** ready-for-agent

- [ ] Scan script gains the issue-body mode: first-seen date carried over by any alias, today for new, fixed Findings dropped, deadlines urgent 3 days / others 30 days, broken entries in their own section; tested
- [ ] Bootstrap skill and templates updated; `check_pinned_actions` green; the 60-day schedule note is in the template
- [ ] Smoke test, only with the owner's yes (it creates a throwaway GitHub repository): the workflow run by hand creates, updates and closes the issue, confirming `issues: write` suffices
- [ ] Plugin version bumped; full check green
