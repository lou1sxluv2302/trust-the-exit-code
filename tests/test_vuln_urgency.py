"""Urgency of kit:vuln-scan Findings: severity read in order, KEV match on any alias, KEV cache fresh, stale, missing."""
from __future__ import annotations

# Contract (docs/specs/vuln-response.md, "Urgency" and "KEV"): urgent when any id of the Advisory is in the CISA KEV
# catalog or its severity is critical; high when severity is high; normal otherwise; "no score" when none. Severity: a
# numeric `max_severity` of the scanner's group (9+ critical, 7 to below 9 high), else the `database_specific.severity`
# label, else none. KEV is read from VULN_SCAN_KEV_SOURCE (a file path or URL; the default is the cisagov/kev-data raw
# file) and cached in VULN_SCAN_KEV_CACHE (default: the git common directory) for 24 hours. Tests serve KEV from
# tests/fixtures/kev_sample.json; nothing here touches the network.

import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # also importable as tests.test_vuln_urgency
import test_vuln_scan as base  # noqa: E402
from stub_tools import ScanHarness  # noqa: E402
import git_env  # noqa: E402  (stub_tools puts scripts/ on sys.path)

KEV = Path(__file__).resolve().parent / "fixtures/kev_sample.json"


def advisory_data(ids: list[str], severity: str | None = None, label: str | None = None) -> dict:
    grp = {"ids": ids, "aliases": ids}
    if severity is not None:
        grp["max_severity"] = severity
    pkg = base.package("a", "1.0.0", [grp])
    if label is not None:
        pkg["vulnerabilities"] = [{"id": ids[0], "aliases": ids, "database_specific": {"severity": label}}]
    return {"results": [base.result("requirements.txt", [pkg])]}


class UrgencyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.h = ScanHarness()
        self.addCleanup(self.h.close)
        self.cache = self.h.repo.parent / "kev-cache.json"
        self.source = KEV

    def scan(self, data: dict, *args: str) -> subprocess.CompletedProcess:
        return self.h.run_scan(data, 1, *args, env={"VULN_SCAN_KEV_SOURCE": str(self.source),
                                                    "VULN_SCAN_KEV_CACHE": str(self.cache)})

    def advisory(self, data: dict) -> dict:
        r = self.scan(data, "--json")
        self.assertEqual(r.returncode, 1, r.stderr)
        report = json.loads(r.stdout)
        self.report = report
        return report["advisories"][0]

    # --- severity and urgency ----------------------------------------------------------------------------------

    def test_numeric_severity_9_or_more_is_urgent(self) -> None:
        adv = self.advisory(advisory_data(["GHSA-aaaa-aaaa-aaaa"], "9.8"))
        self.assertEqual((adv["urgency"], adv["severity"]), ("urgent", "9.8"))
        self.assertEqual(adv["findings"][0]["urgency"], "urgent")

    def test_numeric_severity_7_to_below_9_is_high(self) -> None:
        self.assertEqual(self.advisory(advisory_data(["GHSA-aaaa-aaaa-aaaa"], "7.0"))["urgency"], "high")
        self.assertEqual(self.advisory(advisory_data(["GHSA-aaaa-aaaa-aaaa"], "8.9"))["urgency"], "high")

    def test_numeric_severity_below_7_is_normal(self) -> None:
        adv = self.advisory(advisory_data(["GHSA-aaaa-aaaa-aaaa"], "6.9"))
        self.assertEqual((adv["urgency"], adv["severity"]), ("normal", "6.9"))

    def test_label_is_used_when_there_is_no_number(self) -> None:
        self.assertEqual(self.advisory(advisory_data(["GHSA-aaaa-aaaa-aaaa"], label="CRITICAL"))["urgency"], "urgent")
        self.assertEqual(self.advisory(advisory_data(["GHSA-aaaa-aaaa-aaaa"], "", "HIGH"))["urgency"], "high")
        adv = self.advisory(advisory_data(["GHSA-aaaa-aaaa-aaaa"], label="MODERATE"))
        self.assertEqual((adv["urgency"], adv["severity"]), ("normal", "moderate"))

    def test_a_number_wins_over_a_label(self) -> None:
        self.assertEqual(self.advisory(advisory_data(["GHSA-aaaa-aaaa-aaaa"], "5.0", "CRITICAL"))["urgency"], "normal")

    def test_no_number_and_no_label_is_normal_with_no_score(self) -> None:
        adv = self.advisory(advisory_data(["GHSA-aaaa-aaaa-aaaa"]))
        self.assertEqual((adv["urgency"], adv["severity"]), ("normal", None))
        r = self.scan(advisory_data(["GHSA-aaaa-aaaa-aaaa"], "not a number"))
        self.assertIn("no score", r.stdout)

    def test_text_output_shows_urgency_on_the_advisory_line(self) -> None:
        r = self.scan(advisory_data(["GHSA-aaaa-aaaa-aaaa"], "9.8"))
        self.assertIn("urgent", r.stdout.splitlines()[0])
        self.assertIn("9.8", r.stdout.splitlines()[0])

    # --- KEV ---------------------------------------------------------------------------------------------------

    def test_an_id_in_kev_is_urgent_whatever_the_severity(self) -> None:
        adv = self.advisory(advisory_data(["GHSA-aaaa-aaaa-aaaa", "CVE-2018-18074"], "3.0"))
        self.assertEqual((adv["urgency"], adv["kev"]), ("urgent", True))

    def test_kev_matches_any_alias_uppercased(self) -> None:
        # the catalog entry is written cve-2099-0001 and the scanner's alias CVE-2099-0001 in another group
        adv = self.advisory(advisory_data(["GHSA-bbbb-bbbb-bbbb", "cve-2099-0001"], "3.0"))
        self.assertEqual(adv["urgency"], "urgent")

    def test_an_id_not_in_kev_is_not_urgent_for_that_reason(self) -> None:
        adv = self.advisory(advisory_data(["GHSA-aaaa-aaaa-aaaa", "CVE-2000-0001"], "3.0"))
        self.assertEqual((adv["urgency"], adv["kev"]), ("normal", False))

    def test_kev_is_downloaded_once_and_the_cache_serves_the_next_scan(self) -> None:
        data = advisory_data(["GHSA-aaaa-aaaa-aaaa", "CVE-2018-18074"])
        self.advisory(data)
        self.assertEqual(self.report["kev"]["status"], "downloaded")
        self.assertTrue(self.cache.exists())
        self.source = self.h.repo.parent / "gone.json"  # a fresh cache means no download is attempted
        adv = self.advisory(data)
        self.assertEqual((adv["urgency"], self.report["kev"]["status"]), ("urgent", "fresh"))

    def test_a_stale_cache_is_used_when_the_download_fails_and_its_age_is_printed(self) -> None:
        data = advisory_data(["GHSA-aaaa-aaaa-aaaa", "CVE-2018-18074"])
        self.advisory(data)
        old = time.time() - 30 * 3600
        os.utime(self.cache, (old, old))
        self.source = self.h.repo.parent / "gone.json"
        r = self.scan(data)
        self.assertIn("urgent", r.stdout.splitlines()[0])
        self.assertRegex(r.stdout, r"KEV data is stale \(age 30 hours\)")
        adv = self.advisory(data)
        self.assertEqual(self.report["kev"]["status"], "stale")
        self.assertEqual(adv["urgency"], "urgent")

    def test_an_old_cache_is_refreshed_when_the_download_works(self) -> None:
        data = advisory_data(["GHSA-aaaa-aaaa-aaaa", "CVE-2018-18074"])
        self.cache.write_text(json.dumps({"vulnerabilities": []}), encoding="utf-8")
        old = time.time() - 30 * 3600
        os.utime(self.cache, (old, old))
        adv = self.advisory(data)
        self.assertEqual((adv["urgency"], self.report["kev"]["status"]), ("urgent", "downloaded"))

    def test_no_cache_and_no_download_means_severity_only_and_says_so(self) -> None:
        self.source = self.h.repo.parent / "gone.json"
        data = advisory_data(["GHSA-aaaa-aaaa-aaaa", "CVE-2018-18074"], "8.0")
        r = self.scan(data)
        self.assertIn("KEV data is missing", r.stdout)
        adv = self.advisory(data)
        self.assertEqual((adv["urgency"], adv["kev"], self.report["kev"]["status"]), ("high", None, "missing"))

    def test_an_unreadable_catalog_counts_as_a_failed_download(self) -> None:
        self.source = self.h.repo.parent / "junk.json"
        self.source.write_text("<html>", encoding="utf-8")
        self.advisory(advisory_data(["GHSA-aaaa-aaaa-aaaa"]))
        self.assertEqual(self.report["kev"]["status"], "missing")
        self.assertFalse(self.cache.exists())

    def test_a_clean_scan_does_not_fetch_kev(self) -> None:
        self.source = self.h.repo.parent / "gone.json"
        r = self.h.run_scan({"results": []}, 0, env={"VULN_SCAN_KEV_SOURCE": str(self.source)})
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("KEV", r.stdout + r.stderr)


    def test_the_kev_cache_lives_in_this_repositorys_git_directory_even_when_git_dir_points_elsewhere(self) -> None:
        # a session or hook may export GIT_DIR; git for the cache path must start without it
        decoy = self.h.repo.parent / "decoy"
        decoy.mkdir()
        git_env.run_git("init", "-q", cwd=decoy, capture_output=True)
        git_env.run_git("init", "-q", cwd=self.h.repo, capture_output=True)
        r = self.h.run_scan(advisory_data(["GHSA-aaaa-aaaa-aaaa"]), 1, "--force",
                            env={"VULN_SCAN_KEV_CACHE": None, "VULN_SCAN_KEV_SOURCE": str(KEV),
                                 "GIT_DIR": str(decoy / ".git")})
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertTrue((self.h.repo / ".git" / "vuln-scan-kev.json").is_file())
        self.assertFalse((decoy / ".git" / "vuln-scan-kev.json").exists())


if __name__ == "__main__":
    unittest.main()
