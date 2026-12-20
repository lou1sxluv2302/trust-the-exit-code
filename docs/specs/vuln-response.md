# Spec: vulnerability response in projects that use the kit

Status: ready for tickets after the critic's second pass. Design settled with the owner on 2026-12-20 (grill-with-docs session, then nine decisions after the critic's first review); see GLOSSARY.md (Advisory, Finding, Accepted finding), docs/adr/0001-vuln-scan-in-session.md and docs/research/cve-flow.md.

## Problem Statement

The owner runs the kit in several of their own projects, some large and in more than one language. Vulnerabilities in dependencies are published and exploited often, and today nothing in those projects notices them. `kit:dependency-upgrader` fixes vulnerable dependencies well (a smoke test on 2026-12-20 fixed 14 advisories and stopped correctly at a major upgrade), but only when someone thinks to call it. A new vulnerability can sit in a project for weeks. When it is found, every **Finding** waits in the same queue whatever its danger, a major upgrade stops at "deferred" with nothing prepared, and a finding someone chose to ignore is ignored forever.

## Solution

The kit takes on security patching for every project it is installed in. When the owner opens a kit session, the coordinator starts a scan in the background: a script, not an agent. When the scan reports **Findings**, the coordinator starts `kit:dependency-upgrader` in the background, in parallel with the owner's work. The agent works in a worktree it creates from the remote default branch, fixes each vulnerable package in its own pull request in order of urgency, and hands each security patch or minor pull request to a tested merge script that merges only with proof (the project's check command passed locally and every pull request check passed). A major upgrade arrives as a draft pull request; the coordinator has it reviewed adversarially and marks it ready for the owner to merge. A weekly CI job runs a copy of the same scan script and keeps one issue open while there are **Findings**, so a project nobody opens for weeks is still watched. A **Finding** can be left unfixed only as an **Accepted finding**: recorded by a person, with a reason and an expiry at most 90 days away. Nothing runs Claude without a person starting the session, so there is no API key and no spend outside the owner's plan.

## User Stories

