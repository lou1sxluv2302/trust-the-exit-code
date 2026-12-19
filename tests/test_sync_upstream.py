"""Source selection in scripts/sync_upstream.py: only sources with skills to copy are vendored."""
import contextlib
import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sync_upstream", ROOT / "scripts" / "sync_upstream.py")
sync_upstream = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync_upstream)


class VendoredSourcesTest(unittest.TestCase):
    def test_only_sources_with_a_non_empty_skills_map(self):
        sources = json.loads((ROOT / "upstream.json").read_text(encoding="utf-8"))["sources"]
        expected = {repo for repo, cfg in sources.items() if cfg.get("skills")}
        self.assertEqual(set(sync_upstream.vendored_sources()), expected)

    def test_adapted_only_source_is_skipped(self):
        # cursor/plugins has "skills": {} and an "adapted" map: nothing to download or diff.
        self.assertNotIn("cursor/plugins", sync_upstream.vendored_sources())

    def test_every_vendored_skill_exists_in_the_kit(self):
        for repo, cfg in sync_upstream.vendored_sources().items():
            for name in cfg["skills"]:
                self.assertTrue((sync_upstream.SKILLS / name / "SKILL.md").is_file(), f"{repo}: {name}")


class _Out(io.StringIO):
    def reconfigure(self, **kwargs):  # main() asks stdout for UTF-8
        pass


class ExitCodeTest(unittest.TestCase):
    """`diff --exit-code` on a fake upstream tree and kit skills folder (no network, no git)."""

    def run_diff(self, kit_text: str | None, fetch_error: bool = False, exit_code: bool = True) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as tmp:
            upstream, skills = Path(tmp, "upstream"), Path(tmp, "skills")
            (upstream / "skills" / "a").mkdir(parents=True)
            (upstream / "skills" / "a" / "SKILL.md").write_text("same\n", encoding="utf-8")
            if kit_text is not None:
                (skills / "a").mkdir(parents=True)
                (skills / "a" / "SKILL.md").write_text(kit_text, encoding="utf-8")
            cfg = {"o/r": {"sha": "0" * 40, "skills": {"a": "skills/a"}}}
            error = subprocess.CalledProcessError(1, "gh", stderr=b"boom")
            argv = ["sync_upstream.py", "diff"] + (["--exit-code"] if exit_code else [])
            out, err = _Out(), _Out()
            with mock.patch.object(sync_upstream, "vendored_sources", return_value=cfg), \
                    mock.patch.object(sync_upstream, "SKILLS", skills), \
                    mock.patch.object(sync_upstream, "fetch", side_effect=error if fetch_error else None, return_value=upstream), \
                    mock.patch("sys.argv", argv), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    code = sync_upstream.main()
                except subprocess.CalledProcessError:
                    code = -1
            return code, out.getvalue() + err.getvalue()

    def test_exit_0_when_nothing_differs(self):
        code, out = self.run_diff("same\n")
        self.assertEqual(code, 0)
        self.assertIn("0 file(s) differ", out)

    def test_exit_1_when_a_file_differs(self):
        code, out = self.run_diff("edited\n")
        self.assertEqual(code, 1)
        self.assertIn("differs: a/SKILL.md", out)

    def test_exit_1_when_a_file_is_missing_from_the_kit(self):
        self.assertEqual(self.run_diff(None)[0], 1)

    def test_without_the_flag_a_difference_still_exits_0(self):
        self.assertEqual(self.run_diff("edited\n", exit_code=False)[0], 0)

    def test_fetch_failure_is_exit_2_with_the_flag_and_raises_without(self):
        code, out = self.run_diff("same\n", fetch_error=True)
        self.assertEqual(code, 2)
        self.assertIn("boom", out)
        self.assertEqual(self.run_diff("same\n", fetch_error=True, exit_code=False)[0], -1)


if __name__ == "__main__":
    unittest.main()
