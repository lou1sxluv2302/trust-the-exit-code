---
name: vuln-scan
description: "Scan a project's dependencies for known vulnerabilities with osv-scanner and report each Finding grouped by Advisory, with an exit code: 0 clean, 1 Findings, 2 not scanned. Use at session start, before a release, when asked whether dependencies are vulnerable, or before upgrading a vulnerable package."
---

# Vulnerability scan

One script does the scan; the verdict is its exit code, not a judgment. Run [vuln_scan.py](vuln_scan.py) from the project root (the scan covers the current working directory, recursively):

```
python <skill folder>/vuln_scan.py [--json]
```

Needs Python and [`osv-scanner`](https://github.com/google/osv-scanner) on PATH. Never install tools yourself; when it is missing the script exits 2 and prints the install command, which is for the owner.

## Reading the result

- **Exit 0**: clean.
- **Exit 1**: Findings. The output lists each **Advisory** (canonical id first, then its aliases) with one indented line per lockfile and package version it affects, and ends with a summary line. `--json` prints the same as `{"status", "advisories": [{"id", "aliases", "findings": [{"path", "package", "version", "ecosystem"}]}]}`.
- **Exit 2**: not scanned, with the reason (scanner missing, no lockfile found, scanner crash, unreadable output, or an `osv-scanner.toml` below the root, which would silently not apply there). Say "not scanned" and the reason; never report it as clean.

An **Advisory** is the set of ids (CVE, GHSA, PYSEC) joined through aliases; its canonical id is the GHSA id if there is one, else the CVE id, else the smallest. A **Finding** is one Advisory in one lockfile for one package version, so the same Advisory in two lockfiles is two Findings.
