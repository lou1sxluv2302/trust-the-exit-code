"""kit:vuln-scan issue-body mode: the body of the weekly CI issue, from the scan and the previous body."""
from __future__ import annotations

# Contract (docs/specs/vuln-response.md, "Issue body for CI"; ticket 09): `--issue-body <file>` reads the previous issue
# body from <file> and prints the new body on stdout; the exit code is the scan's (0 clean, 1 Findings, 2 not scanned,
# 3 only broken Accepted findings); the mode scans at once like --force. One line per Finding:
#   - <ids> | <urgency> | <package> <version> | <lockfile> | first seen YYYY-MM-DD | fix by YYYY-MM-DD
# First seen is carried over from the previous line that shares any id (alias) with the Finding and names the same
# lockfile and package, else today (UTC); the deadline is first seen plus 3 days (urgent) or 30 days (others); a Finding
# no longer in the scan drops out; broken entries get their own section. Tests run the script as a process.

import datetime
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_vuln_scan as base  # noqa: E402

URGENT = base.package("urllib3", "1.23.0", [base.group(["GHSA-aaaa-aaaa-aaaa"], ["GHSA-aaaa-aaaa-aaaa", "CVE-2020-1111"], "9.8")])
NORMAL = base.package("idna", "2.7.0", [base.group(["GHSA-bbbb-bbbb-bbbb"], ["GHSA-bbbb-bbbb-bbbb"], "5.0")])


def today() -> datetime.date:
    return datetime.datetime.now(datetime.timezone.utc).date()


class IssueBodyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.h = base.ScanTest("test_clean_scan_exits_zero")
        self.h.setUp()
        self.addCleanup(self.h.tearDown)
        self.previous = self.h.repo.parent / "previous.md"

    def body(self, packages: list[dict], previous: str | None = "", code: int = 1):
        if previous is not None:
            self.previous.write_text(previous, encoding="utf-8")
        data = {"results": [base.result("requirements.txt", packages)]} if packages else {"results": []}
        return self.h.run_scan(data, code if packages else 0, "--issue-body", str(self.previous))

    def test_a_new_finding_is_first_seen_today_with_a_3_day_deadline_when_urgent(self) -> None:
        r = self.body([URGENT])
        self.assertEqual(r.returncode, 1, r.stderr)
        line = next(x for x in r.stdout.splitlines() if x.startswith("- "))
        self.assertIn("GHSA-aaaa-aaaa-aaaa CVE-2020-1111 | urgent | urllib3 1.23.0 | requirements.txt | ", line)
        self.assertTrue(line.endswith(f"first seen {today()} | fix by {today() + datetime.timedelta(days=3)}"), line)

    def test_other_findings_get_30_days(self) -> None:
        r = self.body([NORMAL])
        line = next(x for x in r.stdout.splitlines() if x.startswith("- "))
        self.assertTrue(line.endswith(f"first seen {today()} | fix by {today() + datetime.timedelta(days=30)}"), line)

    def test_first_seen_is_carried_over_and_the_deadline_counts_from_it(self) -> None:
        old = today() - datetime.timedelta(days=10)
        prev = f"- GHSA-aaaa-aaaa-aaaa CVE-2020-1111 | urgent | urllib3 1.23.0 | requirements.txt | first seen {old} | fix by {old}\n"
        r = self.body([URGENT], prev)
        self.assertIn(f"first seen {old} | fix by {old + datetime.timedelta(days=3)}", r.stdout)

    def test_a_later_alias_does_not_reset_the_date(self) -> None:
        old = today() - datetime.timedelta(days=5)
        # the previous body knew the Advisory only by its CVE id (canonical id then was the CVE)
        prev = f"- CVE-2020-1111 | high | urllib3 1.22.0 | requirements.txt | first seen {old} | fix by {old}\n"
        r = self.body([URGENT], prev)
        self.assertIn(f"first seen {old} |", r.stdout)

    def test_the_same_advisory_in_another_lockfile_is_a_new_finding(self) -> None:
        old = today() - datetime.timedelta(days=5)
        prev = f"- GHSA-aaaa-aaaa-aaaa | urgent | urllib3 1.23.0 | other/requirements.txt | first seen {old} | fix by {old}\n"
        r = self.body([URGENT], prev)
        self.assertIn(f"requirements.txt | first seen {today()} |", r.stdout)

    def test_a_fixed_finding_drops_out(self) -> None:
        old = today() - datetime.timedelta(days=5)
        prev = (f"- GHSA-aaaa-aaaa-aaaa | urgent | urllib3 1.23.0 | requirements.txt | first seen {old} | fix by {old}\n"
                f"- GHSA-bbbb-bbbb-bbbb | normal | idna 2.7.0 | requirements.txt | first seen {old} | fix by {old}\n")
        r = self.body([NORMAL], prev)
        self.assertNotIn("GHSA-aaaa-aaaa-aaaa", r.stdout)
        self.assertIn(f"first seen {old}", r.stdout)

    def test_broken_entries_have_their_own_section_and_alone_exit_3(self) -> None:
        (self.h.repo / "osv-scanner.toml").write_text(
            '[[IgnoredVulns]]\nid = "CVE-2020-0001"\nreason = "no name"\n', encoding="utf-8")
        r = self.body([], "")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("Broken", r.stdout)
        self.assertIn("CVE-2020-0001", r.stdout)
        self.assertNotIn("\n- GHSA", r.stdout)

    def test_findings_and_broken_entries_together_exit_1_with_both(self) -> None:
        (self.h.repo / "osv-scanner.toml").write_text(
            '[[IgnoredVulns]]\nid = "CVE-2020-0001"\nreason = "no name"\n', encoding="utf-8")
        r = self.body([URGENT])
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("urllib3", r.stdout)
        self.assertIn("CVE-2020-0001", r.stdout)

    def test_clean_prints_no_finding_lines_and_exits_0(self) -> None:
        r = self.body([])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("\n- ", "\n" + r.stdout)

    def test_scan_failure_exits_2_and_prints_no_body(self) -> None:
        self.previous.write_text("", encoding="utf-8")
        r = self.h.run_scan({}, 127, "--issue-body", str(self.previous))
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")

    def test_an_unreadable_previous_body_is_not_scanned(self) -> None:
        r = self.h.run_scan({"results": []}, 0, "--issue-body", str(self.previous.parent / "nope.md"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("previous", r.stderr)


if __name__ == "__main__":
    unittest.main()
