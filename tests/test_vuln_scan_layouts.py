"""`nested_configs` (kit:vuln-scan, vuln_scan.py) must name every osv-scanner.toml the real osv-scanner loads below the root.

The kit's model of which folders the scanner walks disagreed with the scanner three times in the 0.9.1 review: a nested
`OSV-Scanner.toml` in another case (loaded on a case-insensitive file system, missed: 2dd6a83), a node_modules that only
`.git/info/exclude` or `core.excludesFile` ignores (git says ignored, the scanner reads it, 12 Findings hidden while the
script said clean: 72a8867), and two found afterwards: a folder named `.git` (the scanner reads configs and lockfiles in it,
the walk skipped it) and directory junctions (Python's `os.walk` follows them, the scanner does not, so the script reported
"not scanned" for configs the scanner never reads). A test written against the script's own model of the walk cannot catch
that, so this one is held to the scanner's.

tests/fixtures/osv_layout_readings.json holds per layout (a spec of files, git ignore setup and links) the configs the
real osv-scanner 2.8.0 loaded and the lockfiles it scanned (scripts/gen_layout_fixture.py runs the scanner; this test is
stdlib only and offline). For each layout it builds the same tree and asserts:

- every config the scanner loaded, the root's own aside, is in `nested_configs` (a miss means a config could hide a Finding
  while the script says clean);
- every config `nested_configs` reports that the scanner did not load is in OVER_REFUSALS below with a reason (a new one
  fails, and so does an entry that is no longer true): the script then refuses ("not scanned") a scan the scanner would have
  run without that file.

Layouts with a junction are built on Windows only, symbolic links where the account may make one. The fixture was recorded
on Windows; a symbolic link layout has no recorded reading (the account lacked the privilege), so for those the test checks
only that the walk ends and reports no config through a link (an Inference about the scanner, not a measurement).

Check another copy of the script (a parent commit's) to see the failures:
    KIT_VULN_SCAN_PATH=<path to a vuln_scan.py> python -m unittest tests.test_vuln_scan_layouts
"""
from __future__ import annotations

# Rule (CLAUDE.md rules table): the vuln-scan script names every nested osv-scanner.toml the real osv-scanner loads; fixture
# tests/fixtures/osv_layout_readings.json from scripts/gen_layout_fixture.py (needs osv-scanner and the OSV database).

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "scripts"))
import gen_layout_fixture as gen  # noqa: E402
import stub_tools  # noqa: E402

SCRIPT = Path(os.environ.get("KIT_VULN_SCAN_PATH") or stub_tools.SCRIPT)
FIXTURE = HERE / "fixtures/osv_layout_readings.json"
DATA = json.loads(FIXTURE.read_text(encoding="utf-8"))
CASES: dict[str, dict] = DATA["cases"]

# Layout -> configs `nested_configs` reports and the scanner did not load, each with the reason it is accepted. The script
# refuses these scans (exit 2, "not scanned") though the scanner would have run without the file: the price of failing closed.
OVER_REFUSALS: dict[str, dict[str, str]] = {
    "config-without-lockfile": {"sub/osv-scanner.toml": "the scanner loads a config only for a folder it scans a lockfile in; the script cannot know which "
                                "folders the next scan finds a lockfile in (one added later would load it), so it refuses the file"},
    "node-modules-gitignore-root": {"node_modules/x/osv-scanner.toml": "a .gitignore'd node_modules is skipped by the scanner, but the script does not "
                                    "trust git's ignore state (.git/info/exclude and core.excludesFile do not skip it); owner, 2026-12-22"},
    "node-modules-gitignore-glob": {"node_modules/x/osv-scanner.toml": "same: ignored by `**/node_modules` in the root .gitignore, still refused"},
    "node-modules-gitignore-nested": {"sub/node_modules/x/osv-scanner.toml": "same: ignored by a nested .gitignore, still refused"},
    "node-modules-gitignore-star": {"node_modules/x/osv-scanner.toml": "same: a `*` .gitignore leaves the scanner nothing to scan (exit 128), the script refuses the file"},
}