1. As the owner, I want every kit session to check my project's dependencies for **Advisories** without my asking, so that new vulnerabilities are found within a day of my next session.
2. As the owner, I want the check to run in the background, so that the coordinator's first reply to my request does not wait for it.
3. As the owner, I want a clean project to start no agent, so that scanning every session spends almost nothing of my plan.
4. As the owner, I want the scan to run at most once a day per repository, so that opening many sessions does not repeat the same work.
5. As the owner, I want the scan to run again when a scanned lockfile or HEAD has changed since the last scan, so that a dependency I just added is checked at once.
6. As the owner, I want a skipped scan to replay the last result with its exit code, so that open **Findings** are never hidden by the daily limit.
7. As the owner, I want one **Advisory** with several ids (CVE, GHSA, PYSEC) counted once per lockfile, so that the report is not inflated by aliases.
8. As the owner, I want the same **Advisory** in several lockfiles of a monorepo reported as one **Finding** per lockfile, grouped by **Advisory**, so that each place is fixed and the report stays readable.
9. As the owner, I want each **Finding** to name the lockfile, package, version in use, advisory ids, first fixed version and urgency, so that I can see the risk at a glance.
10. As the owner, I want a **Finding** whose **Advisory** is in CISA's Known Exploited Vulnerabilities catalog, or whose severity is critical (CVSS 9 or more), marked urgent, so that actively exploited and critical issues are fixed first.
11. As the owner, I want a **Finding** with high severity (CVSS 7 to below 9) marked high and the rest normal, with "no score" shown when the advisory has none, so that the order of work follows the danger and unknowns are visible.
12. As the owner, I want the scan to still work when the KEV catalog cannot be downloaded, using the last cached copy if there is one and saying so, so that being offline never hides findings.
13. As the owner, I want the KEV catalog cached for a day, so that sessions do not download it again and again.
14. As the owner, I want a machine without `osv-scanner` to report "not scanned" with the exact install command for its operating system, never "clean", so that a missing tool cannot look like a safe project.
15. As the owner, I want a repository with no lockfile the scanner can read reported as "not scanned: no lockfile found", once per repository state, so that it is neither called clean nor nagged every session.
16. As the owner, I want the kit never to install `osv-scanner` or other tools on my machine by itself, so that changes to my machine stay my decision.
17. As the owner, I want a scanner crash or unreadable output reported as "not scanned", so that a broken scan is never read as a pass.
18. As the owner, I want `kit:dependency-upgrader` started only when there are **Findings**, so that plan usage is spent only when there is something to fix.
19. As the owner, I want a broken **Accepted finding** reported to me without starting the fixing agent for it, and its vulnerability treated as a normal **Finding**, so that a config mistake neither hides a vulnerability nor sends an agent to edit a file it may not touch.
20. As the owner, I want every **Finding** fixed in the session that found it, urgent ones first, so that nothing waits in a queue.
21. As the owner, I want the fixing agent to work in a worktree it creates from the freshly fetched remote default branch, so that it never touches the checkout I am working in and always starts from current code.
22. As the owner, I want a **Finding** that exists on my feature branch but not on the default branch reported to me instead of "fixed" on the default branch, so that fixes land where the problem is.
23. As the owner, I want each vulnerable package fixed in its own pull request on a branch named after the **Advisory**, so that one bad upgrade can be reverted alone.
24. As the owner, I want the agent to report the existing pull request instead of starting again when a `deps/` pull request for the same **Advisory** is already open, so that yesterday's unmerged fix is not duplicated.
25. As the owner, I want two sessions or worktrees of the same repository never to scan and start fixing agents at the same time, so that they do not push to the same branch.
26. As the owner, I want the fix delivered as a pull request, never a direct push to the default branch, so that every change goes through CI.
27. As the owner, I want a repository with no remote, no working `gh` login or a host other than GitHub to get the fix committed on a local `deps/` branch, not pushed and not merged, with the reason stated, so that the agent never improvises on an unknown host.
28. As the owner, I want a security patch or minor pull request merged only by a tested merge script that checks the opt-out line, the project's check command, its local result, every pull request check and the version step, so that the one step I cannot undo before I see it rests on proof, not on an agent's judgment.
29. As the owner, I want the merge script to refuse when any condition is missing or a check is still pending past its time limit, leaving the pull request open, so that nothing merges without proof.
30. As the owner, I want a version change from below 1.0 to a new minor (0.3 to 0.4), or between versions that do not follow semantic versioning, treated as major, so that risky upgrades never merge on their own.
31. As the owner, I want to switch automatic merging off for a project with the exact line `Dependency PRs: no auto-merge` in its CLAUDE.md, so that a sensitive project can require my approval for every upgrade.
32. As the owner, I want an urgent **Finding** that only a major upgrade fixes to arrive as a draft pull request with the breaking changes from the changelog and the check command result, then reviewed by `kit:adversarial-reviewer` before it is marked ready, so that I only have to decide and merge.
33. As the owner, I want a major upgrade for a non-urgent **Finding** reported as deferred with its reason, so that large changes for small risks wait for me.
34. As the owner, I want the existing supply-chain rules of `kit:dependency-upgrader` kept (release-age cooldown except for the release that fixes the advisory, package identity, install scripts, no new direct dependency without approval), also for a version a Dependabot or Renovate pull request picked, so that fast patching does not open a new attack path.
35. As the owner, I want to leave a **Finding** unfixed only by recording an **Accepted finding** with my name, a reason and an expiry at most 90 days away, so that every exception has an owner and an end.
36. As the owner, I want the scan to report an **Accepted finding** that has no named person, no expiry, an expiry more than 90 days away or an expiry in the past, so that exceptions cannot rot.
37. As the owner, I want all **Accepted findings** in one file at the repository root that applies to every lockfile, and the scan to fail when another such file exists deeper in the tree, so that CI and local sessions, root and subprojects, read the same list.
38. As the owner, I want that file protected from Claude's file-editing tools, so that an agent cannot accept a risk for me.
39. As the owner, I want "the vulnerable code is not reachable from this project" usable only as the reason of an **Accepted finding**, never as an automatic downgrade, so that a judgment call is always signed and expires.
40. As the owner, I want a weekly CI job that runs the same scan and keeps one issue open with every **Finding** and its deadline while there are any, and closes it when the scan is clean, so that a project I do not open for weeks is still watched and the issue never goes stale.
41. As the owner, I want each deadline in the CI issue counted from the first day the **Finding** appeared in that issue (urgent within 3 days, others within 30 days), so that the deadline does not restart every week.
42. As the owner, I want the CI job to use no Claude and no API key, so that it costs nothing and changes nothing.
43. As the owner, I want the CI job to fail when the scan could not run, so that a broken job is visible.
44. As the owner, I want CI to install `osv-scanner` from a pinned release whose checksum is verified, so that the scanner itself cannot be swapped.
45. As the owner, I want the project's copy of the scan script compared with the kit's copy at session start and a difference reported once, so that CI and sessions do not drift apart unnoticed.
46. As the owner, I want a project bootstrapped before this feature told once that the weekly scan is not installed, with the step that adds it, so that existing projects get the safety net.
47. As the owner, I want a project that already uses Dependabot or Renovate to keep it, with the agent working on that bot's pull request instead of opening a duplicate, so that adopting the kit does not create noise.
48. As the owner, I want the kit not to enable Dependabot in new projects, so that security pull requests do not skip the cooldown and do not duplicate the agent's work.
49. As the owner, I want the scan to cover every ecosystem `osv-scanner` supports in the repository, including subprojects of a monorepo, so that large multi-language projects are fully checked.
50. As the owner, I want the session's final report to say whether the scan ran, what it found and what was merged, opened, prepared, deferred or not pushed, so that I see the outcome without asking.
51. As a coordinator agent, I want the scan step to be part of my session-start steps, so that it happens in every kit session without a hook installed.
52. As a coordinator agent, I want the scan to tell me through its exit code whether the project is clean, has **Findings**, has only broken **Accepted findings**, or was not scanned, so that I decide without reading prose.
53. As `kit:dependency-upgrader`, I want the scan script available as a preloaded skill and a force flag that bypasses the daily limit without overwriting the shared result, so that my rescan after each upgrade proves each **Finding** is gone.
54. As `kit:dependency-upgrader`, I want each **Finding**'s urgency from the script, so that my order of work is not my own guess.
55. As a project maintainer reading the repository later, I want the reason for scanning in the session instead of cloud tasks, Dependabot or Claude in CI written down, so that I do not undo it by accident.
56. As the owner, I want the kit's own repository to verify the scan script and the merge script with tests that run them as real processes, so that a change to either cannot silently break every project.

