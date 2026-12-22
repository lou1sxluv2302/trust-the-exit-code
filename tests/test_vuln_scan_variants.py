"""Sibling input forms of vuln_scan.py's inputs: read like the canonical form or refuse, never a different verdict.

The rule and its history are in tests/input_variants.py. Three inputs of the scan script are read as text:

- V1 the root `osv-scanner.toml`, every file form of `input_variants.file_variants`: BOM and CRLF read like the plain
  file; every other form (bare CR, VT, FF, NEL, LS, UTF-16/32, Latin-1, NUL) is the documented not-scanned exit 2 (SKILL.md:
  "the config cannot be read"), or the canonical result; never other Findings, other `broken` entries or another exit code.
- V2 the fields of an Accepted finding: `accepted by <name>:` in other spellings, the date in other forms, the table and
  key names in other cases. A form is read as the canonical entry or reported in `broken` (exit 1 or 3 with the
  Finding kept); it never hides a Finding the canonical reading would not, and an `ignore` the scanner would honour is
  never passed to it.
- V3 the KEV cache and source files: the same CVE ids, or the file is unusable (download or `stale` or `missing`
  status, SKILL.md); never another id set used silently.

`KIT_VULN_SCAN_PATH=<vuln_scan.py>` runs another copy of the script (a parent commit's) to show the failures."""
from __future__ import annotations

import datetime
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import git_env  # noqa: E402
import input_variants  # noqa: E402
import stub_tools  # noqa: E402
import test_vuln_scan as base  # noqa: E402
from stub_tools import ScanHarness  # noqa: E402

if os.environ.get("KIT_VULN_SCAN_PATH"):
    stub_tools.SCRIPT = Path(os.environ["KIT_VULN_SCAN_PATH"])

KEV_SAMPLE = Path(__file__).resolve().parent / "fixtures/kev_sample.json"


def today() -> datetime.date:
    return datetime.datetime.now(datetime.timezone.utc).date()


def advisory_data() -> dict:
    pkg = base.package("a", "1.0.0", [base.group(["GHSA-aaaa-aaaa-aaaa"], ["CVE-2020-0001", "GHSA-aaaa-aaaa-aaaa"])])
    return {"results": [base.result("requirements.txt", [pkg])]}


def entry(id_: str = "CVE-2020-0001", reason: str = "accepted by Ada: not reachable",
          until: str | None = None) -> str:
    until = until if until is not None else str(today() + datetime.timedelta(days=30))
    return f'[[IgnoredVulns]]\nid = "{id_}"\nreason = "{reason}"\neffectiveUntil = {until}\n'


class ScanCase(unittest.TestCase):
    def setUp(self) -> None:
        self.h = ScanHarness()
        self.addCleanup(self.h.close)

    def scan_bytes(self, config: bytes | None, data: dict | None = None) -> tuple[int, dict | str]:
        """(exit code, the --json report or the stderr when stdout is not JSON)."""
        path = self.h.repo / "osv-scanner.toml"
        path.unlink(missing_ok=True)
        if config is not None:
            path.write_bytes(config)
        data = advisory_data() if data is None else data
        r = self.h.run_scan(data, 1, "--json", env={"VULN_SCAN_KEV_SOURCE": str(self.h.stubs / "none.json")})
        try:
            return r.returncode, json.loads(r.stdout)
        except ValueError:
            return r.returncode, r.stderr + r.stdout

    def received_config(self) -> str:
        return self.h.config_file.read_text(encoding="utf-8")


