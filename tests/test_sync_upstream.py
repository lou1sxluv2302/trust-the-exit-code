"""Source selection in scripts/sync_upstream.py: only sources with skills to copy are vendored."""
import importlib.util
import json
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