## Implementation Decisions

**Scan script (`kit:vuln-scan`).**
- New model-invocable skill holding one Python script (stdlib only; Python 3.11 or later for TOML parsing) and short instructions. It is the only scan logic. The coordinator and `kit:dependency-upgrader` run the plugin's copy; CI runs the project's copy (see Bootstrap).
- It scans the current working tree with `osv-scanner` recursively (`osv-scanner scan -r`, JSON output, the root `osv-scanner.toml` passed with `--config` so it applies to every lockfile), reads the JSON, and builds one **Finding** per (**Advisory**, lockfile, package, version), where an **Advisory** is the set of ids joined through `aliases` (uppercased). Output: one line per **Finding** grouped by **Advisory**, a summary, and a machine-readable form behind a flag.
- Exit codes: 0 clean; 1 **Findings** present (unaccepted); 3 no **Findings** but at least one broken **Accepted finding**; 2 not scanned. When both **Findings** and broken entries exist, 1 wins and the broken entries are listed. Not scanned covers: `osv-scanner` missing (message names `winget install Google.OSVScanner` or `scoop install osv-scanner` on Windows, `brew install osv-scanner` on macOS and Linux, or the release binaries; sources to be added to the research note), scanner exit 127 or any crash, unreadable output, and scanner exit 128 ("no lockfile found"). A second `osv-scanner.toml` below the root makes the result exit 2 with its path, because the root file would silently not apply there.
- **Urgency**, computed only by the script: urgent when any id of the **Advisory** is in the KEV catalog, or its severity is critical; high when its severity is high; normal otherwise, with "no score" shown when none is found. Severity is read in this order: a numeric `max_severity` from the scanner's group (9 or more critical, 7 to below 9 high), else the advisory's `database_specific.severity` label (CRITICAL, HIGH), else no score. The real tool's output is run once on a repository with a known GHSA to confirm field names; that output becomes a fixture.
- **KEV**: the CISA catalog mirror `cisagov/kev-data` (CC0), pinned to its JSON file on the default branch named in the research note, cached 24 hours inside the git common directory. On a failed download the last cached copy is used and its age is printed; with no cache, urgency uses severity alone and the output says KEV data is missing.
- **Daily limit and replay**: the script stores, inside the git common directory, the last result (Findings, exit code) with a fingerprint: HEAD plus a hash of every file the scanner listed as a source. Without the force flag it replays the stored result, exit code included, when the fingerprint is unchanged and less than 24 hours have passed; otherwise it scans and stores. The force flag always scans and never overwrites the stored result. Reading and writing the stored state, and starting a scan, take an exclusive lock on a sibling lock file with a bounded wait (same pattern as the usage log); a session that cannot take the lock reports "scan already running" and does not start an agent.
- **Accepted findings** live only in the root `osv-scanner.toml` as `[[IgnoredVulns]]` with `id`, `reason` and `effectiveUntil`. The script, not the scanner, decides what is accepted: an entry is valid when `reason` starts with `accepted by <name>:`, `effectiveUntil` is present, not before today and at most 90 days after today, all dates in UTC. Valid entries remove matching **Findings** (matched on any alias); invalid entries are listed and do not remove anything, so their vulnerabilities stay **Findings**.