class ConfigFileFormsTest(ScanCase):
    """V1"""

    def check(self, text: str) -> int:
        canonical = self.scan_bytes(text.encode("utf-8"))
        count = 0
        for label, data, readable in input_variants.file_variants(text):
            got = self.scan_bytes(data)
            count += 1
            if readable:
                self.assertEqual(got, canonical, f"a readable form read as something else: {label}")
            elif got[0] != 2 and got != canonical:
                self.fail(f"read as something else, not refused (exit 2): {label}\ncanonical {canonical!r}\nvariant   {got!r}")
        return count

    def test_a_valid_accepted_finding_in_every_file_form(self) -> None:
        text = "# Chủ sở hữu: Ada\n" + entry(reason="accepted by Ada: không tới được")
        canonical = self.scan_bytes(text.encode("utf-8"))
        self.assertEqual((canonical[0], canonical[1]["status"]), (0, "clean"), canonical)
        self.assertGreaterEqual(self.check(text), 25)

    def test_a_broken_accepted_finding_in_every_file_form(self) -> None:
        text = "# Chủ sở hữu: Ada\n" + entry(until=str(today() - datetime.timedelta(days=1)))
        canonical = self.scan_bytes(text.encode("utf-8"))
        self.assertEqual((canonical[0], len(canonical[1]["broken"])), (1, 1), canonical)
        self.check(text)

    def test_a_config_with_an_ignore_override_in_every_file_form(self) -> None:
        text = '# Chủ sở hữu: Ada\n[[PackageOverrides]]\nname = "a"\necosystem = "PyPI"\nignore = true\n'
        canonical = self.scan_bytes(text.encode("utf-8"))
        self.assertEqual(len(canonical[1]["broken"]), 1, canonical)
        self.check(text)

    def test_the_scanner_never_receives_an_ignore_in_any_file_form_that_is_read(self) -> None:
        text = "# Chủ sở hữu: Ada\n" + entry() + '[[PackageOverrides]]\nname = "a"\nignore = true\n'
        for label, data, _ in input_variants.file_variants(text):
            self.h.config_file.unlink(missing_ok=True)
            code, _ = self.scan_bytes(data)
            if self.h.config_file.exists():
                received = self.received_config()
                self.assertNotIn("IgnoredVulns", received, label)
                self.assertNotIn("ignore", received.replace("IgnoredVulns", ""), label)


