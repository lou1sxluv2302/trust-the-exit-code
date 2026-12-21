"""review_ledger.py (kit:orchestrate) run as a real process on records in a throwaway git repository."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import git_env  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "plugins" / "kit" / "skills" / "orchestrate" / "review_ledger.py"


class LedgerTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name)
        git_env.run_git("init", "-q", cwd=self.repo, check=True, capture_output=True)
        self.reviews = self.repo / ".git" / "kit-reviews"
        self.reviews.mkdir()

    def record(self, name: str, *lines: str) -> None:
        (self.reviews / f"{name}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run_script(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo, capture_output=True, text=True, encoding="utf-8")

    def test_new_findings_continue(self) -> None:
        self.record("a1", "# review", "round: 1", "finding gate:parse | major | open | cmd output")
        done = self.run_script()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("gate:parse: round 1: major open", done.stdout)
        self.assertIn("continue: 1 rounds", done.stdout)
        self.assertNotIn("reopened-settled", done.stdout)
        self.assertNotIn("fix-failed", done.stdout)

    def test_settled_finding_raised_again_is_flagged(self) -> None:
        self.record("a1", "round: 1", "finding gate:parse | major | settled-accepted | owner accepted")
        self.record("a2", "round: 2", "finding gate:parse | major | settled-accepted | raised again")
        done = self.run_script()
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("reopened-settled: gate:parse raised again in round 2", done.stdout)
        self.assertNotIn("fix-failed", done.stdout)
        self.assertIn("round 2: clean", done.stdout)

    def test_contested_finding_raised_again_is_flagged(self) -> None:
        self.record("a1", "round: 1", "finding k1 | minor | settled-contested | file.py:3")
        self.record("a2", "round: 2", "finding k1 | minor | open | again")
        self.assertIn("reopened-settled: k1", self.run_script().stdout)

    def test_fixed_finding_raised_again_means_the_fix_failed(self) -> None:
        self.record("a1", "round: 1", "finding k1 | blocker | fixed | commit abc")
        self.record("a2", "round: 2", "finding k1 | blocker | open | same scope")
        done = self.run_script()
        self.assertIn("fix-failed: k1 raised again in round 2", done.stdout)
        self.assertNotIn("reopened-settled", done.stdout)
        self.assertIn("round 2: not clean", done.stdout)

    def test_cap_reached_exits_1_and_the_cap_can_be_changed(self) -> None:
        for n in range(1, 6):
            self.record(f"r{n}", f"round: {n}", f"finding k{n} | major | open | e")
        done = self.run_script()
        self.assertEqual(1, done.returncode, done.stdout)
        self.assertIn("cap reached: 5 rounds", done.stdout)
        self.assertEqual(0, self.run_script("--cap", "6").returncode)

    def test_two_clean_rounds_converge_and_a_reviewer_not_run_is_not_clean(self) -> None:
        self.record("r1", "round: 1", "finding k1 | minor | open | e")
        self.record("r2", "round: 2")
        done = self.run_script()
        self.assertIn("converged", done.stdout)
        self.record("r2", "round: 2", "not-run: adversarial-reviewer")
        done = self.run_script()
        self.assertNotIn("converged", done.stdout)
        self.assertIn("round 2: not clean (not run: adversarial-reviewer)", done.stdout)

    def test_unreadable_records_exit_2(self) -> None:
        cases = {
            "finding without round": ["finding k | major | open | e"],
            "bad status": ["round: 1", "finding k | major | done | e"],
            "missing field": ["round: 1", "finding k | major"],
            "round twice": ["round: 1", "round: 2"],
        }
        for label, lines in cases.items():
            with self.subTest(label):
                self.record("bad", *lines)
                done = self.run_script()
                self.assertEqual(2, done.returncode, done.stdout)
                self.assertIn("could not read", done.stderr)
        (self.reviews / "bad.md").write_bytes(b"\xff\xfe\x00bad")
        self.assertEqual(2, self.run_script().returncode)
        (self.reviews / "bad.md").unlink()
        self.assertEqual(2, self.run_script().returncode)  # no round at all

    def test_named_records_are_read_instead_of_the_folder(self) -> None:
        self.record("a1", "round: 1", "finding k | major | open | e")
        other = self.repo / "other.md"
        other.write_text("round: 1\nfinding z | nit | open | e\n", encoding="utf-8")
        done = self.run_script(str(other))
        self.assertIn("z: round 1", done.stdout)
        self.assertNotIn("k:", done.stdout)

    def test_outside_a_repository_without_dir_exits_2(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run([sys.executable, str(SCRIPT)], cwd=folder, capture_output=True, text=True)
            self.assertEqual(2, done.returncode)


if __name__ == "__main__":
    unittest.main()
