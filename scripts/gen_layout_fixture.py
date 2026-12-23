#!/usr/bin/env python3
"""Write tests/fixtures/osv_layout_readings.json: which folders the real osv-scanner walks and which nested osv-scanner.toml it loads.

tests/test_vuln_scan_layouts.py holds `nested_configs` (kit:vuln-scan, vuln_scan.py) to the scanner's own walk. The kit's
model of the walk disagreed with the scanner three times in the 0.9.1 review: a nested `OSV-Scanner.toml` in another case
(loaded on Windows, missed), a node_modules that only `.git/info/exclude` or `core.excludesFile` ignores (git says ignored,
the scanner reads it, 12 Findings hidden), and, left open, directory junctions (Python's `os.walk` follows them, the scanner
does not: a false "not scanned") and a folder named `.git` below the root (the scanner reads it, the kit skipped it:
`node_modules/x/.git/osv-scanner.toml` hid urllib3's Findings). A rule written against the kit's own model of the walk
cannot catch that, so this generator builds folder layouts in throwaway repositories, runs the real scanner on each and
keeps what its stderr says: `Loaded filter from: <path>` per config it loads and `Scanned <path> file ...` per lockfile.

Per layout the fixture keeps the spec (files, git setup, links, so the test builds the same tree), the configs loaded and the
lockfiles scanned, relative to the repository folder, or `not_run` with the reason (a symbolic link the account may not make,
a junction off Windows). Every folder with a config also holds a `requirements.txt`, because the scanner loads a config only
for a folder it scans a lockfile in. The scanner runs only here, so the test is stdlib only and offline.

Usage:
  python scripts/gen_layout_fixture.py            rewrite the fixture
  python scripts/gen_layout_fixture.py --check    exit 1 when the fixture differs from what the scanner says now

Needs osv-scanner on PATH and network access to the OSV database; a missing scanner or an unreachable database exits 2 and
names it. Layouts that need a junction (`mklink /J`) or a symbolic link are recorded as `not_run` where they cannot be built.
The readings are those of the platform and scanner version the fixture records under "tool" and "platform" (a path is
recorded as the scanner printed it, so a case-insensitive file system is the one the generator ran on). The layout list lives
here (`layouts()`); the test fails when the fixture's list differs from it, so refresh after editing it.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import git_env  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "osv_layout_readings.json"
CONFIG = '[[PackageOverrides]]\nname = "urllib3"\necosystem = "PyPI"\nignore = true\n'
LOCK = "urllib3==1.23\n"


class ToolMissing(Exception):
    pass


def layouts() -> dict[str, dict]:
    """name -> spec. A spec has `files` (path under the container -> text; `repo/` is the scanned folder, `outside/` a folder
    beside it), and optionally `exclude` (text of .git/info/exclude), `excludes_file` (text of the file core.excludesFile
    names) and `links` (list of {path, target, kind}, kind `junction` or `symlink`, target relative to the container)."""
    out: dict[str, dict] = {}

    def add(name: str, files: dict[str, str] | None = None, **rest) -> None:
        assert name not in out, name
        out[name] = {"files": {"repo/requirements.txt": LOCK, **(files or {})}, **rest}

    def cfg(folder: str, name: str = "osv-scanner.toml") -> dict[str, str]:
        return {f"repo/{folder}/{name}": CONFIG, f"repo/{folder}/requirements.txt": LOCK}

    add("plain")
    add("root-config", {"repo/osv-scanner.toml": CONFIG})
    add("nested", cfg("sub"))
    add("nested-other-case", cfg("sub", "OSV-Scanner.toml"))
    add("nested-upper-case", cfg("sub", "OSV-SCANNER.TOML"))
    add("nested-deep", cfg("a/b/c/d/e"))
    add("nested-and-root", {"repo/osv-scanner.toml": CONFIG, **cfg("sub")})
    add("config-without-lockfile", {"repo/sub/osv-scanner.toml": CONFIG})
    add("folder-named-config", {"repo/osv-scanner.toml/requirements.txt": LOCK, "repo/sub/osv-scanner.toml/requirements.txt": LOCK})
    add("folder-named-config-holding-config", cfg("sub/osv-scanner.toml"))
    # node_modules: nothing, then each way git can ignore it
    add("node-modules", cfg("node_modules/x"))
    add("node-modules-scoped", cfg("node_modules/@s/p"))
    add("node-modules-nested", cfg("node_modules/a/node_modules/b"))
    add("node-modules-in-subfolder", cfg("sub/node_modules/x"))
    add("node-modules-gitignore-root", {**cfg("node_modules/x"), "repo/.gitignore": "node_modules/\n"})
    add("node-modules-gitignore-glob", {**cfg("node_modules/x"), "repo/.gitignore": "**/node_modules\n"})
    add("node-modules-gitignore-nested", {**cfg("sub/node_modules/x"), "repo/sub/.gitignore": "node_modules\n"})
    add("node-modules-gitignore-star", {**cfg("node_modules/x"), "repo/.gitignore": "*\n"})
    add("node-modules-info-exclude", cfg("node_modules/x"), exclude="node_modules/\n")
    add("node-modules-excludes-file", cfg("node_modules/x"), excludes_file="node_modules/\n")
    add("node-modules-with-git-ignored-config", {**cfg("node_modules/x"), "repo/.gitignore": "osv-scanner.toml\n"})
    # a folder named .git below the root (the root's own .git is the repository's)
    add("dot-git-in-subfolder", cfg("sub/.git"))
    add("dot-git-in-node-modules", cfg("node_modules/x/.git"))
    add("dot-git-upper-case", cfg("sub/.GIT"))
    add("dot-git-nested", cfg("a/.git/b"))
    add("dot-git-in-repository-folder", {"repo/.git/osv-scanner.toml": CONFIG, "repo/.git/requirements.txt": LOCK})
    add("dot-git-lockfile-only", {"repo/sub/.git/requirements.txt": LOCK})
    # directory junctions (Windows) and directory symbolic links: a loop back to the root, a sibling, a folder outside
    for kind in ("junction", "symlink"):
        k = kind
        add(f"{k}-loop-to-root", {"repo/osv-scanner.toml": CONFIG, "repo/examples/app/requirements.txt": LOCK},
            links=[{"path": "repo/examples/app/node_modules/pkg", "target": "repo", "kind": k}])
        add(f"{k}-loop-to-root-no-config", {"repo/sub/requirements.txt": LOCK},
            links=[{"path": "repo/loop", "target": "repo", "kind": k}])
        add(f"{k}-to-sibling", cfg("a"), links=[{"path": "repo/b/link", "target": "repo/a", "kind": k}])
        add(f"{k}-to-folder-with-config-outside", {"outside/osv-scanner.toml": CONFIG, "outside/requirements.txt": LOCK},
            links=[{"path": "repo/link", "target": "outside", "kind": k}])
        add(f"{k}-in-node-modules-to-outside", {"outside/osv-scanner.toml": CONFIG, "outside/requirements.txt": LOCK},
            links=[{"path": "repo/node_modules/pkg", "target": "outside", "kind": k}])
        add(f"{k}-to-dot-git-folder", {"outside/.git/osv-scanner.toml": CONFIG, "outside/.git/requirements.txt": LOCK},
            links=[{"path": "repo/link", "target": "outside/.git", "kind": k}])
        add(f"{k}-named-like-a-config-folder", {"outside/requirements.txt": LOCK},
            links=[{"path": "repo/osv-scanner.toml", "target": "outside", "kind": k}])
    return out


def scanner_tool() -> str:
    found = os.environ.get("OSV_SCANNER") or shutil.which("osv-scanner")
    if not found:
        raise ToolMissing("osv-scanner is not on PATH (winget install Google.OSVScanner, scoop install osv-scanner, or brew install osv-scanner)")
    return found


def make_link(container: Path, link: dict) -> str | None:
    """Make the link; the reason it could not be made, or None."""
    path, target = container / link["path"], container / link["target"]
    path.parent.mkdir(parents=True, exist_ok=True)
    if link["kind"] == "junction":
        if sys.platform != "win32":
            return "directory junctions only exist on Windows"
        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(path), str(target)], capture_output=True)
        return None if made.returncode == 0 else f"mklink /J failed: {made.stdout.decode('utf-8', 'replace').strip()}"
    try:
        os.symlink(target, path, target_is_directory=True)
    except OSError as error:
        return f"symbolic links need a privilege this account lacks ({error.__class__.__name__})"
    return None


def build_tree(container: Path, spec: dict) -> str | None:
    """Make the layout under `container`; the reason it cannot be made here, or None."""
    for rel, text in spec["files"].items():
        path = container / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    repo = container / "repo"
    repo.mkdir(exist_ok=True)
    git_env.run_git("init", "-q", cwd=repo, check=True)
    if "exclude" in spec:
        info = repo / ".git" / "info"
        info.mkdir(parents=True, exist_ok=True)
        (info / "exclude").write_bytes(spec["exclude"].encode("utf-8"))
    if "excludes_file" in spec:
        (container / "global-excludes").write_bytes(spec["excludes_file"].encode("utf-8"))
        git_env.run_git("config", "core.excludesFile", str(container / "global-excludes"), cwd=repo, check=True)
    for link in spec.get("links", []):
        reason = make_link(container, link)
        if reason:
            return reason
    return None


def relative(path: str, container: Path) -> str:
    """`path` as the scanner printed it, relative to the repository folder (`../outside/..` for a path beside it)."""
    full = Path(os.path.normpath(path))
    try:
        rel = os.path.relpath(full, container / "repo")
    except ValueError:
        return full.as_posix()
    return Path(rel).as_posix()


def run_layout(tool: str, name: str, spec: dict) -> dict:
    with tempfile.TemporaryDirectory(prefix="kit-osv-layout-") as folder:
        container = Path(folder).resolve()
        reason = build_tree(container, spec)
        if reason:
            return {"not_run": reason}
        repo = container / "repo"
        try:
            done = subprocess.run([tool, "scan", "-r", "--format", "json", str(repo)], cwd=repo, capture_output=True, timeout=180)
        except subprocess.TimeoutExpired:
            return {"not_run": "the scanner did not finish in 180 seconds"}
        finally:
            for link in spec.get("links", []):  # remove a junction or link first: a cleanup that follows it would delete the target's files
                path = container / link["path"]
                if path.is_dir() or path.is_symlink():
                    try:
                        os.rmdir(path)
                    except OSError:
                        os.unlink(path)
        err = done.stderr.decode("utf-8", "replace")
        loaded = sorted(relative(m, container) for m in re.findall(r"^Loaded filter from: (.+?)\s*$", err, re.M))
        scanned = sorted(relative(m, container) for m in re.findall(r"^Scanned (.+?) file and found", err, re.M))
        return {"loaded": loaded, "scanned": scanned, "exit": done.returncode}


def build() -> dict:
    tool = scanner_tool()
    version = subprocess.run([tool, "--version"], capture_output=True, text=True).stdout.splitlines()[0].strip()
    cases = {}
    for name, spec in sorted(layouts().items()):
        cases[name] = {"spec": spec, **run_layout(tool, name, spec)}
    plain = cases["plain"]
    if plain.get("exit") != 1 or plain.get("scanned") != ["requirements.txt"]:
        raise ToolMissing(f"the plain layout did not report urllib3==1.23 vulnerabilities: {plain} (is the OSV database reachable?)")
    return {"tool": version, "platform": sys.platform, "cases": cases}


def run_main(argv: list[str]) -> int:
    if set(argv) - {"--check"}:
        print(__doc__)
        return 2
    try:
        built = build()
    except ToolMissing as error:
        print(f"gen_layout_fixture: cannot run: {error}", file=sys.stderr)
        return 2
    text = json.dumps(built, indent=1, sort_keys=True, ensure_ascii=True) + "\n"
    if "--check" in argv:
        same = FIXTURE.is_file() and FIXTURE.read_text(encoding="utf-8") == text
        print("fixture is current" if same else f"fixture differs from the scanner's readings: rerun without --check to refresh {FIXTURE}")
        return 0 if same else 1
    FIXTURE.write_text(text, encoding="utf-8", newline="\n")
    ran = [c for c in built["cases"].values() if "not_run" not in c]
    print(f"wrote {FIXTURE.relative_to(ROOT)}: {len(built['cases'])} layouts, {len(ran)} run, tool {built['tool']}, {built['platform']}")
    return 0


def main(argv: list[str]) -> int:
    try:
        if sys.stderr is None:  # print(file=None) would write the messages to stdout
            sys.stderr = open(os.devnull, "w", encoding="utf-8")
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):  # not None, and not a test's StringIO
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        return run_main(argv)
    except Exception as error:  # 1 means the fixture differs; anything unexpected is "could not run"
        print(f"gen_layout_fixture: internal error: {type(error).__name__}: {' '.join(str(error).split())}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