class AcceptedEntryFormsTest(ScanCase):
    """V2: many entries in one config, each with its own id and package, so one scan judges a whole matrix."""

    SPACES = [chr(c) for c in range(0x3001) if chr(c).isspace() and chr(c) not in "\n\r\x0b\x0c\x1c\x1d\x1e\x1f\x85\u2028\u2029"]  # line breaks: the whole file is refused (V1)

    def batch(self, entries: list[tuple[str, str, str]]) -> dict[str, bool]:
        """entries: (label, reason, effectiveUntil as TOML text). label -> True when the entry hid its Finding; every
        entry that did not must be in `broken`, with the Finding kept."""
        toml, packages = "", []
        for i, (label, reason, until) in enumerate(entries):
            id_ = f"CVE-2020-{1000 + i}"
            toml += entry(id_, reason.replace("\\", "\\\\").replace('"', '\\"'), until)
            ids = [f"GHSA-aaaa-aaaa-{i:04x}", id_]
            packages.append(base.package(f"p{i}", "1.0.0", [base.group(ids, ids)]))
        code, report = self.scan_bytes(toml.encode("utf-8"), {"results": [base.result("requirements.txt", packages)]})
        self.assertIsInstance(report, dict, report)
        left = {a["id"] for a in report["advisories"]}
        reported = [b["id"] for b in report["broken"]]
        out = {}
        for i, (label, _, _) in enumerate(entries):
            id_ = f"CVE-2020-{1000 + i}"
            kept = f"GHSA-aaaa-aaaa-{i:04x}" in left
            self.assertEqual(kept, id_ in reported, f"{label}: the Finding is {'kept' if kept else 'hidden'} but the entry is "
                             f"{'reported' if id_ in reported else 'not reported'}")
            out[label] = not kept
        return out

    def test_reason_spellings_are_read_like_the_canonical_one_or_reported(self) -> None:
        names = ["Ada", "Ada Lovelace", "ada@example.com", "\u00c1d\u00e1", "A.", "x:y"]
        shapes = ["accepted by {n}: why", "Accepted by {n}: why", "ACCEPTED BY {n}: why", "accepted  by {n}: why",
                  " accepted by {n}: why", "accepted by {n} : why", "accepted by {n}:why", "accepted by\t{n}: why",
                  "accepted by {n}\u00a0: why"]
        entries = [(f"{shape!r} {n!r}", shape.format(n=n), "2099-01-01") for shape in shapes for n in names]
        until = str(today() + datetime.timedelta(days=30))
        entries = [(label, reason, until) for label, reason, _ in entries]
        for s in self.SPACES:
            for shape in ("accepted{s}by Ada: why", "accepted by{s}Ada: why", "accepted by {s}Ada: why", "{s}accepted by Ada: why",
                          "accepted by Ada{s}: why", "accepted by Ada:{s}why"):
                entries.append((shape.replace("{s}", f"U+{ord(s):04X}"), shape.format(s=s), until))
        for reason in ("accepted by \u200bAda: why", "accepted\u200bby Ada: why", "accepted by Ada\uff1a why",
                       "accepted by \u200b: why"):
            entries.append((ascii(reason), reason, until))
        self.batch(entries)  # a hidden Finding or a reported entry; the check is that none is silent

    def test_a_reason_without_a_name_hides_nothing_in_any_space(self) -> None:
        until = str(today() + datetime.timedelta(days=30))
        result = self.batch([(f"U+{ord(s):04X}", f"accepted by {s}: why", until) for s in self.SPACES])
        self.assertEqual([k for k, hidden in result.items() if hidden], [])

    def test_every_date_form_is_read_as_its_day_or_reported(self) -> None:
        d = today()

        def forms(day: datetime.date) -> list[str]:
            s, iso = str(day), day.isocalendar()
            return [s, f'"{s}"', f"'{s}'", f'"{s} "', f'" {s}"', f'"{s}\u00a0"', f'"{s.replace("-", "")}"', f"{s}T00:00:00",
                    f"{s}T00:00:00Z", f"{s} 00:00:00", f'"{s}T00:00:00Z"', f'"{s}T00:00:00z"', f'"{s}T00:00:00 +00:00"',
                    f'"{s}T"', f'"{iso.year}-W{iso.week:02d}-{iso.weekday}"', f'"{day.year}-{day.timetuple().tm_yday:03d}"',
                    f"{s}T12:00:00", f'"{s}T12:00:00.5"', f'"{s.replace("-", chr(0x2011))}"', f'"{s}\\n"', f'"{s} extra"',
                    f'"\\t{s}"', f'"{day.year}-{day.month}-{day.day}"', f'"{s}T23:59:59-12:00"', f'"{s}T00:00:00+14:00"']

        inside = self.batch([(u, "accepted by Ada: why", u) for u in forms(d + datetime.timedelta(days=30))])
        self.assertTrue(any(inside.values()), "no form of an in-window date is accepted")
        for offset in (-1, -30, 91, 365):
            outside = self.batch([(u, "accepted by Ada: why", u) for u in forms(d + datetime.timedelta(days=offset))])
            wrong = [u for u, hidden in outside.items() if hidden]
            # the +/- 12h and 14h forms may move the UTC day by one: only a day two or more away must be refused
            wrong = [u for u in wrong if "-12:00" not in u and "+14:00" not in u]
            self.assertEqual(wrong, [], f"{offset} days away, read as inside the window")

    def test_a_time_zone_moves_the_utc_day(self) -> None:
        d = today()
        one = datetime.timedelta(days=1)
        result = self.batch([
            ("today +02:00 is yesterday in UTC", "accepted by Ada: x", f"{d}T00:30:00+02:00"),
            ("yesterday -05:00 is today in UTC", "accepted by Ada: x", f"{d - one}T23:00:00-05:00"),
            ("30 days +02:00", "accepted by Ada: x", f"{d + 30 * one}T00:30:00+02:00"),
            ("90 days away", "accepted by Ada: x", f"{d + 90 * one}"),
            ("91 days away -02:00 is 90 in UTC", "accepted by Ada: x", f"{d + 91 * one}T00:30:00+02:00"),
            ("92 days away -02:00 is 91 in UTC", "accepted by Ada: x", f"{d + 92 * one}T00:30:00+02:00"),
        ])
        self.assertEqual(result, {"today +02:00 is yesterday in UTC": False, "yesterday -05:00 is today in UTC": True,
                                  "30 days +02:00": True, "90 days away": True,
                                  "91 days away -02:00 is 90 in UTC": True, "92 days away -02:00 is 91 in UTC": False})

    def test_a_non_date_effective_until_is_reported(self) -> None:
        result = self.batch([(u, "accepted by Ada: x", u) for u in
                             ("12:00:00", "20", "true", "[]", "{}", '"soon"', '""', "1e3", "inf", "nan")])
        self.assertEqual([k for k, hidden in result.items() if hidden], [])

    def test_table_and_key_names_in_another_case_are_read_like_the_canonical_ones_or_reported(self) -> None:
        # osv-scanner reads names case-insensitively, so a name in another case is a form it would honour: this script
        # reads it too, or says the entry is broken; a Finding is never hidden without a report
        good = entry()
        forms = [good.replace("IgnoredVulns", n) for n in ("ignoredvulns", "IGNOREDVULNS", "ignoredVulns", "Ignoredvulns")]
        for original, others in (("id", ("ID", "Id")), ("reason", ("Reason", "REASON")),
                                 ("effectiveUntil", ("effectiveuntil", "EffectiveUntil", "EFFECTIVEUNTIL"))):
            forms += [good.replace(f"\n{original} =", f"\n{other} =", 1) for other in others]
        for toml in forms:
            code, report = self.scan_bytes(toml.encode("utf-8"))
            self.assertIsInstance(report, dict, report)
            hidden = not report["advisories"]
            self.assertEqual(hidden, not report["broken"], f"hidden={hidden}, broken={report['broken']}:\n{toml}")

    def test_an_ignore_in_another_case_is_never_passed_to_the_scanner(self) -> None:
        cases = [
            '[[packageoverrides]]\nname = "a"\necosystem = "PyPI"\nignore = true\n',
            '[[PACKAGEOVERRIDES]]\nname = "a"\nignore = true\n',
            '[[PackageOverrides]]\nname = "a"\nIgnore = true\n',
            '[[PackageOverrides]]\nname = "a"\nIGNORE = true\n',
            '[[PackageOverrides]]\nname = "a"\n[PackageOverrides.vulnerability]\nIgnore = true\n',
            '[[PackageOverrides]]\nname = "a"\n[PackageOverrides.Vulnerability]\nignore = true\n',
            '[[PackageOverrides]]\nname = "a"\nvulnerability = {ignore = true}\n',
            '[[PackageOverrides]]\nname = "a"\nVulnerability = {IGNORE = true}\n',
        ]
        for toml in cases:
            self.h.config_file.unlink(missing_ok=True)
            code, report = self.scan_bytes(toml.encode("utf-8"))
            received = self.received_config() if self.h.config_file.exists() else ""
            self.assertNotIn("ignore", received.lower().replace("ignoredvulns", ""),
                             f"the scanner received an ignore:\n{toml}\n{received}")
            if code != 2:
                self.assertEqual(len(report["broken"]), 1, f"an ignore is not reported:\n{toml}")

    def test_an_ignored_vulns_table_in_another_case_is_never_passed_to_the_scanner(self) -> None:
        for name in ("ignoredvulns", "IGNOREDVULNS", "ignoredVulns"):
            self.h.config_file.unlink(missing_ok=True)
            self.scan_bytes(entry().replace("IgnoredVulns", name).encode("utf-8"))
            received = self.received_config() if self.h.config_file.exists() else ""
            self.assertNotIn("ignoredvulns", received.lower(), name)


    def test_a_non_ascii_table_or_key_name_is_not_read(self) -> None:
        # vuln-toml-unicode-casefold (review of ef5b5ba): osv-scanner folds names like Go's EqualFold, so U+017F (long s)
        # reads as s and U+212A (Kelvin) as k; str.lower() leaves both alone, so `[["PackageOverride\u017f"]]` with
        # `ignore = true` reached the scanner and hid every vulnerability (osv-scanner 2.8.0, 24 to 0) while the report said
        # clean. Fail closed: any non-ASCII table or key name, at any depth, is exit 2, never read or passed on.
        override = '[[PackageOverrides]]\nname = "a"\necosystem = "PyPI"\nignore = true\n'
        cases = [override.replace("[[PackageOverrides]]", '[["PackageOverride\u017f"]]'),
                 override.replace("[[PackageOverrides]]", '[["Pac\u212aageOverrides"]]'),
                 override.replace("ignore = true", '"\u0130gnore" = true'),
                 override.replace("ignore = true", 'vulnerability = {"\u0131gnore" = true}'),
                 entry().replace("[[IgnoredVulns]]", '[["IgnoredVuln\u017f"]]'),
                 entry().replace("\nreason =", '\n"rea\u017fon" =', 1)]
        for toml in cases:
            with self.subTest(toml=toml):
                self.h.config_file.unlink(missing_ok=True)
                code, report = self.scan_bytes(toml.encode("utf-8"))
                self.assertEqual(2, code, f"a non-ASCII name was read:\n{toml}\n{report!r}")
                self.assertFalse(self.h.config_file.exists(), "a config was passed to the scanner")

    def test_a_bare_cr_is_not_read_as_a_line_end(self) -> None:
        # vuln-toml-bare-cr-claim (review of ef5b5ba): read_text translated a bare CR to LF before the check, so the
        # documented exit 2 never happened
        code, report = self.scan_bytes(b"# note\r" + entry().encode("utf-8"))
        self.assertEqual(2, code, report)