def load_script():
    spec = importlib.util.spec_from_file_location("vuln_scan_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VULN_SCAN = load_script()


def kit_reading(case_name: str) -> tuple[set[str], set[str]]:
    """(configs `nested_configs` names, configs the scanner loaded other than the root's own), both case-folded: the scanner
    prints the name a case-insensitive file system holds, `OSV-Scanner.toml` as `osv-scanner.toml`."""
    case = CASES[case_name]
    with tempfile.TemporaryDirectory(prefix="kit-layout-test-") as folder:
        container = Path(folder).resolve()
        reason = gen.build_tree(container, case["spec"])
        try:
            if reason:
                raise unittest.SkipTest(reason)
            kit = {p.casefold() for p in VULN_SCAN.nested_configs(container / "repo")}
        finally:
            for link in case["spec"].get("links", []):  # a junction or link goes first: removing the folder must not follow it
                path = container / link["path"]
                if path.is_dir() or path.is_symlink():
                    try:
                        os.rmdir(path)
                    except OSError:
                        os.unlink(path)
    loaded = {p.casefold() for p in case.get("loaded", []) if p.casefold() != VULN_SCAN.CONFIG_NAME.casefold()}
    return kit, loaded


def layouts(kind: str | None) -> list[str]:
    """Layout names whose links are all of `kind` (None: no links); symbolic link layouts have no reading (`not_run`)."""
    out = []
    for name, case in sorted(CASES.items()):
        kinds = {link["kind"] for link in case["spec"].get("links", [])}
        if (kind is None and not kinds) or (kind is not None and kinds == {kind}):
            out.append(name)
    return out


class FixtureTest(unittest.TestCase):
    def test_the_fixture_lists_the_layouts_the_generator_builds(self) -> None:
        self.assertEqual(sorted(gen.layouts()), sorted(CASES), "refresh the fixture: python scripts/gen_layout_fixture.py")
        for name, spec in gen.layouts().items():
            self.assertEqual(spec, CASES[name]["spec"], f"layout {name} differs from the generator's: refresh the fixture")

    def test_the_fixture_holds_what_the_scanner_does_that_the_walk_must_know(self) -> None:
        """Facts of osv-scanner 2.8.0 (Windows) the fix rests on: if one fails the fixture was refreshed against another scanner."""
        loaded = {name: set(case.get("loaded", [])) for name, case in CASES.items()}
        self.assertIn("osv-scanner version: 2.8.0", DATA["tool"])
        self.assertEqual({"node_modules/x/osv-scanner.toml"}, loaded["node-modules-info-exclude"])
        self.assertEqual({"node_modules/x/osv-scanner.toml"}, loaded["node-modules-excludes-file"])
        self.assertEqual(set(), loaded["node-modules-gitignore-root"], "the scanner skips a node_modules a .gitignore ignores")
        self.assertEqual({"node_modules/x/.git/osv-scanner.toml"}, loaded["dot-git-in-node-modules"])
        self.assertEqual({"sub/.git/osv-scanner.toml"}, loaded["dot-git-in-subfolder"])
        self.assertEqual({".git/osv-scanner.toml"}, loaded["dot-git-in-repository-folder"], "the repository's own .git is walked too")
        self.assertEqual({"sub/osv-scanner.toml"}, loaded["nested-other-case"])
        for name in ("junction-loop-to-root", "junction-to-sibling"):
            self.assertNotIn("not_run", CASES[name], "the fixture needs the junction readings (generate it on Windows)")
        self.assertEqual({"osv-scanner.toml"}, loaded["junction-loop-to-root"], "the scanner does not follow a junction back to the root")
        self.assertEqual(set(), loaded["junction-to-folder-with-config-outside"], "the scanner does not follow a junction to a folder outside")
        self.assertEqual({"a/osv-scanner.toml"}, loaded["junction-to-sibling"], "the scanner reads the sibling once, not through the junction")
        self.assertEqual(set(), loaded["junction-in-node-modules-to-outside"])
        self.assertEqual(set(), loaded["junction-to-dot-git-folder"])
        for name, case in CASES.items():  # a config is loaded for a folder the scanner scans a lockfile in
            for path in case.get("loaded", []):
                folder = path.rpartition("/")[0]
                self.assertIn((folder + "/" if folder else "") + "requirements.txt", case["scanned"], f"{name}: {path}")

    def test_every_over_refusal_names_a_layout_and_a_reason(self) -> None:
        for name, refused in OVER_REFUSALS.items():
            self.assertIn(name, CASES)
            for path, reason in refused.items():
                self.assertGreater(len(reason), 30, f"{name}: {path} needs a reason")


class WalkTest(unittest.TestCase):
    def check(self, names: list[str]) -> None:
        self.assertGreater(len(names), 5)
        for name in names:
            with self.subTest(layout=name):
                kit, loaded = kit_reading(name)
                missed = loaded - kit
                self.assertFalse(missed, f"the scanner loads {sorted(missed)[:5]} in layout {name} and nested_configs does not name it: a config "
                                 f"there could hide a Finding while the script says clean. Walk every folder the scanner reads.")
                over = {p for p in kit - loaded}
                accepted = {p.casefold() for p in OVER_REFUSALS.get(name, {})}
                self.assertFalse(over - accepted, f"nested_configs names {sorted(over - accepted)[:5]} in layout {name}, which the scanner never loads: "
                                 f"the script would refuse a scan the scanner runs. Do not walk what the scanner does not read, or add it to "
                                 f"OVER_REFUSALS with the reason.")
                self.assertFalse(accepted - over, f"OVER_REFUSALS lists {sorted(accepted - over)} for layout {name} but the script no longer reports it: delete the entry")

    def test_every_config_the_scanner_loads_is_named_in_the_plain_layouts(self) -> None:
        self.check(layouts(None))

    @unittest.skipUnless(sys.platform == "win32", "directory junctions are Windows-only")
    def test_every_config_the_scanner_loads_is_named_and_no_junction_is_followed(self) -> None:
        self.check(layouts("junction"))

    def test_a_walk_through_directory_symbolic_links_ends_and_names_no_config_behind_one(self) -> None:
        """No scanner reading exists (the generator's account may not make a symlink): that a link is not followed is an inference
        from `os.walk`'s default, and from the scanner not following junctions."""
        names = layouts("symlink")
        self.assertGreater(len(names), 5)
        with tempfile.TemporaryDirectory(prefix="kit-layout-test-") as folder:  # one skip for the test, not one per layout
            try:
                os.symlink(folder, Path(folder, "probe"), target_is_directory=True)
            except OSError:
                self.skipTest("symbolic links need a privilege this account lacks")
            os.unlink(Path(folder, "probe"))
        for name in names:
            with self.subTest(layout=name):
                with tempfile.TemporaryDirectory(prefix="kit-layout-test-") as folder:
                    container = Path(folder).resolve()
                    reason = gen.build_tree(container, CASES[name]["spec"])
                    self.assertIsNone(reason)
                    try:
                        found = {p.casefold() for p in VULN_SCAN.nested_configs(container / "repo")}
                    finally:
                        for link in CASES[name]["spec"]["links"]:
                            os.unlink(container / link["path"]) if (container / link["path"]).is_symlink() else None
                behind = {p for p in found if p.startswith(("link/", "loop/", "b/link/", "examples/app/node_modules/pkg/", "node_modules/pkg/"))}
                self.assertFalse(behind, f"nested_configs reports {sorted(behind)} behind a symbolic link in layout {name}")


class OtherPlatformTest(unittest.TestCase):
    def test_the_walk_runs_where_stat_has_no_reparse_tags(self) -> None:
        """is-junction-off-windows (review of 2a607fc): CPython defines `stat.IO_REPARSE_TAG_*` in `_stat` on Windows only, so
        a walk that read `stat.IO_REPARSE_TAG_MOUNT_POINT` raised AttributeError for any folder on Linux and macOS and every
        scan there exited 2 "internal error" (the weekly CI template runs on ubuntu). Removing the names here makes Windows
        behave like the other platforms, and `os.lstat` there has no `st_reparse_tag` either, so the fake below drops it (a
        walk reading `os.lstat(path).st_reparse_tag` passed the first half alone, review of c6afef7)."""
        import stat
        import types
        from unittest import mock

        real_lstat = os.lstat

        def lstat_without_reparse_tag(path, *args, **kwargs):
            result = real_lstat(path, *args, **kwargs)
            return types.SimpleNamespace(**{name: getattr(result, name) for name in dir(result)
                                            if name.startswith("st_") and name != "st_reparse_tag"})

        absent = {name: getattr(stat, name) for name in dir(stat) if name.startswith("IO_REPARSE_TAG_")}
        with tempfile.TemporaryDirectory(prefix="kit-layout-test-") as folder:
            root = Path(folder)
            (root / "sub" / ".git").mkdir(parents=True)
            (root / "sub" / ".git" / "osv-scanner.toml").write_text("", encoding="utf-8")
            with mock.patch.dict(stat.__dict__), mock.patch.object(os, "lstat", lstat_without_reparse_tag):
                for name in absent:
                    del stat.__dict__[name]
                found = VULN_SCAN.nested_configs(root)
        self.assertEqual(["sub/.git/osv-scanner.toml"], found)


if __name__ == "__main__":
    unittest.main()
