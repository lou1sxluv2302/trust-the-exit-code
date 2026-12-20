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
import time
import urllib.request
from pathlib import Path

PRUNE = {".git", "node_modules"}
CONFIG_NAME = "osv-scanner.toml"
INSTALL = (
    "winget install Google.OSVScanner (or scoop install osv-scanner)"
    if sys.platform == "win32"
    else "brew install osv-scanner"
)
KEV_URL = "https://raw.githubusercontent.com/cisagov/kev-data/develop/known_exploited_vulnerabilities.json"
KEV_MAX_AGE = 24 * 3600
LABELS = {"CRITICAL": 4, "HIGH": 3, "MODERATE": 2, "MEDIUM": 2, "LOW": 1}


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


# --- urgency -----------------------------------------------------------------------------------------------------


def kev_cache_path(root: Path) -> Path | None:
    """VULN_SCAN_KEV_CACHE, else a file in the git common directory; None outside a git repository."""
    if os.environ.get("VULN_SCAN_KEV_CACHE"):
        return Path(os.environ["VULN_SCAN_KEV_CACHE"])
    try:
        proc = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=root,
                              capture_output=True, text=True, encoding="utf-8")
    except OSError:
        return None
    return Path(proc.stdout.strip(), "vuln-scan-kev.json") if proc.returncode == 0 and proc.stdout.strip() else None


def kev_ids(text: str) -> set[str]:
    """The CVE ids of a KEV catalog file, uppercased; ValueError when the text is not a catalog."""
    entries = json.loads(text)["vulnerabilities"]
    return {str(e["cveID"]).strip().upper() for e in entries}


def kev_fetch(source: str) -> str:
    if "://" in source:
        with urllib.request.urlopen(source, timeout=15) as response:  # noqa: S310 (fixed https mirror or a test file)
            return response.read().decode("utf-8")
    return Path(source).read_text(encoding="utf-8")


