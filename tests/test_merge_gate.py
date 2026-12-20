"""Behaviour of kit:vuln-scan's merge script (merge_gate.py), driven through its command line as a real process.

Seam 2 of docs/specs/vuln-response.md. `gh` and `osv-scanner` are stubs on PATH (per-platform launchers, as in
tests/test_vuln_scan.py); the repository is a real throwaway git clone of a throwaway bare origin. The `gh` stub answers
from a JSON file (the facts a real `gh` would read from GitHub: default branch, allowed merge methods, the pull request's
head and base commits (the changed files come from `git diff`, not from gh), the check states over successive polls) and records every call, so a test sees the arguments of the
merge call. The `osv-scanner` stub prints the `requirements-stub.txt` found in the scanned tree, so the head tree and the base
tree (a detached worktree of the base commit) scan differently. Facts `gh` and the scanner report are checked against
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

STUB_FILE = "requirements-stub.txt"  # the scanner stub's canned output; a name on the gate's allowlist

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
path = os.path.join(root, "requirements-stub.txt")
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


def osv_json(packages: list[tuple]) -> str:
    """(path, name, version, [advisory ids]) -> osv-scanner JSON, one result per path."""
    results: dict[str, list] = {}
    for path, name, version, ids in packages:
        results.setdefault(path, []).append({
            "package": {"name": name, "version": version, "ecosystem": "npm"},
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
            "pr": {"headRefOid": head_sha, "baseRefOid": base_sha},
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
        self.make(base=(("package-lock.json", "left", base_version, ()),),
                  head=(("package-lock.json", "left", head_version, ()),), **kw)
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

    def test_a_line_that_only_contains_the_opt_out_text_does_not_opt_out(self) -> None:
        for line in (OPT_OUT + " (soon)\n", "Not: " + OPT_OUT + "\n", "-- " + OPT_OUT + "\n", OPT_OUT.lower() + "\n"):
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
        self.make(base_claude="Check everything: `test -f requirements-stub.txt`\n")
        self.assertEqual(self.run_gate().returncode, 0)

    def test_the_check_command_runs_in_the_repository_root_wherever_the_gate_starts(self) -> None:
        self.make(base_claude="Check everything: `test -f requirements-stub.txt`\n")
        (self.repo / "sub" / "deeper").mkdir(parents=True)
        r = self.run_gate(cwd=self.repo / "sub" / "deeper")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_check_command_runs_through_a_posix_shell_when_only_git_and_python_are_on_path(self) -> None:
        # A PowerShell session has Git's `cmd` folder on PATH, not its `usr/bin`; a POSIX command must still run (not
        # through `cmd /c`, and not through the WSL bash of System32).
        self.make(base_claude="Check everything: `test -f requirements-stub.txt && test -d .`\n")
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

    def test_the_repository_locating_variables_the_gate_drops_are_the_ones_git_env_drops(self) -> None:
        import git_env
        import vuln_scan  # noqa: PLC0415
        self.assertEqual(tuple(vuln_scan.REPOSITORY_LOCATING), tuple(git_env.REPOSITORY_LOCATING))
        gate_source = GATE.read_text(encoding="utf-8")
        self.assertIn("from vuln_scan import REPOSITORY_LOCATING", gate_source)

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

    def test_deleting_a_file_that_is_not_a_manifest_is_refused(self) -> None:
        self.make(head_files={"src/app.py": None})
        self.assertRefused(self.run_gate(), "src/app.py")

    def test_manifests_and_lockfiles_in_any_directory_are_allowed(self) -> None:
        self.make(files=("package.json", "web/yarn.lock", "api/requirements-dev.txt", "svc/go.sum", "Cargo.lock",
                         "a/b/pyproject.toml", "uv.lock", "Gemfile.lock", "composer.lock"))
        self.assertEqual(self.run_gate().returncode, 0)

    def test_a_pull_request_with_no_files_is_refused(self) -> None:
        same = (("package-lock.json", "lodash", "4.17.15", ()),)
        self.make(head=same)
        self.assertRefused(self.run_gate(), "no changed files")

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
                r = self.step(before, after, files=("package.json",))
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_major_pre_1_0_minor_pre_0_1_and_non_semver_steps_refuse(self) -> None:
        for before, after in (("1.2.3", "2.0.0"), ("0.3.1", "0.4.0"), ("0.0.3", "0.0.4"), ("0.0.3", "0.1.0"),
                              ("0.9.0", "1.0.0"), ("2024.1.5", "2024.2.1x"), ("1.2.3", "1.2.3.4"),
                              ("1.2.3", "1.2.4rc1"), ("1.2.3", "1.2.4-beta"), ("1.2.3", "1.2.2"), ("1.2.3", "")):
            with self.subTest(step=f"{before} to {after}"):
                self.fresh()
                self.assertRefused(self.step(before, after), "left")

    def test_the_version_step_is_computed_from_the_base_tree_not_from_the_file_names(self) -> None:
        # the head and base trees differ only in requirements-stub.txt; swapping them flips the verdict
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

    def test_a_removed_package_is_accepted(self) -> None:
        self.make(base=(("package-lock.json", "lodash", "4.17.15", ()), ("package-lock.json", "gone", "9.9.9", ())),
                  head=(("package-lock.json", "lodash", "4.17.16", ()),))
        self.assertEqual(self.run_gate().returncode, 0)

    def test_a_lockfile_that_moves_to_another_folder_is_refused(self) -> None:
        self.make(base=(("package-lock.json", "lodash", "4.17.15", ()),),
                  head=(("web/package-lock.json", "lodash", "5.0.0", ()),),
                  files=("package-lock.json", "web/package-lock.json"))
        self.assertRefused(self.run_gate(), "lockfile")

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
        self.make(head_files={"requirements-stub.txt": "{broken"})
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


if __name__ == "__main__":
    unittest.main()
