# Scan for vulnerable dependencies in the kit session, with a weekly CI scan as the safety net

The kit patches vulnerable dependencies in the owner's own projects as soon as it finds them. The scan is a script (`osv-scanner` plus the CISA KEV list), not an agent: the coordinator starts it in the background at the start of a session, at most once a day per repo or again when HEAD, a lockfile or the accepted list changed, and starts `kit:dependency-upgrader` only when there are **Findings**; the agent works in a worktree it creates from the remote default branch. A weekly CI job runs the same script and opens an issue, so a project nobody opens for weeks is still watched. Nothing runs Claude without a person starting the session, so no API key and no spend outside the owner's plan (owner, 2026-12-20).

## Considered Options

- **Cloud scheduled tasks** (formerly routines): run on the owner's plan, but they are a research preview, belong to one personal account, and it is not known whether a cloud session loads the kit plugin.
- **Claude in CI** with an API key: metered spend, and an agent changing code with nobody watching.
- **Dependabot or Renovate security PRs**: they skip the release-age cooldown for security updates (Dependabot options reference: "The `cooldown` option is only available for version updates, not security updates"), which removes the kit's supply-chain check, and they would duplicate the agent's PRs. A project that already uses one keeps it; the agent then works on that bot's PR.
- **An agent at every session start**: spends plan usage on every session even when there is nothing to fix.

## Consequences

- A machine without `osv-scanner` reports "not scanned", never "clean"; the agent does not install it.
- Security patch and minor upgrades (a pre-1.0 minor or a non-semver change counts as major) are judged by a tested script that never merges and reports `mergeable` or every reason it refuses (owner, 2026-12-21: the owner merges by hand); it checks the default branch's CLAUDE.md, the local check command, the pull request's checks and head commit, and the version step itself. An urgent major arrives as a draft pull request reviewed adversarially; other majors are deferred. A project opts out with `Dependency PRs: no auto-merge` in its CLAUDE.md: the script then never says `mergeable` for it.
