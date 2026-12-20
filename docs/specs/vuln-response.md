# Spec: vulnerability response in projects that use the kit

Status: ready for agent. Design settled with the owner on 2026-12-20 (grill-with-docs session); see GLOSSARY.md (Advisory, Finding, Accepted finding), docs/adr/0001-vuln-scan-in-session.md and docs/research/cve-flow.md.

## Problem Statement

The owner runs the kit in several of their own projects, some large and in more than one language. Vulnerabilities in dependencies are published and exploited often, and today nothing in those projects notices them. `kit:dependency-upgrader` fixes vulnerable dependencies well (a smoke test on 2026-12-20 fixed 14 advisories and stopped correctly at a major upgrade), but only when someone thinks to call it. A new vulnerability can sit in a project for weeks. When it is found, every **Finding** waits in the same queue whatever its danger, a major upgrade stops at "deferred" with nothing prepared, and a finding someone chose to ignore is ignored forever.

## Solution

The kit takes on security patching for every project it is installed in. When the owner opens a kit session, the coordinator starts a scan in the background: a script, not an agent, so a clean project costs no plan usage. When the scan reports **Findings**, the coordinator starts `kit:dependency-upgrader` in its own worktree, in parallel with the owner's work. It fixes every **Finding** in order of urgency, opens a pull request, and merges security patch and minor upgrades on its own when the project's check command and the pull request's CI are green. A major upgrade arrives as a prepared pull request with its breaking changes listed and an adversarial review done, for the owner to merge. A weekly CI job runs the same scan and opens an issue, so a project nobody opens for weeks is still watched. A **Finding** can be left unfixed only as an **Accepted finding**: recorded by a person, with a reason and an expiry at most 90 days away. Nothing runs Claude without a person starting the session, so there is no API key and no spend outside the owner's plan.

## User Stories

1. As the owner, I want every kit session to check my project's dependencies for **Advisories** without my asking, so that new vulnerabilities are found within a day of my next session.
2. As the owner, I want the check to run in the background, so that it never delays the work I opened the session for.
3. As the owner, I want a clean project to cost no plan usage, so that scanning every session is free.
4. As the owner, I want the scan to run at most once a day per repository, so that opening many sessions does not repeat the same work.
5. As the owner, I want the scan to run again when a lockfile has changed since the last scan, so that a dependency I just added is checked at once.
6. As the owner, I want one **Advisory** with several ids (CVE, GHSA, PYSEC) counted once, so that the report is not inflated by aliases.
7. As the owner, I want each **Finding** to name the package, the version in use, the advisory ids, the first fixed version and its urgency, so that I can see the risk at a glance.
8. As the owner, I want a **Finding** that is listed in CISA's Known Exploited Vulnerabilities catalog, or that has a CVSS score of 9 or more, marked urgent, so that actively exploited and critical issues are fixed first.
9. As the owner, I want a **Finding** with a CVSS score from 7 to below 9 marked high and the rest normal, so that the order of work follows the danger.
10. As the owner, I want the scan to still work when the KEV catalog cannot be downloaded, with urgency from CVSS alone and a clear note that KEV data was missing, so that being offline never hides findings.
11. As the owner, I want the KEV catalog cached for a day, so that sessions do not download it again and again.
12. As the owner, I want a machine without `osv-scanner` to report "not scanned" with the exact install command for its operating system, never "clean", so that a missing tool cannot look like a safe project.
13. As the owner, I want the kit never to install `osv-scanner` or other tools on my machine by itself, so that changes to my machine stay my decision.
14. As the owner, I want a scanner crash or unreadable output reported as "not scanned", so that a broken scan is never read as a pass.
15. As the owner, I want `kit:dependency-upgrader` started only when there are **Findings**, so that plan usage is spent only when there is something to fix.
16. As the owner, I want every **Finding** fixed in the session that found it, urgent ones first, so that nothing waits in a queue.
17. As the owner, I want the fixing agent to work in its own worktree on a `deps/` branch, so that it never touches the checkout I am working in.
18. As the owner, I want the fix delivered as a pull request, never a direct push to the default branch, so that every change goes through CI.
19. As the owner, I want a security patch or minor upgrade merged automatically when the project has a check command, that command passes locally, and the pull request's CI passes, so that routine fixes land without my attention.
20. As the owner, I want automatic merging skipped when any of those three conditions is missing, leaving an open pull request, so that nothing merges without proof.
21. As the owner, I want to switch automatic merging off for a project with one line in its CLAUDE.md, so that a sensitive project can require my approval for every upgrade.
22. As the owner, I want an urgent **Finding** that only a major upgrade fixes to arrive as a prepared pull request with the breaking changes from the changelog, the check command result and an adversarial review, so that I only have to decide and merge.
23. As the owner, I want a major upgrade for a non-urgent **Finding** reported as deferred with its reason, so that large changes for small risks wait for me.
24. As the owner, I want the existing supply-chain rules of `kit:dependency-upgrader` kept (release-age cooldown except for the release that fixes the advisory, package identity, install scripts, no new direct dependency without approval), so that fast patching does not open a new attack path.
25. As the owner, I want to leave a **Finding** unfixed only by recording an **Accepted finding** with my name, a reason and an expiry at most 90 days away, so that every exception has an owner and an end.
26. As the owner, I want the scan to fail when an **Accepted finding** has no named person, no expiry, an expiry more than 90 days away or an expiry in the past, so that exceptions cannot rot.
27. As the owner, I want **Accepted findings** kept in the scanner's own configuration file, so that CI and local sessions read the same list.
28. As the owner, I want an agent never to add an **Accepted finding**, so that only a person accepts risk.
29. As the owner, I want "the vulnerable code is not reachable from this project" usable only as the reason of an **Accepted finding**, never as an automatic downgrade, so that a judgment call is always signed and expires.
30. As the owner, I want a weekly CI job that runs the same scan and opens or updates one issue when there are **Findings**, so that a project I do not open for weeks is still watched.
31. As the owner, I want the CI issue to state the deadline that follows from urgency (urgent within 3 days, others within 30 days), so that I know how long I have.
32. As the owner, I want the CI job to use no Claude and no API key, so that it costs nothing and changes nothing.
33. As the owner, I want the CI scan job to fail on a scanner error rather than pass, so that a broken job is visible.
34. As the owner, I want a project that already uses Dependabot or Renovate to keep it, with the agent fixing on that bot's pull request instead of opening a duplicate, so that adopting the kit does not create noise.
35. As the owner, I want the kit not to enable Dependabot in new projects, so that security pull requests do not skip the cooldown and do not duplicate the agent's work.
36. As the owner, I want one scan script shared by the session start, the fixing agent and CI, so that all three agree on what a **Finding** is.
37. As the owner, I want the scan to cover every ecosystem `osv-scanner` supports in the repository, including subprojects of a monorepo, so that large multi-language projects are fully checked.
38. As the owner, I want the session's final report to say whether the scan ran, what it found and what was fixed, merged, prepared or deferred, so that I see the outcome without asking.
39. As a coordinator agent, I want the scan step to be part of my session-start steps, so that it happens in every kit session without a hook installed.
40. As a coordinator agent, I want the scan to tell me through its exit code whether the project is clean, has **Findings** or was not scanned, so that I decide without reading prose.
41. As `kit:dependency-upgrader`, I want the scan script available as a preloaded skill, so that I can rescan after each upgrade and prove each **Finding** is gone.
42. As `kit:dependency-upgrader`, I want each **Finding**'s urgency from the script, so that my order of work is not my own guess.
43. As a project maintainer reading the repository later, I want the reason for scanning in the session instead of cloud tasks, Dependabot or Claude in CI written down, so that I do not undo it by accident.
44. As the owner, I want the kit's own repository to verify the scan script with tests that run it as a real process, so that a change to the script cannot silently break every project.

