# 02: Urgency from KEV and severity

Spec: docs/specs/vuln-response.md (glossary: Advisory, Finding, Accepted finding; ADR 0001).

**What to build:** Each **Finding** carries an urgency computed only by the script: urgent when any id of its Advisory is in the CISA KEV catalog or its severity is critical, high when severity is high, normal otherwise, with "no score" shown when there is none. KEV comes from the `cisagov/kev-data` mirror, cached 24 hours in the git common directory.

**Blocked by:** Ticket 01

**Status:** ready-for-agent

- [ ] Severity read in order: numeric `max_severity` (9+ critical, 7 to below 9 high), else `database_specific.severity` label, else no score
- [ ] KEV match on any alias, uppercased
- [ ] Download failure uses the stale cache and prints its age; no cache means severity only and the output says KEV data is missing
- [ ] Tests cover urgent by KEV, by number, by label, high, normal, no score, fresh, stale and missing KEV (KEV served from a local fixture, no network in tests)
- [ ] Full check command green
