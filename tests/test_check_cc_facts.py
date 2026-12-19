"""scripts/check_cc_facts.py on fixture text: which "tested <date>" facts are older than the installed Claude Code."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_cc_facts.py"
sys.path.insert(0, str(SCRIPT.parent))
import check_cc_facts as ccf  # noqa: E402

FIXTURE = """# Title
- Old fact (tested 2026-12-10, Claude Code 2.1.278).
- Gate (`x`, tested 2026-12-15, Claude Code 2.1.347): detail; another thing tested 2026-12-16; Claude Code 2.1.999 is elsewhere
- No version (tested 2026-12-10). Later text mentions Claude Code 2.1.1.
- Current (tested 2026-12-19, Claude Code 2.1.353)
- Ten (tested 2026-12-19, Claude Code 2.1.10)
- Not a fact: measured 2026-12-10, Claude Code 2.1.1
"""


def run(text: str, *args: str) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, "CLAUDE.md")
        path.write_text(text, encoding="utf-8")
        return subprocess.run([sys.executable, str(SCRIPT), "--file", str(path), *args],
                              capture_output=True, text=True, encoding="utf-8")


class FindFactsTest(unittest.TestCase):
    def test_versions_come_from_the_same_clause_only(self):
        facts = ccf.find_facts(FIXTURE)
        self.assertEqual([(f["line"], f["date"], f["version"]) for f in facts], [
            (2, "2026-12-10", "2.1.278"),
            (3, "2026-12-15", "2.1.347"),
            (3, "2026-12-16", None),
            (4, "2026-12-10", None),
            (5, "2026-12-19", "2.1.353"),
            (6, "2026-12-19", "2.1.10"),
        ])

    def test_versions_compare_numerically(self):
        self.assertEqual(ccf.status({"version": "2.1.10"}, "2.1.9"), "ok")
        self.assertEqual(ccf.status({"version": "2.1.9"}, "2.1.10"), "OLDER")


class CommandTest(unittest.TestCase):
    def test_report_marks_and_summarises_and_exits_0(self):
        done = run(FIXTURE, "--installed", "2.1.353")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("OLDER   line 2", done.stdout)
        self.assertIn("UNKNOWN line 4: tested 2026-12-10, no version recorded", done.stdout)
        self.assertIn("ok      line 5", done.stdout)
        self.assertIn("cc_facts: 6 tested, 3 older, 2 unknown (installed 2.1.353)", done.stdout)

    def test_strict_exits_1_on_older_or_unknown(self):
        self.assertEqual(run(FIXTURE, "--installed", "2.1.353", "--strict").returncode, 1)

    def test_strict_exits_0_when_every_fact_is_current(self):
        text = "- a (tested 2026-12-19, Claude Code 2.1.353)\n- b (tested 2026-12-19, Claude Code 2.1.400)\n"
        done = run(text, "--installed", "2.1.353", "--strict")
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("cc_facts: 2 tested, 0 older, 0 unknown", done.stdout)

    def test_bad_installed_value_is_rejected(self):
        self.assertEqual(run(FIXTURE, "--installed", "banana").returncode, 2)

    def test_installed_must_be_exactly_x_y_z(self):
        for bad in ("2.1.353\n", " 2.1.353", "2.1.353 ", "2.1", "2.1.3.4", "v2.1.3"):
            with self.subTest(bad=bad):
                self.assertEqual(run(FIXTURE, "--installed", bad).returncode, 2)


if __name__ == "__main__":
    unittest.main()