## Implementation Decisions

- **New skill `kit:vuln-scan`**, model-invocable, holding one stdlib Python script and short instructions. It is the only scan logic; the coordinator, `kit:dependency-upgrader` and the CI template call it.
- **Scan script contract.** Input: the project root (default: the current one) and flags for forcing a scan past the daily limit and for machine-readable output. It runs `osv-scanner` over the whole repository, reads its JSON, merges ids that are aliases into one **Advisory**, joins with the KEV catalog by CVE id (aliases included, so GHSA-only npm advisories still match when they carry a CVE alias), applies **Accepted findings**, and prints one line per **Finding** (package, version, ids, first fixed version, urgency) plus a summary. Exit codes: 0 clean (no unaccepted **Findings**), 1 **Findings** present or an **Accepted finding** is invalid, 2 not scanned (scanner missing, crashed, or output unreadable). A not-scanned result names the install command for the platform (`winget install Google.OSVScanner` or `scoop install osv-scanner` on Windows, `brew install osv-scanner` on macOS and Linux, or the release binaries).
- **Urgency** is computed by the script only: urgent when the **Advisory** is in the KEV catalog or its highest CVSS score is 9 or more; high from 7 to below 9; normal otherwise or when no score exists. The exact location and format of severity in `osv-scanner` output (`max_severity` versus per-advisory `severity[].score`) is settled by running the real tool during implementation, then fixed in test fixtures.
- **KEV data** comes from the CISA catalog mirror `cisagov/kev-data` (CC0), cached for 24 hours inside the git common directory. A failed download leaves urgency on CVSS alone and the output says KEV data is missing. EPSS is not used.
- **Daily limit.** The script records the time of the last scan and a fingerprint of the repository's lockfiles inside the git common directory; without the force flag it skips (exit 0 with a "scanned within 24 h" line, or replays the last result) unless 24 hours have passed or a lockfile fingerprint changed. Whether a skip replays the last result or reports only that it skipped is decided in implementation; replaying is preferred so the coordinator still sees open **Findings**.
- **Accepted findings** live in the project's `osv-scanner.toml` as `[[IgnoredVulns]]` entries with `id`, `reason` and `effectiveUntil`. The script validates each entry: `reason` starts with `accepted by <name>:`, `effectiveUntil` is present, not in the past and at most 90 days from today. An invalid entry is reported and makes the exit code 1. The scanner's own handling of the file is relied on for the actual filtering where possible; the script still checks the rules itself.
- **Coordinator change.** Its session-start steps gain one step: run the scan script in the background (shell background job), then, when it exits 1, start `kit:dependency-upgrader` with `isolation: worktree` and a brief listing the **Findings**; when it exits 2, report "not scanned" and the install command once. The step must not delay the owner's request. The coordinator already loads `kit:orchestrate` as its first step; the scan step follows it.
- **`kit:dependency-upgrader` changes.** Preload `kit:vuln-scan`. Take the order of work from the script's urgency. Rescan after each upgrade. Work on a `deps/` branch in its worktree (checking out the default branch head first, as the kit's worktree rule requires), push and open a pull request. Merge on its own only for a security patch or minor upgrade when all three hold: the project's CLAUDE.md names a check command, that command passes, and the pull request's checks pass (`gh pr checks`); and only when CLAUDE.md does not contain the opt-out line `Dependency PRs: no auto-merge`. For an urgent **Finding** fixed only by a major, prepare the pull request with breaking changes from the changelog, the check result and an adversarial review, and stop. For other majors, report deferred. Never add an **Accepted finding**. When a Dependabot or Renovate pull request for the same package exists, work on that pull request instead of opening a new one.
- **CI template.** The guardrails-bootstrap templates gain a weekly scheduled workflow (also runnable by hand) that installs `osv-scanner` with a SHA-pinned official action or release, runs the same scan script, and on exit 1 opens or updates one issue titled for vulnerable dependencies, with each **Finding**'s deadline (urgent 3 days, others 30 days). Exit 2 fails the job. Permissions: read contents, write issues. It uses no Claude and no secrets beyond the default token. The template notes that GitHub disables scheduled workflows on public repositories after 60 days without activity.
- **No Dependabot or Renovate configuration** is added by the templates.
- **Kit bookkeeping.** README and README.vi list the new skill; the coordinator's routing and the roster checks stay consistent; the plugin version is bumped; CLAUDE.md gains one Rules row for the new tests.