class NestedConfigNameTest(ScanCase):
    """vuln-nested-config-filename-case (review of ce6b0df): a config below the root named in another case is opened by
    osv-scanner on a case-insensitive file system (Windows, macOS by default): `sub/OSV-Scanner.toml` with an ignore
    override hid all 12 Findings of urllib3==1.23 (osv-scanner 2.8.0) while the script, matching the exact name, said
    clean. Every spelling a case-insensitive lookup could match is refused like the exact name (exit 2)."""

    def test_a_config_below_the_root_in_any_case_is_refused(self) -> None:
        override = '[[PackageOverrides]]\nname = "a"\necosystem = "PyPI"\nignore = true\n'
        for name in ("osv-scanner.toml", "OSV-Scanner.toml", "OSV-SCANNER.TOML", "Osv-Scanner.Toml", "osv-\u017fcanner.toml"):
            with self.subTest(name=name):
                folder = self.h.repo / "sub"
                folder.mkdir(exist_ok=True)
                for old in folder.iterdir():
                    old.unlink()
                (folder / name).write_text(override, encoding="utf-8")
                code, report = self.scan_bytes(None)
                self.assertEqual(2, code, f"{name}: {report!r}")


class NodeModulesConfigTest(ScanCase):
    """vuln-nested-config-node-modules (reviews of 31de1fe and 7df5763): the walk for configs below the root skipped
    node_modules, then skipped it when `git check-ignore` said so; but osv-scanner 2.8.0 reads a config in a node_modules
    that only `.git/info/exclude` or `core.excludesFile` ignores (git: ignored, scanner: read), and it hid all 12 Findings
    of urllib3==1.23 while the script said clean. Fail closed (owner, 2026-12-22): node_modules is always walked, so a config
    there is exit 2 whatever ignores the folder (a package that ships one makes the scan "not scanned" until it is gone)."""

    def write(self) -> None:
        folder = self.h.repo / "node_modules" / "x"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "osv-scanner.toml").write_text('[[PackageOverrides]]\nname = "a"\nignore = true\n', encoding="utf-8")

    def test_a_config_in_node_modules_is_refused_whatever_ignores_it(self) -> None:
        self.write()
        code, report = self.scan_bytes(None)  # no repository
        self.assertEqual(2, code, report)
        git_env.run_git("init", "-q", cwd=self.h.repo, check=True, capture_output=True)
        excludes = self.h.repo.parent / "global-excludes"
        excludes.write_text("node_modules/\n", encoding="utf-8")
        cases = [("no ignore", lambda: None),
                 (".git/info/exclude", lambda: (self.h.repo / ".git" / "info").mkdir(exist_ok=True)
                  or (self.h.repo / ".git" / "info" / "exclude").write_text("node_modules/\n", encoding="utf-8")),
                 ("core.excludesFile", lambda: git_env.run_git("config", "core.excludesFile", str(excludes), cwd=self.h.repo,
                                                               check=True, capture_output=True)),
                 (".gitignore", lambda: (self.h.repo / ".gitignore").write_text("node_modules/\n", encoding="utf-8"))]
        for label, add in cases:  # cumulative: each case adds one more source that ignores the folder
            with self.subTest(ignored_by=label):
                add()
                code, report = self.scan_bytes(None)
                self.assertEqual(2, code, report)


