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
- **Exit 2**: not scanned, with the reason (scanner missing, no lockfile found, scanner crash, unreadable output, a wrong or abbreviated option, or an `osv-scanner.toml` below the root, which osv-scanner reads for that folder without this script checking it). A config below the root counts in any case, such as `OSV-Scanner.toml`, since a case-insensitive file system opens it, and inside any `node_modules`, ignored or not, since osv-scanner reads one there when only `.git/info/exclude` or a global excludes file ignores the folder, and inside a folder named `.git` (the repository's own included), which it reads too; a Windows directory junction, which osv-scanner does not follow, and a symbolic link are not walked; a package that ships an `osv-scanner.toml` makes the scan "not scanned" until it is removed. Say "not scanned" and the reason; never report it as clean. `--help` prints every option and exits 2 too, never 0.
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

The id (or any alias) hides that Advisory in every lockfile. An entry is valid when `reason` starts `accepted by <name>:`, `effectiveUntil` is a date not in the past (UTC) and at most 90 days away. Anything else is **broken** and hides nothing: an expired date, a missing name or date, more than 90 days, an unreadable date, or a `[[PackageOverrides]]` entry that sets `ignore` (package or vulnerability level), which would hide vulnerabilities without an expiry. Only the owner adds or renews an entry; an agent never does. Table and key names are read in any ASCII case (osv-scanner does, so `[[packageoverrides]]` with `IGNORE = true` is broken like the canonical form); a name with any non-ASCII character is not read (exit 2, "cannot be read"), since osv-scanner folds Unicode case too (`PackageOverrideſ` with a long s hides like `PackageOverrides`). A UTF-8 byte-order mark is ignored; a file with a bare CR, VT, FF, NEL, U+2028 or U+2029, a control character or bytes that are not UTF-8 (UTF-16, Latin-1) is not read: exit 2, "cannot be read". The KEV file follows the same text rule and falls back to the download or `stale`/`missing` when unusable.

## Daily limit, force and modes

Without `--force` the script scans at most once a day: it keeps the last result in the git common directory and replays it, exit code included, while HEAD, the scanned lockfiles, the root `osv-scanner.toml` and the UTC date are unchanged. Opening many sessions does not rescan, and open Findings are never hidden. A scan holds a lock; a second session that cannot take it within a couple of seconds exits 2 with "scan already running", and must not start an agent for it.

- `--force`: scan now, take no lock, never read or write the stored result. Use it to prove a fix (rescan after each upgrade).
- `--all-packages`: also list every (lockfile, package, version) the scanner resolved; implies `--force`.
- `--issue-body FILE`: the weekly CI mode (scans at once like `--force`). Reads the previous issue body from FILE and prints the new one: a line per Finding with its first-seen date (carried over by any shared alias, today for a new one) and deadline (urgent 3 days, others 30 days from first seen), fixed Findings dropped, broken accepted findings in their own section. The exit code is the scan's. `kit:guardrails-bootstrap`'s workflow uses it.
- A not-scanned reason prints once per state; later runs say "not scanned" without repeating it (exit code stays 2). `--renotify` prints it again.
- Session-start notices: after a scan or replay (not with `--force`) the script prints, on stderr and once each, that the project's `tools/vuln_scan.py` differs from this script (copy this one over it, or rerun `kit:guardrails-bootstrap`), and that no workflow in `.github/workflows` runs the scan (`kit:guardrails-bootstrap` adds it; "no weekly CI scan in local mode" when the project copy is not tracked by git). `--renotify` prints them again.

## Checking a dependency pull request for the owner

[merge_gate.py](merge_gate.py) never merges, and nothing else in the kit does either (the kit's own checks fail on any merge command in a plugin file). It computes the verdict, `mergeable` or `refused` with every reason, and the owner merges by hand. Run it from a checkout of the pull request's branch, in the shell tool's background mode, since it can wait up to 30 minutes for checks:

```
python <skill folder>/merge_gate.py <pull request number>
```

Needs `gh` (signed in, GitHub remote) and `osv-scanner` on PATH. It computes every condition itself and takes none from you: CLAUDE.md on the default branch (exists, has no line that reads `Dependency PRs: no auto-merge` (the opt-out: the gate then never says `mergeable` for this repository) in any case once a byte-order mark, any Unicode whitespace, blockquote marks, list markers and task boxes are ignored, and has a `Check everything:` command), local HEAD equals the pull request head and the working tree has no uncommitted change to tracked files (checked again after the check command, which is code of the repository and can move HEAD or rewrite files), only dependency manifests and lockfiles changed (from `git diff`, both paths of a rename, file names matched case-sensitively), a changed `package.json` or `pyproject.toml` comes with a change of every lockfile that could govern it (each `package-lock.json` or `uv.lock` in its folder and in every folder above it, whether it lists the manifest or not; none refuses; a `yarn.lock` or `pnpm-lock.yaml` beside or above a `package.json`, or a `poetry.lock` or `Pipfile.lock` beside or above a `pyproject.toml`, refuses, a lockfile of the other ecosystem does not; a `pyproject.toml` whose only change is in `build-system.requires` needs no lockfile, since uv.lock does not record build requirements, but each changed requirement must be a patch or minor step with its name, extras, marker and operators unchanged, so `==1.21.0` to `==1.22.0` passes and `==9.0.0`, a downgrade or `>=61` to `>=68` refuses), the pull request head is read again after the wait for checks and after the check command and must still be the judged commit, the pull request has checks and none failed or was cancelled while at least one passed (skipped alone is not a pass), the version step of every package between the base commit and the head commit (all-packages scans of both commits as committed, never of the working tree after the check command) is patch or minor, and the check command passes in the repository root. Every judgement is made before any code of the pull request runs; the check command runs last, only when nothing else refused, and only adds a reason. Below 1.0 a minor step counts as major, below 0.1 any step does, and a version that is not plain numeric `MAJOR[.MINOR[.PATCH]]` (minor and patch default to 0) does too. A pull request that adds or removes a whole lockfile, or leaves a base version of a package without a patch or minor successor in the same lockfile, is refused.

The gate is default deny and says `mergeable` only for a pull request whose sole effect is changing version numbers, and only for three kinds of file, the ones whose reading by the real tool the kit tests against pip, npm and uv: `package.json` with `package-lock.json`, `pyproject.toml` with `uv.lock`, and `requirements*.txt`. A pull request that touches any other dependency file (`Cargo.toml`, `Cargo.lock`, `poetry.lock`, `Pipfile`, `Pipfile.lock`, `composer.json`, `composer.lock`, `go.mod`, `go.sum`, `Gemfile`, `Gemfile.lock`, `yarn.lock`, `pnpm-lock.yaml`), or adds or renames a manifest or lockfile, stays open for the owner; the refusal names the file. A `[tool.poetry]` table of `pyproject.toml` is compared as it is, so a Poetry project's pins never get a `mergeable` verdict here.

A changed manifest, with every version specifier masked, equals its base: adding, removing or renaming a package, any change to extras, markers, aliases, dist-tags or the comments of a requirements file, and any source (`file:`, `link:`, git, a URL, an `npm:` alias, `path`, `@ url`, `-e`, `--index-url`) refuses. A version specifier is what the package tool itself reads as a registry version or range: for npm what npm-package-arg types as `version` or `range`, so a dist-tag (`latest`, but also `1abc`, `1.2.3.4`, `v1x`) is not one and neither is a spec with a number part of 16 digits or more; for pip and uv a comparator list over ASCII digits; and a name ending in an archive extension pip knows (`left-1.0.1.tgz`, `.tbz`, `.tar.lz`) is a file, never a version. A byte order mark at the start of a manifest is read as the tool reads it, as none. Nothing else is read for the tool: white space inside a requirement or a specifier is a space or a tab only (a no-break space, U+0085, U+001F or another Unicode space refuses), a file that is not UTF-8 refuses (UTF-16, UTF-32 and Latin-1 included), and line ends are read as stored, so a bare CR in a TOML file refuses.

In `package-lock.json` and `uv.lock` every entry is compared whole with its base entry, and a field the gate does not know counts as a change. The project's own entry (`packages[""]`, the `editable` or `virtual` package) and every entry whose version did not change equal their base entries in every field, version numbers in dependency specifiers aside. An entry whose version changed differs only in the fields that move with the version (npm: `version`, `integrity`, the version part of `resolved`; uv: `version` and the URL version part, hash, size and upload time of its files), so a changed `bin`, `os`, `engines`, `license`, source or git commit refuses; its dependency lists may gain names. An entry new to the lockfile may only use its ecosystem's canonical registry URL, and a new `package-lock.json` entry that has a `name` must name the package its `node_modules/...` path names. The tables are `MASKED_FIELDS` and `DECLARATIONS` in [merge_gate.py](merge_gate.py). A legitimate pull request these rules refuse (a Dependabot change that adds a transitive package to a manifest, changes extras, or bumps a package whose new version changes its `engines` or `license`) stays open for the owner. The refusal names the file and the entry.

Known limitation: the gate runs offline and cannot read the dependency list the registry has for a new version, so a lockfile-only pull request that bumps a package and invents a dependency under it (a real package of the canonical registry) is not detected, and `npm ci` or `uv sync --frozen` would install it. The origin rule below limits who can open such a pull request; the rest is accepted.

A package of a base lockfile that is missing from the same head lockfile refuses (a swap for another name, a removal, a move to another lockfile), and a package new to a lockfile is accepted only when some package already in it has a version of the base replaced by another in the same pull request (a copy added beside the old one is no replacement). The pull request must come from a branch of the same repository (`isCrossRepository` false, never a fork) and have been opened by Dependabot or Renovate or sit on a branch that starts with `deps/`; an unreadable field refuses.

- **Exit 0**: `mergeable: pull request <n> at <head sha>`. Nothing was merged; report the verdict and leave the merge to the owner.
- **Exit 1**: refused, with every reason printed. Report the reasons and leave the pull request for the owner.
- **Exit 2**: could not run, and nothing else refused (when a reason exists, a could-not-run beside it is not printed and the exit is 1) (no `git`, not inside a checkout, no `gh`, not signed in, not GitHub, no `osv-scanner`, a scan that did not run, a `VULN_MERGE_WAIT_S` that is not a finite non-negative number, data from `gh` of a shape the gate does not expect; a scan whose only problem is a broken Accepted finding counts as run). Report it; a pull request the gate could not judge is not merged.

Never pass it a different pull request than the checkout's, and never work around a refusal. A local-mode project (no CLAUDE.md on the default branch) always gets `refused`.
