"""Behaviour of kit:vuln-scan's merge script (merge_gate.py), driven through its command line as a real process.

Seam 2 of docs/specs/vuln-response.md. `gh` and `osv-scanner` are stubs on PATH (per-platform launchers, as in
tests/test_vuln_scan.py); the repository is a real throwaway git clone of a throwaway bare origin. The `gh` stub answers
from a JSON file (the facts a real `gh` would read from GitHub: default branch, allowed merge methods, the pull request's
head and base commits (the changed files come from `git diff`, not from gh), the check states over successive polls) and records every call, so a test sees the arguments of the
merge call. The `osv-scanner` stub prints the `stub/package-lock.json` found in the scanned tree, so the head tree and the base
tree (a detached worktree of the base commit) scan differently; a fixture package takes the ecosystem of its lockfile's
name (PyPI for `requirements*.txt`, npm otherwise). Everything goes through the command line, except `LineReaderTest`,
which calls `merge_gate.check_command` to show that the opt-out line and the `Check everything:` line accept the same
line shapes. Facts `gh` and the scanner report are checked against
the real tools: `gh pr checks --json bucket` buckets are pass, fail, pending, skipping, cancel and the command exits 8 while
checks are pending (gh 2.102.0, `gh pr checks --help`); `gh pr merge` has `--match-head-commit`, `--delete-branch`,
`--squash`, `--merge`, `--rebase`, `--admin` (`gh pr merge --help`); the all-packages scan lists non-vulnerable packages
(osv-scanner 2.8.0 probe, 2026-12-20).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from stub_tools import GATE, SCRIPT as SCAN, SKILL, path_without, write_launcher  # noqa: E402
from git_env import run_git  # noqa: E402  (stub_tools puts scripts/ on sys.path)

sys.path.insert(0, str(SKILL))  # vuln_scan, the sibling script merge_gate imports from
import merge_gate  # noqa: E402  (the line readers are also checked as functions, see LineReaderTest)

STUB_FILE = "stub/package-lock.json"  # the scanner stub's canned output; a lockfile with no entries, so the gate's content rules pass it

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
    print(json.dumps(cfg["pr"]))
elif head == ["pr", "checks"]:
    seen = sum(1 for c in calls if c[:2] == ["pr", "checks"])
    polls = cfg["checks"]
    states = polls[min(seen, len(polls) - 1)]
    print(json.dumps(states))
    buckets = [s["bucket"] for s in states]
    sys.exit(8 if "pending" in buckets else 1 if "fail" in buckets else 0)
elif head == ["pr", "merge"]:
    sys.exit(cfg.get("merge_exit", 0))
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
text = open(path, encoding="utf-8").read().replace("{ROOT}", root.replace("\\\\", "/"))
sys.stdout.write(text)
sys.exit(1 if any(p.get("vulnerabilities") for r in json.loads(text)["results"] for p in r["packages"]) else 0)
'''

CLAUDE = "# Project\n\nCheck everything: `exit 0`\n"
OPT_OUT = "Dependency PRs: no auto-merge"
PASS = [{"name": "ci", "state": "SUCCESS", "bucket": "pass"}]
CHECKED = {"squashMergeAllowed": True, "mergeCommitAllowed": True, "rebaseMergeAllowed": True}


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
        first = {STUB_FILE: osv_json(list(base))}
        if base_claude is not None:
            first["CLAUDE.md"] = base_claude
        first.update(base_files or {})
        for path in (head_files or {}):
            if head_files[path] is None:
                first.setdefault(path, "to be deleted\n")
        base_sha = self.commit(first, "base")
        git(self.repo, "push", "-q", "origin", "main")
        git(self.repo, "switch", "-q", "-c", "deps/x")
        change = {STUB_FILE: osv_json(list(head)), **{p: "x\n" for p in files}, **(head_files or {})}
        if head_claude is not None:
            change["CLAUDE.md"] = head_claude
        head_sha = self.commit(change, "head")
        self.cfg = {
            "repo": {"defaultBranchRef": {"name": "main"}, **CHECKED},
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

    def merge_calls(self) -> list[list[str]]:
        return [c for c in self.gh_calls() if c[:2] == ["pr", "merge"]]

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
        kw.setdefault("head_files", {STUB_FILE: osv_json(list(head)) + "\n"})  # a diff even when the version is the same
        self.make(base=(("package-lock.json", "left", base_version, ()),), head=head, **kw)
        return self.run_gate()

    # --- the merge ---------------------------------------------------------------------------------------------

    def test_all_conditions_met_merges_with_the_first_method_the_head_commit_and_delete_branch(self) -> None:
        self.make()
        r = self.run_gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        (call,) = self.merge_calls()
        self.assertEqual(call[:3], ["pr", "merge", "7"])
        self.assertIn("--squash", call)
        self.assertEqual(call[call.index("--match-head-commit") + 1], self.head_sha)
        self.assertIn("--delete-branch", call)
        self.assertNotIn("--admin", call)

    def test_merge_method_is_the_first_allowed_squash_then_merge_then_rebase(self) -> None:
        for allowed, flag in (({"squashMergeAllowed": False}, "--merge"),
                              ({"squashMergeAllowed": False, "mergeCommitAllowed": False}, "--rebase")):
            with self.subTest(flag=flag):
                self.gh_log.unlink(missing_ok=True)
                self.fresh()
                self.make()
                self.cfg["repo"].update(allowed)
                r = self.run_gate()
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                (call,) = self.merge_calls()
                self.assertIn(flag, call)
                self.assertEqual(len([f for f in call if f in ("--squash", "--merge", "--rebase")]), 1)

    def test_no_merge_method_allowed_is_refused(self) -> None:
        self.make()
        self.cfg["repo"].update(squashMergeAllowed=False, mergeCommitAllowed=False, rebaseMergeAllowed=False)
        self.assertRefused(self.run_gate(), "merge method")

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

    def test_a_merge_call_that_fails_is_a_refusal_and_not_a_merge(self) -> None:
        self.make(merge_exit=1)
        r = self.run_gate()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("the merge call failed", r.stdout)
        self.assertNotIn("merged pull request", r.stdout)
        self.assertEqual(len(self.merge_calls()), 1)

    def test_a_git_dir_pointing_at_another_repository_does_not_change_what_the_gate_reads(self) -> None:
        self.make()
        other = self.base / "other"
        other.mkdir()
        git(other, "init", "-q", "-b", "main")
        git(other, "commit", "-q", "--allow-empty", "-m", "elsewhere")
        r = self.run_gate(GIT_DIR=str(other / ".git"), GIT_WORK_TREE=str(other))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(self.merge_calls()), 1)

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
                "Cargo.lock": "version = 3\n", "uv.lock": "version = 1\n", "package.json": '{"dependencies": {"a": "1"}}',
                "a/b/pyproject.toml": '[project]\ndependencies = ["a==1.0.0"]\n', "go.mod": "module m\n",
                "Pipfile": '[packages]\na = "==1.0.0"\n', "composer.lock": "{}\n"}
        head = {**base, "api/requirements-dev.txt": "a==1.0.1\n", "package.json": '{"dependencies": {"a": "1.1"}}',
                "a/b/pyproject.toml": '[project]\ndependencies = ["a==1.0.1"]\n'}
        self.make(base_files=base, head_files={k: v for k, v in head.items() if base[k] != v})
        r = self.run_gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_pull_request_with_no_files_is_refused(self) -> None:
        same = (("package-lock.json", "lodash", "4.17.15", ()),)
        self.make(head=same)
        self.assertRefused(self.run_gate(), "no changed files")

    # --- a changed manifest keeps everything outside its dependency declarations ------------------------------------

    def manifest(self, path: str, before: str, after: str) -> subprocess.CompletedProcess:
        self.fresh()
        self.make(base_files={path: before}, head_files={path: after})
        return self.run_gate()

    PACKAGE = '{"name": "app", "scripts": {"test": "jest"}, "dependencies": {"left": "1.0.0"}}'
    PYPROJECT = '[project]\nname = "app"\ndependencies = ["left==1.0.0"]\n[tool.pytest]\naddopts = "-q"\n'

    def test_a_dependency_version_change_in_each_manifest_merges(self) -> None:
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

    def test_a_renamed_manifest_is_never_merged_whatever_its_content(self) -> None:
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
                                         lock("evil.example", "sha512-a")), "left 1.0.0: source changed")
        self.assertRefused(self.manifest("package-lock.json", lock("registry.npmjs.org", "sha512-a"),
                                         lock("registry.npmjs.org", "sha512-b")),
                           "left 1.0.0: integrity changed without a version change")

    def test_a_lockfile_kind_without_a_content_rule_never_merges_automatically(self) -> None:
        for path in ("yarn.lock", "pnpm-lock.yaml", "Gemfile.lock", "Gemfile", "app/Cargo.toml", "Cargo.lock", "poetry.lock",
                     "Pipfile.lock", "go.mod", "composer.lock"):
            with self.subTest(path=path):
                self.assertRefused(self.manifest(path, "a\n", "b\n"), f"{path}: no content rule for this kind of file")

    def test_a_version_bump_in_build_system_requires_merges(self) -> None:
        before = '[build-system]\nrequires = ["setuptools>=61"]\nbuild-backend = "setuptools.build_meta"\n'
        r = self.manifest("pyproject.toml", before, before.replace("61", "62"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRefused(self.manifest("pyproject.toml", before, before.replace("setuptools.build_meta", "evil")),
                           "pyproject.toml: changes more than version numbers: build-system.build-backend")

    def test_a_plain_version_bump_in_every_kind_that_can_merge_merges(self) -> None:
        npm = lambda v: json.dumps({"packages": {"node_modules/left": {  # noqa: E731
            "version": v, "resolved": f"https://registry.npmjs.org/left/-/left-{v}.tgz", "integrity": "sha512-" + v}}})
        base = {"package.json": '{"dependencies": {"left": "^1.0.0"}}', "package-lock.json": npm("1.0.0"),
                "requirements.txt": "left==1.0.0 --hash=sha256:aa\n", "pyproject.toml": '[project]\ndependencies = ["left>=1.0.0"]\n'}
        head = {"package.json": '{"dependencies": {"left": "^1.0.1"}}', "package-lock.json": npm("1.0.1"),
                "requirements.txt": "left==1.0.1 --hash=sha256:bb\n", "pyproject.toml": '[project]\ndependencies = ["left>=1.0.1"]\n'}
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
        self.assertEqual(len(self.merge_calls()), 1)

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

    def test_the_pull_request_of_a_dependency_bot_from_the_same_repository_merges(self) -> None:
        for login in ("app/dependabot", "app/renovate", "dependabot[bot]", "renovate[bot]"):
            with self.subTest(login=login):
                self.fresh()
                r = self.gate_with(author={"is_bot": True, "login": login})
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_human_on_a_deps_branch_merges(self) -> None:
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

    def test_a_new_package_beside_a_replaced_version_still_merges(self) -> None:
        self.make(head=(("package-lock.json", "lodash", "4.17.16", ()), ("package-lock.json", "newdep", "1.0.0", ())))
        r = self.run_gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_lockfile_that_the_pull_request_deletes_is_refused_by_the_version_step(self) -> None:
        # V7: the content rules compare a deleted lockfile with an empty one and find nothing; the version step must
        lock = json.dumps({"lockfileVersion": 3, "packages": {}})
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
        self.assertEqual(len(self.merge_calls()), 1)

    def test_a_scan_with_only_broken_accepted_findings_still_has_its_versions_compared(self) -> None:
        broken = '[[IgnoredVulns]]\nid = "CVE-2020-0001"\n'
        self.make(base=(("package-lock.json", "lodash", "4.17.15", ()),), head=(("package-lock.json", "lodash", "5.0.0", ()),),
                  base_files={"osv-scanner.toml": broken}, head_files={"osv-scanner.toml": broken})
        self.assertRefused(self.run_gate(), "lodash")

    def test_a_scan_that_cannot_run_is_could_not_run(self) -> None:
        self.make(head_files={STUB_FILE: '{"results": "broken"}'})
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
                self.assertEqual(len(self.merge_calls()), 1)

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

    # --- housekeeping ------------------------------------------------------------------------------------------------

    def worktrees(self) -> list[str]:
        return [line for line in git(self.repo, "worktree", "list", "--porcelain").splitlines() if line.startswith("worktree ")]

    def test_the_base_worktree_is_removed_after_a_merge_and_after_a_refusal(self) -> None:
        self.make()
        self.assertEqual(self.run_gate().returncode, 0)
        self.assertEqual(len(self.worktrees()), 1, self.worktrees())
        self.fresh()
        self.make(base=(("package-lock.json", "left", "1.0.0", ()),), head=(("package-lock.json", "left", "2.0.0", ()),))
        self.assertRefused(self.run_gate(), "major")
        self.assertEqual(len(self.worktrees()), 1, self.worktrees())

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


class NeverMergedTest(ContentCase):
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

    def never_merges(self, name: str) -> None:
        base, bump = self.KINDS[name]
        for before, after in ((base, bump), (base, base), (base, None), (None, bump)):
            with self.subTest(before=before, after=after):
                self.refuses(name, before, after, "no content rule for this kind of file")

    def test_a_poetry_dependency_table_of_a_pyproject_is_not_a_declaration(self) -> None:
        """A Poetry project keeps its pins in poetry.lock, which never merges, so a pyproject.toml of one that changes alone
        is compared as it is: a bump in `[tool.poetry]` refuses (Q9a)."""
        base = '[tool.poetry.dependencies]\nleft = "^1.0.0"\n'
        self.refuses("pyproject.toml", base, base.replace("1.0.0", "1.0.1"), "tool.poetry.dependencies.left")
        group = '[tool.poetry.group.dev.dependencies]\nx = "1.0"\n'
        self.refuses("pyproject.toml", group, group.replace("1.0", "1.1"), "tool.poetry.group.dev.dependencies.x")

    def test_no_parser_of_a_kind_that_never_merges_is_left_in_the_gate(self) -> None:
        for leftover in ("cargo_entries", "poetry_entries", "pipenv_entries", "composer_entries", "go_mod_problems", "go_sum_problems",
                         "table_masker", "cargo_map", "poetry_map", "pipfile_map", "composer_map", "GO_REQUIRE"):
            self.assertFalse(hasattr(merge_gate, leftover), leftover)
        self.assertEqual(set(merge_gate.DECLARATIONS), {"package.json", "pyproject.toml"})
        self.assertEqual(set(merge_gate.LOCKFILES), {"package-lock.json", "uv.lock"})


for _name in NeverMergedTest.KINDS:
    setattr(NeverMergedTest, "test_" + _name.replace(".", "_").replace("-", "_").lower() + "_never_merges",
            lambda self, _name=_name: self.never_merges(_name))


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
