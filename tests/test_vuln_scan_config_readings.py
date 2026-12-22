"""The scan script must read osv-scanner.toml the way the real osv-scanner does: a spelling the scanner honours never hides
a Finding the script then reports as clean.

Review found it twice: vuln_scan.py compared table and key names with `str.lower()`, osv-scanner folds case like Go's
`strings.EqualFold`, so `[["PackageOverrideſ"]]` (U+017F, a long s) with `ignore = true` hid all 24 vulnerabilities of
`urllib3==1.23` while the script said clean (ef5b5ba, osv-scanner 2.8.0). A rule written against the script's own reading
cannot catch that, so this test holds the script to the scanner's.

tests/fixtures/osv_config_readings.json holds, per variant (a config text: cases of a name, fold partners, quoted and dotted
keys, inline tables, other value types), how many of the baseline's vulnerabilities the real scanner hid with it
(scripts/gen_config_fixture.py runs the scanner; this test is stdlib only and offline). For every variant the scanner
honours (`hidden` above 0, or `ambiguous`: a reading that changes from run to run), vuln_scan.py run as a real process with a stub scanner must either exit 2 (not scanned: it does not
read the file) or keep the Finding and hand the scanner a config in which no spelling that could hide anything is left.
"Could hide" is `model_hides` below, a reading by Unicode case folding (a superset of EqualFold), which the fixture
checks: every variant the real scanner honours and tomllib parses must be one the model flags, so the model cannot drift
from the scanner without this test failing.

Check another copy of the script (for example the one before the fix):
    KIT_VULN_SCAN_PATH=<path to a vuln_scan.py> python -m unittest tests.test_vuln_scan_config_readings
"""
from __future__ import annotations

# Rule (CLAUDE.md rules table): the vuln-scan script reads osv-scanner.toml names like the real osv-scanner; fixture
# tests/fixtures/osv_config_readings.json from scripts/gen_config_fixture.py (needs osv-scanner and the OSV database).

import json
import os
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stub_tools  # noqa: E402
import test_vuln_scan as base  # noqa: E402
from stub_tools import ScanHarness  # noqa: E402

if os.environ.get("KIT_VULN_SCAN_PATH"):
    stub_tools.SCRIPT = Path(os.environ["KIT_VULN_SCAN_PATH"])

FIXTURE = Path(__file__).resolve().parent / "fixtures/osv_config_readings.json"
DATA = json.loads(FIXTURE.read_text(encoding="utf-8"))
CASES: dict[str, dict] = DATA["cases"]
IDS = ["GHSA-mh33-7rrq-662w", "PYSEC-2019-132", "CVE-2019-11324"]  # one advisory of urllib3 1.23, as the scanner names it


def folded(key: object) -> str:
    return key.casefold().strip() if isinstance(key, str) else ""


def items(value: object) -> list[dict]:
    """The tables of a `[[Name]]` array, or of a single `[Name]` table."""
    if isinstance(value, dict):
        return [value]
    return [i for i in value if isinstance(i, dict)] if isinstance(value, list) else []


def model_hides(config: dict) -> bool:
    """True when some spelling in the config could make osv-scanner hide a vulnerability: a table folding to
    `ignoredvulns` with an entry, or one folding to `packageoverrides` with an `ignore` (not set to false) at package level
    or in its `vulnerability` table, in any case. Deliberately wider than the scanner: names, ecosystems and ids are not read."""
    for key, value in config.items():
        if folded(key) == "ignoredvulns" and items(value):
            return True
        if folded(key) == "packageoverrides":
            for override in items(value):
                tables = [override] + [t for k, v in override.items() if folded(k) == "vulnerability" for t in items(v)]
                if any(folded(k) == "ignore" and v is not False for table in tables for k, v in table.items()):
                    return True
    return False


def honoured() -> dict[str, dict]:
    """Variants the scanner hid something with, and the ones whose reading changes from run to run (it may)."""
    return {name: case for name, case in CASES.items() if case["hidden"] or (case["ambiguous"] and not case["scanner_error"])}


def hidden_text(case: dict) -> str:
    return f"{case['hidden']} of {DATA['baseline']}" if case["hidden"] else "some of the"