**Merge script (`merge_gate`, in the same skill).**
- The only thing in the kit allowed to run `gh pr merge`. Input: a pull request and the from and to versions. It refuses unless all hold: the project's CLAUDE.md has no line matching exactly `Dependency PRs: no auto-merge`; CLAUDE.md has a `Check everything:` line naming a command (the guardrails-bootstrap CLAUDE.md template's format); that command, run by the script in the pull request's branch, exits 0; `gh pr checks` reports at least one check and all pass, waiting up to a set time while checks are pending; the version step is patch or minor under the rules below. It merges without `--admin` and prints the reason for every refusal. Exit 0 merged, 1 refused, 2 could not run (no `gh`, not authenticated, not GitHub).
- Version step: for semantic versions, patch and minor are allowed; below 1.0 a minor step counts as major; any version that does not parse as semantic versioning (calendar versions, PEP 440 forms beyond plain release numbers) counts as major.

**Coordinator.**
- A new session-start step after loading `kit:orchestrate`: call `kit:vuln-scan`, take the script path from the skill's base directory, and start the scan with the shell tool's background mode. The first reply to the owner does not wait for it. When the background job ends: exit 0, note "clean" for the final report; exit 1, start `kit:dependency-upgrader` as a background agent with the **Findings** in its brief (after checking that no `deps/` pull request for the same **Advisory** is open); exit 3, tell the owner which **Accepted findings** are broken; exit 2, report "not scanned" and the reason once per fingerprint.
- Also at session start: compare the hash of the project's `tools/vuln_scan.py` (when present) with the plugin's script and report a difference once; when the project has no weekly scan workflow, report once that the safety net is not installed and that `kit:guardrails-bootstrap` adds it (local-mode projects get "no weekly CI scan in local mode" instead).
- When `kit:dependency-upgrader` returns a draft major pull request, run `kit:adversarial-reviewer` on its commit, then mark the pull request ready only when the review passes, and report it to the owner for merging.
- "Never decided alone" gains one named exception: merging a dependency pull request through `merge_gate`, which holds the checks.
- The coordinator's file must keep a `git checkout` instruction if it mentions worktree isolation (`check_worktree_checkout`).

**`kit:dependency-upgrader`.**
- Preload `kit:vuln-scan`. Keep `memory`; do not run it with `isolation: worktree`. For each fix it fetches, then creates its own worktree with a new branch `deps/<advisory-id>-<package>` from `origin/<default branch>`, and removes the worktree when done (plain `git worktree remove`).
- Before fixing, confirm the **Finding** exists on the default branch (scan in its worktree with the force flag); a **Finding** only on the owner's current branch is reported, not fixed.
- One package per pull request, in order of urgency; rescan with the force flag after each upgrade. Patch or minor: push, open the pull request, run `merge_gate`, report its result. Major for an urgent **Finding**: push and open a draft pull request with breaking changes from the changelog and the check result, then return it to the coordinator for review. Major for other **Findings**: report deferred. Replace the old line "a major upgrade goes back to the caller" with these rules.
- No remote, `gh auth status` failing, or a host other than GitHub: commit on the local `deps/` branch, do not push or merge, report "not pushed: <reason>".
- When a Dependabot or Renovate pull request for the same package is open, work on that pull request (same cooldown and identity checks on the version it picked) instead of opening a new one.
- Never add or edit an **Accepted finding**.

**Bootstrap templates (`kit:guardrails-bootstrap`).**
- Copy the scan script into the project as `tools/vuln_scan.py`.
- Add `osv-scanner.toml` to the `protected` list of the guardrails config template.
- Add a weekly scheduled workflow (also runnable by hand), permissions read contents and write issues: download a pinned `osv-scanner` release binary and verify its SHA-256, run `tools/vuln_scan.py --force`; on exit 1 or 3, create or update one issue (fixed title) whose body lists each **Finding** with the date it first appeared, carried over from the previous body, and its deadline (urgent 3 days, others 30 days); on exit 0, close that issue if open; on exit 2, fail the job. No Claude, no secrets beyond the default token. All actions pinned by commit SHA. The template notes that GitHub disables scheduled workflows on public repositories after 60 days without activity, and that `issues: write` is the documented-by-inference permission to verify in the smoke test.
- No Dependabot or Renovate configuration is added.
- Local mode: the scan script and protection are installed; the workflow is not, and the skill says so.