## Testing Decisions

- A good test runs the scan script as a real process and checks only what a caller sees: the printed **Findings** and summary, and the exit code. No test calls functions inside the script, so its internals can be rewritten freely.
- **The one seam: the scan script's command line.** `osv-scanner` is replaced by a stub on PATH that prints a fixture JSON (and, for some cases, exits with an error or prints garbage), the KEV catalog by a local fixture, and `osv-scanner.toml` by fixture files. Cases: clean project; aliases merged into one **Advisory**; urgent by KEV, urgent by CVSS 9, high, normal, no score; KEV download failure; **Accepted finding** valid, missing name, missing expiry, expiry past, expiry over 90 days; scanner missing (exit 2 with an install command), scanner crash, unreadable output; daily limit skip, lockfile change forcing a rescan, force flag.
- Prior art: the hook tests run the real guard script as a subprocess with `uvx` replaced by a stub on PATH, per platform launcher included; the new tests follow that pattern and run under the repo's parallel runner and strict-skip rules.
- **Kit rules** for the new skill (references resolve, preload allowed, roster and README listings) are covered by the existing `check_kit` rules; no new rule is needed unless implementation finds one.
- **Agent and coordinator behaviour** is prose and is verified by smoke tests, not unit tests: `claude -p` with the kit as a plugin directory and a cheap model, in a throwaway repository with a known vulnerable pin, checking that the scan ran in the background, that the agent was started only when there were **Findings**, and that a pull request (or, without a remote, a branch) was produced. A second smoke test runs the CI workflow template once in a throwaway GitHub repository, or with a local runner if one is available, and records the result.
- The real `osv-scanner` is run once during implementation to fix the fixture format; that run's output is kept as a fixture.

## Out of Scope

- Patching projects the owner does not control, or sending pull requests to other people's open-source projects.
- Cloud scheduled tasks, Claude in CI, and any API key.
- A `SessionStart` hook template (possible later; the coordinator step covers kit sessions now).
- EPSS scores and any other prioritisation feed beyond KEV and CVSS.
- Enabling Dependabot or Renovate.
- Scanning container images, operating system packages or licences.
- Changing the kit's own repository CI to scan itself: it has almost no dependencies.

## Further Notes

- `osv-scanner` facts verified on 2026-12-20: install methods, `aliases` in JSON output, `osv-scanner.toml` with `effectiveUntil`, exit codes 1 (findings), 127 (error), 128 (no packages). Still open: the severity field format and the flag for a recursive scan; settle by running the tool.
- BOD 22-01 is superseded by BOD 26-04; the 3 and 30 day deadlines are the owner's choice, anchored on PCI's one month for critical patches, not on a CISA rule.
- Today the coordinator is the only place the scan starts; sessions that call agents directly without the coordinator do not scan, and the weekly CI job covers that gap.