class WalkLayoutProcessTest(ScanCase):
    """vuln-nested-config-walk-layouts (review of 72a8867, left open in 0.9.1): osv-scanner 2.8.0 reads a config in a folder
    named `.git` below the root and in the root's own `.git` (`node_modules/x/.git/osv-scanner.toml` hid urllib3's Findings
    while the script said clean) and does not follow a directory junction (npm makes one per `file:` dependency; Python's
    `os.walk` does, so a repo with a root config and a junction back to it was refused with 63 configs). The layouts and the
    scanner's readings are in tests/test_vuln_scan_layouts.py; this runs the script as a process on two of them."""

    CONFIG = '[[PackageOverrides]]\nname = "a"\necosystem = "PyPI"\nignore = true\n'

    def test_a_config_in_a_folder_named_dot_git_is_refused(self) -> None:
        for folder in ("sub/.git", "node_modules/x/.git", ".git"):
            with self.subTest(folder=folder):
                path = self.h.repo / folder
                path.mkdir(parents=True, exist_ok=True)
                (path / "osv-scanner.toml").write_text(self.CONFIG, encoding="utf-8")
                code, report = self.scan_bytes(None)
                self.assertEqual(2, code, report)
                self.assertIn("osv-scanner.toml", report if isinstance(report, str) else json.dumps(report))
                (path / "osv-scanner.toml").unlink()

    @unittest.skipUnless(sys.platform == "win32", "directory junctions are Windows-only")
    def test_a_junction_back_to_the_root_is_not_walked(self) -> None:
        (self.h.repo / "osv-scanner.toml").write_text(entry(), encoding="utf-8")
        loop = self.h.repo / "examples" / "app" / "node_modules" / "pkg"
        loop.parent.mkdir(parents=True)
        subprocess.run(["cmd", "/c", "mklink", "/J", str(loop), str(self.h.repo)], capture_output=True, check=True)
        try:
            code, report = self.scan_bytes((self.h.repo / "osv-scanner.toml").read_bytes())
        finally:
            os.rmdir(loop)
        self.assertIn(code, (0, 1, 3), report)  # not 2: the one config is the root's own


