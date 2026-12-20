# 05: Coordinator scans at session start

Spec: docs/specs/vuln-response.md (glossary: Advisory, Finding, Accepted finding; ADR 0001).

**What to build:** Every kit session scans without the owner asking. After loading `kit:orchestrate`, the coordinator calls `kit:vuln-scan`, starts the script in the shell tool's background mode and answers the owner without waiting. On exit 0 it notes "clean" for the final report; on 3 it tells the owner which Accepted findings are broken; on 2 it reports "not scanned" and the reason (once per fingerprint). It also reports, once, a project copy of the script that differs from the plugin's (with the fix) and a missing weekly workflow (or "no weekly CI scan in local mode"). Exit 1 handling is ticket 07.

**Blocked by:** Ticket 01, Ticket 04

**Status:** ready-for-agent

- [ ] Coordinator prompt updated; `check_kit` green (including the worktree-checkout rule if isolation is mentioned)
- [ ] Smoke test (a): `claude -p --plugin-dir plugins/kit --agent kit:coordinator` with a cheap model in a clean throwaway repo; the first reply arrives before the scan ends and no agent is started; evidence recorded in the review record
- [ ] Plugin version bumped; full check green
