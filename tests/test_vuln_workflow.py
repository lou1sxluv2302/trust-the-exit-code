"""The weekly vuln-scan workflow template of kit:guardrails-bootstrap: its issue-sync step run with a stub `gh`."""
from __future__ import annotations

# Contract (docs/specs/vuln-response.md, "Bootstrap" and Seam 1's CI cases; ticket 09): the template runs weekly and by
# hand with read contents and write issues only, downloads one pinned osv-scanner release and checks its SHA-256
# before running it, runs `tools/vuln_scan.py --force --issue-body <previous body>`, and on exit 1 or 3 creates the one
# issue (or edits it, given the previous body), on exit 0 closes it if open (and does nothing if not), on exit 2 fails
# the job without touching the issue. The template says that GitHub disables scheduled workflows after 60 days and
# that `issues: write` is to be confirmed. The guardrails template protects osv-scanner.toml. The YAML is not parsed
# (no PyYAML here): the sync step's shell text is cut out of the file and run with bash, `gh` and `python` stubs. What
# only GitHub can show (that `issues: write` suffices, that the cron fires) is the owner's smoke test.

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "plugins/kit/skills/guardrails-bootstrap/templates"
WORKFLOW = TEMPLATES / "ci/vuln-scan.yml"
GUARD = TEMPLATES / "hooks/guard.py"
PINNED_SUM = "8ef2f8645e489d8801cfa658c6e7baca2a51e8972170a09e80bedd4ccb768494"

GH_STUB = '''\
import json, os, sys
state = os.path.join(os.environ["STUB_DIR"], "issues.json")
data = json.load(open(state, encoding="utf-8"))
args = sys.argv[1:]
with open(os.path.join(os.environ["STUB_DIR"], "calls.log"), "a", encoding="utf-8") as log:
    log.write(" ".join(args[:2]) + "\\n")
def body_file():
    return open(args[args.index("--body-file") + 1], encoding="utf-8").read()
if args[:2] == ["issue", "list"]:
    if data["open"]:
        print(data["open"])
elif args[:2] == ["issue", "view"]:
    sys.stdout.write(data["body"])
elif args[:2] == ["issue", "create"]:
    data.update(open=1, body=body_file(), title=args[args.index("--title") + 1])
elif args[:2] == ["issue", "edit"]:
    data["body"] = body_file()
elif args[:2] == ["issue", "close"]:
    data["open"] = 0
json.dump(data, open(state, "w", encoding="utf-8"))
'''
SCAN_STUB = '''\
import os, sys
i = sys.argv.index("--issue-body")
open(os.path.join(os.environ["STUB_DIR"], "previous_seen.txt"), "w", encoding="utf-8").write(open(sys.argv[i + 1], encoding="utf-8").read())
assert "--force" in sys.argv
if os.environ["FAKE_CODE"] in ("1", "3"):
    sys.stdout.write("NEW BODY\\n")
sys.exit(int(os.environ["FAKE_CODE"]))
'''


def sync_step() -> str:
    lines = WORKFLOW.read_text(encoding="utf-8").splitlines()
    start = next(i for i, l in enumerate(lines) if "name: Scan and keep one issue in sync" in l)
    run = next(i for i in range(start, len(lines)) if lines[i].strip() == "run: |")
    out = []
    for line in lines[run + 1:]:
        if line.strip() and not line.startswith(" " * 10):
            break
        out.append(line[10:])
    return "\n".join(out) + "\n"


class WorkflowTextTest(unittest.TestCase):
    text = WORKFLOW.read_text(encoding="utf-8")

    def test_runs_weekly_and_by_hand_with_only_the_permissions_it_needs(self) -> None:
        self.assertIn("schedule:", self.text)
        self.assertIn("workflow_dispatch:", self.text)
        self.assertRegex(self.text, r"permissions:\n  contents: read\n  issues: write\n")
        self.assertEqual(len(re.findall(r"^\s+\w+: (?:read|write)$", self.text, re.M)), 2)

    def test_installs_the_pinned_release_and_verifies_its_checksum_before_running_it(self) -> None:
        self.assertIn("releases/download/v2.8.0/osv-scanner_linux_amd64", self.text)
        self.assertLess(self.text.index(f"{PINNED_SUM}  osv-scanner\" | sha256sum -c -"), self.text.index("chmod +x"))

    def test_uses_no_secret_but_the_default_token_and_no_claude(self) -> None:
        self.assertEqual(re.findall(r"\$\{\{ ?([^}]*?) ?\}\}", self.text), ["github.token"])
        self.assertNotIn("claude", self.text.lower().replace("no claude", ""))

    def test_says_scheduled_workflows_are_disabled_after_60_days_and_issues_write_is_unconfirmed(self) -> None:
        self.assertIn("60 days", self.text)
        self.assertIn("issues: write", self.text.split("name: vuln-scan")[0])

    def test_runs_the_scan_script_so_the_session_notice_sees_the_workflow(self) -> None:
        self.assertIn("vuln_scan", self.text)

    def test_the_guardrails_template_protects_osv_scanner_toml(self) -> None:
        project = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, project, True)
        (project / ".claude").mkdir()
        shutil.copy(TEMPLATES / "guardrails.json", project / ".claude/guardrails.json")
        event = {"cwd": str(project), "tool_name": "Edit", "tool_input": {"file_path": str(project / "osv-scanner.toml")}}
        r = subprocess.run([sys.executable, str(GUARD), "pre"], input=json.dumps(event), capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, r.stderr)


