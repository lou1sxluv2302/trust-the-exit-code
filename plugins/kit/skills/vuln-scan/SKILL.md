---
name: vuln-scan
description: "Scan a project's dependencies for known vulnerabilities with osv-scanner and report each Finding grouped by Advisory, with an exit code: 0 clean, 1 Findings, 2 not scanned, 3 no Findings but a broken Accepted finding. Use at session start, before a release, when asked whether dependencies are vulnerable, or before upgrading a vulnerable package."
---

# Vulnerability scan

One script does the scan; the verdict is its exit code, not a judgment. Run [vuln_scan.py](vuln_scan.py) from the project root (the scan covers the current working directory, recursively):

```
python <skill folder>/vuln_scan.py [--json] [--force] [--all-packages] [--renotify] [--issue-body PREVIOUS_FILE]
```

Needs Python and [`osv-scanner`](https://github.com/google/osv-scanner) on PATH. Never install tools yourself; when it is missing the script exits 2 and prints the install command, which is for the owner.

## Reading the result

- **Exit 0**: clean.
- **Exit 1**: Findings. The output lists each **Advisory** (canonical id first, then its aliases, then `[urgency, severity]`, plus `in KEV` when it is) with one indented line per lockfile and package version it affects, each ending `fixed in <version>` or `no fixed version`, and a summary line.
- **Exit 2**: not scanned, with the reason (scanner missing, no lockfile found, scanner crash, unreadable output, or an `osv-scanner.toml` below the root, which would silently not apply there). Say "not scanned" and the reason; never report it as clean.
- **Exit 3**: no Findings, but an entry of the root `osv-scanner.toml` is broken (listed after the summary as `broken <kind> entry <id>: <problem>`). Report the entries; the owner renews or removes them. Never edit them.

`--json` prints one object:

```
{"status": "findings" | "broken" | "clean",
 "kev": {"status": "fresh" | "downloaded" | "stale" | "missing" | "not needed", ...},
 "advisories": [{"id", "aliases", "severity", "kev", "urgency",
                 "findings": [{"path", "package", "version", "ecosystem", "urgency", "fixed"}]}],
 "broken": [{"kind", "id", "problem"}],
 "packages": [{"path", "package", "version", "ecosystem"}]}
```

`packages` appears only with `--all-packages`. `fixed` is the first fixed version the vulnerability records name for that package, or null. `severity` is the highest score as text (`"9.8"`), else the database label in lowercase, else null. `kev` is true, false, or null when no KEV data could be read. Not scanned prints `{"status": "not_scanned", "reason", "advisories": []}` and exits 2.

An **Advisory** is the set of ids (CVE, GHSA, PYSEC) joined through aliases; its canonical id is the GHSA id if there is one, else the CVE id, else the smallest. A **Finding** is one Advisory in one lockfile for one package version, so the same Advisory in two lockfiles is two Findings.

## Urgency

Each Advisory has one urgency, shared by its Findings; it sets the order of work and the deadline.

- **urgent**: any id of the Advisory is in the CISA Known Exploited Vulnerabilities catalog, or its severity is critical (score 9.0 or more, else the label `critical`). Fix first; the weekly issue allows 3 days.
- **high**: severity 7.0 up to 9.0 (else the label `high`). 30 days.
- **normal**: anything lower or without a score. 30 days.

A score is read before a label. The KEV catalog is cached for 24 hours; when it cannot be downloaded the script says so on the output and urgency uses severity alone.

## Accepted findings

A Finding stays unfixed only as an **Accepted finding**, written by a person in the root `osv-scanner.toml`:

```toml
[[IgnoredVulns]]
id = "GHSA-xxxx-xxxx-xxxx"
reason = "accepted by <name>: <why it is safe for now>"
effectiveUntil = 2027-01-31
```

The id (or any alias) hides that Advisory in every lockfile. An entry is valid when `reason` starts `accepted by <name>:`, `effectiveUntil` is a date not in the past (UTC) and at most 90 days away. Anything else is **broken** and hides nothing: an expired date, a missing name or date, more than 90 days, an unreadable date, or a `[[PackageOverrides]]` entry that sets `ignore` (package or vulnerability level), which would hide vulnerabilities without an expiry. Only the owner adds or renews an entry; an agent never does.

## Daily limit, force and modes

Without `--force` the script scans at most once a day: it keeps the last result in the git common directory and replays it, exit code included, while HEAD, the scanned lockfiles, the root `osv-scanner.toml` and the UTC date are unchanged. Opening many sessions does not rescan, and open Findings are never hidden. A scan holds a lock; a second session that cannot take it within a couple of seconds exits 2 with "scan already running", and must not start an agent for it.

- `--force`: scan now, take no lock, never read or write the stored result. Use it to prove a fix (rescan after each upgrade).
- `--all-packages`: also list every (lockfile, package, version) the scanner resolved; implies `--force`.
- `--issue-body FILE`: the weekly CI mode (scans at once like `--force`). Reads the previous issue body from FILE and prints the new one: a line per Finding with its first-seen date (carried over by any shared alias, today for a new one) and deadline (urgent 3 days, others 30 days from first seen), fixed Findings dropped, broken accepted findings in their own section. The exit code is the scan's. `kit:guardrails-bootstrap`'s workflow uses it.
- A not-scanned reason prints once per state; later runs say "not scanned" without repeating it (exit code stays 2). `--renotify` prints it again.
- Session-start notices: after a scan or replay (not with `--force`) the script prints, on stderr and once each, that the project's `tools/vuln_scan.py` differs from this script (copy this one over it, or rerun `kit:guardrails-bootstrap`), and that no workflow in `.github/workflows` runs the scan (`kit:guardrails-bootstrap` adds it; "no weekly CI scan in local mode" when the project copy is not tracked by git). `--renotify` prints them again.

## Merging a dependency pull request

[merge_gate.py](merge_gate.py) is the only thing in the kit that merges a pull request; nothing else may run the merge command (the kit's own checks fail on the command text anywhere else). Run it from a checkout of the pull request's branch, in the shell tool's background mode, since it can wait up to 30 minutes for checks:

```
python <skill folder>/merge_gate.py <pull request number>
```

Needs `gh` (signed in, GitHub remote) and `osv-scanner` on PATH. It computes every condition itself and takes none from you: CLAUDE.md on the default branch (exists, has no line that reads `Dependency PRs: no auto-merge` in any case once a byte-order mark, any Unicode whitespace, blockquote marks, list markers and task boxes are ignored, and has a `Check everything:` command), local HEAD equals the pull request head and the working tree has no uncommitted change, only dependency manifests and lockfiles changed (from `git diff`, both paths of a rename, file names matched case-sensitively), the check command passes in the repository root, the pull request has checks and none failed or was cancelled while at least one passed (skipped alone is not a pass), and the version step of every package between the base tree and the head tree (all-packages scans) is patch or minor. Below 1.0 a minor step counts as major, below 0.1 any step does, and a version that is not plain numeric `MAJOR.MINOR.PATCH` does too. A pull request that adds or removes a whole lockfile, or leaves a base version of a package without a patch or minor successor in the same lockfile, is refused.

The gate is default deny: it merges only a pull request whose sole effect is changing version numbers. With every version specifier masked, a changed manifest, parsed with every version specifier masked, must equal its base: adding, removing or renaming a package, any change to extras, markers, features, aliases, dist-tags or (in a requirements file and `go.mod`) comments, and any source (`file:`, `link:`, git, a URL, an `npm:` alias, `path`, `package =`, `[patch]`, `@ url`, `-e`, `--index-url`, `go.mod` `replace` or `toolchain`) refuses. A version specifier is what the package tool itself reads as a registry version or range: for npm what npm-package-arg types as `version` or `range`, so a dist-tag (`latest`, but also `1abc`, `1.2.3.4`, `v1x`) is not one; for the others a comparator list over numbers (the Poetry `python` key is a marker, not a version); and a name ending in an archive extension pip knows (`left-1.0.1.tgz`, `.tbz`, `.tar.lz`) is a file, never a version. In a lockfile, an entry's download URL with its version masked must equal its base entry's, an entry new to the lockfile may only use its ecosystem's canonical registry URL, and a hash or integrity value changes only together with its version (`go.sum` lines of a module go only when the module's version changes, so a deleted `go.sum` refuses). In every lockfile kind that records one, the project's own entry (`packages[""]` of `package-lock.json`, the `editable` or `virtual` package of `uv.lock`, the workspace crates of `Cargo.lock`, the platform keys of `composer.lock`; `poetry.lock` and `Pipfile.lock` have none) and every entry whose version did not change keep their dependency lists, so a lockfile-only change cannot add a dependency to the project or to a package it leaves at the same version. The kinds that are parsed are listed once, in the tables of [merge_gate.py](merge_gate.py) (`DECLARATIONS`, `LINE_MANIFESTS`, `LOCKFILES`). A file of any other allowlisted kind (`yarn.lock`, `pnpm-lock.yaml`, `Gemfile.lock`) or a `Gemfile` never merges here, and neither does a manifest or lockfile that is added or renamed; a legitimate pull request these rules refuse (a Dependabot change that adds a transitive package to a manifest, or changes extras) stays open for the owner. The refusal names the file and the entry. A package of a base lockfile that is missing from the same head lockfile refuses (a swap for another name, a removal, a move to another lockfile), and a package new to a lockfile is accepted only when some package already in it has a version of the base replaced by another in the same pull request (a copy added beside the old one is no replacement). The pull request must come from a branch of the same repository (`isCrossRepository` false, never a fork) and have been opened by Dependabot or Renovate or sit on a branch that starts with `deps/`; an unreadable field refuses.

- **Exit 0**: merged.
- **Exit 1**: refused, with the reason printed. The pull request stays open; report the reason and leave it for the owner.
- **Exit 2**: could not run (no `gh`, not signed in, not GitHub, no `osv-scanner`, a scan that did not run; a scan whose only problem is a broken Accepted finding counts as run). Report it; never merge by hand instead.

Never pass it a different pull request than the checkout's, and never work around a refusal.