class TextReportEncodingTest(ScanCase):
    def test_the_text_report_is_printed_on_a_cp1252_pipe(self) -> None:
        # vuln-text-report-cp1252 (review of ce6b0df): a broken entry whose text cp1252 cannot write (a Vietnamese date)
        # crashed the text report: "not scanned" (exit 2) and no Findings shown, though the scan ran
        (self.h.repo / "osv-scanner.toml").write_text(entry(until='"\u0111\u1ebfn 15/1"'), encoding="utf-8")
        r = self.h.run_scan(advisory_data(), 1, env={"PYTHONUTF8": "0", "PYTHONIOENCODING": "cp1252",
                                                     "VULN_SCAN_KEV_SOURCE": str(self.h.stubs / "none.json")})
        self.assertEqual(1, r.returncode, r.stderr)
        self.assertIn("GHSA-aaaa-aaaa-aaaa", r.stdout)
        self.assertNotIn("internal error", r.stderr)


class MissingStderrTest(ScanCase):
    def test_findings_with_no_stderr_are_one_json_object_and_exit_1(self) -> None:
        # vuln-stderr-none-printed-result (review of 7df5763): emit wrote stdout, then raised on sys.stderr None before the
        # result counted as printed; the catch-all's print(file=None) went to stdout: a second object, exit 2
        wrapper = self.h.stubs / "no_stderr.py"
        target = Path(stub_tools.SCRIPT).resolve()
        wrapper.write_text(f"import runpy, sys\nsys.stderr = None\nsys.argv = [{str(target)!r}] + sys.argv[1:]\n"
                           f"runpy.run_path({str(target)!r}, run_name='__main__')\n", encoding="utf-8")
        saved, stub_tools.SCRIPT = stub_tools.SCRIPT, wrapper
        try:
            r = self.h.run_scan(advisory_data(), 1, "--json", "--force", env={"VULN_SCAN_KEV_SOURCE": str(self.h.stubs / "none.json")})
        finally:
            stub_tools.SCRIPT = saved
        self.assertEqual(1, r.returncode, r.stdout[-600:])
        self.assertEqual("findings", json.loads(r.stdout)["status"])


