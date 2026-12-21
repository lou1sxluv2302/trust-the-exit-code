"""The merge gate must read a dependency file the way the real tool does: when it accepts a change, the tool's reading of
the new file differs from its reading of the old one only in versions.

Owner decision Q5 (2026-12-21): a pull request merged without a person may change only version numbers. Pass 4 of the
adversarial review found one root cause behind three bugs: the gate's own parser read a file differently from pip, npm
and uv (a comment line ending in a backslash joined to the next line by the gate, not by pip, hid `--index-url`; an npm
`resolved` or a uv wheel URL on the same host named another project; `left-1.0.1.tgz` read as a version and as a file by
npm). A rule written against the gate's reading cannot catch that. This test holds the gate to the tools' reading.

tests/fixtures/dependency_readings.json holds, per case (a base and a head text of one file, written in
scripts/gen_reading_fixture.py), what pip's requirements-file parser, npm-package-arg with pacote, and `uv sync
--frozen --offline` made of each text, versions left out. The tools run only in the generator, so this test is stdlib
only and offline. Per case the gate's `content_problems` is asked about the pair; an empty answer (it would merge) must
come with equal readings. Cases the gate refuses are not judged here: refusing more than needed is the gate's own tests'
business.

Check another version of the gate (for example the one before the fix):
    KIT_GATE_PATH=<path to a merge_gate.py> python -m unittest tests.test_gate_vs_tools
"""
from __future__ import annotations

# Rule (CLAUDE.md rules table):
# | The merge script reads a dependency file the way the real tool does (the gate's own parser once disagreed with pip, npm and uv): for every base/head pair in the fixture, when `content_problems` accepts it, the tool's reading of head differs from base only in versions. The tools are pip's requirements parser, npm-package-arg and pacote, and `uv sync --frozen --offline`, run once by the generator (needs pip, node with npm, uv; a missing one exits 2 naming it; `--check` compares the fixture with the tools now, local only), so the test is stdlib only and offline and needs no entry in `ALLOWED_SKIPS`. `KIT_GATE_PATH=<merge_gate.py>` swaps the gate: against 481f40b 15 of 284 cases fail (npm number parts of 17 digits 9, a `bin`, install script or `os` an npm entry gains 4, digits of another script 2), at HEAD none |
# `tests/test_gate_vs_tools.py`, `tests/fixtures/dependency_readings.json` from `scripts/gen_reading_fixture.py` (the test fails when the case lists drift) |

import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SKILL = ROOT / "plugins" / "kit" / "skills" / "vuln-scan"
FIXTURE = HERE / "fixtures" / "dependency_readings.json"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(SKILL))  # vuln_scan, the sibling script merge_gate imports from


