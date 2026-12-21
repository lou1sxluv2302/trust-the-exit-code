# 01: Basic scan: kit:vuln-scan finds Findings and reports by exit code

Spec: docs/specs/vuln-response.md (glossary: Advisory, Finding, Accepted finding; ADR 0001).

**What to build:** A new model-invocable skill `kit:vuln-scan` with one stdlib scan script (Python 3.11+). Run in a project, it scans the working tree recursively with `osv-scanner`, joins ids through aliases into one **Advisory** with a canonical id (GHSA, else CVE, else the smallest id), and prints one **Finding** per (Advisory, lockfile, package), grouped by Advisory, plus a summary and a machine-readable form behind a flag. Exit 0 clean, 1 Findings, 2 not scanned.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] The real `osv-scanner` has been run once on a throwaway repository with a known vulnerable pin; its JSON is kept as a test fixture and the severity and alias field locations are recorded in the spec's Further Notes
- [ ] Exit 2 with the platform install command when `osv-scanner` is missing; exit 2 on scanner exit 127, on exit 128 ("no lockfile found"), on unreadable output, and when an `osv-scanner.toml` exists below the root (path named)
- [ ] Aliases merge into one Advisory; the same Advisory in two lockfiles gives two Findings; canonical id rule tested
- [ ] Tests run the script as a real process with `osv-scanner` replaced by a stub on PATH (per-platform launcher, as in the hook tests) and pass under `KIT_STRICT_SKIPS=1 python scripts/run_tests.py`
- [ ] README.md and README.vi.md list the skill; plugin version bumped; CLAUDE.md Rules table has one row naming the new tests; full check command green
