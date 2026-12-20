#!/usr/bin/env python3
"""Scan the working tree with osv-scanner and report Findings.

    python vuln_scan.py [--json] [--force] [--all-packages] [--renotify]

Exit 0 clean, 1 Findings, 2 not scanned. Python standard library only.

Without --force the script scans at most once a day: inside the git common directory it keeps the last result with a
fingerprint (HEAD, hash of every file the scanner listed as a source, hash of the root osv-scanner.toml, UTC date) and
replays it, exit code included, while the fingerprint is unchanged and the result under 24 hours old. A scan and the
stored state sit under an exclusive lock with a bounded wait (`VULN_SCAN_LOCK_WAIT_S`, default 2 s); a session that
cannot take it reports "scan already running". --force scans at once, takes no lock and never reads or writes the stored
result; --all-packages also lists every (lockfile, package, version) the scanner resolved and implies --force. A
not-scanned reason prints once per fingerprint (the `notified` record next to the result); --renotify prints it again.

Terms (GLOSSARY.md): an Advisory is the set of ids (CVE, GHSA, PYSEC, ...) joined through aliases; a Finding is one
Advisory in one lockfile for one package version. The canonical id of an Advisory is its GHSA id, else its CVE id, else
the smallest id; ids are compared case-insensitively (see `normalize`).

Later tickets extend `scan` (urgency, accepted findings, replay, all-packages mode) and `main` (flags); each result
passes through `build_advisories` and `render`, so those hooks need no change to the scanner call.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

PRUNE = {".git", "node_modules"}
REPLAY_SECONDS = 24 * 3600
STATE_NAME, LOCK_NAME, NOTIFIED_NAME = "vuln-scan.json", "vuln-scan.lock", "vuln-scan-notified.json"
LOCK_WAIT_S = 2.0
REPOSITORY_LOCATING = (  # git is started without these, as scripts/git_env.py does (this file imports nothing from there)
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
)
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


def run_scanner(scanner: str, root: Path, all_packages: bool = False) -> dict:
    cmd = [scanner, "scan", "-r", *(["--all-packages"] if all_packages else []), "--format", "json", str(root)]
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


def build_packages(data: dict, root: Path) -> list[dict]:
    """Every (lockfile, package, version) the scanner resolved, vulnerable or not, sorted, each once."""
    found = {}
    for res in data["results"]:
        path = relative_path(str((res.get("source") or {}).get("path", "")), root)
        for pkg in res.get("packages") or []:
            info = pkg.get("package") or {}
            key = (path, str(info.get("name", "")), str(info.get("version", "")))
            found[key] = {"path": key[0], "package": key[1], "version": key[2], "ecosystem": str(info.get("ecosystem", ""))}
    return [found[k] for k in sorted(found)]


def source_paths(data: dict, root: Path) -> list[str]:
    return sorted({relative_path(str((r.get("source") or {}).get("path", "")), root) for r in data["results"]})


def render_packages(packages: list[dict]) -> str:
    return "\n".join([f"packages: {len(packages)} resolved",
                      *(f"  {p['package']} {p['version']}  {p['path']}" for p in packages)])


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


def scan(root: Path, all_packages: bool = False, info: dict | None = None) -> list[dict]:
    """Advisories of the tree. When `info` is given it receives `sources` (every path the scanner listed) and, with
    `all_packages`, `packages` (every resolved package)."""
    scanner = find_scanner()
    nested = nested_configs(root)
    if nested:
        raise NotScanned(f"{', '.join(nested)}: an {CONFIG_NAME} below the root would not apply there; "
                         "keep the one at the root")
    data = run_scanner(scanner, root, all_packages)
    if info is not None:
        info["sources"] = source_paths(data, root)
        if all_packages:
            info["packages"] = build_packages(data, root)
    return build_advisories(data, root)


def run(argv: list[str], all_packages: bool = False, sources: list[str] | None = None) -> int:
    """One scan, printed (the former `main`). `sources` receives the paths the scanner listed."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--json", action="store_true", help="print a machine-readable report")
    args = parser.parse_args(argv)
    root = Path.cwd().resolve()
    info: dict = {}
    try:
        advisories = scan(root, all_packages, info)
    except NotScanned as error:
        if args.json:
            print(json.dumps({"status": "not_scanned", "reason": str(error), "advisories": []}, indent=2))
        else:
            print(f"vuln-scan: not scanned: {error}", file=sys.stderr)
        return 2
    if sources is not None:
        sources.extend(info.get("sources", []))
    status = "findings" if advisories else "clean"
    packages = info.get("packages")
    if args.json:
        print(json.dumps({"status": status, "advisories": advisories, **({} if packages is None else {"packages": packages})},
                         indent=2))
    else:
        print(render(advisories))
        if packages is not None:
            print(render_packages(packages))
    return 1 if advisories else 0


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
        "date": datetime.datetime.now(datetime.timezone.utc).date().isoformat(),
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


def captured(argv: list[str], all_packages: bool, sources: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = run(argv, all_packages, sources)
    return code, out.getvalue(), err.getvalue()


def emit(stdout: str, stderr: str) -> None:
    sys.stdout.write(stdout)
    sys.stderr.write(stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--all-packages", action="store_true")
    parser.add_argument("--renotify", action="store_true")
    opts, rest = parser.parse_known_args(argv)
    root = Path.cwd().resolve()
    common = git_out(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if opts.force or opts.all_packages or not common:
        code, out, err = captured(rest, opts.all_packages, [])
        emit(out, err)
        return code
    state_dir = Path(common)
    mode = "json" if "--json" in rest else "text"
    try:
        wait = float(os.environ.get("VULN_SCAN_LOCK_WAIT_S", LOCK_WAIT_S))
    except ValueError:
        wait = LOCK_WAIT_S
    try:
        with exclusive_lock(state_dir / LOCK_NAME, wait):
            return locked_run(root, state_dir, rest, mode, opts.renotify)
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
        emit(entry.get("stdout", ""), entry.get("stderr", ""))
        return int(entry.get("code", 2))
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
        emit(out, err)
        return 2
    new = fingerprint(root, sources)
    modes = state.get("modes") if isinstance(state.get("modes"), dict) and old == new else {}
    modes[mode] = {"at": time.time(), "code": code, "stdout": out, "stderr": err}
    write_json(state_dir / STATE_NAME, {"fingerprint": new, "modes": modes})
    emit(out, err)
    return code


if __name__ == "__main__":
    sys.exit(main())