def _load_gate():
    path = os.environ.get("KIT_GATE_PATH")
    if not path:
        import merge_gate
        return merge_gate
    spec = importlib.util.spec_from_file_location("merge_gate_under_test", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # NamedTuple and dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


gate = _load_gate()
DATA = json.loads(FIXTURE.read_text(encoding="utf-8"))
CASES: dict[str, dict] = DATA["cases"]

NPM_REGISTRY = "https://registry.npmjs.org"


def npm_lock_difference(base: dict, head: dict) -> str | None:
    """None when the head lock reads as the base's with other versions: an entry both have is read equal, an entry new to
    the head comes from its own place on the canonical registry (Q5 lets a new transitive package in), and an entry only the
    base has is gone (the version step checks what a removal does)."""
    if "error" in base or "error" in head:
        return None if base == head else f"base {base}, head {head}"
    for key, entry in head["entries"].items():
        old = base["entries"].get(key)
        if old is not None:
            if old != entry:
                return f"{key}: read as {old} before and {entry} after"
            continue
        name = entry["name"]
        canonical = ["remote", f"{NPM_REGISTRY}/{name}/-/{name.rsplit('/', 1)[-1]}-<v>.tgz"]
        if entry["resolved"] != canonical or entry["link"]:
            return f"{key}: a new entry read as {entry['resolved']}, the canonical reading is {canonical}"
    return None


def uv_difference(base: dict, head: dict) -> str | None:
    """None when uv reads the head as the base with other versions. A different package is a new entry (Q5 lets one in)
    when uv fetches it as its own project from the canonical file host."""
    if base == head:
        return None
    new, old = head["fetch"], base["fetch"]
    if "package" in new and "package" in old and new["package"] != old["package"]:
        canonical = (new["location"] == "https://files.pythonhosted.org/packages/<hash>" and new["file_project"] == new["package"]
                     and head["would_install"] == [new["package"]])
        if canonical:
            return None
    return f"base read as {json.dumps(base, sort_keys=True)}, head as {json.dumps(head, sort_keys=True)}"


def difference(case: dict) -> str | None:
    """Why the tool reads the head as more than a version change of the base; None when it does not."""
    old, new = case["base_reading"], case["head_reading"]
    if case["name"] == "package-lock.json":
        return npm_lock_difference(old, new)
    if case["name"] == "uv.lock":
        return uv_difference(old, new)
    return None if old == new else f"base read as {json.dumps(old, sort_keys=True)}, head as {json.dumps(new, sort_keys=True)}"


class GateAgreesWithToolsTest(unittest.TestCase):
    def test_accepted_pairs_differ_only_in_versions(self) -> None:
        for case_id, case in sorted(CASES.items()):
            with self.subTest(case=case_id):
                problems = gate.content_problems(case["name"], case["base"], case["head"])
                if problems:
                    continue
                why = difference(case)
                self.assertIsNone(why, f"the gate would merge {case_id} ({case['note'] or 'no past finding'}) but the tool reads it "
                                       f"as more than a version change: {why}")

    def test_the_proof_cases_exist_and_the_tools_read_them_differently(self) -> None:
        """Each past finding has cases, and for each the tool really reads the head differently: else the test above
        could not fail on the bug it was written for."""
        # V3 npm dist-tags, V4 pip archive extensions, V6 a uv root dependency; pass 6: P6F5 a number part npm cannot hold,
        # P6B a field of an unchanged npm entry that npm acts on (`bin`)
        tools = {"F1": {"pip"}, "F2": {"npm", "uv"}, "F5": {"pip", "npm"}, "V3": {"npm"}, "V4": {"pip"}, "V6": {"uv"}, "P6F5": {"npm"},
                 "P6B": {"npm"}}
        for note in tools:
            hits = {i: c for i, c in CASES.items() if c["note"] == note}
            self.assertGreaterEqual(len(hits), 1 if note == "V6" else 3, f"{note}: too few cases")
            for tool in tools[note]:
                differing = [i for i, c in hits.items() if c["tool"] == tool and difference(c)]
                self.assertTrue(differing, f"{note}: no {tool} case the tool reads as a change beyond versions")

    def test_the_gate_accepts_something_of_every_kind(self) -> None:
        """A gate that refuses everything would pass the test above; every kind needs a pair it merges."""
        merged = {c["name"] for c in CASES.values() if not gate.content_problems(c["name"], c["base"], c["head"])}
        for name in ("requirements.txt", "package.json", "package-lock.json", "uv.lock"):
            self.assertIn(name, merged, f"the gate refuses every {name} pair, so nothing here is checked for it")

    def test_a_byte_order_mark_the_tools_ignore_does_not_refuse_a_bump(self) -> None:
        """P6F7: pip and npm read a file that starts with a UTF-8 byte order mark as if it had none; the gate must too."""
        for case_id in ("pip:bom", "npm:bom", "npm:bom-both"):
            case = CASES[case_id]
            self.assertIsNone(difference(case), f"{case_id}: the tool no longer reads it as equal")
            self.assertEqual(gate.content_problems(case["name"], case["base"], case["head"]), [], case_id)

    def test_digits_of_another_script_are_refused_whatever_the_tools_make_of_them(self) -> None:
        for case_id, case in CASES.items():
            if case["note"] == "P6F6":
                with self.subTest(case=case_id):
                    self.assertTrue(gate.content_problems(case["name"], case["base"], case["head"]))

    def test_a_plain_version_bump_reads_equal(self) -> None:
        for case_id in ("pip:bump", "npm:spec:bump", "npm:bump", "uv:bump"):
            self.assertIsNone(difference(CASES[case_id]), case_id)


class VersionStepSeesTheSwapsTest(unittest.TestCase):
    """The differential test above judges `content_problems` only, which lets a canonical-registry package replace
    another one (uv:name-changed, npm:key-renamed: the tool reads a different package, and Q5 lets a new entry in). The
    version step must refuse them (Q6, 2026-12-21): the package the base had is gone from the head lockfile."""

    def scans(self, path: str, ecosystem: str, old: str, new: str) -> tuple[dict, dict]:
        pack = lambda name, version: {"packages": [{"path": path, "package": name, "version": version,  # noqa: E731
                                                    "ecosystem": ecosystem}], "advisories": []}
        return pack(old, "1.0.0"), pack(new, "1.0.1")

    def test_the_swap_cases_exist_and_only_the_version_step_refuses_the_npm_one(self) -> None:
        case = CASES["npm:key-renamed"]
        self.assertEqual(gate.content_problems(case["name"], case["base"], case["head"]), [], "npm:key-renamed")
        # Q8: the project's own entry of the uv.lock names the new package, so the content rules refuse that swap as well
        case = CASES["uv:name-changed"]
        self.assertTrue(any("the project's own entry" in p for p in gate.content_problems(case["name"], case["base"], case["head"])))

    def test_a_package_swapped_for_another_name_is_refused_by_the_version_step(self) -> None:
        for path, ecosystem in (("uv.lock", "PyPI"), ("package-lock.json", "npm")):
            with self.subTest(path=path):
                base, head = self.scans(path, ecosystem, "left", "evil")
                problems = gate.version_problems(base, head)
                self.assertTrue(any("left" in p and "not in the pull request" in p for p in problems), problems)


class FixtureTest(unittest.TestCase):
    def test_fixture_has_the_cases_the_generator_lists(self) -> None:
        import gen_reading_fixture
        wanted = {c["id"]: {k: c[k] for k in ("tool", "name", "base", "head", "note")} for c in gen_reading_fixture.CASES}
        have = {i: {k: c[k] for k in ("tool", "name", "base", "head", "note")} for i, c in CASES.items()}
        self.assertEqual(sorted(wanted), sorted(have), "the case list drifted: python scripts/gen_reading_fixture.py")
        for case_id, fields in wanted.items():
            self.assertEqual(fields, have[case_id], f"{case_id} drifted: python scripts/gen_reading_fixture.py")

    def test_fixture_records_the_tools(self) -> None:
        self.assertEqual({"pip", "node", "npm", "uv"}, set(DATA["tools"]))


if __name__ == "__main__":
    unittest.main()
