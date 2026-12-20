# 03: Accepted findings and a scanner config that cannot hide anything

Spec: docs/specs/vuln-response.md (glossary: Advisory, Finding, Accepted finding; ADR 0001).

**What to build:** The owner can leave an Advisory unfixed only through an **Accepted finding** in the root `osv-scanner.toml`. The scanner never sees an ignore: the script passes it a temporary copy of the config without `[[IgnoredVulns]]` and without any `ignore` key of `[[PackageOverrides]]`, and decides acceptance itself.

**Blocked by:** Ticket 01

**Status:** ready-for-agent

- [ ] An entry is valid when `reason` starts with `accepted by <name>:` and `effectiveUntil` is present, not before today and at most 90 days after today (UTC)
- [ ] A valid entry removes the matching Findings in every lockfile, matched on any alias; an invalid entry removes nothing
- [ ] A `[[PackageOverrides]]` ignore is reported as broken, is not passed to the scanner (the stub records the config it received), and the vulnerability it would hide stays a Finding
- [ ] Exit 3 when there are no Findings but broken entries; exit 1 lists broken entries too
- [ ] Tests cover valid, missing name, missing expiry, expired, over 90 days, alias match, PackageOverrides ignore, exit 3 and exit 1 with broken entries; full check green
