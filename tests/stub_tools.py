"""Shared helpers of the kit:vuln-scan tests: stub launchers, a PATH without the real tools, and plain harnesses.

A stub tool is a Python file plus a per-platform launcher (`<name>.bat` on Windows, an executable `<name>` elsewhere)
in a folder put first on PATH. The harnesses are plain classes, not TestCases, so a test module that needs one builds
it and closes it in a cleanup instead of instantiating another module's TestCase by test name.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import git_env  # noqa: E402

SKILL = HERE.parent / "plugins/kit/skills/vuln-scan"
SCRIPT = SKILL / "vuln_scan.py"
GATE = SKILL / "merge_gate.py"

# osv-scanner stub of the scan tests: records its argv, copies the --config it was given, prints a canned JSON.
OSV_STUB = '''\
import json, os, sys
with open(os.environ["STUB_ARGV"], "w", encoding="utf-8") as f:
    json.dump(sys.argv[1:], f)
if "--config" in sys.argv:
    with open(sys.argv[sys.argv.index("--config") + 1], encoding="utf-8") as src, \\
            open(os.environ["STUB_CONFIG"], "w", encoding="utf-8") as dst:
        dst.write(src.read())
root = sys.argv[-1]
text = open(os.environ["STUB_STDOUT"], encoding="utf-8").read().replace("{ROOT}", root.replace("\\\\", "/"))
sys.stdout.write(text)
sys.exit(int(os.environ["STUB_EXIT"]))
'''


def write_launcher(folder: Path, name: str, script: str) -> None:
    """`folder/<name>` (`.bat` on Windows) that runs `folder/<script>` with this Python and the arguments."""
    if os.name == "nt":
        (folder / f"{name}.bat").write_text(f'@"{sys.executable}" "%~dp0{script}" %*\r\n', encoding="utf-8")
    else:
        launcher = folder / name
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/{script}" "$@"\n', encoding="utf-8")
        launcher.chmod(0o755)


_SHIMS: dict[tuple[str, ...], Path] = {}


def _shim(dropped: list[str], hidden: set[str]) -> Path:
    """A folder of symlinks to every program in `dropped` except `hidden`, made once per process. On Linux the real gh
    sits in /usr/bin beside git, sh and bash (GitHub's Ubuntu runners), so taking the folder off PATH would hide them too."""
    key = tuple(dropped) + ("|",) + tuple(sorted(hidden))
    if key not in _SHIMS:
        folder = Path(tempfile.mkdtemp(prefix="kit-path-shim-"))
        for entry in dropped:
            try:
                children = sorted(Path(entry).iterdir())
            except OSError:
                continue
            for child in children:
                link = folder / child.name
                if child.name in hidden or link.exists() or link.is_symlink():
                    continue
                try:
                    link.symlink_to(os.path.realpath(child))
                except OSError:
                    pass
        _SHIMS[key] = folder
    return _SHIMS[key]


def path_without(*tools: str, first: Path | None = None) -> str:
    """PATH with every folder that holds one of `tools` (as `<tool>`, `.exe` or `.bat`) taken out, `first` put in front.
    Outside Windows the other programs of a dropped folder stay reachable through a folder of symlinks (see `_shim`)."""
    names = [n + ext for n in tools for ext in ("", ".exe", ".bat")]
    entries = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    keep = [p for p in entries if not any((Path(p) / n).exists() for n in names)]
    dropped = [p for p in entries if p not in keep]
    if dropped and os.name != "nt":
        keep.append(str(_shim(dropped, set(names))))
    return os.pathsep.join(([str(first)] if first else []) + keep)


class ScanHarness:
    """A temporary repository and an `osv-scanner` stub on PATH; `run_scan` runs vuln_scan.py in it as a real process."""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.base = base
        self.repo = base / "repo"
        self.repo.mkdir()
        self.stubs = base / "stubs"
        self.stubs.mkdir()
        (self.stubs / "stub_osv.py").write_text(OSV_STUB, encoding="utf-8")
        write_launcher(self.stubs, "osv-scanner", "stub_osv.py")
        self.argv_file = base / "argv.json"
        self.config_file = base / "config_received.toml"

    def close(self) -> None:
        self._tmp.cleanup()

    def path(self, stub: bool = True) -> str:
        """PATH for the script: the stub first, or with every real osv-scanner taken out."""
        return path_without("osv-scanner", first=self.stubs if stub else None)

    def run_scan(self, payload: str | dict | None = None, exit_code: int = 0, *args: str, stub: bool = True,
                 env: dict[str, str | None] | None = None) -> subprocess.CompletedProcess:
        """Run the script with the stub printing `payload` and exiting `exit_code`; `env` adds to or replaces the
        environment of the child only, and a value of None removes the variable."""
        stdout_file = self.stubs / "stdout.txt"
        text = payload if isinstance(payload, str) else json.dumps(payload if payload is not None else {"results": []})
        stdout_file.write_text(text, encoding="utf-8")
        full = dict(os.environ, PATH=self.path(stub), STUB_STDOUT=str(stdout_file), STUB_EXIT=str(exit_code),
                    STUB_ARGV=str(self.argv_file), STUB_CONFIG=str(self.config_file), PYTHONUTF8="1")
        full.setdefault("VULN_SCAN_KEV_SOURCE", str(self.stubs / "no-kev.json"))  # no network: an absent file
        full.setdefault("VULN_SCAN_KEV_CACHE", str(self.stubs / "kev-cache.json"))
        for key, value in (env or {}).items():
            if value is None:
                full.pop(key, None)
            else:
                full[key] = value
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo, env=full, capture_output=True,
                              text=True, encoding="utf-8", timeout=60)


