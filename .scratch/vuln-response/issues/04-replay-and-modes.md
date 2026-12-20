# 04: Daily limit, replay, lock, one-time notices, force and all-packages modes

Spec: docs/specs/vuln-response.md (glossary: Advisory, Finding, Accepted finding; ADR 0001).

**What to build:** Opening many sessions does not rescan: within 24 hours and with an unchanged fingerprint the script replays the stored result with its exit code. A lock stops two sessions from scanning at once. Notices meant to appear once are remembered. The force flag and the all-packages mode always scan without touching the stored state.

**Blocked by:** Ticket 01

**Status:** ready-for-agent

- [ ] Fingerprint = HEAD + hash of every scanner source file + hash of the root `osv-scanner.toml` + today's UTC date; a change triggers a scan
- [ ] Replay returns the stored exit code; force always scans, takes no lock, never writes the stored result
- [ ] Exclusive lock with a bounded wait (usage-log pattern); a held lock reports "scan already running"
- [ ] A `notified` record makes each one-time notice (not scanned for this fingerprint, script copy differs for this hash pair, weekly workflow missing) print once; a flag reprints
- [ ] `--all-packages` lists every (lockfile, package, version) the scanner resolved and implies force
- [ ] Tests for each of the above, including the lock held by another process; full check green