class ModelTest(unittest.TestCase):
    def test_the_fixture_is_not_empty_and_has_the_fold_partners(self) -> None:
        self.assertGreaterEqual(len(honoured()), 50)
        self.assertEqual(24, DATA["baseline"])
        texts = [case["config"] for case in honoured().values()]
        self.assertTrue(any("\u017f" in t for t in texts), "no honoured variant with U+017F (long s)")
        self.assertTrue(any("\u212a" in t for t in texts), "no honoured variant with U+212A (Kelvin sign)")
        self.assertTrue(any(c["scanner_error"] for c in CASES.values()))

    def test_the_model_flags_every_variant_the_real_scanner_honours(self) -> None:
        """The model is only a safe check when it is at least as wide as the scanner: the scanner hid something, so the model says so.
        A failure here means the scanner reads a spelling the model does not know: widen `model_hides`, refresh the fixture."""
        for name, case in honoured().items():
            try:
                config = tomllib.loads(case["config"].removeprefix("\ufeff"))
            except ValueError:
                continue  # the script refuses a file tomllib cannot read (exit 2), checked in ScanTest
            with self.subTest(variant=name):
                self.assertTrue(model_hides(config), f"osv-scanner hid {hidden_text(case)} vulnerabilities with this config, the model does not flag it:\n{case['config']}")

    def test_the_model_flags_the_canonical_entries_and_not_a_config_without_ignore(self) -> None:
        self.assertTrue(model_hides(tomllib.loads(CASES["po:canonical"]["config"])))
        self.assertTrue(model_hides(tomllib.loads(CASES["iv:canonical"]["config"])))
        self.assertFalse(model_hides(tomllib.loads('[[PackageOverrides]]\nname = "a"\nignore = false\n')))
        self.assertFalse(model_hides({}))


class ScanTest(unittest.TestCase):
    def setUp(self) -> None:
        self.h = ScanHarness()
        self.addCleanup(self.h.close)
        pkg = base.package("urllib3", "1.23", [base.group(IDS[:1], IDS)])
        self.data = {"results": [base.result("requirements.txt", [pkg])]}

    def scan(self, config: str) -> tuple[int, object]:
        path = self.h.repo / "osv-scanner.toml"
        path.write_bytes(config.encode("utf-8"))
        self.h.config_file.unlink(missing_ok=True)
        done = self.h.run_scan(self.data, 1, "--json", env={"VULN_SCAN_KEV_SOURCE": str(self.h.stubs / "none.json")})
        try:
            return done.returncode, json.loads(done.stdout)
        except ValueError:
            return done.returncode, done.stderr + done.stdout

    def test_no_variant_the_scanner_honours_hides_a_finding_unreported(self) -> None:
        """Per variant: exit 2, or the Finding is reported and the config the scanner receives has nothing that could hide it."""
        refused = kept = 0
        for name, case in honoured().items():
            with self.subTest(variant=name):
                code, report = self.scan(case["config"])
                if code == 2:
                    refused += 1
                    continue
                self.assertIsInstance(report, dict, report)
                self.assertIn(code, (1, 3), f"exit {code}: the scanner hides {hidden_text(case)} vulnerabilities with this config, "
                              f"the script reported {report.get('status')}. Read a name the way the scanner does (Unicode case folding, "
                              f"`str.casefold()`, not `str.lower()`) or refuse it with exit 2.\n{case['config']}")
                self.assertEqual([IDS[0]], [a["id"] for a in report["advisories"]], f"the Finding is missing from the report:\n{case['config']}")
                kept += 1
                if self.h.config_file.exists():
                    received = tomllib.loads(self.h.config_file.read_text(encoding="utf-8"))
                    self.assertFalse(model_hides(received), "the scanner would receive a config that hides vulnerabilities (the script "
                                     "kept a spelling it did not recognise as `ignore`: read names with Unicode case folding "
                                     f"(`str.casefold()`), or refuse a name outside ASCII with exit 2):\n{self.h.config_file.read_text(encoding='utf-8')}"
                                     f"\nfrom:\n{case['config']}")
        self.assertGreater(refused + kept, 50)


if __name__ == "__main__":
    unittest.main()
