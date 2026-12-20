#!/usr/bin/env python3
"""Scan the working tree with osv-scanner and report Findings.

    python vuln_scan.py [--json]

Exit 0 clean, 1 Findings, 2 not scanned. Python standard library only.

Terms (GLOSSARY.md): an Advisory is the set of ids (CVE, GHSA, PYSEC, ...) joined through aliases; a Finding is one
Advisory in one lockfile for one package version. The canonical id of an Advisory is its GHSA id, else its CVE id, else
the smallest id; ids are compared case-insensitively (see `normalize`).

Later tickets extend `scan` (urgency, accepted findings, replay, all-packages mode) and `main` (flags); each result
passes through `build_advisories` and `render`, so those hooks need no change to the scanner call.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PRUNE = {".git", "node_modules"}
CONFIG_NAME = "osv-scanner.toml"
INSTALL = (
    "winget install Google.OSVScanner (or scoop install osv-scanner)"
    if sys.platform == "win32"
    else "brew install osv-scanner"
)


class NotScanned(Exception):
    """The tree was not scanned; the message says why."""


def find_scanner() -> str:
    found = shutil.which("osv-scanner")
    if not found:
        raise NotScanned(f"osv-scanner is not installed. Install it with {INSTALL}, or from the release binaries "
                         "(https://github.com/google/osv-scanner/releases).")
    return found


def nested_configs(root: Path) -> list[str]:
    """Every osv-scanner.toml below the root, relative, forward slashes (the root's own file is not one)."""
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in PRUNE)
        if CONFIG_NAME in files and Path(folder) != root:
            found.append(Path(folder, CONFIG_NAME).relative_to(root).as_posix())
    return found


def run_scanner(scanner: str, root: Path) -> dict:
    cmd = [scanner, "scan", "-r", "--format", "json", str(root)]
    try:
        proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError as error:
        raise NotScanned(f"osv-scanner could not be started: {error}") from error
    if proc.returncode == 128:
        raise NotScanned("osv-scanner found no lockfile (exit code 128): nothing to scan here")
    if proc.returncode not in (0, 1):
        raise NotScanned(f"osv-scanner failed with exit code {proc.returncode}: {proc.stderr.strip()[-300:]}")
    try:
        data = json.loads(proc.stdout)
    except ValueError as error:
        raise NotScanned(f"osv-scanner output is unreadable (not JSON: {error})") from error
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise NotScanned("osv-scanner output is unreadable (no `results` list)")
    return data


class Joiner:
    """Union-find over ids: ids that share an alias, in any group or lockfile, are one Advisory."""

    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def join(self, ids: list[str]) -> None:
        ids = [i for i in ids if i]
        for other in ids[1:]:
            self.parent[self.find(other)] = self.find(ids[0])
        if ids:
            self.find(ids[0])


def ids_of(record: dict) -> list[str]:
    values = [record.get("id", ""), *(record.get("ids") or []), *(record.get("aliases") or [])]
    return [normalize(v) for v in values if isinstance(v, str) and v]


def normalize(id_: str) -> str:
    """Compare ids case-insensitively; show a GHSA id the way GitHub writes it (lowercase after the prefix)."""
    id_ = id_.strip()
    return "GHSA-" + id_[5:].lower() if id_.upper().startswith("GHSA-") else id_.upper()


def canonical_id(ids: set[str]) -> str:
    for prefix in ("GHSA-", "CVE-"):
        chosen = sorted(i for i in ids if i.startswith(prefix))
        if chosen:
            return chosen[0]
    return min(ids)


def relative_path(path: str, root: Path) -> str:
    try:
        return Path(path).resolve().relative_to(root).as_posix()
    except (ValueError, OSError):
        return path


def build_advisories(data: dict, root: Path) -> list[dict]:
    """[{id, aliases, findings: [{path, package, version, ecosystem}]}], advisories and findings sorted."""
    joiner = Joiner()
    seen: list[tuple[str, str, str, str, str, list[str]]] = []  # (path, name, version, ecosystem, anchor, ids)
    for res in data["results"]:
        path = relative_path(str((res.get("source") or {}).get("path", "")), root)
        for pkg in res.get("packages") or []:
            info = pkg.get("package") or {}
            groups = [ids_of(g) for g in pkg.get("groups") or []]
            for record in pkg.get("vulnerabilities") or []:
                groups.append(ids_of(record))
            for ids in groups:
                joiner.join(ids)
            for ids in groups:
                if ids:
                    seen.append((path, str(info.get("name", "")), str(info.get("version", "")),
                                 str(info.get("ecosystem", "")), ids[0], ids))
    members: dict[str, set[str]] = {}
    for *_, ids in seen:
        for i in ids:
            members.setdefault(joiner.find(i), set()).add(i)
    advisories: dict[str, dict] = {}
    for path, name, version, ecosystem, anchor, _ in seen:
        ids = members[joiner.find(anchor)]
        canon = canonical_id(ids)
        entry = advisories.setdefault(canon, {"id": canon, "aliases": sorted(ids - {canon}), "findings": {}})
        entry["findings"][(path, name, version)] = {"path": path, "package": name, "version": version,
                                                    "ecosystem": ecosystem}
    out = []
    for canon in sorted(advisories):
        entry = advisories[canon]
        entry["findings"] = [entry["findings"][k] for k in sorted(entry["findings"])]
        out.append(entry)
    return out


def render(advisories: list[dict]) -> str:
    if not advisories:
        return "vuln-scan: clean, no findings"
    lines = []
    for adv in advisories:
        lines.append(" ".join([adv["id"], *adv["aliases"]]))
        for f in adv["findings"]:
            lines.append(f"  {f['package']} {f['version']}  {f['path']}")
    total = sum(len(a["findings"]) for a in advisories)
    lines.append(f"vuln-scan: {total} findings in {len(advisories)} advisories")
    return "\n".join(lines)


def scan(root: Path) -> list[dict]:
    scanner = find_scanner()
    nested = nested_configs(root)
    if nested:
        raise NotScanned(f"{', '.join(nested)}: an {CONFIG_NAME} below the root would not apply there; "
                         "keep the one at the root")
    return build_advisories(run_scanner(scanner, root), root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--json", action="store_true", help="print a machine-readable report")
    args = parser.parse_args(argv)
    root = Path.cwd().resolve()
    try:
        advisories = scan(root)
    except NotScanned as error:
        if args.json:
            print(json.dumps({"status": "not_scanned", "reason": str(error), "advisories": []}, indent=2))
        else:
            print(f"vuln-scan: not scanned: {error}", file=sys.stderr)
        return 2
    status = "findings" if advisories else "clean"
    if args.json:
        print(json.dumps({"status": status, "advisories": advisories}, indent=2))
    else:
        print(render(advisories))
    return 1 if advisories else 0


if __name__ == "__main__":
    sys.exit(main())
