#!/usr/bin/env python3
"""Scan the working tree with osv-scanner and report Findings.

    python vuln_scan.py [--json]

Exit 0 clean, 1 Findings, 2 not scanned, 3 no Findings but a broken Accepted finding. Python 3.11+, standard library only.

Terms (GLOSSARY.md): an Advisory is the set of ids (CVE, GHSA, PYSEC, ...) joined through aliases; a Finding is one
Advisory in one lockfile for one package version. The canonical id of an Advisory is its GHSA id, else its CVE id, else
the smallest id; ids are compared case-insensitively (see `normalize`).

Later tickets extend `scan` (urgency, accepted findings, replay, all-packages mode) and `main` (flags); each result
passes through `build_advisories` and `render`, so those hooks need no change to the scanner call.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None  # type: ignore[assignment]

MAX_ACCEPT_DAYS = 90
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


def run_scanner(scanner: str, root: Path, config: Path | None = None) -> dict:
    cmd = [scanner, "scan", "-r", "--format", "json", *(["--config", str(config)] if config else []), str(root)]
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


def read_config(root: Path) -> dict:
    path = root / CONFIG_NAME
    if not path.is_file():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:  # tomllib.TOMLDecodeError and UnicodeDecodeError are ValueErrors
        raise NotScanned(f"{CONFIG_NAME} at the root cannot be read: {error}") from error


def toml_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{json.dumps(k)} = {toml_value(v)}" for k, v in value.items()) + "}"
    return json.dumps(str(value), ensure_ascii=False)


def dump_toml(data: dict) -> str:
    """Write the tables the scanner reads: scalars and inline values per key, one [[array]] table per list of tables."""
    lines = [f"{json.dumps(k)} = {toml_value(v)}" for k, v in data.items()
             if not (isinstance(v, list) and v and all(isinstance(i, dict) for i in v))]
    for key, items in data.items():
        if isinstance(items, list) and items and all(isinstance(i, dict) for i in items):
            for item in items:
                lines += ["", f"[[{json.dumps(key)}]]"]
                lines += [f"{json.dumps(k)} = {toml_value(v)}" for k, v in item.items()]
    return "\n".join(lines) + "\n"


def without_ignore(override: dict) -> dict:
    """The override without `ignore` at package level or in its `vulnerability` table (an emptied table goes too)."""
    out = {k: v for k, v in override.items() if k != "ignore"}
    vuln = out.get("vulnerability")
    if isinstance(vuln, dict):
        rest = {k: v for k, v in vuln.items() if k != "ignore"}
        if rest:
            out["vulnerability"] = rest
        else:
            del out["vulnerability"]
    return out


def stripped_config(config: dict) -> dict:
    """The config without any way to hide a vulnerability: no [[IgnoredVulns]], no `ignore` key in a package override
    (package or vulnerability level)."""
    out = {k: v for k, v in config.items() if k not in ("IgnoredVulns", "PackageOverrides")}
    overrides = [without_ignore(o) for o in config.get("PackageOverrides") or [] if isinstance(o, dict)]
    if overrides:
        out["PackageOverrides"] = overrides
    return out


def accepted_entries(config: dict, today: datetime.date) -> tuple[list[dict], list[dict]]:
    """([valid {id, ids}], [broken {kind, id, problem}]). Valid: `reason` starts `accepted by <name>:`, `effectiveUntil`
    present, not before today and at most 90 days after (UTC dates). A package override that sets `ignore` (package or vulnerability level) is broken."""
    valid: list[dict] = []
    broken: list[dict] = []
    for entry in config.get("IgnoredVulns") or []:
        id_ = normalize(str(entry.get("id", "")))
        reason, until = entry.get("reason"), entry.get("effectiveUntil")
        problem = None
        if not id_:
            problem = "no id"
        elif not (isinstance(reason, str) and re.match(r"accepted by [^:\s][^:]*:", reason)):
            problem = "reason must start with `accepted by <name>:`"
        elif until is None:
            problem = "effectiveUntil is missing"
        else:
            day = until_date(until)
            if day is None:
                problem = f"effectiveUntil {until!r} is not a date"
            elif day < today:
                problem = f"effectiveUntil {day} is in the past"
            elif day > today + datetime.timedelta(days=MAX_ACCEPT_DAYS):
                problem = f"effectiveUntil {day} is more than {MAX_ACCEPT_DAYS} days away"
        if problem:
            broken.append({"kind": "IgnoredVulns", "id": id_, "problem": problem})
        else:
            valid.append({"id": id_})
    for override in config.get("PackageOverrides") or []:
        vuln = override.get("vulnerability") if isinstance(override, dict) else None
        if isinstance(override, dict) and (override.get("ignore") or (isinstance(vuln, dict) and vuln.get("ignore"))):
            name = f"{override.get('ecosystem', '?')}:{override.get('name', '?')}"
            broken.append({"kind": "PackageOverrides", "id": name,
                           "problem": "ignore is not allowed, it would hide vulnerabilities without an expiry; "
                                      "use an Accepted finding (IgnoredVulns)"})
    return valid, broken


def until_date(value: object) -> datetime.date | None:
    if isinstance(value, datetime.datetime):
        if value.tzinfo:
            value = value.astimezone(datetime.timezone.utc)
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str):
        try:
            return until_date(datetime.datetime.fromisoformat(value.strip().replace("Z", "+00:00")))
        except ValueError:
            return None
    return None


def drop_accepted(advisories: list[dict], valid: list[dict]) -> list[dict]:
    accepted = {e["id"] for e in valid}
    return [a for a in advisories if not accepted & {normalize(i) for i in [a["id"], *a["aliases"]]}]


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


def render_broken(broken: list[dict]) -> str:
    return "\n".join(f"broken {b['kind']} entry {b['id']}: {b['problem']}" for b in broken)


def scan(root: Path, broken: list[dict] | None = None) -> list[dict]:
    """Advisories left after valid Accepted findings; `broken` (if given) is filled with the broken entries."""
    scanner = find_scanner()
    nested = nested_configs(root)
    if nested:
        raise NotScanned(f"{', '.join(nested)}: an {CONFIG_NAME} below the root would not apply there; "
                         "keep the one at the root")
    config = read_config(root)
    valid, bad = accepted_entries(config, datetime.datetime.now(datetime.timezone.utc).date())
    if broken is not None:
        broken.extend(bad)
    if not (root / CONFIG_NAME).is_file():
        return drop_accepted(build_advisories(run_scanner(scanner, root), root), valid)
    # The scanner never sees an ignore: it gets a temporary copy without them and the script decides acceptance.
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp, CONFIG_NAME)
        copy.write_text(dump_toml(stripped_config(config)), encoding="utf-8")
        data = run_scanner(scanner, root, copy)
    return drop_accepted(build_advisories(data, root), valid)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--json", action="store_true", help="print a machine-readable report")
    args = parser.parse_args(argv)
    root = Path.cwd().resolve()
    broken: list[dict] = []
    try:
        if tomllib is None:
            raise NotScanned(f"Python 3.11 or newer is required (tomllib reads {CONFIG_NAME}); this is "
                             f"{sys.version.split()[0]}")
        advisories = scan(root, broken)
    except NotScanned as error:
        if args.json:
            print(json.dumps({"status": "not_scanned", "reason": str(error), "advisories": []}, indent=2))
        else:
            print(f"vuln-scan: not scanned: {error}", file=sys.stderr)
        return 2
    status = "findings" if advisories else "broken" if broken else "clean"
    if args.json:
        print(json.dumps({"status": status, "advisories": advisories, "broken": broken}, indent=2))
    else:
        print(render(advisories) if advisories or not broken else "vuln-scan: no findings")
        if broken:
            print(render_broken(broken))
    return 1 if advisories else 3 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