class KevFileFormsTest(ScanCase):
    """V3"""

    KEV_TEXT = json.dumps({"title": "Danh mục", "vulnerabilities": [
        {"cveID": "CVE-2018-18074", "vendorProject": "Python Ê"}, {"cveID": "cve-2099-0001"}]}, indent=2,
        ensure_ascii=False) + "\n"

    def report(self, cache: bytes | None, source: bytes | None, ids=("GHSA-aaaa-aaaa-aaaa", "CVE-2018-18074")) -> dict:
        cache_path, source_path = self.h.stubs / "kev-cache.json", self.h.stubs / "kev-source.json"
        for path, content in ((cache_path, cache), (source_path, source)):
            path.unlink(missing_ok=True)
            if content is not None:
                path.write_bytes(content)
        grp = {"ids": list(ids), "aliases": list(ids), "max_severity": "3.0"}
        data = {"results": [base.result("requirements.txt", [base.package("a", "1.0.0", [grp])])]}
        r = self.h.run_scan(data, 1, "--json", env={"VULN_SCAN_KEV_SOURCE": str(source_path),
                                                    "VULN_SCAN_KEV_CACHE": str(cache_path)})
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def verdict(self, report: dict) -> tuple:
        adv = report["advisories"][0]
        return adv["kev"], adv["urgency"]

    def test_a_cache_file_in_every_form_gives_the_same_ids_or_is_not_used(self) -> None:
        canonical = self.verdict(self.report(self.KEV_TEXT.encode("utf-8"), None))
        self.assertEqual(canonical, (True, "urgent"))
        good_source = self.KEV_TEXT.encode("utf-8")
        for label, data, readable in input_variants.file_variants(self.KEV_TEXT):
            # (a) a good source behind it: the verdict is the canonical one whether the cache or the download served it
            self.assertEqual(self.verdict(self.report(data, good_source)), canonical, f"cache {label}")
            # (b) no source: the cache serves the canonical ids or the data is missing (kev null), never other ids
            report = self.report(data, None)
            got = self.verdict(report)
            if readable:
                self.assertEqual(got, canonical, f"cache {label}")
            else:
                self.assertIn(got, [canonical, (None, "normal")], f"cache {label}: {report['kev']}")
                self.assertIn(report["kev"]["status"], ["fresh", "missing"], label)

    def test_a_source_file_in_every_form_gives_the_same_ids_or_is_missing(self) -> None:
        canonical = self.verdict(self.report(None, self.KEV_TEXT.encode("utf-8")))
        for label, data, readable in input_variants.file_variants(self.KEV_TEXT):
            report = self.report(None, data)
            got = self.verdict(report)
            if readable:
                self.assertEqual(got, canonical, f"source {label}")
            else:
                self.assertIn(got, [canonical, (None, "normal")], f"source {label}: {report['kev']}")

    def test_a_catalog_with_a_different_id_set_is_not_read_as_the_canonical_one(self) -> None:
        # the matrix above compares with the plain file; this pins that the plain file's ids are the ones asked for
        other = self.KEV_TEXT.replace("CVE-2018-18074", "CVE-2018-99999")
        self.assertEqual(self.verdict(self.report(None, other.encode("utf-8"))), (False, "normal"))


if __name__ == "__main__":
    unittest.main()