**Kit bookkeeping.** README and README.vi list the new skill; the plugin version is bumped; CLAUDE.md gains one Rules row naming the new tests.

## Testing Decisions

- A good test runs a script as a real process and checks only what a caller sees: printed lines and the exit code. No test calls functions inside a script.
- **Seam 1, the scan script's command line.** `osv-scanner` is a stub on PATH (per-platform launcher, as in the hook tests) that prints fixture JSON or exits 127, 128 or with garbage; KEV is a local fixture (fresh, stale, missing); `osv-scanner.toml` comes from fixtures. Cases: clean; aliases merged; one **Advisory** in two lockfiles gives two **Findings**; urgent by KEV, urgent by numeric severity, urgent by label, high, normal, no score; KEV download failure with and without cache; **Accepted finding** valid, missing name, missing expiry, expiry past, expiry over 90 days, matched through an alias; broken entry only (exit 3); both (exit 1); second `osv-scanner.toml` deeper (exit 2); scanner missing, 127, 128, garbage (exit 2 with the right message); replay within 24 hours with exit code; rescan on fingerprint change; force flag does not overwrite the stored result; lock held by another process reports "scan already running".
- **Seam 2, the merge script's command line.** `gh` is a stub on PATH recording its arguments and returning scripted check states; the check command is a fixture command that exits 0 or 1. Cases: all conditions met merges (and never passes `--admin`); opt-out line present; no `Check everything:` line; check command fails; no checks reported; a failing check; checks pending past the time limit; major, pre-1.0 minor, non-semver versions refused; `gh` missing or unauthenticated (exit 2).
- Prior art: the hook tests run the real guard script as a subprocess with `uvx` replaced by a stub on PATH; the usage-log tests prove the lock. The new tests follow both and run under the parallel runner and strict-skip rules.
- **Kit rules** for the new skill and the edited agents are covered by existing `check_kit` rules (references, preloads, roster, worktree checkout).
- **Agent and coordinator behaviour** is prose, verified by smoke tests with `claude -p`, the kit as a plugin directory and a cheap model, in throwaway repositories: (a) clean repo: scan runs in the background, the first reply arrives before it ends, no agent starts; (b) repo with a known vulnerable pin and no remote: one agent starts, a local `deps/` branch with the fix exists, the report says "not pushed: no remote"; (c) optionally, a throwaway GitHub repository: a patch pull request is opened and merged through `merge_gate` only after its checks pass. The weekly workflow is run once by hand in a throwaway GitHub repository to confirm the issue is created, updated and closed and that `issues: write` suffices.

## Out of Scope

- Patching projects the owner does not control, or sending pull requests to other people's open-source projects.
- Cloud scheduled tasks, Claude in CI, and any API key.
- A `SessionStart` hook template (possible later; the coordinator step covers kit sessions now). Sessions that call agents without the coordinator do not scan; the weekly CI job covers them where it is installed.
- A weekly CI scan for local-mode projects.
- EPSS scores and any prioritisation feed beyond KEV and severity.
- A CVSS vector calculator.
- Enabling Dependabot or Renovate.
- Scanning container images, operating system packages or licences.
- Changing the kit's own repository CI to scan itself: it has almost no dependencies.

## Further Notes

- `osv-scanner` facts verified on 2026-12-20 (sources in docs/research/cve-flow.md): `aliases` in JSON output, `osv-scanner.toml` with `effectiveUntil` applying to its own directory only unless passed with `--config`, recursive scan with `-r`, exit codes 1 (findings), 127 (error), 128 (no packages). The install commands came from the osv-scanner installation page and must be added to the research note's sources. The severity field format is settled by the fixture run.
- BOD 22-01 is superseded by BOD 26-04; the 3 and 30 day deadlines are the owner's choice, anchored on PCI's one month for critical patches, not on a CISA rule.
- The scan costs a few coordinator tool calls per session even when clean; "no plan usage" means no agent, not zero tokens.
- Dependabot stops rebasing a pull request once someone else has pushed to it (inference from its documented behaviour; confirm if it matters).