class IssueSyncTest(unittest.TestCase):
    def setUp(self) -> None:
        self.bash = shutil.which("bash")
        self.assertIsNotNone(self.bash, "bash is needed to run the workflow's shell step")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.dir = base / "stub"
        self.dir.mkdir()
        self.repo = base / "repo"
        (self.repo / "tools").mkdir(parents=True)
        py = Path(sys.executable).as_posix()
        (self.dir / "gh_stub.py").write_text(GH_STUB, encoding="utf-8")
        (self.repo / "tools/vuln_scan.py").write_text(SCAN_STUB, encoding="utf-8")
        for name, target in (("gh", f"{self.dir.as_posix()}/gh_stub.py"), ("python", "")):
            (self.dir / name).write_text(f'#!/bin/sh\nexec "{py}" {target or ""} "$@"\n', encoding="utf-8", newline="\n")
        self.state = self.dir / "issues.json"
        self.step = sync_step()

    def sync(self, code: int, open_issue: int = 0, body: str = "") -> subprocess.CompletedProcess:
        self.state.write_text(json.dumps({"open": open_issue, "body": body}), encoding="utf-8")
        for name in ("gh", "python"):
            (self.dir / name).chmod(0o755)
        env = {"PATH": f"{self.dir.as_posix()}:/usr/bin:/bin:{Path(self.bash).parent.as_posix()}", "STUB_DIR": str(self.dir),
               "FAKE_CODE": str(code), "TEMP": str(self._tmp.name), "TMPDIR": str(self._tmp.name)}
        return subprocess.run([self.bash, "-eo", "pipefail", "-c", self.step], cwd=self.repo, env=env,
                              capture_output=True, text=True, timeout=60)

    def issue(self) -> dict:
        return json.loads(self.state.read_text(encoding="utf-8"))

    def calls(self) -> list[str]:
        log = self.dir / "calls.log"
        return log.read_text(encoding="utf-8").split("\n")[:-1] if log.exists() else []

    def test_findings_create_the_issue_with_the_scripts_body(self) -> None:
        r = self.sync(1)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.issue()["body"], "NEW BODY\n")
        self.assertEqual(self.issue()["title"], "Vulnerable dependencies (weekly scan)")
        self.assertIn("issue create", self.calls())

    def test_findings_update_the_open_issue_and_the_script_gets_its_previous_body(self) -> None:
        r = self.sync(1, open_issue=7, body="OLD BODY\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.dir / "previous_seen.txt").read_text(encoding="utf-8"), "OLD BODY\n")
        self.assertEqual(self.issue()["body"], "NEW BODY\n")
        self.assertIn("issue edit", self.calls())
        self.assertNotIn("issue create", self.calls())

    def test_only_broken_entries_also_write_the_issue(self) -> None:
        self.assertEqual(self.sync(3).returncode, 0)
        self.assertEqual(self.issue()["body"], "NEW BODY\n")

    def test_a_clean_scan_closes_the_open_issue(self) -> None:
        self.assertEqual(self.sync(0, open_issue=7, body="OLD").returncode, 0)
        self.assertEqual(self.issue()["open"], 0)
        self.assertIn("issue close", self.calls())

    def test_a_clean_scan_with_no_issue_writes_nothing(self) -> None:
        self.assertEqual(self.sync(0).returncode, 0)
        self.assertEqual([c for c in self.calls() if c != "issue list"], [])

    def test_a_scan_that_could_not_run_fails_the_job_and_leaves_the_issue(self) -> None:
        r = self.sync(2, open_issue=7, body="OLD\n")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.issue(), {"open": 7, "body": "OLD\n"})
        self.assertEqual([c for c in self.calls() if c not in ("issue list", "issue view")], [])


if __name__ == "__main__":
    unittest.main()