def load_kev(root: Path, now: float | None = None) -> tuple[set[str] | None, dict]:
    """(ids, status). Status: fresh (cache under 24 hours old), downloaded, stale (download failed, old cache used,
    age_hours), missing (no usable cache either; ids is None)."""
    now = time.time() if now is None else now
    cache = kev_cache_path(root)
    cached: tuple[set[str], float] | None = None
    if cache and cache.is_file():
        try:
            cached = (kev_ids(cache.read_text(encoding="utf-8")), max(0.0, now - cache.stat().st_mtime))
        except (OSError, ValueError, KeyError, TypeError):
            cached = None
    if cached and cached[1] < KEV_MAX_AGE:
        return cached[0], {"status": "fresh", "age_hours": int(cached[1] // 3600)}
    try:
        text = kev_fetch(os.environ.get("VULN_SCAN_KEV_SOURCE") or KEV_URL)
        ids = kev_ids(text)
    except (OSError, ValueError, KeyError, TypeError) as error:
        if cached:
            return cached[0], {"status": "stale", "age_hours": int(cached[1] // 3600), "reason": str(error)}
        return None, {"status": "missing", "reason": str(error)}
    if cache:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(text, encoding="utf-8")
        except OSError:
            pass
    return ids, {"status": "downloaded"}


def severities(data: dict) -> dict[str, tuple[float | None, str | None]]:
    """id -> (highest numeric max_severity, highest database_specific.severity label, lowercase) from the scanner output."""
    found: dict[str, list] = {}

    def note(ids: list[str], number: float | None, label: str | None) -> None:
        for i in ids:
            entry = found.setdefault(i, [None, None])
            if number is not None and (entry[0] is None or number > entry[0]):
                entry[0] = number
            if label and (entry[1] is None or LABELS.get(label.upper(), 0) > LABELS.get(entry[1].upper(), 0)):
                entry[1] = label.lower()

    for res in data["results"]:
        for pkg in res.get("packages") or []:
            for grp in pkg.get("groups") or []:
                try:
                    number = float(grp.get("max_severity"))
                except (TypeError, ValueError):
                    number = None
                note(ids_of(grp), number, None)
            for record in pkg.get("vulnerabilities") or []:
                label = (record.get("database_specific") or {}).get("severity")
                note(ids_of(record), None, label if isinstance(label, str) else None)
    return {i: (v[0], v[1]) for i, v in found.items()}


def urgency_of(number: float | None, label: str | None, kev: bool) -> tuple[str, str | None]:
    """(urgency, severity text): a number is read before a label; no score gives normal."""
    if number is not None:
        level = "critical" if number >= 9 else "high" if number >= 7 else "normal"
        text = f"{number:g}" if number != int(number) else f"{number:.1f}"
    elif label:
        level, text = (label if label in ("critical", "high") else "normal"), label
    else:
        level, text = "normal", None
    return ("urgent" if kev or level == "critical" else "high" if level == "high" else "normal"), text


def add_urgency(advisories: list[dict], data: dict, root: Path) -> dict:
    """Set severity, urgency and kev on each Advisory and urgency on its Findings; returns the KEV status."""
    kev, status = load_kev(root) if advisories else (None, {"status": "not needed"})
    by_id = severities(data)
    for adv in advisories:
        ids = [adv["id"], *adv["aliases"]]
        numbers = [by_id[i][0] for i in ids if i in by_id and by_id[i][0] is not None]
        labels = [by_id[i][1] for i in ids if i in by_id and by_id[i][1]]
        label = max(labels, key=lambda x: LABELS.get(x.upper(), 0)) if labels else None
        adv["kev"] = None if kev is None else any(i.upper() in kev for i in ids)
        adv["urgency"], adv["severity"] = urgency_of(max(numbers) if numbers else None, label, bool(adv["kev"]))
        for f in adv["findings"]:
            f["urgency"] = adv["urgency"]
    return status


def kev_note(status: dict) -> str | None:
    if status["status"] == "stale":
        return f"vuln-scan: KEV data is stale (age {status['age_hours']} hours): download failed ({status['reason']})"
    if status["status"] == "missing":
        return f"vuln-scan: KEV data is missing (download failed: {status['reason']}); urgency uses severity only"
    return None


def render(advisories: list[dict], kev: dict | None = None) -> str:
    if not advisories:
        return "vuln-scan: clean, no findings"
    lines = []
    for adv in advisories:
        lines.append(" ".join([adv["id"], *adv["aliases"]]) + f"  [{adv['urgency']}, {adv['severity'] or 'no score'}"
                     + (", in KEV" if adv["kev"] else "") + "]")
        for f in adv["findings"]:
            lines.append(f"  {f['package']} {f['version']}  {f['path']}")
    note = kev_note(kev) if kev else None
    if note:
        lines.append(note)
    total = sum(len(a["findings"]) for a in advisories)
    lines.append(f"vuln-scan: {total} findings in {len(advisories)} advisories")
    return "\n".join(lines)


def scan(root: Path) -> tuple[list[dict], dict]:
    scanner = find_scanner()
    nested = nested_configs(root)
    if nested:
        raise NotScanned(f"{', '.join(nested)}: an {CONFIG_NAME} below the root would not apply there; "
                         "keep the one at the root")
    data = run_scanner(scanner, root)
    advisories = build_advisories(data, root)
    return advisories, add_urgency(advisories, data, root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--json", action="store_true", help="print a machine-readable report")
    args = parser.parse_args(argv)
    root = Path.cwd().resolve()
    try:
        advisories, kev = scan(root)
    except NotScanned as error:
        if args.json:
            print(json.dumps({"status": "not_scanned", "reason": str(error), "advisories": []}, indent=2))
        else:
            print(f"vuln-scan: not scanned: {error}", file=sys.stderr)
        return 2
    status = "findings" if advisories else "clean"
    if args.json:
        print(json.dumps({"status": status, "kev": kev, "advisories": advisories}, indent=2))
    else:
        print(render(advisories, kev))
    return 1 if advisories else 0


if __name__ == "__main__":
    sys.exit(main())
