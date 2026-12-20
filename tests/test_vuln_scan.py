"""Behaviour of kit:vuln-scan's scan script, driven through its CLI with `osv-scanner` replaced by a stub on PATH."""
from __future__ import annotations

# Contract (CLAUDE.md Rules table row "kit:vuln-scan scan script"): the script scans the working tree with
# `osv-scanner scan -r --format json`, joins ids through aliases into one Advisory (canonical id: GHSA, else CVE, else
# the smallest id), prints one Finding per (Advisory, lockfile, package) grouped by Advisory and a summary, has a
# machine-readable form behind `--json`, and exits 0 clean, 1 Findings, 2 not scanned (scanner missing, exit 127, exit
# 128, any other failure, unreadable output, an `osv-scanner.toml` below the root).
# Fixture: tests/fixtures/osv_scanner_probe.json is real osv-scanner 2.8.0 output (2026-12-20) on a probe repository,
# `affected`, `references` and `details` dropped from each vulnerability, the repository path replaced by `{ROOT}`.

import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "plugins/kit/skills/vuln-scan/vuln_scan.py"
PROBE = Path(__file__).resolve().parent / "fixtures/osv_scanner_probe.json"

STUB = '''\
import json, os, sys
with open(os.environ["STUB_ARGV"], "w", encoding="utf-8") as f:
    json.dump(sys.argv[1:], f)
if "--config" in sys.argv:
    with open(sys.argv[sys.argv.index("--config") + 1], encoding="utf-8") as src, \
            open(os.environ["STUB_CONFIG"], "w", encoding="utf-8") as dst:
        dst.write(src.read())
root = sys.argv[-1]
text = open(os.environ["STUB_STDOUT"], encoding="utf-8").read().replace("{ROOT}", root.replace("\\\\", "/"))
sys.stdout.write(text)
sys.exit(int(os.environ["STUB_EXIT"]))
'''


def package(name: str, version: str, groups: list[dict], vulnerabilities: list[dict] | None = None) -> dict:
    return {
        "package": {"name": name, "version": version, "ecosystem": "PyPI", "purl": f"pkg:pypi/{name}@{version}"},
        "groups": groups,
        "vulnerabilities": vulnerabilities or [],
    }


def result(path: str, packages: list[dict], kind: str = "lockfile") -> dict:
    return {"source": {"path": "{ROOT}/" + path, "type": kind}, "packages": packages}


def group(ids: list[str], aliases: list[str], severity: str = "5.0") -> dict:
    return {"ids": ids, "aliases": aliases, "max_severity": severity}


class ScanTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.repo = base / "repo"
        self.repo.mkdir()
        self.stubs = base / "stubs"
        self.stubs.mkdir()
        (self.stubs / "stub_osv.py").write_text(STUB, encoding="utf-8")
        if os.name == "nt":
            (self.stubs / "osv-scanner.bat").write_text(f'@"{sys.executable}" "%~dp0stub_osv.py" %*\r\n', encoding="utf-8")
        else:
            launcher = self.stubs / "osv-scanner"
            launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/stub_osv.py" "$@"\n', encoding="utf-8")
            launcher.chmod(0o755)
        self.argv_file = base / "argv.json"
        self.config_file = base / "config_received.toml"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def path(self, stub: bool = True) -> str:
        """PATH for the script: the stub first, or with every real osv-scanner taken out."""
        keep = [p for p in os.environ.get("PATH", "").split(os.pathsep)
                if p and not any((Path(p) / n).exists() for n in ("osv-scanner", "osv-scanner.exe", "osv-scanner.bat"))]
        return os.pathsep.join(([str(self.stubs)] if stub else []) + keep)

    def run_scan(self, payload: str | dict | None = None, exit_code: int = 0, *args: str,
                 stub: bool = True) -> subprocess.CompletedProcess:
        stdout_file = self.stubs / "stdout.txt"
        text = payload if isinstance(payload, str) else json.dumps(payload if payload is not None else {"results": []})
        stdout_file.write_text(text, encoding="utf-8")
        env = dict(os.environ, PATH=self.path(stub), STUB_STDOUT=str(stdout_file), STUB_EXIT=str(exit_code),
                   STUB_ARGV=str(self.argv_file), STUB_CONFIG=str(self.config_file), PYTHONUTF8="1")
        env.setdefault("VULN_SCAN_KEV_SOURCE", str(self.stubs / "no-kev.json"))  # no network: an absent file
        env.setdefault("VULN_SCAN_KEV_CACHE", str(self.stubs / "kev-cache.json"))
        return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.repo, env=env, capture_output=True,
                              text=True, encoding="utf-8", timeout=60)

    def probe(self) -> dict:
        return json.loads(PROBE.read_text(encoding="utf-8"))

    # --- results -----------------------------------------------------------------------------------------------

    def test_clean_scan_exits_zero(self) -> None:
        r = self.run_scan({"results": []}, 0)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("clean", r.stdout)

    def test_scanner_is_asked_for_a_recursive_json_scan_of_the_working_tree(self) -> None:
        self.run_scan({"results": []}, 0)
        argv = json.loads(self.argv_file.read_text(encoding="utf-8"))
        self.assertEqual(argv[:1], ["scan"])
        self.assertIn("-r", argv)
        self.assertEqual(argv[argv.index("--format") + 1], "json")
        self.assertEqual(Path(argv[-1]).resolve(), self.repo.resolve())

    def test_real_output_gives_one_finding_per_advisory_lockfile_and_package(self) -> None:
        r = self.run_scan(self.probe(), 1, "--json")
        self.assertEqual(r.returncode, 1, r.stderr)
        report = json.loads(r.stdout)
        self.assertEqual(report["status"], "findings")
        # Counts read off the fixture by hand: lodash 5 advisories; requests 5; urllib3 12 in two lockfiles; idna 2.
        self.assertEqual(len(report["advisories"]), 24)
        self.assertEqual(sum(len(a["findings"]) for a in report["advisories"]), 36)

    def test_the_same_advisory_in_two_lockfiles_is_two_findings(self) -> None:
        r = self.run_scan(self.probe(), 1, "--json")
        advisory = next(a for a in json.loads(r.stdout)["advisories"] if a["id"] == "GHSA-r64q-w8jr-g9qp")
        self.assertEqual(sorted(f["path"] for f in advisory["findings"]),
                         ["requirements.txt", "sub/requirements.txt"])
        self.assertEqual({(f["package"], f["version"]) for f in advisory["findings"]}, {("urllib3", "1.23.0")})

    def test_a_package_the_scanner_lists_twice_for_one_path_counts_once(self) -> None:
        # requirements.txt appears as source type lockfile and as type unknown (transitive); idna only in the second.
        r = self.run_scan(self.probe(), 1, "--json")
        advisory = next(a for a in json.loads(r.stdout)["advisories"] if a["id"] == "GHSA-jjg7-2v4v-x38h")
        self.assertEqual([(f["path"], f["package"]) for f in advisory["findings"]], [("requirements.txt", "idna")])

    def test_ids_join_through_aliases_into_one_advisory_with_a_ghsa_canonical_id(self) -> None:
        r = self.run_scan(self.probe(), 1, "--json")
        advisory = next(a for a in json.loads(r.stdout)["advisories"] if a["id"] == "GHSA-x84v-xcm2-53pg")
        self.assertEqual(advisory["aliases"], ["CVE-2018-18074", "PYSEC-2018-28"])

    def test_text_output_groups_findings_under_the_advisory_and_ends_with_a_summary(self) -> None:
        r = self.run_scan(self.probe(), 1)
        lines = r.stdout.splitlines()
        head = next(i for i, line in enumerate(lines) if line.startswith("GHSA-x84v-xcm2-53pg"))
        self.assertIn("CVE-2018-18074", lines[head])
        self.assertIn("PYSEC-2018-28", lines[head])
        self.assertEqual(lines[head + 1].strip(), "requests 2.19.1  requirements.txt")
        self.assertIn("36 findings in 24 advisories", lines[-1])

    def test_ids_in_different_groups_that_share_an_alias_are_one_advisory(self) -> None:
        data = {"results": [result("requirements.txt", [package("a", "1.0.0", [
            group(["GHSA-aaaa-aaaa-aaaa"], ["CVE-2020-0001", "GHSA-aaaa-aaaa-aaaa"]),
            group(["PYSEC-2020-1"], ["cve-2020-0001", "PYSEC-2020-1"]),
        ])])]}
        advisories = json.loads(self.run_scan(data, 1, "--json").stdout)["advisories"]
        self.assertEqual(len(advisories), 1)
        self.assertEqual(advisories[0]["id"], "GHSA-aaaa-aaaa-aaaa")
        self.assertEqual(advisories[0]["aliases"], ["CVE-2020-0001", "PYSEC-2020-1"])

    def canonical(self, ids: list[str]) -> str:
        data = {"results": [result("requirements.txt", [package("a", "1.0.0", [group(ids, ids)])])]}
        return json.loads(self.run_scan(data, 1, "--json").stdout)["advisories"][0]["id"]

    def test_canonical_id_is_ghsa_then_cve_then_the_smallest_id(self) -> None:
        self.assertEqual(self.canonical(["PYSEC-2020-1", "CVE-2020-9", "GHSA-zzzz-zzzz-zzzz", "GHSA-aaaa-bbbb-cccc"]),
                         "GHSA-aaaa-bbbb-cccc")
        self.assertEqual(self.canonical(["PYSEC-2020-1", "CVE-2020-9", "CVE-2019-5"]), "CVE-2019-5")
        self.assertEqual(self.canonical(["PYSEC-2020-2", "OSV-2020-1", "PYSEC-2020-1"]), "OSV-2020-1")

    def test_packages_without_vulnerabilities_are_not_findings(self) -> None:
        data = {"results": [result("requirements.txt", [package("certifi", "2020.1.1", [])])]}
        r = self.run_scan(data, 0)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("clean", r.stdout)

    def test_a_root_osv_scanner_toml_is_not_a_reason_to_refuse(self) -> None:
        (self.repo / "osv-scanner.toml").write_text("", encoding="utf-8")
        self.assertEqual(self.run_scan({"results": []}, 0).returncode, 0)

    # --- not scanned (exit 2) ----------------------------------------------------------------------------------

    def not_scanned(self, r: subprocess.CompletedProcess, *needles: str) -> None:
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        for needle in needles:
            self.assertIn(needle, r.stdout + r.stderr)

    def test_missing_scanner_names_the_install_command_for_the_platform(self) -> None:
        r = self.run_scan(None, 0, stub=False)
        install = "winget install Google.OSVScanner" if sys.platform == "win32" else "brew install osv-scanner"
        self.not_scanned(r, "osv-scanner", install)

    def test_scanner_exit_127_is_not_scanned(self) -> None:
        self.not_scanned(self.run_scan("", 127), "exit code 127")

    def test_scanner_exit_128_no_lockfile_is_not_scanned(self) -> None:
        self.not_scanned(self.run_scan("", 128), "no lockfile")

    def test_any_other_scanner_failure_is_not_scanned(self) -> None:
        self.not_scanned(self.run_scan("", 3), "exit code 3")

    def test_unreadable_output_is_not_scanned(self) -> None:
        self.not_scanned(self.run_scan("not json at all", 1), "unreadable")
        self.not_scanned(self.run_scan('{"results": 5}', 1), "unreadable")
        self.not_scanned(self.run_scan("", 0), "unreadable")

    def test_osv_scanner_toml_below_the_root_is_not_scanned_and_named(self) -> None:
        sub = self.repo / "pkg" / "inner"
        sub.mkdir(parents=True)
        (sub / "osv-scanner.toml").write_text("", encoding="utf-8")
        self.not_scanned(self.run_scan({"results": []}, 0), "osv-scanner.toml", "pkg/inner/osv-scanner.toml")

    def test_not_scanned_in_json_mode_is_machine_readable(self) -> None:
        r = self.run_scan("", 128, "--json")
        self.assertEqual(r.returncode, 2)
        report = json.loads(r.stdout)
        self.assertEqual(report["status"], "not_scanned")
        self.assertIn("no lockfile", report["reason"])

    # --- accepted findings and the config the scanner receives -------------------------------------------------

    def utc_today(self) -> datetime.date:
        return datetime.datetime.now(datetime.timezone.utc).date()

    def accepted(self, id_: str = "CVE-2020-0001", reason: str | None = "accepted by Ada: not reachable",
                 days: int | None = 30) -> str:
        lines = ["[[IgnoredVulns]]", f'id = "{id_}"']
        if reason is not None:
            lines.append(f'reason = "{reason}"')
        if days is not None:
            lines.append(f"effectiveUntil = {self.utc_today() + datetime.timedelta(days=days)}")
        return "\n".join(lines) + "\n"

    def two_lockfiles(self) -> dict:
        pkg = package("a", "1.0.0", [group(["GHSA-aaaa-aaaa-aaaa"], ["CVE-2020-0001", "GHSA-aaaa-aaaa-aaaa"])])
        return {"results": [result("requirements.txt", [pkg]), result("sub/requirements.txt", [pkg])]}

    def scan_with_config(self, toml: str, payload: dict | None = None) -> subprocess.CompletedProcess:
        (self.repo / "osv-scanner.toml").write_text(toml, encoding="utf-8")
        data = self.two_lockfiles() if payload is None else payload
        return self.run_scan(data, 1 if data["results"] else 0, "--json")

    def test_a_valid_entry_removes_the_finding_in_every_lockfile(self) -> None:
        r = self.scan_with_config(self.accepted())
        self.assertEqual(r.returncode, 0, r.stderr)
        report = json.loads(r.stdout)
        self.assertEqual((report["status"], report["advisories"], report["broken"]), ("clean", [], []))

    def test_a_valid_entry_matches_on_any_alias_in_any_case(self) -> None:
        self.assertEqual(self.scan_with_config(self.accepted("cve-2020-0001")).returncode, 0)
        self.assertEqual(self.scan_with_config(self.accepted("GHSA-AAAA-AAAA-AAAA")).returncode, 0)

    def test_a_valid_entry_removes_only_its_own_advisory(self) -> None:
        data = self.two_lockfiles()
        data["results"][0]["packages"].append(package("b", "1.0.0", [group(["GHSA-bbbb-bbbb-bbbb"], [])]))
        r = self.scan_with_config(self.accepted(), data)
        self.assertEqual(r.returncode, 1)
        self.assertEqual([a["id"] for a in json.loads(r.stdout)["advisories"]], ["GHSA-bbbb-bbbb-bbbb"])

    def assert_broken(self, toml: str, needle: str, exit_code: int = 1) -> dict:
        r = self.scan_with_config(toml)
        self.assertEqual(r.returncode, exit_code, r.stdout + r.stderr)
        report = json.loads(r.stdout)
        self.assertEqual(len(report["advisories"]), 1, "the vulnerability stays a Finding")
        self.assertEqual(len(report["advisories"][0]["findings"]), 2)
        self.assertEqual(len(report["broken"]), 1)
        self.assertIn(needle, report["broken"][0]["problem"])
        return report

    def test_an_entry_without_a_name_removes_nothing(self) -> None:
        self.assert_broken(self.accepted(reason="not reachable"), "accepted by")
        self.assert_broken(self.accepted(reason="accepted by : not reachable"), "accepted by")
        self.assert_broken(self.accepted(reason=None), "accepted by")

    def test_an_entry_without_an_expiry_removes_nothing(self) -> None:
        self.assert_broken(self.accepted(days=None), "effectiveUntil")

    def test_an_expired_entry_removes_nothing_and_today_is_still_valid(self) -> None:
        self.assert_broken(self.accepted(days=-1), "past")
        self.assertEqual(self.scan_with_config(self.accepted(days=0)).returncode, 0)

    def test_an_expiry_more_than_90_days_away_removes_nothing_and_90_is_valid(self) -> None:
        self.assert_broken(self.accepted(days=91), "90 days")
        self.assertEqual(self.scan_with_config(self.accepted(days=90)).returncode, 0)

    def test_a_broken_entry_listed_text_output_names_the_id_and_the_problem(self) -> None:
        (self.repo / "osv-scanner.toml").write_text(self.accepted(days=None), encoding="utf-8")
        r = self.run_scan({"results": []}, 0)
        self.assertEqual(r.returncode, 3)
        self.assertIn("CVE-2020-0001", r.stdout)
        self.assertIn("effectiveUntil", r.stdout)

    def test_only_broken_entries_exit_3_and_findings_with_broken_entries_exit_1(self) -> None:
        r = self.scan_with_config(self.accepted("CVE-2099-1", days=None), {"results": []})
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        report = json.loads(r.stdout)
        self.assertEqual((report["status"], len(report["broken"]), report["advisories"]), ("broken", 1, []))
        both = self.scan_with_config(self.accepted("CVE-2099-1", days=None))
        self.assertEqual(both.returncode, 1)
        self.assertEqual(len(json.loads(both.stdout)["broken"]), 1)

    def test_no_ignore_reaches_the_scanner(self) -> None:
        toml = ('[[IgnoredVulns]]\nid = "CVE-2020-0001"\nreason = "accepted by Ada: x"\n'
                f"effectiveUntil = {self.utc_today() + datetime.timedelta(days=5)}\n"
                '[[PackageOverrides]]\nname = "a"\necosystem = "PyPI"\nignore = true\nreason = "r"\n'
                '[[PackageOverrides]]\nname = "b"\necosystem = "PyPI"\nversion = "2"\n'
                '[PackageOverrides.license]\noverride = ["MIT"]\n')
        self.scan_with_config(toml)
        received = self.config_file.read_text(encoding="utf-8")
        self.assertNotIn("IgnoredVulns", received)
        self.assertNotIn("ignore", received.replace("IgnoredVulns", ""))
        import tomllib
        parsed = tomllib.loads(received)
        self.assertEqual([o["name"] for o in parsed["PackageOverrides"]], ["a", "b"])
        self.assertEqual(parsed["PackageOverrides"][1]["license"], {"override": ["MIT"]})

    def test_a_package_overrides_ignore_is_broken_and_its_vulnerability_stays_a_finding(self) -> None:
        toml = '[[PackageOverrides]]\nname = "a"\necosystem = "PyPI"\nignore = true\nreason = "r"\n'
        report = self.assert_broken(toml, "ignore")
        self.assertEqual(report["broken"][0]["kind"], "PackageOverrides")

    def test_a_package_overrides_ignore_alone_exits_3_when_nothing_is_vulnerable(self) -> None:
        toml = '[[PackageOverrides]]\nname = "a"\necosystem = "PyPI"\nignore = true\n'
        self.assertEqual(self.scan_with_config(toml, {"results": []}).returncode, 3)

    def test_a_vulnerability_level_ignore_is_broken_stripped_and_its_vulnerability_stays_a_finding(self) -> None:
        import tomllib
        toml = '[[PackageOverrides]]\nname = "a"\necosystem = "PyPI"\nvulnerability.ignore = true\nreason = "r"\n'
        report = self.assert_broken(toml, "ignore")
        self.assertEqual(report["broken"][0]["kind"], "PackageOverrides")
        received = tomllib.loads(self.config_file.read_text(encoding="utf-8"))
        self.assertNotIn("ignore", received["PackageOverrides"][0].get("vulnerability", {}))

    def test_a_vulnerability_table_without_ignore_true_is_not_broken_and_is_kept(self) -> None:
        import tomllib
        toml = ('[[PackageOverrides]]\nname = "a"\necosystem = "PyPI"\n'
                '[PackageOverrides.vulnerability]\nignore = false\nreason = "kept"\n')
        self.assertEqual(self.scan_with_config(toml, {"results": []}).returncode, 0)
        received = tomllib.loads(self.config_file.read_text(encoding="utf-8"))
        self.assertEqual(received["PackageOverrides"][0]["vulnerability"], {"reason": "kept"})

    def test_a_package_overrides_without_ignore_is_fine(self) -> None:
        toml = '[[PackageOverrides]]\nname = "a"\necosystem = "PyPI"\nignore = false\n'
        self.assertEqual(self.scan_with_config(toml, {"results": []}).returncode, 0)

    def test_without_a_root_config_the_scanner_gets_no_config(self) -> None:
        self.run_scan({"results": []}, 0)
        self.assertNotIn("--config", json.loads(self.argv_file.read_text(encoding="utf-8")))

    def test_an_unreadable_root_config_is_not_scanned(self) -> None:
        (self.repo / "osv-scanner.toml").write_text("[[IgnoredVulns\n", encoding="utf-8")
        self.not_scanned(self.run_scan({"results": []}, 0), "osv-scanner.toml")


if __name__ == "__main__":
    unittest.main()
