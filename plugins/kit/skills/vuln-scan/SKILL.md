---
name: vuln-scan
description: "Scan a project's dependencies for known vulnerabilities with osv-scanner and report each Finding grouped by Advisory, with an exit code: 0 clean, 1 Findings, 2 not scanned. Use at session start, before a release, when asked whether dependencies are vulnerable, or before upgrading a vulnerable package."
---

# Vulnerability scan

One script does the scan; the verdict is its exit code, not a judgment. Run [vuln_scan.py](vuln_scan.py) from the project root (the scan covers the current working directory, recursively):

```
python <skill folder>/vuln_scan.py [--json] [--force] [--all-packages] [--renotify] [--issue-body PREVIOUS_FILE]
```

Needs Python and [`osv-scanner`](https://github.com/google/osv-scanner) on PATH. Never install tools yourself; when it is missing the script exits 2 and prints the install command, which is for the owner.

## Reading the result

- **Exit 0**: clean.
- **Exit 1**: Findings. The output lists each **Advisory** (canonical id first, then its aliases) with one indented line per lockfile and package version it affects, and ends with a summary line. `--json` prints the same as `{"status", "advisories": [{"id", "aliases", "findings": [{"path", "package", "version", "ecosystem"}]}]}`.
- **Exit 2**: not scanned, with the reason (scanner missing, no lockfile found, scanner crash, unreadable output, or an `osv-scanner.toml` below the root, which would silently not apply there). Say "not scanned" and the reason; never report it as clean.

An **Advisory** is the set of ids (CVE, GHSA, PYSEC) joined through aliases; its canonical id is the GHSA id if there is one, else the CVE id, else the smallest. A **Finding** is one Advisory in one lockfile for one package version, so the same Advisory in two lockfiles is two Findings.

## Daily limit, force and modes

Without `--force` the script scans at most once a day: it keeps the last result in the git common directory and replays it, exit code included, while HEAD, the scanned lockfiles, the root `osv-scanner.toml` and the UTC date are unchanged. Opening many sessions does not rescan, and open Findings are never hidden. A scan holds a lock; a second session that cannot take it within a couple of seconds exits 2 with "scan already running", and must not start an agent for it.

- `--force`: scan now, take no lock, never read or write the stored result. Use it to prove a fix (rescan after each upgrade).
- `--all-packages`: also list every (lockfile, package, version) the scanner resolved; implies `--force`.
- `--issue-body FILE`: the weekly CI mode (scans at once like `--force`). Reads the previous issue body from FILE and prints the new one: a line per Finding with its first-seen date (carried over by any shared alias, today for a new one) and deadline (urgent 3 days, others 30 days from first seen), fixed Findings dropped, broken accepted findings in their own section. The exit code is the scan's. `guardrails-bootstrap`'s workflow uses it.
- A not-scanned reason prints once per state; later runs say "not scanned" without repeating it (exit code stays 2). `--renotify` prints it again.
- Session-start notices: after a scan or replay (not with `--force`) the script prints, on stderr and once each, that the project's `tools/vuln_scan.py` differs from this script (copy this one over it, or rerun `kit:guardrails-bootstrap`), and that no workflow in `.github/workflows` runs the scan (`kit:guardrails-bootstrap` adds it; "no weekly CI scan in local mode" when the project copy is not tracked by git). `--renotify` prints them again.

## Merging a dependency pull request

[merge_gate.py](merge_gate.py) is the only thing in the kit that merges a pull request; nothing else may run the merge command (`check_kit` fails on the text anywhere else). Run it from a checkout of the pull request's branch, in the shell tool's background mode, since it can wait up to 30 minutes for checks:

```
python <skill folder>/merge_gate.py <pull request number>
```

Needs `gh` (signed in, GitHub remote) and `osv-scanner` on PATH. It computes every condition itself and takes none from you: CLAUDE.md on the default branch (exists, no exact `Dependency PRs: no auto-merge` line, has a `Check everything:` command), local HEAD equals the pull request head, only dependency manifests and lockfiles changed, the check command passes here, every pull request check passes, and the version step of every package between the base tree and the head tree (all-packages scans) is patch or minor. Below 1.0 a minor step counts as major, below 0.1 any step does, and a version that is not plain numeric `MAJOR.MINOR.PATCH` does too.

- **Exit 0**: merged.
- **Exit 1**: refused, with the reason printed. The pull request stays open; report the reason and leave it for the owner.
- **Exit 2**: could not run (no `gh`, not signed in, not GitHub, no `osv-scanner`, a scan that did not run). Report it; never merge by hand instead.

Never pass it a different pull request than the checkout's, and never work around a refusal.
