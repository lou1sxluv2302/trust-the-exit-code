"""kit:vuln-scan's session-start notices: project copy of the script differs, weekly scan workflow missing."""
from __future__ import annotations

# Contract (docs/specs/vuln-response.md, "Also at session start"; ticket 05): after a scan (or a replay) without --force
# the script prints, on stderr and once per key (the `notified` record; --renotify prints them again):
#   - when `tools/vuln_scan.py` exists and its hash differs from the running script's: that the copy differs, with the
#     fix (copy the plugin's script over it, or rerun kit:guardrails-bootstrap); key = both hashes;
#   - when no file in `.github/workflows/` mentions vuln_scan: "no weekly CI scan" with kit:guardrails-bootstrap as the
#     fix, or "no weekly CI scan in local mode" when the project copy exists but git does not track it.
# --force prints no notice (it is the CI and upgrader path).

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_vuln_scan_replay as replay  # noqa: E402
from test_vuln_scan import SCRIPT  # noqa: E402

DIFFERS, NO_WORKFLOW, LOCAL = "differs from the plugin's", "no weekly CI scan", "no weekly CI scan in local mode"


class NoticeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.h = replay.ReplayTest("test_a_clean_result_is_replayed_too")
        self.h.setUp()
        self.addCleanup(self.h.tearDown)
        self.repo = self.h.repo

    def scan(self, *args: str):
        r = self.h.scan(replay.CLEAN, 0, *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def install_copy(self, same: bool, tracked: bool) -> None:
        (self.repo / "tools").mkdir(exist_ok=True)
        text = SCRIPT.read_text(encoding="utf-8") + ("" if same else "\n# edited\n")
        (self.repo / "tools/vuln_scan.py").write_text(text, encoding="utf-8", newline="\n")
        if tracked:
            self.h.commit("tools")

    def workflow(self) -> None:
        (self.repo / ".github/workflows").mkdir(parents=True)
        (self.repo / ".github/workflows/vuln.yml").write_text("run: python tools/vuln_scan.py --force\n", encoding="utf-8")
        self.h.commit("workflow")

    def test_copy_that_differs_is_reported_once_with_the_fix(self) -> None:
        self.workflow()
        self.install_copy(same=False, tracked=True)
        first = self.scan()
        self.assertIn(DIFFERS, first.stderr)
        self.assertIn("kit:guardrails-bootstrap", first.stderr)
        self.assertNotIn(DIFFERS, self.scan().stderr)
        self.assertIn(DIFFERS, self.scan("--renotify").stderr)

    def test_identical_copy_and_a_workflow_print_nothing(self) -> None:
        self.workflow()
        self.install_copy(same=True, tracked=True)
        self.assertEqual(self.scan().stderr, "")

    def test_a_new_edit_of_the_copy_is_a_new_notice(self) -> None:
        self.workflow()
        self.install_copy(same=False, tracked=True)
        self.assertIn(DIFFERS, self.scan().stderr)
        (self.repo / "tools/vuln_scan.py").write_text("# other\n", encoding="utf-8")
        self.assertIn(DIFFERS, self.scan().stderr)

    def test_missing_workflow_is_reported_once(self) -> None:
        self.install_copy(same=True, tracked=True)
        first = self.scan()
        self.assertIn(NO_WORKFLOW, first.stderr)
        self.assertNotIn("local mode", first.stderr)
        self.assertIn("kit:guardrails-bootstrap", first.stderr)
        self.assertNotIn(NO_WORKFLOW, self.scan().stderr)

    def test_untracked_copy_means_local_mode(self) -> None:
        self.install_copy(same=True, tracked=False)
        self.assertIn(LOCAL, self.scan().stderr)

    def test_project_without_any_copy_is_told_the_safety_net_is_missing(self) -> None:
        self.assertIn(NO_WORKFLOW, self.scan().stderr)

    def test_a_workflow_that_runs_the_script_silences_the_notice(self) -> None:
        self.workflow()
        self.assertNotIn(NO_WORKFLOW, self.scan().stderr)

    def test_force_prints_no_notice(self) -> None:
        self.assertEqual(self.scan("--force").stderr, "")


if __name__ == "__main__":
    unittest.main()
