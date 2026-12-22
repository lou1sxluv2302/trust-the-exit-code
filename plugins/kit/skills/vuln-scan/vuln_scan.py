#!/usr/bin/env python3
"""Scan the working tree with osv-scanner and report Findings.

    python vuln_scan.py [--json] [--force] [--all-packages] [--renotify] [--issue-body PREVIOUS_FILE]

Exit 0 clean, 1 Findings, 2 not scanned (an unexpected error too; with --json it still prints the not_scanned object; an
error after the result was printed, in the session notices, keeps that result and its code and is said on stderr), 3 no
Findings but a broken Accepted finding. --help prints the usage and exits 2 (nothing was scanned, and 0 means clean); an
unknown or abbreviated option is not scanned too, on every run (it is never stored or replayed). With --json
the --help text goes to stderr and stdout holds the not_scanned object. Python 3.11+, standard library only.

Without --force the script scans at most once a day: inside the git common directory it keeps the last result with a
fingerprint (HEAD, hash of every file the scanner listed as a source, hash of the root osv-scanner.toml, UTC date) and
replays it, exit code included, while the fingerprint is unchanged and the result under 24 hours old. A scan and the
stored state sit under an exclusive lock with a bounded wait (`VULN_SCAN_LOCK_WAIT_S`, default 2 s); a session that
cannot take it reports "scan already running". --force scans at once, takes no lock and never reads or writes the stored
result; --all-packages also lists every (lockfile, package, version) the scanner resolved and implies --force. A
not-scanned reason prints once per fingerprint (the `notified` record next to the result); --renotify prints it again.
--issue-body scans at once like --force and prints the body of the weekly CI issue (see `issue_body`) given the previous
body read from the file; the exit code is the scan's.

Terms: an Advisory is the set of ids (CVE, GHSA, PYSEC, ...) joined through aliases; a Finding is one
Advisory in one lockfile for one package version. The canonical id of an Advisory is its GHSA id, else its CVE id, else
the smallest id; ids are compared case-insensitively (see `normalize`).
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python < 3.11
    tomllib = None  # type: ignore[assignment]

MAX_ACCEPT_DAYS = 90
REPLAY_SECONDS = 24 * 3600
STATE_NAME, LOCK_NAME, NOTIFIED_NAME = "vuln-scan.json", "vuln-scan.lock", "vuln-scan-notified.json"
LOCK_WAIT_S = 2.0
REPOSITORY_LOCATING = (  # git is started without these: they would point it at another repository
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
)
CONFIG_NAME = "osv-scanner.toml"
ODD_TEXT = re.compile(r"\r(?!\n)|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x85\u2028\u2029]")  # all but tab, LF and CR before LF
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
    # merge_gate hands over the absolute path it found outside the checkout: the PATH search below also looks in the
    # current directory on Windows, which is the pull request's own tree there
    found = os.environ.get("VULN_SCAN_OSV_SCANNER") or shutil.which("osv-scanner")
    if not found:
        raise NotScanned(f"osv-scanner is not installed. Install it with {INSTALL}, or from the release binaries "
                         "(https://github.com/google/osv-scanner/releases).")
    return found


def nested_configs(root: Path) -> list[str]:
    """Every osv-scanner.toml below the root, relative, forward slashes (the root's own file is not one).

    Every folder is walked (fail closed) except a directory junction (and a symbolic link, which `os.walk` does not follow): osv-scanner 2.8.0 reads a config in a node_modules
    that `.git/info/exclude` or `core.excludesFile` ignores, and in a folder named `.git` (the repository's own too), so
    neither is skipped; it does not follow a junction (npm makes one per `file:` dependency, often back to the project
    root), where Python's `os.walk` does, so one is not walked. tests/test_vuln_scan_layouts.py holds this walk to the
    scanner's own (tests/fixtures/osv_layout_readings.json)."""
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not is_junction(Path(folder, d)))
        if Path(folder) != root:
            found += [Path(folder, f).relative_to(root).as_posix() for f in sorted(files) if is_config_name(f)]
    return found


# IO_REPARSE_TAG_MOUNT_POINT, written out: `stat` defines the name on Windows only, and `st_reparse_tag` exists only there too
MOUNT_POINT_TAG = 0xA0000003


def is_junction(path: Path) -> bool:
    """`path` is a Windows directory junction (a mount-point reparse point; `os.path.isjunction` needs Python 3.12). A
    volume mount point has the same tag and is skipped with it: the scanner is not known to read through one (Go reports both
    as irregular files). Another reparse point (a OneDrive placeholder) is a folder like any other."""
    try:
        return getattr(os.lstat(path), "st_reparse_tag", 0) == MOUNT_POINT_TAG
    except OSError:
        return False


def is_config_name(name: str) -> bool:
    """`name` could be opened as osv-scanner.toml by a case-insensitive file system (Windows, macOS by default): any case,
    and the Unicode case folds (a long s), so a config below the root in another spelling is refused, never missed."""
    return CONFIG_NAME in {name.lower(), name.upper().lower(), name.casefold()}


def run_scanner(scanner: str, root: Path, all_packages: bool = False, config: Path | None = None) -> dict:
    cmd = [scanner, "scan", "-r", *(["--all-packages"] if all_packages else []), "--format", "json",
           *(["--config", str(config)] if config else []), str(root)]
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
        text = path.read_bytes().decode("utf-8-sig")  # bytes as stored: read_text would turn a bare CR into a line feed
        odd = ODD_TEXT.search(text)
        if odd:  # a bare CR, VT, FF, NEL, LS, PS or a control character ends a line for an editor but not for TOML: a
            # comment would swallow the entries after it, so the file is not read (fail closed, never another set of entries)
            raise ValueError(f"character U+{ord(odd.group()):04X} at offset {odd.start()} is not a line feed or CRLF")
        config = tomllib.loads(text)
        odd_name = non_ascii_name(config)
        if odd_name is not None:  # osv-scanner folds names like Go's EqualFold (U+017F reads as s, U+212A as k), which
            # str.lower() does not: a non-ASCII name could be a table or key the scanner honours and this script misses
            raise ValueError(f"table or key name {odd_name!r} is not ASCII")
        return config
    except (OSError, ValueError) as error:  # tomllib.TOMLDecodeError and UnicodeDecodeError are ValueErrors
        raise NotScanned(f"{CONFIG_NAME} at the root cannot be read: {error}") from error


def non_ascii_name(value: object) -> str | None:
    """The first table or key name, at any depth, with a character outside ASCII, or None."""
    if isinstance(value, dict):
        for key, item in value.items():
            if not key.isascii():
                return key
            found = non_ascii_name(item)
            if found is not None:
                return found
    elif isinstance(value, list):
        for item in value:
            found = non_ascii_name(item)
            if found is not None:
                return found
    return None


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


def keys_named(table: dict, name: str) -> list[str]:
    """Every key of the table that is `name` in any case: osv-scanner matches table and key names case-insensitively
    (seen with osv-scanner 2.8.0: `[[packageoverrides]]` and `IGNORE = true` hide vulnerabilities like the canonical names)."""
    return [k for k in table if isinstance(k, str) and k.lower() == name.lower()]


def without_ignore(override: dict) -> dict:
    """The override without `ignore` at package level or in its `vulnerability` table (an emptied table goes too), in any case."""
    out = {k: v for k, v in override.items() if k.lower() != "ignore"}
    for key in keys_named(out, "vulnerability"):
        vuln = out[key]
        if isinstance(vuln, dict):
            rest = {k: v for k, v in vuln.items() if k.lower() != "ignore"}
            if rest:
                out[key] = rest
            else:
                del out[key]
    return out


def stripped_config(config: dict) -> dict:
    """The config without any way to hide a vulnerability: no [[IgnoredVulns]], no `ignore` key in a package override
    (package or vulnerability level), whatever the case of the names."""
    hidden = {k.lower() for k in ("IgnoredVulns", "PackageOverrides")}
    out = {k: v for k, v in config.items() if not (isinstance(k, str) and k.lower() in hidden)}
    overrides = [without_ignore(o) for key in keys_named(config, "PackageOverrides")
                 for o in config[key] or [] if isinstance(o, dict)]
    if overrides:
        out["PackageOverrides"] = overrides
    return out


def field(entry: dict, name: str) -> object:
    """The value of `name` in any case; two keys that differ only in case are ambiguous and read as missing."""
    keys = keys_named(entry, name)
    return entry[keys[0]] if len(keys) == 1 else None


def accepted_entries(config: dict, today: datetime.date) -> tuple[list[dict], list[dict]]:
    """([valid {id, ids}], [broken {kind, id, problem}]). Valid: `reason` starts `accepted by <name>:`, `effectiveUntil`
    present, not before today and at most 90 days after (UTC dates). A package override that sets `ignore` (package or vulnerability level) is broken."""
    valid: list[dict] = []
    broken: list[dict] = []
    for entry in (e for key in keys_named(config, "IgnoredVulns") for e in config[key] or []):
        id_ = normalize(str(field(entry, "id") or ""))
        reason, until = field(entry, "reason"), field(entry, "effectiveUntil")
        problem = None
        if any(len(keys_named(entry, n)) > 1 for n in ("id", "reason", "effectiveUntil")):
            problem = "a key is written twice in different cases"
        elif not id_:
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
    for override in (o for key in keys_named(config, "PackageOverrides") for o in config[key] or []):
        if not isinstance(override, dict):
            continue
        vulns = [override[k] for k in keys_named(override, "vulnerability")]
        if any(override[k] for k in keys_named(override, "ignore")) or any(
                isinstance(v, dict) and any(v[k] for k in keys_named(v, "ignore")) for v in vulns):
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


def utc_today() -> datetime.date:
    return datetime.datetime.now(datetime.timezone.utc).date()


def exit_code(advisories: list[dict], broken: list[dict]) -> int:
    """1 Findings, 3 no Findings but a broken Accepted finding, 0 clean."""
    return 1 if advisories else 3 if broken else 0


def relative_path(path: str, root: Path) -> str:
    try:
        return Path(path).resolve().relative_to(root).as_posix()
    except (ValueError, OSError):
        return path


def package_key(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def version_key(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text))


def fixed_versions(record: dict, name: str, ecosystem: str) -> list[str]:
    """Every `fixed` event of the record's `affected[].ranges[]` for this package and ecosystem (GIT ranges hold commits)."""
    out = []
    for affected in record.get("affected") or []:
        pkg = affected.get("package") or {}
        if package_key(str(pkg.get("name", ""))) != package_key(name):
            continue
        if pkg.get("ecosystem") and ecosystem and str(pkg["ecosystem"]).lower() != ecosystem.lower():
            continue
        for rng in affected.get("ranges") or []:
            if rng.get("type") == "GIT":
                continue
            out += [e["fixed"] for e in rng.get("events") or [] if isinstance(e, dict) and isinstance(e.get("fixed"), str)]
    return out


def first_fixed(candidates: list[str], version: str) -> str | None:
    """The lowest fixed version above the one in use (numeric parts compared); with none above, the lowest listed."""
    ordered = sorted(set(candidates), key=version_key)
    later = [c for c in ordered if version_key(c) > version_key(version)]
    return (later or ordered or [None])[0]


def build_advisories(data: dict, root: Path) -> list[dict]:
    """[{id, aliases, findings: [{path, package, version, ecosystem, fixed}]}], advisories and findings sorted. `fixed`
    is the first fixed version the vulnerability records name for the package, or None."""
    joiner = Joiner()
    seen: list[tuple[str, str, str, str, str, list[str], list[str]]] = []  # (path, name, version, ecosystem, anchor, ids, fixed)
    for res in data["results"]:
        path = source_path(res, root)
        for pkg in res.get("packages") or []:
            info = pkg.get("package") or {}
            groups = [ids_of(g) for g in pkg.get("groups") or []]
            fixed: list[list[str]] = [[] for _ in groups]
            for record in pkg.get("vulnerabilities") or []:
                groups.append(ids_of(record))
                fixed.append(fixed_versions(record, str(info.get("name", "")), str(info.get("ecosystem", ""))))
            for ids in groups:
                joiner.join(ids)
            for ids, fixes in zip(groups, fixed):
                if ids:
                    seen.append((path, str(info.get("name", "")), str(info.get("version", "")),
                                 str(info.get("ecosystem", "")), ids[0], ids, fixes))
    members: dict[str, set[str]] = {}
    for *_, ids, _fixes in seen:
        for i in ids:
            members.setdefault(joiner.find(i), set()).add(i)
    advisories: dict[str, dict] = {}
    candidates: dict[tuple[str, str, str, str], list[str]] = {}  # (advisory, path, name, version) -> fixed versions
    for path, name, version, ecosystem, anchor, _, fixes in seen:
        ids = members[joiner.find(anchor)]
        canon = canonical_id(ids)
        entry = advisories.setdefault(canon, {"id": canon, "aliases": sorted(ids - {canon}), "findings": {}})
        entry["findings"][(path, name, version)] = {"path": path, "package": name, "version": version,
                                                    "ecosystem": ecosystem}
        candidates.setdefault((canon, path, name, version), []).extend(fixes)
    out = []
    for canon in sorted(advisories):
        entry = advisories[canon]
        found = [entry["findings"][k] for k in sorted(entry["findings"])]
        for f in found:
            f["fixed"] = first_fixed(candidates[(canon, f["path"], f["package"], f["version"])], f["version"])
        entry["findings"] = found
        out.append(entry)
    return out


def build_packages(data: dict, root: Path) -> list[dict]:
    """Every (lockfile, package, version) the scanner resolved, vulnerable or not, sorted, each once."""
    found = {}
    for res in data["results"]:
        path = source_path(res, root)
        for pkg in res.get("packages") or []:
            info = pkg.get("package") or {}
            key = (path, str(info.get("name", "")), str(info.get("version", "")))
            found[key] = {"path": key[0], "package": key[1], "version": key[2], "ecosystem": str(info.get("ecosystem", ""))}
    return [found[k] for k in sorted(found)]


def source_path(res: dict, root: Path) -> str:
    """The lockfile (or other source) of one scanner result, relative to the root, forward slashes."""
    return relative_path(str((res.get("source") or {}).get("path", "")), root)


def source_paths(data: dict, root: Path) -> list[str]:
    return sorted({source_path(r, root) for r in data["results"]})


def render_packages(packages: list[dict]) -> str:
    return "\n".join([f"packages: {len(packages)} resolved",
                      *(f"  {p['package']} {p['version']}  {p['path']}" for p in packages)])




# --- urgency -----------------------------------------------------------------------------------------------------


def kev_cache_path(root: Path) -> Path | None:
    """VULN_SCAN_KEV_CACHE, else a file in the git common directory; None outside a git repository."""
    if os.environ.get("VULN_SCAN_KEV_CACHE"):
        return Path(os.environ["VULN_SCAN_KEV_CACHE"])
    common = git_out(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(common, "vuln-scan-kev.json") if common else None


def kev_ids(text: str) -> set[str]:
    """The CVE ids of a KEV catalog file, uppercased; ValueError when the text is not a catalog."""
    entries = json.loads(text)["vulnerabilities"]
    return {str(e["cveID"]).strip().upper() for e in entries}


def kev_fetch(source: str) -> str:
    if "://" in source:
        with urllib.request.urlopen(source, timeout=15) as response:  # noqa: S310 (fixed https mirror or a test file)
            return response.read().decode("utf-8-sig")
    return Path(source).read_text(encoding="utf-8-sig")


def load_kev(root: Path, now: float | None = None) -> tuple[set[str] | None, dict]:
    """(ids, status). Status: fresh (cache under 24 hours old), downloaded, stale (download failed, old cache used,
    age_hours), missing (no usable cache either; ids is None)."""
    now = time.time() if now is None else now
    cache = kev_cache_path(root)
    cached: tuple[set[str], float] | None = None
    if cache and cache.is_file():
        try:
            cached = (kev_ids(cache.read_text(encoding="utf-8-sig")), max(0.0, now - cache.stat().st_mtime))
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


def add_urgency(advisories: list[dict], data: dict, root: Path, use_kev: bool = True) -> dict:
    """Set severity, urgency and kev on each Advisory and urgency on its Findings; returns the KEV status."""
    kev, status = load_kev(root) if advisories and use_kev else (None, {"status": "not needed"})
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
            lines.append(f"  {f['package']} {f['version']}  {f['path']}  "
                         + (f"fixed in {f['fixed']}" if f.get("fixed") else "no fixed version"))
    note = kev_note(kev) if kev else None
    if note:
        lines.append(note)
    total = sum(len(a["findings"]) for a in advisories)
    lines.append(f"vuln-scan: {total} findings in {len(advisories)} advisories")
    return "\n".join(lines)


def render_broken(broken: list[dict]) -> str:
    return "\n".join(f"broken {b['kind']} entry {b['id']}: {b['problem']}" for b in broken)


def scan(root: Path, all_packages: bool = False, info: dict | None = None,
         broken: list[dict] | None = None) -> tuple[list[dict], dict]:
    """(advisories left after valid Accepted findings, KEV status). `broken` (if given) is filled with the broken
    entries. When `info` is given it receives `sources` (every path the scanner listed) and, with `all_packages`,
    `packages` (every resolved package). All-packages mode needs no KEV data and fetches none."""
    scanner = find_scanner()
    nested = nested_configs(root)
    if nested:
        raise NotScanned(f"{', '.join(nested)}: osv-scanner reads an {CONFIG_NAME} below the root for that folder, "
                         "unchecked by this script (it could hide Findings); remove it and keep the one at the root")
    config = read_config(root)
    valid, bad = accepted_entries(config, utc_today())
    if broken is not None:
        broken.extend(bad)
    # The scanner never sees an ignore (in every mode, all-packages included, so no package is hidden): it gets a
    # temporary copy without them and the script decides acceptance.
    with tempfile.TemporaryDirectory() as tmp:
        copy = None
        if (root / CONFIG_NAME).is_file():
            copy = Path(tmp, CONFIG_NAME)
            copy.write_text(dump_toml(stripped_config(config)), encoding="utf-8")
        data = run_scanner(scanner, root, all_packages, copy)
    if info is not None:
        info["sources"] = source_paths(data, root)
        if all_packages:
            info["packages"] = build_packages(data, root)
    advisories = drop_accepted(build_advisories(data, root), valid)
    return advisories, add_urgency(advisories, data, root, use_kev=not all_packages)


DEADLINE_DAYS = {"urgent": 3}
DEFAULT_DEADLINE_DAYS = 30
ISSUE_MARKER = "<!-- kit:vuln-scan -->"


def read_previous_findings(text: str) -> list[tuple[set[str], str, str, datetime.date]]:
    """(ids, lockfile, package, first seen) of each finding line of a previous issue body."""
    out = []
    for line in text.splitlines():
        parts = line[2:].split(" | ") if line.startswith("- ") else []
        if len(parts) != 6 or not parts[4].startswith("first seen ") or len(parts[2].split()) != 2:
            continue
        try:
            seen = datetime.date.fromisoformat(parts[4][len("first seen "):])
        except ValueError:
            continue
        out.append(({normalize(i) for i in parts[0].split()}, parts[3], parts[2].split()[0], seen))
    return out


def issue_body(advisories: list[dict], broken: list[dict], previous: str, today: datetime.date) -> str:
    """The weekly CI issue body: one line per Finding with its first-seen date (carried over from `previous` by any
    shared id, same lockfile and package; else today) and deadline (urgent 3 days, others 30), then broken entries."""
    old = read_previous_findings(previous)
    lines = [ISSUE_MARKER, "## Findings", ""]
    count = 0
    for adv in advisories:
        ids = [adv["id"], *adv["aliases"]]
        for f in adv["findings"]:
            seen = min((d for i, path, name, d in old if path == f["path"] and name == f["package"]
                        and i & set(ids)), default=today)
            days = DEADLINE_DAYS.get(adv["urgency"], DEFAULT_DEADLINE_DAYS)
            lines.append(f"- {' '.join(ids)} | {adv['urgency']} | {f['package']} {f['version']} | {f['path']} | "
                         f"first seen {seen} | fix by {seen + datetime.timedelta(days=days)}")
            count += 1
    if not count:
        lines.append("None.")
    if broken:
        lines += ["", "## Broken accepted findings and overrides", "", *(f"- {b['kind']} {b['id']}: {b['problem']}"
                                                                      for b in broken)]
    return "\n".join(lines) + "\n"


def run(argv: list[str], all_packages: bool = False, sources: list[str] | None = None) -> int:
    """One scan, printed. `sources` receives the paths the scanner listed."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--json", action="store_true", help="print a machine-readable report")
    parser.add_argument("--issue-body", metavar="PREVIOUS_FILE", help="print the weekly CI issue body")
    args = parser.parse_args(argv)
    root = Path.cwd().resolve()
    broken: list[dict] = []
    info: dict = {}
    try:
        previous = ""
        if args.issue_body:
            try:
                previous = Path(args.issue_body).read_text(encoding="utf-8")
            except OSError as error:
                raise NotScanned(f"cannot read the previous issue body {args.issue_body}: {error}")
        if tomllib is None:
            raise NotScanned(f"Python 3.11 or newer is required (tomllib reads {CONFIG_NAME}); this is "
                             f"{sys.version.split()[0]}")
        advisories, kev = scan(root, all_packages, info, broken)
    except NotScanned as error:
        if args.json:
            print(json.dumps({"status": "not_scanned", "reason": str(error), "advisories": []}, indent=2))
        else:
            print(f"vuln-scan: not scanned: {error}", file=sys.stderr)
        return 2
    if sources is not None:
        sources.extend(info.get("sources", []))
    status = "findings" if advisories else "broken" if broken else "clean"
    packages = info.get("packages")
    if args.issue_body:
        if advisories or broken:
            print(issue_body(advisories, broken, previous, utc_today()), end="")
        return exit_code(advisories, broken)
    if args.json:
        print(json.dumps({"status": status, "kev": kev, "advisories": advisories, "broken": broken,
                          **({} if packages is None else {"packages": packages})}, indent=2))
    else:
        print(render(advisories, kev) if advisories or not broken else "vuln-scan: no findings")
        if broken:
            print(render_broken(broken))
        if packages is not None:
            print(render_packages(packages))
    return exit_code(advisories, broken)


# --- daily limit, replay, lock, one-time notices ------------------------------------------------------------------


def git_out(root: Path, *args: str) -> str | None:
    """stdout of `git -C root *args`, or None; started without the repository-locating variables."""
    env = {k: v for k, v in os.environ.items() if k not in REPOSITORY_LOCATING}
    try:
        done = subprocess.run(["git", "-C", str(root), *args], env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def file_hash(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return "missing"


def fingerprint(root: Path, sources: list[str]) -> dict:
    return {
        "head": git_out(root, "rev-parse", "HEAD") or "none",
        "config": file_hash(root / CONFIG_NAME),
        "date": utc_today().isoformat(),
        "sources": {p: file_hash(root / p) for p in sources},
    }


class LockBusy(Exception):
    pass


@contextlib.contextmanager
def exclusive_lock(path: Path, wait: float):
    """Exclusive lock on a sibling file, polled for at most `wait` seconds (the usage-log pattern of the guard hook);
    raises LockBusy when it is not taken."""
    with path.open("a+b") as lock:
        deadline = time.monotonic() + wait
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise LockBusy(path.name) from None
                time.sleep(0.01)
        try:
            yield
        finally:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict) -> None:
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(temp, path)


def notify_once(state_dir: Path, key: str, renotify: bool) -> bool:
    """True when the one-time notice `key` should print now; records it. Call under the lock."""
    path = state_dir / NOTIFIED_NAME
    keys = read_json(path).get("keys")
    keys = keys if isinstance(keys, list) else []
    show = renotify or key not in keys
    if key not in keys:
        write_json(path, {"keys": keys[-200:] + [key]})
    return show


def project_notices(root: Path) -> list[tuple[str, str]]:
    """(key, text) for each session-start condition worth one notice: the project's `tools/vuln_scan.py` differs from
    this script, or no workflow in `.github/workflows` runs the scan (local mode when git does not track the copy)."""
    notices = []
    copy = root / "tools" / "vuln_scan.py"
    if copy.is_file():
        mine, theirs = file_hash(Path(__file__).resolve()), file_hash(copy)
        if mine != theirs:
            notices.append((f"copy_differs:{mine}:{theirs}",
                            "vuln-scan: tools/vuln_scan.py differs from the plugin's script, so CI and sessions may "
                            "disagree. Copy the plugin's vuln_scan.py over it, or rerun kit:guardrails-bootstrap."))
    workflows = root / ".github" / "workflows"
    runs_scan = workflows.is_dir() and any(
        "vuln_scan" in f.read_text(encoding="utf-8", errors="replace")
        for f in workflows.iterdir() if f.suffix in (".yml", ".yaml") and f.is_file())
    if not runs_scan:
        local = copy.is_file() and git_out(root, "ls-files", "--error-unmatch", "tools/vuln_scan.py") is None
        notices.append(("no_workflow_local" if local else "no_workflow",
                        "vuln-scan: no weekly CI scan in local mode (no workflow is installed; sessions are the only scan)"
                        if local else
                        "vuln-scan: no weekly CI scan (no workflow in .github/workflows runs vuln_scan.py), so a project "
                        "nobody opens is not watched. kit:guardrails-bootstrap adds it."))
    return notices


def captured(argv: list[str], all_packages: bool, sources: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = run(argv, all_packages, sources)
    return code, out.getvalue(), err.getvalue()


PRINTED: list[int] = []  # the exit code of the result emit() printed; once printed, it is the run's verdict


def emit(stdout: str, stderr: str, code: int) -> int:
    sys.stdout.write(stdout)
    PRINTED.append(code)  # the result is out: a failure writing the notes after it does not change the verdict
    sys.stderr.write(stderr)
    return code


def main(argv: list[str] | None = None) -> int:
    if sys.stderr is None:  # a closed descriptor, pythonw: print(file=sys.stderr) would fall back to stdout
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    for stream in (s for s in (sys.stdout, sys.stderr) if s is not None):  # None: a closed descriptor, pythonw
        # a cp1252 pipe cannot write every name or date of a report (Vietnamese)
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        return run_scan(argv)
    except Exception as error:  # 1 means "Findings": an unexpected failure must never look like that (tests/test_exit_contract.py)
        reason = f"{type(error).__name__}: {error}".encode("ascii", "backslashreplace").decode("ascii")
        if PRINTED:  # the result is out (the notices run after it): it stands, and --json stays one object
            print(f"vuln-scan: internal error after the result was printed: {reason}", file=sys.stderr)
            return PRINTED[-1]
        print(f"vuln-scan: not scanned: internal error: {reason}", file=sys.stderr)
        if "--json" in (sys.argv[1:] if argv is None else argv):  # --json always prints one object (SKILL.md)
            print(json.dumps({"status": "not_scanned", "reason": f"internal error: {reason}", "advisories": []}, indent=2))
        return 2


class BadOptions(Exception):
    """An unknown, abbreviated or malformed option, raised instead of argparse's exit so the reason is not swallowed."""


class Options(argparse.ArgumentParser):
    """Every option, read on the real streams before `captured` redirects them. argparse prints --help and its errors
    and then exits; inside `captured` both went to a buffer nobody printed, so outside a repository --help exited 0
    with no output and a mistyped option exited 2 with no reason, and in a repository with a stored result both
    replayed that result (--help printed "clean" and exited 0)."""

    json_mode = False  # --json always prints one object (SKILL.md): the help then goes to stderr

    def print_help(self, file=None) -> None:
        super().print_help(sys.stderr if self.json_mode else file)

    def exit(self, status: int = 0, message: str | None = None) -> None:  # only --help gets here: error() raises
        if self.json_mode:
            print(json.dumps({"status": "not_scanned", "reason": "--help: the usage is on stderr",
                              "advisories": []}, indent=2))
        raise SystemExit(2)  # 0 would mean "scanned, clean"

    def error(self, message: str) -> None:
        raise BadOptions(message)


def json_requested(argv: list[str] | None) -> bool:
    return "--json" in (sys.argv[1:] if argv is None else argv)


def options(argv: list[str] | None = None) -> Options:
    parser = Options(prog="vuln_scan.py", description=__doc__.split("\n")[0], allow_abbrev=False,
                     epilog="Exit codes: 0 clean, 1 Findings, 2 not scanned (also after --help or a wrong option), "
                            "3 no Findings but a broken Accepted finding.")
    parser.json_mode = json_requested(argv)
    parser.add_argument("--json", action="store_true", help="print one machine-readable object")
    parser.add_argument("--force", action="store_true", help="scan now; never read or write the stored result")
    parser.add_argument("--all-packages", action="store_true", help="also list every resolved package; implies --force")
    parser.add_argument("--renotify", action="store_true", help="print the one-time notices again")
    parser.add_argument("--issue-body", metavar="PREVIOUS_FILE", help="print the weekly CI issue body")
    return parser


def run_scan(argv: list[str] | None) -> int:
    try:  # before anything is captured or replayed: a bad option or --help never reaches the stored result
        options(argv).parse_args(argv)
    except BadOptions as error:
        reason = f"bad option: {error}"
        print(f"vuln-scan: not scanned: {reason}\n{options().format_usage().rstrip()}", file=sys.stderr)
        if json_requested(argv):  # --json always prints one object (SKILL.md)
            print(json.dumps({"status": "not_scanned", "reason": reason, "advisories": []}, indent=2))
        return 2
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--all-packages", action="store_true")
    parser.add_argument("--renotify", action="store_true")
    opts, rest = parser.parse_known_args(argv)
    root = Path.cwd().resolve()
    common = git_out(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if opts.force or opts.all_packages or any(a.split("=")[0] == "--issue-body" for a in rest) or not common:
        code, out, err = captured(rest, opts.all_packages, [])
        return emit(out, err, code)
    state_dir = Path(common)
    mode = "json" if "--json" in rest else "text"
    try:
        wait = float(os.environ.get("VULN_SCAN_LOCK_WAIT_S", LOCK_WAIT_S))
    except ValueError:
        wait = LOCK_WAIT_S
    try:
        with exclusive_lock(state_dir / LOCK_NAME, wait):
            code = locked_run(root, state_dir, rest, mode, opts.renotify)
            for key, text in project_notices(root):
                if notify_once(state_dir, key, opts.renotify):
                    print(text, file=sys.stderr)
            return code
    except LockBusy:
        print("vuln-scan: not scanned: scan already running (another session holds the lock); "
              "try again in a minute", file=sys.stderr)
        return 2


def locked_run(root: Path, state_dir: Path, rest: list[str], mode: str, renotify: bool) -> int:
    state = read_json(state_dir / STATE_NAME)
    old = state.get("fingerprint") if isinstance(state.get("fingerprint"), dict) else {}
    old_sources = sorted(old.get("sources") or {}) if isinstance(old.get("sources"), dict) else []
    entry = (state.get("modes") or {}).get(mode) if isinstance(state.get("modes"), dict) else None
    if (isinstance(entry, dict) and fingerprint(root, old_sources) == old
            and 0 <= time.time() - float(entry.get("at", 0)) < REPLAY_SECONDS):
        return emit(entry.get("stdout", ""), entry.get("stderr", ""), int(entry.get("code", 2)))
    sources: list[str] = []
    code, out, err = captured(rest, False, sources)
    if code == 2:
        key = "not_scanned:" + hashlib.sha256(json.dumps(fingerprint(root, old_sources), sort_keys=True).encode()).hexdigest()
        if mode == "text" and not notify_once(state_dir, key, renotify):
            print("vuln-scan: not scanned (the reason was reported for this state; --renotify shows it again)",
                  file=sys.stderr)
            return 2
        if mode == "json":
            notify_once(state_dir, key, renotify)
        return emit(out, err, 2)
    new = fingerprint(root, sources)
    modes = state.get("modes") if isinstance(state.get("modes"), dict) and old == new else {}
    modes[mode] = {"at": time.time(), "code": code, "stdout": out, "stderr": err}
    write_json(state_dir / STATE_NAME, {"fingerprint": new, "modes": modes})
    return emit(out, err, code)


if __name__ == "__main__":
    sys.exit(main())
