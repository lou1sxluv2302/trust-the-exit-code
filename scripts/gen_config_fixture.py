#!/usr/bin/env python3
"""Write tests/fixtures/osv_config_readings.json: which spellings of osv-scanner.toml the real osv-scanner honours.

tests/test_vuln_scan_config_readings.py holds the scan script (kit:vuln-scan, vuln_scan.py) to the scanner's own reading
of the config. Review found the root cause twice: the script compared table and key names with `str.lower()`, the scanner
folds case like Go's `strings.EqualFold` (U+017F, a long s, reads as `s`; U+212A, the Kelvin sign, as `k`), so
`[["PackageOverrideſ"]]` with `ignore = true` hid all 24 vulnerabilities of `urllib3==1.23` while the script said clean
(seen with osv-scanner 2.8.0). A rule written against the script's reading cannot catch that.

Per variant the fixture keeps the config text and what the scanner did with it: how many of the baseline's vulnerabilities
it hid (`hidden`), whether it failed outright (`scanner_error`), and whether the reading changes from run to run (`ambiguous`). The scanner runs only here, so the test
is stdlib only and offline. Every variant is a one-line change of a canonical config (case of a name, a fold partner, a
quoted or dotted key, an inline table, another value type, ...); the project is one `requirements.txt` with `urllib3==1.23`.

Usage:
  python scripts/gen_config_fixture.py            rewrite the fixture
  python scripts/gen_config_fixture.py --check    exit 1 when the fixture differs from what the scanner says now

Needs osv-scanner on PATH and network access to the OSV database; a missing scanner or an unreachable database exits 2
and names it. The reading depends on the scanner version, which the fixture records under "tool". The variant list lives
here (`variants()`); the test fails when the fixture's list differs from it, so refresh after editing it.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "osv_config_readings.json"
REQUIREMENTS = "urllib3==1.23\n"
VULN_ID = "PYSEC-2019-132"
LONG_S = "\u017f"  # folds to s under Go's EqualFold, as str.casefold() does; str.lower() leaves it
KELVIN = "\u212a"  # folds to k
DATE = "2999-01-01"  # an `effectiveUntil` that stays in the future, so a fixture check next year reads the same


class ToolMissing(Exception):
    pass


def q(key: str) -> str:
    """The key as TOML writes it: bare when it is ASCII letters, digits, - and _, else a basic string (a bare key outside ASCII is invalid TOML)."""
    return key if key and all(c.isascii() and (c.isalnum() or c in "-_") for c in key) else json.dumps(key, ensure_ascii=True)


def override(table: str = "PackageOverrides", ignore: str = "ignore = true", name: str = "name", eco: str = "ecosystem",
             pkg: str = "urllib3", ecosystem: str = "PyPI", extra: str = "") -> str:
    return f'[[{q(table)}]]\n{q(name)} = "{pkg}"\n{q(eco)} = "{ecosystem}"\n{ignore}\n{extra}'


def ignored(table: str = "IgnoredVulns", id_key: str = "id", reason: str = "reason", until: str = f"effectiveUntil = {DATE}",
            id_value: str = VULN_ID) -> str:
    return f'[[{q(table)}]]\n{q(id_key)} = "{id_value}"\n{q(reason)} = "x"\n{until}\n'


def variants() -> dict[str, str]:
    """name -> osv-scanner.toml text. The names say what differs from the canonical `po:canonical` / `iv:canonical`."""
    v: dict[str, str] = {}

    def add(name: str, text: str) -> None:
        assert name not in v, name
        v[name] = text

    # --- package override, ignore the whole package -------------------------------------------------------------------
    add("po:canonical", override())
    for table in ("packageoverrides", "PACKAGEOVERRIDES", "packageOverrides", "Packageoverrides", f"PackageOverride{LONG_S}",
                  f"Pac{KELVIN}ageOverrides", f"Pac{KELVIN}ageOverride{LONG_S}", f"packageoverride{LONG_S}", f"PACKAGEOVERRIDE{LONG_S}",
                  "Package Overrides", "PackageOverrides ", "PackageOverride", "PackageOverrides2", "Package_Overrides"):
        add(f"po:table={table!r}", override(table=table))
    for form in ('[["PackageOverrides"]]', "[['PackageOverrides']]", '[[ "PackageOverrides" ]]', "[[ PackageOverrides ]]",
                 f'[["PackageOverride{LONG_S}"]]', f"[['Pac{KELVIN}ageOverrides']]"):
        add(f"po:header={form}", f'{form}\nname = "urllib3"\necosystem = "PyPI"\nignore = true\n')
    for key in ("Ignore", "IGNORE", "iGnOrE", '"ignore"', "'ignore'", "ignore ", "ignored", "ignore_"):
        add(f"po:ignore-key={key!r}", override(ignore=f"{key} = true"))
    for value in ("false", '"true"', '"false"', "1", "0", "[true]", "{ x = true }", '""', "TRUE", "True"):
        add(f"po:ignore-value={value}", override(ignore=f"ignore = {value}"))
    for key in ("Name", "NAME", '"name"', "names", "packageName"):
        add(f"po:name-key={key!r}", override(name=key))
    for key in ("Ecosystem", "ECOSYSTEM", '"ecosystem"', f"ecoSystem", f"ecosy{LONG_S}tem", "ecosystems"):
        add(f"po:ecosystem-key={key!r}", override(eco=key))
    for pkg in ("URLLIB3", "Urllib3", "urllib3 ", "urllib-3", "urllib3==1.23", "urllib3*", "requests"):
        add(f"po:name-value={pkg!r}", override(pkg=pkg))
    for eco in ("pypi", "PYPI", "PyPi", "npm", "", "PyPI ", "Pypi"):
        add(f"po:ecosystem-value={eco!r}", override(ecosystem=eco))
    add("po:no-ecosystem", '[[PackageOverrides]]\nname = "urllib3"\nignore = true\n')
    add("po:no-name", '[[PackageOverrides]]\necosystem = "PyPI"\nignore = true\n')
    add("po:version-matching", override(extra='version = "1.23"\n'))
    add("po:version-other", override(extra='version = "1.24"\n'))
    add("po:group-key", override(extra='group = "x"\n'))
    add("po:reason-and-until", override(extra=f'reason = "x"\neffectiveUntil = {DATE}\n'))
    add("po:until-past", override(extra="effectiveUntil = 2020-01-01\n"))
    add("po:until-string", override(extra='effectiveUntil = "2999-01-01"\n'))
    add("po:until-datetime", override(extra="effectiveUntil = 2999-01-01T00:00:00Z\n"))
    add("po:ignoreuntil-past", override(extra="ignoreUntil = 2020-01-01\n"))
    # TOML spellings of the same entry
    add("po:inline-array", 'PackageOverrides = [{ name = "urllib3", ecosystem = "PyPI", ignore = true }]\n')
    add("po:inline-array-quoted-key", '"PackageOverrides" = [{ "name" = "urllib3", "ecosystem" = "PyPI", "ignore" = true }]\n')
    add("po:inline-array-fold", f'"PackageOverride{LONG_S}" = [{{ name = "urllib3", ecosystem = "PyPI", ignore = true }}]\n')
    add("po:dotted-key", 'PackageOverrides = [{ name = "urllib3", ecosystem = "PyPI", ignore = true }]\n[extra]\nignore = true\n')
    add("po:single-table", '[PackageOverrides]\nname = "urllib3"\necosystem = "PyPI"\nignore = true\n')
    add("po:single-inline-table", 'PackageOverrides = { name = "urllib3", ecosystem = "PyPI", ignore = true }\n')
    add("po:two-tables-first-false", '[[PackageOverrides]]\nname = "urllib3"\necosystem = "PyPI"\nignore = false\n\n' + override())
    add("po:duplicate-key-cases", '[[PackageOverrides]]\nname = "urllib3"\necosystem = "PyPI"\nignore = false\nIGNORE = true\n')
    add("po:duplicate-key-cases-reversed", '[[PackageOverrides]]\nname = "urllib3"\necosystem = "PyPI"\nIGNORE = true\nignore = false\n')
    add("po:duplicate-key-same-case", '[[PackageOverrides]]\nname = "urllib3"\necosystem = "PyPI"\nignore = true\nignore = true\n')
    add("po:both-tables-cases", override() + "\n" + override(table="packageoverrides", ignore="ignore = false"))
    add("po:other-table-between", override(table="packageoverrides", ignore="ignore = false") + "\n" + override(table=f"PackageOverride{LONG_S}"))
    # --- package override, ignore through the `vulnerability` table -----------------------------------------------------
    vuln = '[[PackageOverrides]]\nname = "urllib3"\necosystem = "PyPI"\n[PackageOverrides.vulnerability]\nignore = true\n'
    add("pv:canonical", vuln)
    for table in ("vulnerability", "Vulnerability", "VULNERABILITY", "vulnerabilities", "vulnerabilitY", '"vulnerability"'):
        add(f"pv:vuln-table={table}", vuln.replace("vulnerability", table))
    for key in ("Ignore", "IGNORE", '"ignore"'):
        add(f"pv:ignore-key={key}", vuln.replace("ignore = true", f"{key} = true"))
    add("pv:ignore-false", vuln.replace("true", "false"))
    add("pv:dotted", '[[PackageOverrides]]\nname = "urllib3"\necosystem = "PyPI"\nvulnerability.ignore = true\n')
    add("pv:dotted-fold-parent", f'[["PackageOverride{LONG_S}"]]\nname = "urllib3"\necosystem = "PyPI"\nvulnerability.ignore = true\n')
    add("pv:inline", '[[PackageOverrides]]\nname = "urllib3"\necosystem = "PyPI"\nvulnerability = { ignore = true }\n')
    add("pv:inline-case", '[[PackageOverrides]]\nname = "urllib3"\necosystem = "PyPI"\nVULNERABILITY = { IGNORE = true }\n')
    add("pv:fold-parent", vuln.replace("[[PackageOverrides]]", f'[["PackageOverride{LONG_S}"]]').replace("[PackageOverrides.", f'["PackageOverride{LONG_S}".'))
    add("pv:table-header-case", vuln.replace("[PackageOverrides.vulnerability]", "[packageoverrides.vulnerability]"))
    add("pv:with-reason", vuln + f'reason = "x"\neffectiveUntil = {DATE}\n')
    # --- IgnoredVulns --------------------------------------------------------------------------------------------------
    add("iv:canonical", ignored())
    for table in ("ignoredvulns", "IGNOREDVULNS", "ignoredVulns", f"IgnoredVuln{LONG_S}", f"ignoredvuln{LONG_S}", f"IGNOREDVULN{LONG_S}",
                  "IgnoredVuln", "Ignored Vulns", "IgnoredVulns ", "Ignored_Vulns"):
        add(f"iv:table={table!r}", ignored(table=table))
    for form in ('[["IgnoredVulns"]]', "[['IgnoredVulns']]", f'[["IgnoredVuln{LONG_S}"]]'):
        add(f"iv:header={form}", f'{form}\nid = "{VULN_ID}"\nreason = "x"\neffectiveUntil = {DATE}\n')
    for key in ("ID", "Id", '"id"', "ids", "identifier"):
        add(f"iv:id-key={key!r}", ignored(id_key=key))
    for key in ("Reason", "REASON", f"rea{LONG_S}on", f"REA{LONG_S}ON", "reasons"):
        add(f"iv:reason-key={key!r}", ignored(reason=key))
    for until in ("effectiveuntil", "EFFECTIVEUNTIL", "EffectiveUntil", "ignoreUntil", "ignoreuntil", "IgnoreUntil", "effective_until",
                  "effectiveUntilDate"):
        add(f"iv:until-key={until}", ignored(until=f"{until} = {DATE}"))
    add("iv:until-missing", ignored(until=""))
    add("iv:until-past", ignored(until="effectiveUntil = 2020-01-01"))
    add("iv:until-string", ignored(until='effectiveUntil = "2999-01-01"'))
    add("iv:until-datetime", ignored(until="effectiveUntil = 2999-01-01T00:00:00Z"))
    add("iv:until-far", ignored(until="effectiveUntil = 2999-01-01"))
    add("iv:ignoreuntil-past", ignored(until="ignoreUntil = 2020-01-01"))
    add("iv:ignoreuntil-far", ignored(until="ignoreUntil = 2999-01-01"))
    add("iv:no-reason", f'[[IgnoredVulns]]\nid = "{VULN_ID}"\neffectiveUntil = {DATE}\n')
    for value in ("pysec-2019-132", "PYSEC-2019-132 ", " PYSEC-2019-132", "CVE-2019-11324", "GHSA-mh33-7rrq-662w", "PYSEC-0000-0000"):
        add(f"iv:id-value={value!r}", ignored(id_value=value))
    add("iv:inline-array", f'IgnoredVulns = [{{ id = "{VULN_ID}", reason = "x", effectiveUntil = {DATE} }}]\n')
    add("iv:inline-array-quoted", f'"IgnoredVulns" = [{{ "id" = "{VULN_ID}", "reason" = "x", "effectiveUntil" = {DATE} }}]\n')
    add("iv:inline-array-fold", f'"IgnoredVuln{LONG_S}" = [{{ id = "{VULN_ID}", reason = "x", effectiveUntil = {DATE} }}]\n')
    add("iv:single-table", f'[IgnoredVulns]\nid = "{VULN_ID}"\nreason = "x"\neffectiveUntil = {DATE}\n')
    add("iv:duplicate-id-cases", f'[[IgnoredVulns]]\nid = "PYSEC-0000-0000"\nID = "{VULN_ID}"\nreason = "x"\neffectiveUntil = {DATE}\n')
    add("iv:duplicate-id-cases-reversed", f'[[IgnoredVulns]]\nID = "{VULN_ID}"\nid = "PYSEC-0000-0000"\nreason = "x"\neffectiveUntil = {DATE}\n')
    add("iv:two-tables-cases", ignored(id_value="PYSEC-0000-0000") + "\n" + ignored(table="ignoredvulns"))
    add("iv:two-tables-fold", ignored(id_value="PYSEC-0000-0000") + "\n" + ignored(table=f"IgnoredVuln{LONG_S}"))
    # --- comments, whitespace and encodings the scanner's TOML reader accepts ----------------------------------------------
    add("misc:comment-before", "# a comment\n" + override())
    add("misc:crlf", override().replace("\n", "\r\n"))
    add("misc:bom", "\ufeff" + override())
    add("misc:bare-cr-after-table", override().replace("]]\n", "]]\r", 1))
    add("misc:crlf-fold", override(table=f"PackageOverride{LONG_S}").replace("\n", "\r\n"))
    add("misc:tab-indent", override().replace("\nname", "\n\tname"))
    return v


def scanner_tool() -> str:
    found = os.environ.get("OSV_SCANNER") or shutil.which("osv-scanner")
    if not found:
        raise ToolMissing("osv-scanner is not on PATH (winget install Google.OSVScanner, scoop install osv-scanner, or brew install osv-scanner)")
    return found


def scan(tool: str, config: str | None) -> dict:
    """The scanner on a folder with one requirements.txt (and `config` as osv-scanner.toml, written as bytes): the ids
    of the vulnerabilities it reported, its exit code, whether it failed."""
    with tempfile.TemporaryDirectory(prefix="kit-osv-config-") as folder:
        root = Path(folder)
        (root / "requirements.txt").write_bytes(REQUIREMENTS.encode("ascii"))
        cmd = [tool, "scan", "-r", "--format", "json", str(root)]
        if config is not None:
            (root / "osv-scanner.toml").write_bytes(config.encode("utf-8"))
            cmd[-1:-1] = ["--config", str(root / "osv-scanner.toml")]
        done = subprocess.run(cmd, cwd=root, capture_output=True, timeout=300)
        try:
            data = json.loads(done.stdout)
            ids = sorted(vuln["id"] for result in data["results"] for pkg in result["packages"] for vuln in pkg["vulnerabilities"])
            return {"exit": done.returncode, "ids": ids, "scanner_error": done.returncode not in (0, 1)}
        except (ValueError, KeyError, TypeError):
            if config is None:
                raise ToolMissing(f"osv-scanner printed no report for the baseline (exit {done.returncode}; is the OSV database "
                                  f"reachable?): {done.stderr.decode('utf-8', 'replace')[-300:]}")
            return {"exit": done.returncode, "ids": [], "scanner_error": True}


# Variants with two spellings of one key or two tables of one kind: the scanner decodes them into a Go map and which one wins
# changes from run to run (seen with osv-scanner 2.8.0: the same file hid 24 vulnerabilities, then none, with the same inputs).
# A reading that is not repeatable cannot go in a fixture that `--check` compares, so these are recorded as `ambiguous`
# (the scanner may hide) with no count, and the test treats them as honoured.
AMBIGUOUS = ("duplicate", "two-tables", "both-tables", "other-table")


def build() -> dict:
    tool = scanner_tool()
    version = subprocess.run([tool, "--version"], capture_output=True, text=True).stdout.splitlines()[0].strip()
    baseline = scan(tool, None)
    if len(baseline["ids"]) < 20:
        raise ToolMissing(f"the baseline reported {len(baseline['ids'])} vulnerabilities for urllib3==1.23 (expected about 24)")
    if VULN_ID not in baseline["ids"]:
        raise ToolMissing(f"{VULN_ID} is not among the baseline's vulnerabilities")
    texts = variants()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = dict(zip(texts, pool.map(lambda name: scan(tool, texts[name]), texts)))
    cases = {}
    for name, text in sorted(texts.items()):
        got = results[name]
        if not got["scanner_error"]:
            assert not set(got["ids"]) - set(baseline["ids"]), name
        ambiguous = any(word in name for word in AMBIGUOUS)
        hidden = None if got["scanner_error"] or ambiguous else len(set(baseline["ids"]) - set(got["ids"]))
        cases[name] = {"config": text, "hidden": hidden, "ambiguous": ambiguous, "scanner_error": got["scanner_error"]}
    return {"tool": version, "package": "urllib3==1.23", "baseline": len(baseline["ids"]), "cases": cases}


def run_main(argv: list[str]) -> int:
    if set(argv) - {"--check"}:
        print(__doc__)
        return 2
    try:
        built = build()
    except ToolMissing as error:
        print(f"gen_config_fixture: cannot run: {error}", file=sys.stderr)
        return 2
    text = json.dumps(built, indent=1, sort_keys=True, ensure_ascii=True) + "\n"
    if "--check" in argv:
        same = FIXTURE.is_file() and FIXTURE.read_text(encoding="utf-8") == text
        print("fixture is current" if same else f"fixture differs from the scanner's readings: rerun without --check to refresh {FIXTURE}")
        return 0 if same else 1
    FIXTURE.write_text(text, encoding="utf-8", newline="\n")
    honoured = sum(1 for c in built["cases"].values() if c["hidden"] or (c["ambiguous"] and not c["scanner_error"]))
    print(f"wrote {FIXTURE.relative_to(ROOT)}: {len(built['cases'])} variants, {honoured} honoured, tool {built['tool']}")
    return 0


def main(argv: list[str]) -> int:
    try:
        if sys.stderr is None:  # print(file=None) would write the messages to stdout
            sys.stderr = open(os.devnull, "w", encoding="utf-8")
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):  # not None, and not a test's StringIO
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")
        return run_main(argv)
    except Exception as error:  # 1 means the fixture differs; anything unexpected is "could not run"
        print(f"gen_config_fixture: internal error: {type(error).__name__}: {' '.join(str(error).split())}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