class RepoHarness:
    """A git repository with an `osv-scanner` stub on PATH, for the replay, lock and notice tests."""

    def __init__(self) -> None:
        self.holders: list[subprocess.Popen] = []
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.repo = base / "repo"
        self.repo.mkdir()
        self.stubs = base / "stubs"
        self.stubs.mkdir()
        (self.stubs / "stub_osv.py").write_text(OSV_STUB, encoding="utf-8")
        write_launcher(self.stubs, "osv-scanner", "stub_osv.py")
        self.argv_file = base / "argv.json"
        (self.repo / "requirements.txt").write_text("urllib3==1.23\n", encoding="utf-8")
        self.git("init", "-q")
        self.commit("first")
        self.state_dir = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip())

    def close(self) -> None:
        for proc in self.holders:  # a held lock file cannot be deleted on Windows
            if not proc.stdin.closed:
                proc.stdin.close()
            proc.wait(timeout=10)
        self._tmp.cleanup()

    def git(self, *args: str) -> subprocess.CompletedProcess:
        done = git_env.run_git("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                               *args, cwd=self.repo, capture_output=True, text=True, encoding="utf-8")
        assert done.returncode == 0, done.stderr
        return done

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def scan(self, payload: dict | str, exit_code: int, *args: str, **env: str) -> subprocess.CompletedProcess:
        stdout_file = self.stubs / "stdout.txt"
        stdout_file.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
        self.argv_file.unlink(missing_ok=True)
        full = dict(os.environ, PATH=path_without("osv-scanner", first=self.stubs), STUB_STDOUT=str(stdout_file),
                    STUB_EXIT=str(exit_code), STUB_ARGV=str(self.argv_file), STUB_CONFIG=str(self.stubs / "config.toml"),
                    PYTHONUTF8="1", **env)
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo, env=git_env.scrubbed_env(full),
                              capture_output=True, text=True, encoding="utf-8", timeout=60)

    def scanner_ran(self) -> bool:
        return self.argv_file.exists()

    def stored(self) -> dict:
        return json.loads((self.state_dir / "vuln-scan.json").read_text(encoding="utf-8"))
