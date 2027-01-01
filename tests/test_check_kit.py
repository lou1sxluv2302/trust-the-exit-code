"""Each rule in check_kit has a fixture that must fail and one that must pass.

Run: python -m unittest discover -s tests
"""
from __future__ import annotations

import ast
import itertools
import json
import re
import shutil
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_kit  # noqa: E402
import input_variants  # noqa: E402
from git_env import run_git  # noqa: E402

GOOD_SKILL = "---\nname: {name}\ndescription: Does a thing.\n---\n\nBody.\n"
POINTER = "In Grok Build (not Claude Code), load the `kit:platforms` skill first: it maps the names."
GOOD_AGENT = "---\nname: {name}\ndescription: An agent.\ntools: Read, Grep\nskills:\n  - kit:alpha\n---\n\n" + POINTER + "\n\nBody.\n"

CHECKOUT_LINE = "First run `git checkout --detach <commit>`."
COORDINATOR = "---\nname: coordinator\ndescription: Routes.\ntools: {tools}\n---\n\nBody.\n"


class Repo:
    """A minimal valid kit layout in a temp dir; tests mutate one thing each."""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.write("plugins/kit/.claude-plugin/plugin.json", json.dumps({"name": "kit"}))
        self.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha"))
        self.write("plugins/kit/skills/platforms/SKILL.md", GOOD_SKILL.format(name="platforms"))  # the agents' Grok pointer names it
        self.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe"))
        self.write("plugins/kit/external-skills.txt", "# external\nsimplify\n")

    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def errors(self) -> list[str]:
        return [str(f) for f in check_kit.check(self.root) if f.level == "ERROR"]

    def close(self) -> None:
        self._tmp.cleanup()


class CheckKitTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Repo()

    def tearDown(self) -> None:
        self.repo.close()

    def assertFailsWith(self, fragment: str) -> None:
        errors = self.repo.errors()
        self.assertTrue(any(fragment in e for e in errors), f"expected an error containing {fragment!r}, got {errors}")

    def test_baseline_passes(self) -> None:
        self.assertEqual(self.repo.errors(), [])

    def test_invalid_json_fails(self) -> None:
        self.repo.write("plugins/kit/.claude-plugin/plugin.json", "{name: kit}")
        self.assertFailsWith("invalid JSON")

    def test_skill_name_must_match_folder(self) -> None:
        self.repo.write("plugins/kit/skills/beta/SKILL.md", GOOD_SKILL.format(name="gamma"))
        self.assertFailsWith("must equal folder name")

    def test_skill_without_frontmatter_fails(self) -> None:
        self.repo.write("plugins/kit/skills/beta/SKILL.md", "# no frontmatter\n")
        self.assertFailsWith("missing YAML frontmatter")

    def test_skill_without_description_fails(self) -> None:
        self.repo.write("plugins/kit/skills/beta/SKILL.md", "---\nname: beta\n---\n")
        self.assertFailsWith("description is empty")

    def test_agent_unknown_skill_fails(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("kit:alpha", "kit:nope"))
        self.assertFailsWith("neither in the kit nor in external-skills.txt")

    def test_agent_disabled_tool_fails(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("Read, Grep", "Read, TodoWrite"))
        self.assertFailsWith("'TodoWrite' is disabled by default")

    def test_read_only_agent_without_disallowed_tools_fails(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("An agent.", "An agent. Read-only."))
        self.assertFailsWith("disallowedTools does not deny Edit, Write")

    def test_read_only_agent_listing_write_fails(self) -> None:
        agent = GOOD_AGENT.format(name="probe").replace("An agent.", "Read-only agent.").replace("Read, Grep", "Read, Write\ndisallowedTools: Write, Edit")
        self.repo.write("plugins/kit/agents/probe.md", agent)
        self.assertFailsWith("tools lists 'Write'")

    def test_read_only_agent_with_disallowed_tools_passes(self) -> None:
        agent = GOOD_AGENT.format(name="probe").replace("An agent.", "Read-only agent.").replace("Read, Grep", "Read, Grep\ndisallowedTools: Write, Edit, NotebookEdit")
        self.repo.write("plugins/kit/agents/probe.md", agent)
        self.assertEqual(self.repo.errors(), [])

    def test_read_only_agent_with_shell_fails(self) -> None:
        agent = GOOD_AGENT.format(name="probe").replace("An agent.", "Read-only agent.").replace("Read, Grep", "Read, Bash\ndisallowedTools: Write, Edit")
        self.repo.write("plugins/kit/agents/probe.md", agent)
        self.assertFailsWith("tools lists 'Bash'")

    def test_read_only_agent_without_tools_list_fails(self) -> None:
        agent = GOOD_AGENT.format(name="probe").replace("An agent.", "Read-only agent.").replace("tools: Read, Grep", "disallowedTools: Write, Edit")
        self.repo.write("plugins/kit/agents/probe.md", agent)
        self.assertFailsWith("inherits a shell")

    def test_unpinned_action_fails(self) -> None:
        self.repo.write(".github/workflows/ci.yml", "jobs:\n  a:\n    steps:\n      - uses: actions/checkout@v4\n")
        self.assertFailsWith("not pinned to a commit SHA")

    def test_unpinned_action_in_commented_template_fails(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/ci.yml", "steps:\n      # - uses: actions/setup-node@v4\n")
        self.assertFailsWith("not pinned to a commit SHA")

    def test_pinned_action_passes(self) -> None:
        self.repo.write(".github/workflows/ci.yml", "steps:\n  - uses: actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4.4.0\n  - uses: ./local-action\n")
        self.assertEqual(self.repo.errors(), [])

    def test_memory_with_worktree_isolation_fails(self) -> None:
        agent = GOOD_AGENT.format(name="probe").replace("Read, Grep", "Read, Grep\nmemory: project\nisolation: worktree")
        self.repo.write("plugins/kit/agents/probe.md", agent)
        self.assertFailsWith("memory with isolation: worktree")

    def test_agent_missing_from_coordinator_allowlist_fails(self) -> None:
        self.repo.write("plugins/kit/agents/coordinator.md", COORDINATOR.format(tools="Agent(Explore), Read"))
        self.assertFailsWith("missing kit:probe")

    def test_agent_in_coordinator_allowlist_passes(self) -> None:
        self.repo.write("plugins/kit/agents/coordinator.md", COORDINATOR.format(tools="Agent(kit:probe), Read"))
        self.repo.write("README.md", "`coordinator` and `probe`\n")
        self.assertEqual(self.repo.errors(), [])

    def test_agent_missing_from_readme_fails(self) -> None:
        self.repo.write("README.vi.md", "no agents here\n")
        self.assertFailsWith("agent 'probe' is not listed")

    def test_agent_missing_from_workflow_diagram_fails(self) -> None:
        self.repo.write("docs/workflow.svg", "<svg><text>other</text></svg>\n")
        self.assertFailsWith("missing from the workflow diagram")

    def test_worktree_isolation_without_memory_passes(self) -> None:
        agent = GOOD_AGENT.format(name="probe").replace("Read, Grep", "Read, Grep\nisolation: worktree").replace("Body.", CHECKOUT_LINE)
        self.repo.write("plugins/kit/agents/probe.md", agent)
        self.assertEqual(self.repo.errors(), [])

    def test_worktree_isolation_without_checkout_fails_in_frontmatter(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("Read, Grep", "Read, Grep\nisolation: worktree"))
        self.assertFailsWith("plugins/kit/agents/probe.md: sets or asks for isolation: worktree but never says to check out the commit")
        self.assertFailsWith("git checkout --detach <commit>")

    def test_worktree_isolation_with_checkout_passes(self) -> None:
        agent = GOOD_AGENT.format(name="probe").replace("Read, Grep", "Read, Grep\nisolation: worktree").replace("Body.", "First run `git checkout --detach <commit>`.")
        self.repo.write("plugins/kit/agents/probe.md", agent)
        self.assertEqual(self.repo.errors(), [])

    def test_worktree_isolation_in_a_skill_body_needs_a_checkout(self) -> None:
        body = 'Spawn adversaries, each with `isolation: "worktree"`.\n'
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + body)
        self.assertFailsWith("plugins/kit/skills/alpha/SKILL.md: sets or asks for isolation: worktree")
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + body + "Then `git checkout --detach <commit>`.\n")
        self.assertEqual(self.repo.errors(), [])

    def test_worktree_isolation_in_json_or_keyword_form_needs_a_checkout(self) -> None:
        for body in ('Call Agent with `{"isolation": "worktree"}`.\n', 'Agent(subagent_type="x", isolation="worktree")\n',
                     "Isolation : worktree\n", "Then run `git checkout-index` with `isolation: worktree`.\n"):
            with self.subTest(body=body):
                self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + body)
                self.assertFailsWith("plugins/kit/skills/alpha/SKILL.md: sets or asks for isolation: worktree")
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "Several worktrees: isolation: worktrees.\n")
        self.assertEqual(self.repo.errors(), [])

    def test_worktree_isolation_in_a_forked_skill_is_exempt(self) -> None:
        self.repo.write("upstream.json", json.dumps({"sources": {"o/r": {"sha": "a" * 40, "skills": {"alpha": {}}}}}))
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "Use `isolation: worktree`.\n")
        self.assertEqual([e for e in self.repo.errors() if "isolation" in e], [])

    def test_file_without_isolation_mention_is_untouched(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "Run the thing in isolation.\n")
        self.assertEqual(self.repo.errors(), [])

    def test_interrogate_as_of_f088373_fails_and_head_passes(self) -> None:
        """The real past mistake: interrogate asked for worktrees without saying to check out the commit."""
        old = (Path(__file__).parent / "fixtures" / "interrogate_f088373.md").read_text(encoding="utf-8")
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", old.replace("name: interrogate", "name: alpha", 1))
        self.assertFailsWith("sets or asks for isolation: worktree but never says to check out the commit")
        head = (Path(__file__).resolve().parents[1] / "plugins/kit/skills/interrogate/SKILL.md").read_text(encoding="utf-8")
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", head.replace("name: interrogate", "name: alpha", 1))
        self.assertEqual([e for e in self.repo.errors() if "worktree" in e], [])

    def test_agent_external_skill_passes(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("kit:alpha", "simplify"))
        self.assertEqual(self.repo.errors(), [])

    def test_agent_ignored_plugin_field_fails(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("tools:", "permissionMode: plan\ntools:"))
        self.assertFailsWith("ignored for plugin agents")

    def test_agent_too_many_skills_fails(self) -> None:
        many = "".join(f"  - kit:alpha\n" for _ in range(33))
        self.repo.write("plugins/kit/agents/probe.md", f"---\nname: probe\ndescription: x\nskills:\n{many}---\n")
        self.assertFailsWith("max is 32")

    def test_agent_name_must_match_file(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="other"))
        self.assertFailsWith("must equal file name")

    def test_dangling_kit_reference_fails(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "Call kit:missing next.\n")
        self.assertFailsWith("reference 'kit:missing' does not exist")

    def test_kit_reference_to_agent_passes(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "Spawn kit:probe.\n")
        self.assertEqual(self.repo.errors(), [])

    def test_broken_relative_link_fails(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "See [x](missing.md).\n")
        self.assertFailsWith("broken relative link")

    def test_working_relative_link_passes(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/ref.md", "ref\n")
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "See [x](ref.md) and [y](https://example.com).\n")
        self.assertEqual(self.repo.errors(), [])

    def test_trailing_dot_link_fails_on_every_os(self) -> None:
        # Windows strips trailing dots and spaces, so Path("ref.md.").exists() is True there; Linux CI says no.
        self.repo.write("plugins/kit/skills/alpha/ref.md", "ref\n")
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "See [x](ref.md.) and [y](..../ref.md).\n")
        errors = [e for e in self.repo.errors() if "broken relative link" in e]
        self.assertEqual(len(errors), 2, errors)

    def test_ellipsis_placeholder_link_passes(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "> Explain it ([link](...)) or ([link](…)).\n")
        self.assertEqual(self.repo.errors(), [])

    def test_leaked_term_fails(self) -> None:
        self.repo.write(".leaked-terms", "# private terms\nLEAKME\n")
        self.repo.write("templates/CLAUDE.md.tmpl", "Use the LEAKME data.\n")
        self.assertFailsWith("leaked into the kit")

    def test_leaked_term_from_env_fails(self) -> None:
        self.repo.write("templates/CLAUDE.md.tmpl", "Use the LEAKME data.\n")
        with mock.patch.dict(os.environ, {"KIT_LEAKED_TERMS": "OTHER\nLEAKME"}):
            self.assertFailsWith("leaked into the kit")

    def test_leaked_term_outside_plugin_fails(self) -> None:
        self.repo.write(".leaked-terms", "LEAKME\n")
        self.repo.write("README.md", "Built for LEAKME.\n")
        self.assertFailsWith("leaked into the kit")

    def test_leak_check_is_whole_token(self) -> None:
        self.repo.write(".leaked-terms", "LEAKME\n")
        self.repo.write("templates/CLAUDE.md.tmpl", "LEAKMEX timecode and XLEAKME ids are fine.\n")
        self.assertEqual(self.repo.errors(), [])

    def test_no_leaked_terms_warns_instead_of_failing(self) -> None:
        with mock.patch.dict(os.environ, {"KIT_LEAKED_TERMS": ""}):
            findings = check_kit.check(self.repo.root)
        self.assertEqual([f for f in findings if f.level == "ERROR"], [])
        self.assertTrue(any("leak check skipped" in f.message for f in findings))

    def test_em_dash_in_kit_file_fails(self) -> None:
        self.repo.write("README.md", "Kit — agents.\n")
        self.assertFailsWith("em dash")

    def test_em_dash_in_forked_skill_is_exempt(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "Upstream — text.\n")
        self.repo.write("upstream.json", json.dumps({"sources": {"o/r": {"sha": "1fffdf0c54d9", "skills": {"alpha": "skills/alpha"}}}}))
        self.assertEqual(self.repo.errors(), [])

    def test_agent_preloading_user_only_skill_fails(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", "---\nname: alpha\ndescription: x\ndisable-model-invocation: true\n---\n")
        self.assertFailsWith("silently skipped")

    def test_skill_calling_user_only_skill_fails(self) -> None:
        self.repo.write("plugins/kit/skills/beta/SKILL.md", "---\nname: beta\ndescription: x\ndisable-model-invocation: true\n---\n")
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + 'Call the Skill tool with "kit:beta".\n')
        self.assertFailsWith("user-only")

    def test_mentioning_user_only_skill_as_command_passes(self) -> None:
        self.repo.write("plugins/kit/skills/beta/SKILL.md", "---\nname: beta\ndescription: x\ndisable-model-invocation: true\n---\n")
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "Ask the user to run /kit:beta.\n")
        self.assertEqual(self.repo.errors(), [])

    def _user_only_beta(self) -> None:
        self.repo.write("plugins/kit/skills/beta/SKILL.md", "---\nname: beta\ndescription: x\ndisable-model-invocation: true\n---\n")

    def test_agent_preloading_user_only_skill_via_block_list_fails(self) -> None:
        self._user_only_beta()
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("  - kit:alpha\n", "  - kit:alpha\n  - kit:beta\n"))
        self.assertFailsWith("preloads 'kit:beta'")

    def test_agent_skills_comma_string_fails(self) -> None:
        self._user_only_beta()
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("skills:\n  - kit:alpha", "skills: kit:beta"))
        self.assertFailsWith("probe.md: skills must be a YAML block list")

    def test_agent_skills_inline_list_fails(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("skills:\n  - kit:alpha", "skills: [kit:alpha]"))
        self.assertFailsWith("skills must be a YAML block list")

    def test_agent_skills_single_bare_string_fails(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("skills:\n  - kit:alpha", "skills: alpha"))
        self.assertFailsWith("skills must be a YAML block list")

    def test_coordinator_allowlist_entry_must_match_whole_name(self) -> None:
        self.repo.write("plugins/kit/agents/builder.md", GOOD_AGENT.format(name="builder"))
        self.repo.write("plugins/kit/agents/coordinator.md", COORDINATOR.format(tools="Agent(kit:probe, kit:builder-x), Read"))
        self.assertFailsWith("missing kit:builder")

    def test_diagram_name_is_matched_as_a_whole_token(self) -> None:
        self.repo.write("plugins/kit/agents/critic.md", GOOD_AGENT.format(name="critic"))
        self.repo.write("docs/workflow.svg", "<svg><text>probe</text><text>critical path</text></svg>\n")
        errors = self.repo.errors()
        self.assertTrue(any("agent 'critic' is missing from the workflow diagram" in e for e in errors), errors)

    def test_diagram_name_next_to_punctuation_counts(self) -> None:
        self.repo.write("plugins/kit/agents/builder.md", GOOD_AGENT.format(name="builder"))
        self.repo.write("docs/workflow.svg", "<svg><text>probe</text><text>builder (sonnet)</text></svg>\n")
        self.assertEqual(self.repo.errors(), [])

    def test_glued_kit_name_in_skill_tool_clause_is_not_a_reference(self) -> None:
        self._user_only_beta()
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + 'Call the Skill tool with "mykit:beta".\n')
        self.assertEqual(self.repo.errors(), [])

    def _skills_form(self, skills_block: str) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("skills:\n  - kit:alpha", skills_block))

    def test_agent_skills_mapping_fails(self) -> None:
        self._skills_form("skills:\n  alpha: x")
        self.assertFailsWith("skills must be a YAML block list")

    def test_agent_skills_dash_without_space_fails(self) -> None:
        self._skills_form("skills:\n  -kit:alpha")
        self.assertFailsWith("skills must be a YAML block list")

    def test_agent_skills_empty_quoted_string_fails(self) -> None:
        self._skills_form("skills: ''")
        self.assertFailsWith("skills must be a YAML block list")

    def test_agent_bare_skills_key_means_no_skills(self) -> None:
        self._skills_form("skills:")
        self.assertEqual(self.repo.errors(), [])

    def test_agent_skills_comment_on_key_line_is_a_block_list(self) -> None:
        self._user_only_beta()
        self._skills_form("skills: # preloaded\n  - kit:beta")
        errors = self.repo.errors()
        self.assertTrue(any("preloads 'kit:beta'" in e for e in errors), errors)
        self.assertFalse(any("block list" in e for e in errors), errors)

    def test_agent_skills_zero_indent_items_are_a_block_list(self) -> None:
        self._user_only_beta()
        self._skills_form("skills:\n- kit:alpha\n- kit:beta")
        self.assertFailsWith("preloads 'kit:beta'")

    def test_agent_skills_comment_and_blank_lines_inside_the_list_pass(self) -> None:
        self._skills_form("skills:\n  # the vocabulary\n  - kit:alpha\n\n  - kit:alpha")
        self.assertEqual(self.repo.errors(), [])

    def test_agent_skills_tab_indented_item_fails(self) -> None:
        self._skills_form("skills:\n\t- kit:alpha")
        self.assertFailsWith("skills must be a YAML block list")

    def test_agent_skills_repeated_key_with_scalar_fails(self) -> None:
        self._skills_form("skills:\n  - kit:alpha\nmodel: sonnet\nskills: kit:alpha")
        self.assertFailsWith("skills must be a YAML block list")

    def test_agent_tools_tab_indented_fails(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("tools: Read, Grep", "tools:\n\t- Read\n\t- TodoWrite"))
        self.assertFailsWith("probe.md: frontmatter is indented with a tab")

    def test_skill_frontmatter_tab_indented_fails(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha").replace("---\n\n", "metadata:\n\tauthor: x\n---\n\n", 1))
        self.assertFailsWith("alpha/SKILL.md: frontmatter is indented with a tab")

    def test_opener_other_than_exactly_three_dashes_fails(self) -> None:
        for opener in ("--- ", "----", "---x", "--- tools: Read"):
            with self.subTest(opener=opener):
                self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("---\n", opener + "\n", 1))
                self.assertFailsWith(f"frontmatter line 1: {opener!r} is not supported (the opener must be exactly ---)")
                self.assertFailsWith("probe.md: missing YAML frontmatter")

    # --- frontmatter the reader does not understand is an ERROR, never a silent drop ----------
    def _agent_with(self, old: str, new: str) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace(old, new, 1))

    def assertUnsupported(self, old: str, new: str, reason: str) -> None:
        self._agent_with(old, new)
        self.assertFailsWith(f"is not supported ({reason})")

    def test_flow_collection_fails(self) -> None:
        self.assertUnsupported("tools: Read, Grep", "tools: [Read, Grep]", "a flow collection; write a block list")

    def test_anchor_tag_or_alias_fails(self) -> None:
        for value in ("&i worktree", "!!str worktree", "*i"):
            with self.subTest(value=value):
                self.assertUnsupported("tools: Read, Grep", f"isolation: {value}", "anchors, tags and aliases")

    def test_colon_space_inside_a_plain_value_fails(self) -> None:
        self.assertUnsupported("tools: Read, Grep", "tools: Read: Grep", "a colon followed by a space inside a plain value; quote the value")

    def test_text_after_the_closing_quote_fails(self) -> None:
        self.assertUnsupported("tools: Read, Grep", 'tools: "Read" Grep', "quotes must close on the same line and only a comment may follow")

    def test_unclosed_quote_fails(self) -> None:
        self.assertUnsupported("tools: Read, Grep", 'tools: "Read', "quotes must close on the same line and only a comment may follow")

    def test_unsupported_double_quote_escape_fails(self) -> None:
        self.assertUnsupported("description: An agent.", 'description: "a\\qb"', "this escape in a double-quoted value; use single quotes")

    def test_bare_text_line_fails(self) -> None:
        self.assertUnsupported("tools: Read, Grep", "tools: Read, Grep\nnot a mapping line", "a key is bare letters, digits, - or _ followed by a colon")

    def test_quoted_key_fails(self) -> None:
        self.assertUnsupported("tools: Read, Grep", '"tools": Read, Grep', "a key is bare letters, digits, - or _ followed by a colon")

    def test_item_before_any_key_fails(self) -> None:
        self.assertUnsupported("description: An agent.", "- stray\ndescription: An agent.", "a list item after a key that has a value, or before any key")

    def test_no_space_after_the_colon_fails(self) -> None:
        self.assertUnsupported("tools: Read, Grep", "tools:#x", "write a space after the colon")

    def test_list_item_continued_on_the_next_line_fails(self) -> None:
        self.assertUnsupported("tools: Read, Grep", "tools:\n  - Read\n    more", "a list item that continues on the next line; keep one line per item")

    def test_empty_list_item_fails(self) -> None:
        self.assertUnsupported("tools: Read, Grep", "tools:\n  -\n  - Read", "an empty list item")

    def test_list_items_at_different_indents_fail(self) -> None:
        self.assertUnsupported("tools: Read, Grep", "tools:\n  - Read\n- Grep", "list items at different indents")

    def test_list_item_that_is_a_mapping_fails(self) -> None:
        self.assertUnsupported("tools: Read, Grep", "tools:\n  - a: b", "a colon followed by a space inside a plain value; quote the value")

    def test_list_item_that_is_a_flow_list_or_nested_list_fails(self) -> None:
        for item, reason in (("[a]", "a flow collection; write a block list"), ("- a", "a nested list or an indicator followed by a space"), ("&x a", "anchors, tags and aliases")):
            with self.subTest(item=item):
                self.assertUnsupported("tools: Read, Grep", f"tools:\n  - {item}", reason)

    def test_list_item_with_an_unclosed_quote_fails(self) -> None:
        self.assertUnsupported("tools: Read, Grep", 'tools:\n  - "Read', "quotes must close on the same line and only a comment may follow")

    def test_null_spellings_are_null_for_every_key_a_rule_reads(self) -> None:
        for spelling in ("null", "~", "Null", "NULL"):
            with self.subTest(spelling=spelling):
                self.repo.write("plugins/kit/agents/critic.md", f"---\nname: critic\ndescription: A read-only reviewer.\ntools: {spelling}\ndisallowedTools: {spelling}\n---\n\nBody.\n")
                self.assertFailsWith("description says read-only but has no tools list, so it inherits a shell")
                self.assertFalse([e for e in self.repo.errors() if "unknown tool" in e])
        fm = check_kit.parse_frontmatter("---\nname: null\ndescription: ~\nmemory: NULL\nisolation: Null\nx: nuLL\n---\n")
        self.assertEqual(fm, {"name": [], "description": [], "memory": [], "isolation": [], "x": "nuLL"})

    def test_null_is_not_null_inside_quotes_or_with_more_text(self) -> None:
        fm = check_kit.parse_frontmatter("---\na: 'null'\nb: null more\n---\n")
        self.assertEqual(fm, {"a": "null", "b": "null more"})

    def test_null_list_item_fails(self) -> None:
        for item in ("~", "null", "# only a comment"):
            with self.subTest(item=item):
                self.assertUnsupported("tools: Read, Grep", f"tools:\n  - {item}", "a null list item")

    def test_value_starting_with_a_yaml_indicator_fails(self) -> None:
        for first in ("@x", "`x", "%x", "]x", "}x", ",x", "|x", ">x", "> text", "| text", "? x", "-", "- ", ": x"):
            with self.subTest(first=first):
                self._agent_with("tools: Read, Grep", f"tools: {first}")
                self.assertFailsWith("is not supported (")
        self._agent_with("description: An agent.", "description: > Independent critic, read-only.")
        self.assertFailsWith("a value cannot start with '>' (YAML indicator)")

    def test_list_item_starting_with_a_yaml_indicator_fails(self) -> None:
        for first in ("@x", "|x", ",x", "]x", "|", ">", "? x", "-"):
            with self.subTest(first=first):
                self._agent_with("tools: Read, Grep", f"tools:\n  - {first}")
                self.assertFailsWith("is not supported (")

    def test_tab_after_the_list_dash_fails(self) -> None:
        for dash in ("-\ta", "- \ta"):
            with self.subTest(dash=dash):
                self.assertUnsupported("tools: Read, Grep", f"tools:\n  {dash}", "a tab after the dash")

    def test_value_that_only_looks_like_an_indicator_is_text(self) -> None:
        fm = check_kit.parse_frontmatter("---\na: ?x\nb: -x\nc: :x\nd: Read#notes, Bash\n---\n")
        self.assertEqual(fm, {"a": "?x", "b": "-x", "c": ":x", "d": "Read#notes, Bash"})

    def test_hash_inside_a_word_is_not_a_comment(self) -> None:
        self._agent_with("tools: Read, Grep", "tools: Read#notes, TodoWrite")
        self.assertFailsWith("tools: 'TodoWrite' is disabled by default")

    def test_block_scalar_header_keeps_its_indent_digit_and_chomping(self) -> None:
        for header in ("|2", ">2-", "|+1", "|1+", ">-2"):
            with self.subTest(header=header):
                self._agent_with("description: An agent.", f"description: {header}\n    read-only agent")
                self.assertFalse([e for e in self.repo.errors() if "is not supported" in e])
                self.assertFailsWith("description says read-only but disallowedTools does not deny")
        fm = check_kit.parse_frontmatter("---\nd: |2\n   x\n---\n")
        self.assertEqual(fm["d"], " x\n")

    def test_broken_line_under_a_nested_mapping_fails(self) -> None:
        for rows, reason in (
            ("  a: b\n  c: d: e", "a colon followed by a space inside a plain value; quote the value"),
            ("  a: b\n  - c", "a mapping line is `key: value`, all at one indent"),
            ("  a: b\n bad", "a mapping line is `key: value`, all at one indent"),
            ("  a: 'b", "quotes must close on the same line and only a comment may follow"),
            ("  a: @b", "a value cannot start with '@' (YAML indicator)"),
            ("  a:\n    - b\n    - - c", "a nested list or an indicator followed by a space"),
        ):
            with self.subTest(rows=rows):
                self.assertUnsupported("tools: Read, Grep", f"tools: Read, Grep\nmetadata:\n{rows}", reason)

    def test_value_under_a_nested_key_must_sit_on_its_line(self) -> None:
        reason = "a value that continues on the next line; put the value on the key line, or use | or >"
        for rows in ("  a: b\n    deeper", "  a: 'b'\n    deeper", "  a: b\n    c: d"):
            with self.subTest(rows=rows):
                self.assertUnsupported("tools: Read, Grep", f"tools: Read, Grep\nmetadata:\n{rows}", reason)
        for rows in ("  a:\n    text", "  a:\n    'text'", "  a:\n    ~"):
            with self.subTest(rows=rows):
                self.assertUnsupported("tools: Read, Grep", f"tools: Read, Grep\nmetadata:\n{rows}", "put the value on the key line, or use | or >")

    def test_valid_nested_mapping_under_another_key_still_passes(self) -> None:
        self._agent_with("tools: Read, Grep", "tools: Read, Grep\nmetadata:\n  a: b\n  c:\n    d: e\n    f:\n      - g\n  h: |\n    text: x\n  i: 'q'")
        self.assertEqual(self.repo.errors(), [])

    def test_mapping_under_a_key_a_rule_reads_fails(self) -> None:
        self.assertUnsupported("tools: Read, Grep", "tools:\n  TodoWrite: true\n  Bash: true", "a mapping under a key that a rule reads; a name a rule looks for would hide in it")

    def test_literal_and_folded_block_scalars_keep_their_line_breaks(self) -> None:
        body = "name: a\ndescription: {h}\n  one\n  two\n\n  three\n"
        read = lambda h: check_kit.parse_frontmatter("---\n" + body.format(h=h) + "---\n")["description"]
        self.assertEqual(read("|"), "one\ntwo\n\nthree\n")
        self.assertEqual(read(">"), "one two\nthree\n")
        self.assertEqual(read("|-"), "one\ntwo\n\nthree")
        self.assertEqual(read(">+"), "one two\nthree\n")

    def test_block_scalar_line_indented_less_than_the_first_fails(self) -> None:
        self.assertUnsupported("description: An agent.", "description: >\n    a\n  b", "a block scalar line is indented less than its first line, or a leading blank line is indented more than it")

    def test_block_scalar_leading_blank_line_indented_more_than_the_text_fails(self) -> None:
        reason = "a block scalar line is indented less than its first line, or a leading blank line is indented more than it"
        for header, blank in (("|", "    "), (">", "     "), ("|-", "   "), (">+", "      ")):
            with self.subTest(header=header, blank=len(blank)):
                self.assertUnsupported("description: An agent.", f"description: {header}\n{blank}\n  A read-only agent.", reason)
        self._agent_with("tools: Read, Grep", "tools: |\n    \n  Read, Glob")
        self.assertFailsWith(f"is not supported ({reason})")

    def test_block_scalar_leading_blank_lines_up_to_the_indent_pass(self) -> None:
        for blank in ("", " ", "  "):
            fm = check_kit.parse_frontmatter(f"---\nd: |\n{blank}\n  text\n---\n")
            self.assertEqual(fm["d"], "\ntext\n")
        self.assertEqual(check_kit.frontmatter_problems("---\nd: |2\n     \n  text\n---\n"), [])  # an explicit indent allows it

    def test_skill_frontmatter_problems_are_reported_too(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha").replace("---\n\n", "tools: [a]\n---\n\n", 1))
        self.assertFailsWith("alpha/SKILL.md: frontmatter line 4: 'tools: [a]' is not supported")

    def test_the_message_names_the_file_line_and_the_supported_forms(self) -> None:
        self._agent_with("tools: Read, Grep", "tools: [Read]")
        self.assertFailsWith("frontmatter line 4: 'tools: [Read]' is not supported")
        self.assertFailsWith("the reader takes bare keys, plain, quoted and block (| >) scalars, # comments and block lists")

    # --- forms YAML allows that must now be read, not mangled ---------------------------------
    def test_trailing_comment_does_not_hide_a_disabled_tool(self) -> None:
        for form in ("tools: Read, TodoWrite # note", "tools:\n  - Read\n  - TodoWrite # note"):
            with self.subTest(form=form):
                self._agent_with("tools: Read, Grep", form)
                self.assertFailsWith("tools: 'TodoWrite' is disabled by default")

    def test_trailing_comment_does_not_hide_isolation_or_user_only(self) -> None:
        self._agent_with("tools: Read, Grep", "memory: project\nisolation: worktree # note")
        self.assertFailsWith("memory with isolation: worktree")
        self.repo.write("plugins/kit/skills/beta/SKILL.md", GOOD_SKILL.format(name="beta").replace("---\n\n", "disable-model-invocation: true # note\n---\n\n", 1))
        self._agent_with("  - kit:alpha", "  - kit:alpha # note\n  - kit:beta")
        self.assertFailsWith("preloads 'kit:beta'")

    def test_block_scalar_description_still_says_read_only(self) -> None:
        for header in (">", "|", ">-", "|+", ">2"):
            with self.subTest(header=header):
                self._agent_with("description: An agent.", f"description: {header}\n  A read-only\n  reviewer.")
                self.assertFailsWith("description says read-only but disallowedTools does not deny")

    def test_reads_what_yaml_reads_for_comments_quotes_and_folding(self) -> None:
        text = ("---\nname: a # c\ndescription: >-\n  one\n  two\n\n  three\ntools: 'it''s' # c\n"
                'x: "a # b"\nskills: # c\n- s1 # c\n- "s2"\n---\n')
        self.assertEqual(check_kit.frontmatter_problems(text), [])
        self.assertEqual(check_kit.parse_frontmatter(text), {
            "name": "a", "description": "one two\nthree", "tools": "it's", "x": "a # b", "skills": ["s1", "s2"]})

    def test_value_that_continues_on_the_next_line_fails(self) -> None:
        reason = "a value that continues on the next line; put the value on the key line, or use | or >"
        for first, more in (
            ("tools: Read, Grep", "\n  more"),
            ("tools: Read, Grep # note", "\n  more"),
            ('tools: "Read, Grep"', "\n  more"),
            ("tools: 'Read, Grep'", "\n  more"),
            ("tools: Read", "\n  a: b"),
            ("tools: Read", "\n  # note\n  more"),
        ):
            with self.subTest(first=first, more=more):
                self.assertUnsupported("tools: Read, Grep", first + more, reason)

    def test_value_on_the_line_after_the_key_fails(self) -> None:
        for value in ("Read, Glob, Bash", '"Read, Glob, Bash"', "'Read, Glob, Bash'", "~", "null", "yes", "Read\n- Bash"):
            with self.subTest(value=value):
                self.repo.write("plugins/kit/agents/critic.md", f"---\nname: critic\ndescription: A read-only reviewer.\ntools:\n  {value}\n---\n\nBody.\n")
                self.assertFailsWith("is not supported (put the value on the key line, or use | or >)")

    def test_value_on_the_line_after_a_key_hides_nothing_from_the_rules(self) -> None:
        self._agent_with("tools: Read, Grep", "memory: project\nisolation:\n  'worktree'")
        self.assertFailsWith("is not supported (put the value on the key line, or use | or >)")

    def test_zero_indent_item_after_a_plain_value_fails(self) -> None:
        self.assertUnsupported("tools: Read, Grep", "tools: Read\n- Bash", "a list item after a key that has a value, or before any key")

    def test_a_block_list_and_a_block_scalar_are_still_values(self) -> None:
        self._agent_with("tools: Read, Grep", "tools:\n- Read\n- Grep\nmetadata:\n  note: |\n    two\n    lines")
        self.assertEqual(self.repo.errors(), [])

    def test_yaml_1_1_boolean_words_are_booleans_for_every_key(self) -> None:
        for word in ("yes", "Yes", "YES", "on", "On", "ON", "true", "True", "TRUE"):
            self.assertIs(check_kit.parse_frontmatter(f"---\nk: {word}\n---\n")["k"], True, word)
        for word in ("no", "No", "NO", "off", "Off", "OFF", "false", "False", "FALSE"):
            self.assertIs(check_kit.parse_frontmatter(f"---\nk: {word}\n---\n")["k"], False, word)
        fm = check_kit.parse_frontmatter("---\na: y\nb: n\nc: 'yes'\nd: yes please\n---\n")
        self.assertEqual(fm, {"a": "y", "b": "n", "c": "yes", "d": "yes please"})

    def test_user_only_skill_with_a_yaml_true_word_is_user_only(self) -> None:
        for word in ("yes", "Yes", "on", "ON", "True"):
            with self.subTest(word=word):
                self.repo.write("plugins/kit/skills/beta/SKILL.md", GOOD_SKILL.format(name="beta").replace("---\n\n", f"disable-model-invocation: {word}\n---\n\n", 1))
                self._agent_with("  - kit:alpha", "  - kit:alpha\n  - kit:beta")
                self.assertFailsWith("preloads 'kit:beta'")

    def test_boolean_words_turn_off_what_yaml_turns_off(self) -> None:
        self._agent_with("tools: Read, Grep", "memory: off\nisolation: worktree")
        self.repo.write("plugins/kit/agents/probe.md", self.repo.root.joinpath("plugins/kit/agents/probe.md").read_text(encoding="utf-8").replace("Body.", CHECKOUT_LINE))
        self.assertEqual(self.repo.errors(), [])
        self._agent_with("tools: Read, Grep", "memory: on\nisolation: worktree")
        self.assertFailsWith("memory with isolation: worktree")
        self._agent_with("description: An agent.", "description: no")
        self.assertFailsWith("description is empty")

    def test_boolean_word_as_a_list_item_fails(self) -> None:
        for word in ("yes", "Off", "TRUE"):
            with self.subTest(word=word):
                self.assertUnsupported("tools: Read, Grep", f"tools:\n  - {word}", "a boolean word as a list item; quote it if it is text")

    def test_control_characters_fail(self) -> None:
        for char in ("\x01", "\x0c", "\x1f", "\x7f", "\x85", "\u2028"):
            with self.subTest(char=repr(char)):
                self.assertUnsupported("tools: Read, Grep", f"tools: Read{char}Grep", "a control character")
        self._agent_with("tools: Read, Grep", "metadata:\n  note: |\n    a\x01b")
        self.assertFailsWith("is not supported (a control character)")

    def test_tab_after_the_indicator_is_still_an_indicator(self) -> None:
        for first in ("-\tx", "?\tx", ":\tx"):
            with self.subTest(first=first):
                self._agent_with("tools: Read, Grep", f"tools: {first}")
                self.assertFailsWith("is not supported (")

    def test_nested_mapping_lines_at_another_indent_fail(self) -> None:
        for rows in ("    a: b\n  c: d", "  a: b\n c: d", "  a:\n    - b\n   - c"):
            with self.subTest(rows=rows):
                self._agent_with("tools: Read, Grep", f"tools: Read, Grep\nmetadata:\n{rows}")
                self.assertFailsWith("is not supported (")
        self._agent_with("tools: Read, Grep", "tools: Read, Grep\nmetadata:\n  - a\n - b")
        self.assertFailsWith("is not supported (")

    def test_dash_rule_later_in_a_file_is_not_frontmatter(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", "# Title\nname: probe\ndescription: An agent.\n---\nBody.\n")
        self.assertFailsWith("probe.md: missing YAML frontmatter")

    def test_unclosed_frontmatter_is_missing(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", "---\nname: probe\ndescription: An agent.\n")
        self.assertFailsWith("probe.md: missing YAML frontmatter")

    def test_space_then_tab_indent_fails(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("tools: Read, Grep", "tools:\n \t- Read"))
        self.assertFailsWith("probe.md: frontmatter is indented with a tab")

    def test_tab_inside_a_value_or_in_the_body_passes(self) -> None:
        agent = GOOD_AGENT.format(name="probe").replace("tools: Read, Grep", "tools: Read,\tGrep") + "\tindented body line\n"
        self.repo.write("plugins/kit/agents/probe.md", agent)
        self.assertEqual(self.repo.errors(), [])

    def test_agent_skills_deeper_second_item_fails(self) -> None:
        self._skills_form("skills:\n  - kit:alpha\n    - kit:alpha")
        self.assertFailsWith("skills must be a YAML block list")

    def test_agent_skills_repeated_key_may_change_indent(self) -> None:
        self._skills_form("skills:\n  - kit:alpha\nmodel: sonnet\nskills:\n- kit:alpha")
        self.assertEqual(self.repo.errors(), [])

    def test_agent_skills_mixed_item_indent_fails(self) -> None:
        self._skills_form("skills:\n  - kit:alpha\n- kit:alpha")
        self.assertFailsWith("skills must be a YAML block list")

    def test_agent_skills_hash_glued_to_key_is_a_value(self) -> None:
        self._skills_form("skills:#x\n  - kit:alpha")
        self.assertFailsWith("skills must be a YAML block list")

    def test_description_that_is_only_a_comment_is_empty(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("description: An agent.", "description: # read-only"))
        self.assertFailsWith("probe.md: description is empty")

    def test_is_block_list_reads_crlf_frontmatter(self) -> None:
        mapping = "---\r\nname: probe\r\nskills:\r\n  alpha: x\r\n---\r\n"
        self.assertFalse(check_kit.is_block_list(mapping, "skills"))
        self.assertTrue(check_kit.is_block_list(mapping.replace("alpha: x", "- kit:alpha"), "skills"))

    def test_valid_multi_entry_coordinator_passes(self) -> None:
        self.repo.write("plugins/kit/agents/builder.md", GOOD_AGENT.format(name="builder"))
        self.repo.write("plugins/kit/agents/coordinator.md", COORDINATOR.format(tools="Agent(kit:probe, kit:builder), Read"))
        self.assertEqual(self.repo.errors(), [])

    def test_coordinator_tools_as_yaml_list_passes(self) -> None:
        self.repo.write("plugins/kit/agents/coordinator.md", COORDINATOR.format(tools="\n  - Agent(kit:probe)\n  - Read"))
        self.assertEqual(self.repo.errors(), [])

    def test_allowlist_inside_another_tool_name_does_not_count(self) -> None:
        self.repo.write("plugins/kit/agents/coordinator.md", COORDINATOR.format(tools="MyAgent(kit:probe), Read"))
        self.assertFailsWith("missing kit:probe")

    def test_diagram_name_glued_to_a_preceding_letter_does_not_count(self) -> None:
        self.repo.write("plugins/kit/agents/critic.md", GOOD_AGENT.format(name="critic"))
        self.repo.write("docs/workflow.svg", "<svg><text>probe</text><text>xcritic</text></svg>\n")
        self.assertFailsWith("agent 'critic' is missing from the workflow diagram")

    def test_user_only_flag_is_case_insensitive(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", "---\nname: alpha\ndescription: x\ndisable-model-invocation: True\n---\n")
        self.assertFailsWith("silently skipped")

    def test_kit_prefixed_external_skill_name_is_unknown(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("kit:alpha", "kit:simplify"))
        self.assertFailsWith("skill 'kit:simplify' is neither in the kit nor in external-skills.txt")

    def test_skill_folder_without_skill_md_fails_once(self) -> None:
        (self.repo.root / "plugins/kit/skills/empty").mkdir()
        self.assertEqual(self.repo.errors(), ["ERROR plugins/kit/skills/empty: skill folder has no SKILL.md"])

    def test_other_plugin_skill_with_user_only_bare_name_is_not_a_preload(self) -> None:
        self._user_only_beta()
        self.repo.write("plugins/kit/external-skills.txt", "other:beta\n")
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe").replace("kit:alpha", "other:beta"))
        self.assertEqual(self.repo.errors(), [])

    def test_upstream_missing_skill_fails(self) -> None:
        self.repo.write("upstream.json", json.dumps({"sources": {"o/r": {"sha": "1fffdf0c54d9", "skills": {"ghost": "skills/ghost"}}}}))
        self.assertFailsWith("forked skill 'ghost' not found")

    def test_upstream_bad_sha_fails(self) -> None:
        self.repo.write("upstream.json", json.dumps({"sources": {"o/r": {"sha": "main", "skills": {}}}}))
        self.assertFailsWith("malformed sha")


    def test_gh_pr_merge_text_in_a_plugin_file_fails(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "Run gh pr merge 5.\n")
        self.assertFailsWith("alpha/SKILL.md: runs or names a pull request merge")

    def test_gh_pr_merge_text_is_found_in_any_plugin_file_and_spacing(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha"))
        self.repo.write("plugins/kit/skills/alpha/run.sh", "gh   pr\tmerge --squash\n")
        self.assertFailsWith("alpha/run.sh: runs or names a pull request merge")

    def test_gh_pr_merge_text_in_the_merge_script_fails_too(self) -> None:
        # the gate reports a verdict and never merges: no file is exempt
        self.repo.write("plugins/kit/skills/vuln-scan/SKILL.md", GOOD_SKILL.format(name="vuln-scan"))
        self.repo.write("plugins/kit/skills/vuln-scan/merge_gate.py", '"""Runs gh pr merge."""\n')
        self.assertFailsWith("vuln-scan/merge_gate.py: runs or names a pull request merge")

    def test_gh_pr_merge_evasions_are_found(self) -> None:
        cases = {
            "list_form.py": 'subprocess.run(["gh", "pr", "merge", n, "--squash"])\n',
            "list_multiline.py": 'cmd = [\n    "gh",\n    "pr",\n    "merge",\n]\n',
            "quoted.sh": 'gh "pr" merge 5 --squash\n',
            "single_quoted.sh": "gh 'pr' 'merge' 5\n",
            "continuation.sh": "gh pr \\\n  merge 5 --squash\n",
            "crlf_continuation.sh": "gh pr \\\r\n  merge 5\n",
            "powershell.ps1": "gh pr `\n  merge 5\n",
            "api.sh": "gh api -X PUT repos/o/r/pulls/5/merge -f merge_method=squash\n",
            "api_split.sh": "gh api \\\n  -X PUT repos/o/r/pulls/5/merge\n",
            "graphql.sh": "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'\n",
            "exe.cmd": "gh.exe pr merge 5 --squash\n",
            "cmd_suffix.cmd": "gh.cmd pr merge 5\n",
            "exe_list.py": 'subprocess.run(["gh.exe", "pr", "merge", n])\n',
            "exe_api.sh": "gh.exe api -X PUT repos/o/r/pulls/5/merge\n",
            # adversarial pass 7, V6
            "splice_single.sh": "gh pr 'mer''ge' 5\n",
            "splice_double.sh": 'gh pr "mer""ge" 5\n',
            "backslash.sh": "gh pr mer\\ge 5\n",
            "backtick.ps1": "gh pr `merge` 5\n",
            "global_flag.sh": "gh -R o/r pr merge 5\n",
            "global_flag_equals.sh": "gh --repo=o/r pr merge 5\n",
            "env_prefix.sh": "GH_REPO=o/r gh pr merge 5\n",
            "auto.sh": "gh pr merge --auto 5\n",
            "api_merges.sh": "gh api repos/o/r/merges -f base=main -f head=x\n",
            "api_order.sh": "gh api repos/o/r/pulls/5/merge -X PUT\n",
            "graphql_auto.sh": "gh api graphql -f query='mutation { enablePullRequestAutoMerge(input:{}) {x} }'\n",
            "global_flag_api.sh": "gh -R o/r api -X PUT repos/o/r/pulls/5/merge\n",
            "nbsp.sh": "gh\u00a0pr merge 5\n",
            # adversarial pass 8, F1: flags after `pr`, a continuation inside the word, REST in any client, concatenation
            "flags_after_pr.sh": "gh pr -R o/r merge 5\n",
            "long_flag_after_pr.sh": "gh pr --repo o/r merge 5\n",
            "long_flag_equals_after_pr.sh": "gh pr --repo=o/r merge 5\n",
            "flag_both_sides.sh": "gh -R o/r pr --squash merge 5\n",
            "word_continuation.sh": "gh pr mer\\\nge 5\n",
            "word_continuation_crlf.sh": "gh pr mer\\\r\nge 5\n",
            "word_continuation_ps.ps1": "gh pr mer`\nge 5\n",
            "curl.sh": "curl -X PUT -H \"Authorization: Bearer $T\" https://api.github.com/repos/o/r/pulls/5/merge\n",
            "requests.py": 'requests.put(f"https://api.github.com/repos/{repo}/pulls/{number}/merge", headers=h)\n',
            "invoke_rest_method.ps1": "Invoke-RestMethod -Method Put -Uri https://api.github.com/repos/o/r/pulls/5/merge\n",
            "octokit.js": "await octokit.pulls.merge({ owner, repo, pull_number: 5 })\n",
            "octokit_rest.js": "await octokit.rest.pulls.merge({ owner, repo, pull_number: 5 })\n",
            "hub_api.sh": "hub api -X PUT repos/o/r/pulls/5/merge\n",
            "api_endpoint_next_line.sh": "gh api -X PUT\nrepos/o/r/pulls/5/merge\n",
            "api_merges_next_line.sh": "gh api -X POST\nrepos/o/r/merges\n",
            "concatenation.py": 'subprocess.run("gh pr " + "merge " + n)\n',
            "concatenation_in_list.py": 'subprocess.run(["gh", "pr", "mer" + "ge", n])\n',
            "concatenation_single.ps1": "gh pr 'mer' + 'ge' 5\n",
            # flags with values in any form, either side of `pr`, and the argv forms of Python, JSON and PowerShell
            "attached_short_repo.sh": "gh -Ro/r pr merge 5\n",
            "attached_short_repo_after.sh": "gh pr -Ro/r merge 5\n",
            "separate_value_before_merge.sh": "gh pr --match-head-commit abc merge 5\n",
            "separate_value_after_merge.sh": "gh --repo o/r pr merge 5\n",
            "equals_quoted_value.sh": 'gh pr --subject="fix x" merge 5\n',
            "equals_single_quoted_value.sh": "gh pr --subject='fix x' merge 5\n",
            "separate_body.sh": "gh pr --body done merge 5\n",
            "separate_quoted_body.sh": 'gh pr --body "all done now" merge 5\n',
            "many_flags.sh": "gh -R o/r pr --subject s --body b --squash merge 5\n",
            "argv_with_value.py": 'subprocess.run(["gh", "pr", "--subject", subj, "merge", n])\n',
            "argv_json.json": '["gh", "pr", "--repo", "o/r", "merge", "5"]\n',
            "powershell_splat.ps1": "& gh @('pr','merge',$n)\n",
            # the route a Claude Code cloud session has for turning on auto-merge, since GraphQL is refused there (seen 2027-01-01)
            "cloud_auto_merge.sh": "gh api -X PUT repos/o/r/pulls/5/ccr/auto_merge\n",
            "cloud_auto_merge_curl.sh": "curl -X PUT https://api.github.com/repos/o/r/pulls/5/ccr/auto_merge\n",
            "cloud_auto_merge.py": 'requests.put(f"https://api.github.com/repos/{repo}/pulls/{number}/ccr/auto_merge")\n',
            "powershell_splat_flags.ps1": "& gh @('pr','--repo','o/r','merge',$n)\n",
        }
        for name, text in cases.items():
            with self.subTest(name=name):
                self.tearDown()  # each case starts from a new repository; the one the last case made is closed
                self.setUp()
                self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha"))
                self.repo.write("plugins/kit/skills/alpha/" + name, text)
                self.assertFailsWith(f"alpha/{name}: runs or names a pull request merge")

    def test_gh_pr_merge_in_a_hidden_folder_of_the_plugin_is_found(self) -> None:
        # hook templates live under `.claude/` inside a skill; only build output is skipped
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha"))
        for folder in (".claude/hooks", ".github/workflows", ".hidden"):
            with self.subTest(folder=folder):
                self.repo.write(f"plugins/kit/skills/alpha/templates/{folder}/merge.sh", "gh pr merge 5 --squash\n")
                self.assertFailsWith(f"templates/{folder}/merge.sh: runs or names")

    def test_gh_pr_merge_in_utf16_with_a_bom_is_found(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha"))
        path = self.repo.write("plugins/kit/skills/alpha/run.ps1", "x")
        path.write_bytes("gh pr merge 5 --squash\r\n".encode("utf-16"))
        self.assertFailsWith("alpha/run.ps1: runs or names")

    def test_a_file_that_cannot_be_decoded_is_reported_not_skipped(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha"))
        self.repo.write("plugins/kit/skills/alpha/blob.bin", "x").write_bytes(b"gh pr merge\xff\xfe\x80")
        self.assertFailsWith("alpha/blob.bin: cannot be read as UTF-8")

    def test_gh_pr_merge_in_a_skipped_directory_is_not_scanned(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha"))
        self.repo.write("plugins/kit/skills/alpha/__pycache__/x.pyc", "gh pr merge\n")
        self.repo.write("plugins/kit/skills/alpha/__pycache__/y.pyc", "ok").write_bytes(b"\xff\xfe\x80")
        self.assertEqual(self.repo.errors(), [])

    def test_ordinary_gh_and_merge_text_is_not_flagged(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha")
                        + "Run gh pr list, then gh pr view 5. A merge conflict is not a pull request merge.\n"
                        + "gh api repos/o/r/pulls/5/comments\n"
                        + "gh api -X POST repos/o/r/pulls/5/ccr/ready_for_review\n")
        self.assertEqual(self.repo.errors(), [])

    def test_names_that_only_start_with_merge_and_prose_about_the_merge_state_are_not_flagged(self) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha")
                        + "Use gh to read the pr merge state, not to change it. See `gh pr view 5 --json mergeStateStatus`.\n"
                        + "gh pr -R o/r view 5 --json mergeable\n"
                        + "git merge-base origin/main HEAD, then the merge-queue docs, and git merge main.\n"
                        + "gh pr checks 5 --repo o/r\nA pull request merge needs a review (gh pr list).\n"
                        + "gh pr view 5 --json mergeable --jq .mergeable; gh pr list --search merge\n"
                        + "gh -R o/r pr view 5; echo merge\n")
        self.assertEqual(self.repo.errors(), [])

    def test_a_word_built_at_run_time_is_a_documented_limit_of_reading_text(self) -> None:
        # check_kit reads text and does not run code: a variable or a command substitution that builds the word is not found
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha"))
        self.repo.write("plugins/kit/skills/alpha/var.sh", "m=merge; gh pr $m 5\n")
        self.repo.write("plugins/kit/skills/alpha/subst.sh", "gh pr $(echo merge) 5\n")
        # a git merge or push is no pull request merge (also documented in the comment of check_no_merge)
        self.repo.write("plugins/kit/skills/alpha/git.sh", "git checkout main && git merge feature && git push origin main\n")
        self.assertEqual(self.repo.errors(), [])

    def test_the_real_plugin_has_no_file_that_merges(self) -> None:
        found = check_kit.check(Path(__file__).resolve().parents[1])
        self.assertEqual([str(f) for f in found if "pull request merge" in str(f)], [])

    def test_prose_lint_skill_without_report_writer_reference_fails(self) -> None:
        self.repo.write("plugins/kit/skills/orchestrate/SKILL.md", GOOD_SKILL.format(name="orchestrate"))
        self.assertFailsWith("must reference kit:prose-lint")

    def write_prose_lint_files(self, skip: str = "") -> None:
        self.repo.write("plugins/kit/skills/prose-lint/SKILL.md", GOOD_SKILL.format(name="prose-lint"))
        for name in ("orchestrate", "improve-codebase-architecture", "pr", "to-questionnaire"):
            if name != skip:
                body = GOOD_SKILL.format(name=name) + "Lint with kit:prose-lint.\n"
                self.repo.write(f"plugins/kit/skills/{name}/SKILL.md", body)
        if skip != "report-writer":
            body = GOOD_AGENT.format(name="report-writer") + "Lint with kit:prose-lint.\n"
            self.repo.write("plugins/kit/agents/report-writer.md", body)

    def test_prose_lint_skill_with_report_writer_reference_passes(self) -> None:
        self.write_prose_lint_files()
        self.assertEqual(self.repo.errors(), [])

    def test_a_listed_prose_file_that_is_missing_fails_once_prose_lint_exists(self) -> None:
        self.write_prose_lint_files(skip="pr")
        self.assertFailsWith("listed in PROSE_LINT_FILES but missing")

    def test_report_writer_without_prose_lint_reference_fails(self) -> None:
        self.repo.write("plugins/kit/agents/report-writer.md", GOOD_AGENT.format(name="report-writer"))
        self.assertFailsWith("must reference kit:prose-lint")

    def test_glued_prose_lint_name_is_not_a_reference(self) -> None:
        self.write_prose_lint_files()
        self.repo.write("plugins/kit/skills/pr/SKILL.md", GOOD_SKILL.format(name="pr") + "Lint with mykit:prose-lint.\n")
        self.assertFailsWith("pr/SKILL.md: delivers prose for people: must reference kit:prose-lint")

    def test_longer_skill_name_is_not_a_prose_lint_reference(self) -> None:
        self.write_prose_lint_files()
        self.repo.write("plugins/kit/skills/prose-lint-extra/SKILL.md", GOOD_SKILL.format(name="prose-lint-extra"))
        self.repo.write("plugins/kit/skills/pr/SKILL.md", GOOD_SKILL.format(name="pr") + "Lint with kit:prose-lint-extra.\n")
        self.assertFailsWith("pr/SKILL.md: delivers prose for people: must reference kit:prose-lint")

    def test_prose_lint_reference_in_another_file_of_the_folder_does_not_count(self) -> None:
        self.repo.write("plugins/kit/skills/pr/SKILL.md", GOOD_SKILL.format(name="pr"))
        self.repo.write("plugins/kit/skills/pr/CREDITS.md", "kit:prose-lint\n")
        self.assertFailsWith("must reference kit:prose-lint")


class FieldsTest(unittest.TestCase):
    """Unknown frontmatter keys warn, documented fields with a wrong value fail."""

    def setUp(self) -> None:
        self.repo = Repo()

    def tearDown(self) -> None:
        self.repo.close()

    def agent(self, extra: str) -> None:
        self.repo.write("plugins/kit/agents/probe.md", f"---\nname: probe\ndescription: An agent.\n{extra}\n---\n\nBody.\n")

    def skill(self, extra: str) -> None:
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", f"---\nname: alpha\ndescription: Does a thing.\n{extra}\n---\n\nBody.\n")

    def findings(self, level: str) -> list[str]:
        return [str(f) for f in check_kit.check(self.repo.root) if f.level == level]

    def assertOne(self, level: str, fragment: str) -> None:
        found = self.findings(level)
        self.assertTrue(any(fragment in f for f in found), f"expected {level} containing {fragment!r}, got {found}")

    def assertNone(self, fragment: str) -> None:
        found = [f for f in self.findings("ERROR") + self.findings("WARN") if fragment in f]
        self.assertEqual(found, [])

    def test_field_lists_cover_every_key_a_rule_reads(self) -> None:
        self.assertLessEqual(check_kit.PLUGIN_AGENT_IGNORED_FIELDS, check_kit.AGENT_FIELDS)
        self.assertLessEqual(check_kit.RULE_KEYS - check_kit.TYPED_SKILL_FIELDS - {"disable-model-invocation"}, check_kit.AGENT_FIELDS)
        self.assertLessEqual(check_kit.TYPED_AGENT_FIELDS, check_kit.AGENT_FIELDS)
        self.assertLessEqual(check_kit.TYPED_SKILL_FIELDS, check_kit.SKILL_FIELDS)
        self.assertLessEqual({"name", "description", "disable-model-invocation"}, check_kit.SKILL_FIELDS)

    def test_agent_unknown_key_warns_and_names_the_real_field(self) -> None:
        self.agent("allowedTools: Read")
        self.assertOne("WARN", "probe.md: allowedTools: unknown agent field (did you mean tools?)")

    def test_agent_unknown_key_with_no_close_field_has_no_hint(self) -> None:
        self.agent("zzzzzz: 1")
        self.assertOne("WARN", "zzzzzz: unknown agent field")
        self.assertNone("did you mean")

    def test_agent_misspelled_key_gets_nearest_field(self) -> None:
        self.agent("maxTurn: 3")
        self.assertOne("WARN", "maxTurn: unknown agent field (did you mean maxTurns?)")

    def test_agent_documented_keys_pass(self) -> None:
        self.agent("tools: Read\nmodel: sonnet\nmemory: project\ncolor: cyan\nmaxTurns: 5\nbackground: true\neffort: high")
        self.assertNone("unknown agent field")

    def test_agent_ignored_plugin_field_stays_an_error_not_a_warning(self) -> None:
        self.agent("hooks: x")
        self.assertOne("ERROR", "field 'hooks' is ignored for plugin agents")
        self.assertNone("unknown agent field")

    def test_skill_unknown_key_warns_and_names_the_real_field(self) -> None:
        self.skill("allowedTools: Read")
        self.assertOne("WARN", "alpha/SKILL.md: allowedTools: unknown skill field (did you mean allowed-tools?)")

    def test_skill_documented_keys_pass(self) -> None:
        self.skill("argument-hint: x\nuser-invocable: false\ncontext: fork\nagent: Explore\nlicense: MIT\nmetadata:\n  a: b")
        self.assertNone("unknown skill field")

    def test_a_skill_field_in_an_agent_says_it_belongs_to_skills(self) -> None:
        self.agent("disable-model-invocation: true")
        self.assertOne("WARN", "disable-model-invocation: unknown agent field (a skill field; agents do not read it)")
        self.assertNone("did you mean")

    def test_an_agent_field_in_a_skill_says_it_belongs_to_agents(self) -> None:
        self.skill("disallowedTools: Bash")
        self.assertOne("WARN", "alpha/SKILL.md: disallowedTools: unknown skill field (an agent field; skills do not read it)")
        self.assertNone("did you mean")

    def test_unbalanced_parentheses_in_skill_tools_are_an_error_naming_the_field(self) -> None:
        for field, value in (("allowed-tools", "Read) Frob, Nope"), ("allowed-tools", "Bash(git status, Read"), ("disallowed-tools", "Bash(git status, Read")):
            self.skill(f"{field}: {value}")
            self.assertOne("ERROR", f"{field}: unbalanced parentheses")
        self.skill("allowed-tools: Read, Bash(git status*)")
        self.assertNone("unbalanced")

    def test_skill_background_must_be_a_boolean(self) -> None:
        self.skill("background: maybe")
        self.assertOne("ERROR", "SKILL.md: background: 'maybe' is not a boolean")
        self.skill("background: true")
        self.assertNone("background:")

    def test_agent_color_outside_the_documented_set_fails(self) -> None:
        self.agent("color: teal")
        self.assertOne("ERROR", "color: 'teal' is not one of red")
        self.agent("color: pink")
        self.assertNone("color:")

    def test_effort_outside_the_documented_set_fails_for_agents_and_skills(self) -> None:
        self.agent("effort: huge")
        self.assertOne("ERROR", "probe.md: effort: 'huge'")
        self.agent("effort: xhigh")
        self.assertNone("effort:")
        self.skill("effort: huge")
        self.assertOne("ERROR", "SKILL.md: effort: 'huge'")

    def test_max_turns_must_be_a_positive_integer(self) -> None:
        for bad in ("0", "-1", "3.5", "many"):
            with self.subTest(value=bad):
                self.agent(f"maxTurns: {bad}")
                self.assertOne("ERROR", "maxTurns:")
        self.agent("maxTurns: 12")
        self.assertNone("maxTurns:")

    def test_agent_background_must_be_a_boolean(self) -> None:
        self.agent("background: sometimes")
        self.assertOne("ERROR", "background: 'sometimes' is not a boolean")
        for ok in ("true", "no", "yes", "off", "false"):
            with self.subTest(value=ok):
                self.agent(f"background: {ok}")
                self.assertNone("background:")

    def test_agent_grok_flags_must_be_booleans_and_are_known_fields(self) -> None:
        for field in ("readonly", "is_background"):
            with self.subTest(field=field):
                self.agent(f"{field}: yes please")
                self.assertOne("ERROR", f"{field}: 'yes please' is not a YAML boolean")
                for ok in ("true", "false", "true # a note", "false\t# a note", "  true  "):
                    self.agent(f"{field}: {ok}")
                    self.assertNone(f"{field}:")
                for empty in ("", " # nothing here"):  # a null: the flag is not set
                    self.agent(f"{field}:{empty}")
                    self.assertEqual(self.findings("ERROR"), [])

    def test_agent_grok_flags_reject_every_other_spelling(self) -> None:
        """grok-bool-reading: quoted values, 1 and 0, yes and no, on and off, any case, a value glued to a comment, a block."""
        for field in ("readonly", "is_background"):
            for bad in ('"true"', "'false'", "1", "0", "yes", "No", "on", "OFF", "True", "FALSE", "true#note", "~", "[true]", "|"):
                with self.subTest(field=field, value=bad):
                    self.agent(f"{field}: {bad}")
                    self.assertTrue(self.findings("ERROR"), f"{field}: {bad} passed")

    def flag_errors(self, field: str, value: str) -> list[str]:
        """The ERRORs of the two rules that read an agent's frontmatter (the whole check costs 30 ms a run, too slow for 450 runs)."""
        self.agent(f"{field}: {value}")
        kit = check_kit.load_kit(self.repo.root)
        return [str(f) for rule in (check_kit.check_agents, check_kit.check_frontmatter_fields) for f in rule(kit) if f.level == "ERROR"]

    def test_grok_flags_agree_with_the_plain_tokens_for_every_case_variant_and_every_unicode_space(self) -> None:
        """grok-bool-reading, fix-failed in round 3: tRue, fALSE and a no-break space passed. The check reports an error exactly when
        the value is not the plain `true` or `false` (a space or a tab around it, or a ` # comment`, is fine). Variants: every case
        spelling of true, false, yes, no, on and off, and each Unicode space (as `str.isspace` has them) before, after and between
        the words of a value; the carriage return is a line break in YAML, so the file forms of tests/input_variants.py cover it."""
        plain = re.compile(r"[ \t]*(true|false)([ \t]+#.*)?[ \t]*")
        values = {"".join(combo) for word in ("true", "false", "yes", "no", "on", "off")
                  for combo in itertools.product(*[(c, c.upper()) for c in word])}
        spaces = [space for space in input_variants.SPACES if space != "\r"]
        values |= {pad + word + after for word in ("true", "false") for space in spaces for pad, after in ((space, ""), ("", space), (space, space))}
        values |= {"tr" + space + "ue" for space in spaces}
        count = 0
        for field in ("readonly", "is_background"):
            for value in sorted(values):
                errors = self.flag_errors(field, value)
                expected_plain = plain.fullmatch(value) is not None
                count += 1
                self.assertEqual(errors == [], expected_plain, f"{field}: {value!r} -> {errors}")
                if value.isalpha() and not expected_plain:  # a case variant is an error of this rule, naming the field
                    self.assertTrue(any(f"{field}:" in e for e in errors), f"{field}: {value!r} -> {errors}")
        self.assertGreater(count, 400)

    def test_skill_context_only_accepts_fork(self) -> None:
        self.skill("context: inline")
        self.assertOne("ERROR", "context: 'inline' is not one of fork")
        self.skill("context: fork")
        self.assertNone("context:")

    def test_skill_agent_needs_context_fork(self) -> None:
        self.skill("agent: Explore")
        self.assertOne("ERROR", "agent is only read together with context: fork")
        self.skill("agent: Explore\ncontext: fork")
        self.assertNone("agent is only read")

    def test_skill_user_invocable_must_be_a_boolean(self) -> None:
        self.skill("user-invocable: nope")
        self.assertOne("ERROR", "user-invocable: 'nope' is not a boolean")
        self.skill("user-invocable: no")
        self.assertNone("user-invocable:")

    def test_skill_tool_names_go_through_the_unknown_tool_warning(self) -> None:
        self.skill("allowed-tools: Read Bash(git status *), Frobnicate")
        self.assertOne("WARN", "allowed-tools: unknown tool 'Frobnicate'")
        self.assertNone("unknown tool 'Read'")
        self.assertNone("unknown tool 'Bash'")
        self.skill("disallowed-tools:\n  - Grep\n  - Nope")
        self.assertOne("WARN", "disallowed-tools: unknown tool 'Nope'")
        self.assertNone("unknown tool 'Grep'")


class FrontmatterTest(unittest.TestCase):
    def test_parses_scalars_quotes_and_lists(self) -> None:
        fm = check_kit.parse_frontmatter('---\nname: a\ndescription: "x: y"\nskills:\n  - s1\n  - kit:s2\n---\nbody')
        self.assertEqual(fm, {"name": "a", "description": "x: y", "skills": ["s1", "kit:s2"]})


class OneSourceTest(unittest.TestCase):
    """Rule R10: a tracked copy of a kit agent or skill outside plugins/kit is an error (`git ls-files`, `.claude/` included);
    an untracked file is not looked at."""

    def setUp(self) -> None:
        self.repo = Repo()
        run_git("init", "-q", cwd=self.repo.root, check=True)

    def tearDown(self) -> None:
        self.repo.close()

    def track(self, rel: str, text: str = "copy\n") -> None:
        self.repo.write(rel, text)
        run_git("add", "-f", rel, cwd=self.repo.root, check=True)

    def one_source_errors(self) -> list[str]:
        return [e for e in self.repo.errors() if "one source" in e]

    def test_clean_tree_passes(self) -> None:
        self.assertEqual(self.repo.errors(), [])

    def test_a_copied_agent_fails_naming_the_fix(self) -> None:
        self.track("CURSOR/agents/probe.md")
        errors = self.one_source_errors()
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("CURSOR/agents/probe.md", errors[0])
        self.assertIn("delete the copy", errors[0])

    def test_a_copied_skill_fails(self) -> None:
        self.track("somewhere/deep/alpha/SKILL.md")
        self.assertEqual(len(self.one_source_errors()), 1)

    def test_a_tracked_claude_folder_copy_fails_and_an_untracked_one_does_not(self) -> None:
        """one-source-claude-dir: `.claude/agents/critic.md` and `.claude/skills/tdd/SKILL.md` were skipped before."""
        self.repo.write("plugins/kit/skills/tdd/SKILL.md", GOOD_SKILL.format(name="tdd"))
        self.repo.write(".claude/agents/probe.md", "local\n")
        self.repo.write(".claude/skills/tdd/SKILL.md", "local\n")
        self.repo.write(".claude/worktrees/x/agents/probe.md", "a worktree\n")
        self.assertEqual(self.one_source_errors(), [])
        self.track(".claude/agents/probe.md")
        self.track(".claude/skills/tdd/SKILL.md")
        errors = self.one_source_errors()
        self.assertEqual(sorted(e.split(":")[0].replace("ERROR ", "") for e in errors), [".claude/agents/probe.md", ".claude/skills/tdd/SKILL.md"])

    def test_other_names_and_folders_pass(self) -> None:
        for rel in ("CURSOR/agents/other.md", "docs/agents/probe.md.txt", "docs/notes/probe.md", "docs/other/SKILL.md"):
            self.track(rel, "x\n")
        self.assertEqual(self.one_source_errors(), [])

    def test_the_kit_itself_is_not_a_copy(self) -> None:
        self.track("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe"))
        self.assertEqual(self.one_source_errors(), [])

    def test_outside_a_git_repository_the_rule_says_so_instead_of_passing_silently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(self.repo.root, Path(tmp) / "r", ignore=shutil.ignore_patterns(".git"))
            findings = check_kit.check(Path(tmp) / "r")
        self.assertTrue(any(f.level == "WARN" and "not a git repository" in f.message for f in findings), findings)


class GrokManifestTest(unittest.TestCase):
    """Rule R4: the Grok Build manifest, the ship table and the marketplace entry agree with the Claude manifest and the agents."""

    CLAUDE = {"name": "kit", "version": "1.0.0", "description": "Desc."}
    GROK = {"name": "kit", "version": "1.0.0", "description": "Desc.", "skills": "./skills/", "agents": ["./agents/probe.md"]}
    TABLE = {"probe": {"ship": True}}
    MARKET = {"name": "m", "owner": {"name": "o"}, "plugins": [{"name": "kit", "source": "./plugins/kit"}]}
    OFF = {"ship": False, "reason": "no write limit in Grok", "fallback": "review it yourself in the main session"}
    TABLE_PATH = "docs/platforms/grok-agents.json"
    REFERENCE = "plugins/kit/skills/platforms/references/grok-build.md"

    def setUp(self) -> None:
        self.repo = Repo()
        self.put("plugins/kit/.claude-plugin/plugin.json", self.CLAUDE)
        self.put("plugins/kit/.cursor-plugin/plugin.json", self.GROK)
        self.put(self.TABLE_PATH, self.TABLE)
        self.put(".cursor-plugin/marketplace.json", self.MARKET)
        self.put(".claude-plugin/marketplace.json", self.MARKET)  # the comparand of the Grok marketplace entry

    def tearDown(self) -> None:
        self.repo.close()

    def put(self, rel: str, data: object) -> None:
        self.repo.write(rel, json.dumps(data))

    def manifest(self, **fields: object) -> None:
        self.put("plugins/kit/.cursor-plugin/plugin.json", {**self.GROK, **fields})

    def unship(self, name: str = "risky", entry: dict | None = None, listed: bool = False) -> None:
        self.repo.write(f"plugins/kit/agents/{name}.md", GOOD_AGENT.format(name=name))
        self.put(self.TABLE_PATH, {**self.TABLE, name: self.OFF if entry is None else entry})

    def assertFailsWith(self, fragment: str) -> None:
        errors = self.repo.errors()
        self.assertTrue(any(fragment in e for e in errors), f"expected an error containing {fragment!r}, got {errors}")

    def test_consistent_layout_passes(self) -> None:
        self.assertEqual(self.repo.errors(), [])

    def test_no_grok_file_at_all_means_no_rule(self) -> None:
        for rel in ("plugins/kit/.cursor-plugin/plugin.json", self.TABLE_PATH, ".cursor-plugin/marketplace.json"):
            (self.repo.root / rel).unlink()
        self.assertEqual(self.repo.errors(), [])

    def test_a_ship_table_or_marketplace_without_the_manifest_fails_instead_of_turning_the_rule_off(self) -> None:
        (self.repo.root / "plugins/kit/.cursor-plugin/plugin.json").unlink()
        self.assertFailsWith("plugins/kit/.cursor-plugin/plugin.json: is missing but")
        (self.repo.root / self.TABLE_PATH).unlink()
        self.assertFailsWith("is missing but .cursor-plugin/marketplace.json exists")

    def test_a_missing_marketplace_with_the_manifest_fails(self) -> None:
        (self.repo.root / ".cursor-plugin/marketplace.json").unlink()
        self.assertFailsWith(".cursor-plugin/marketplace.json: is missing but plugins/kit/.cursor-plugin/plugin.json exists")

    def test_a_manifest_that_is_not_an_object_fails(self) -> None:
        self.repo.write("plugins/kit/.cursor-plugin/plugin.json", "[1]")
        self.assertFailsWith("is not a JSON object")

    def test_the_skills_field_must_be_the_plugins_skills_folder(self) -> None:
        for value in ("./other/", "./skills/../x", None):
            with self.subTest(value=value):
                self.manifest(skills=value)
                self.assertFailsWith("'skills' is")
        self.manifest(skills="skills")  # another spelling of the same folder
        self.assertEqual(self.repo.errors(), [])

    def test_a_version_that_differs_fails(self) -> None:
        self.manifest(version="0.9.0")
        self.assertFailsWith("'version' is '0.9.0' but the Claude manifest has '1.0.0'")

    def test_a_description_that_differs_fails(self) -> None:
        self.manifest(description="Other.")
        self.assertFailsWith("'description' is")

    def test_a_missing_or_unreadable_claude_manifest_is_an_error_not_an_empty_comparand(self) -> None:
        """r4-unenforced-branches: `or {}` made a deleted Claude plugin.json compare the Grok manifest with nothing."""
        claude = self.repo.root / "plugins/kit/.claude-plugin/plugin.json"
        claude.unlink()
        self.assertFailsWith("plugins/kit/.claude-plugin/plugin.json: is missing or not a JSON object")
        claude.write_text("[1]", encoding="utf-8")
        self.assertFailsWith("plugins/kit/.claude-plugin/plugin.json: is missing or not a JSON object")
        claude.write_text("{not json", encoding="utf-8")
        self.assertFailsWith("plugins/kit/.claude-plugin/plugin.json: is missing or not a JSON object")

    def test_a_missing_or_unreadable_claude_marketplace_is_an_error_not_an_empty_comparand(self) -> None:
        claude = self.repo.root / ".claude-plugin/marketplace.json"
        claude.unlink()
        self.assertFailsWith(".claude-plugin/marketplace.json: is missing or not a JSON object")
        claude.write_text("{not json", encoding="utf-8")
        self.assertFailsWith(".claude-plugin/marketplace.json: is missing or not a JSON object")
        self.put(".claude-plugin/marketplace.json", {**self.MARKET, "plugins": [{"name": "other", "source": "./plugins/kit"}]})
        self.assertFailsWith(".claude-plugin/marketplace.json: has no 'plugins' entry named 'kit'")
        self.put(".claude-plugin/marketplace.json", {**self.MARKET, "plugins": "kit"})
        self.assertFailsWith(".claude-plugin/marketplace.json: has no 'plugins' entry named 'kit'")

    def test_a_name_that_differs_fails(self) -> None:
        self.manifest(name="other")
        self.assertFailsWith("'name' is 'other'")

    def test_a_missing_ship_table_fails(self) -> None:
        (self.repo.root / self.TABLE_PATH).unlink()
        self.assertFailsWith("docs/platforms/grok-agents.json is missing")

    def test_an_agent_without_a_ship_entry_fails(self) -> None:
        self.repo.write("plugins/kit/agents/extra.md", GOOD_AGENT.format(name="extra"))
        self.assertFailsWith("agent 'extra' has no entry in docs/platforms/grok-agents.json")

    def test_a_ship_entry_without_an_agent_fails(self) -> None:
        self.put(self.TABLE_PATH, {**self.TABLE, "ghost": {"ship": True}})
        self.assertFailsWith("entry 'ghost' has no file in plugins/kit/agents")

    def test_a_ship_value_that_is_not_a_boolean_fails(self) -> None:
        self.put(self.TABLE_PATH, {"probe": {"ship": "yes"}})
        self.assertFailsWith("\"ship\" must be true or false")

    def test_an_entry_that_is_not_an_object_fails(self) -> None:
        self.put(self.TABLE_PATH, {"probe": "ship"})
        self.assertFailsWith("entry 'probe' is not a JSON object")

    def test_ship_false_without_a_reason_or_a_fallback_fails_naming_each(self) -> None:
        self.put(self.TABLE_PATH, {"probe": {"ship": False}})
        self.manifest(agents=[])
        self.assertFailsWith("ship false needs a non-empty \"reason\"")
        self.assertFailsWith("ship false needs a non-empty \"fallback\"")
        self.put(self.TABLE_PATH, {"probe": {"ship": False, "reason": "r", "fallback": "  "}})
        self.assertFailsWith("ship false needs a non-empty \"fallback\"")

    def test_a_manifest_list_with_an_unshipped_agent_fails(self) -> None:
        self.put(self.TABLE_PATH, {"probe": self.OFF})
        self.assertFailsWith("'agents' lists ./agents/probe.md but its ship entry is false")

    def test_a_manifest_list_missing_a_shipped_agent_fails(self) -> None:
        self.manifest(agents=[])
        self.assertFailsWith("'agents' is missing ./agents/probe.md")

    def test_a_manifest_agents_path_that_does_not_exist_fails(self) -> None:
        self.manifest(agents=["./agents/probe.md", "./agents/gone.md"])
        self.assertFailsWith("'agents' path ./agents/gone.md does not exist")

    def test_every_spelling_of_a_valid_path_is_accepted_and_never_reported_missing(self) -> None:
        for spelling in ("agents/probe.md", "./agents/probe.md", "././agents/probe.md"):
            with self.subTest(spelling=spelling):
                self.manifest(agents=[spelling])
                self.assertEqual(self.repo.errors(), [])
        self.manifest(agents="./agents/probe.md")  # a string is one path
        self.assertEqual(self.repo.errors(), [])

    def test_a_duplicate_a_skill_file_and_an_escaping_path_fail(self) -> None:
        self.manifest(agents=["./agents/probe.md", "agents/probe.md"])
        self.assertFailsWith("lists agents/probe.md twice")
        self.manifest(agents=["./agents/probe.md", "./skills/alpha/SKILL.md"])
        self.assertFailsWith("is not an agent file of the kit")
        for bad in ("../kit/agents/probe.md", "/agents/probe.md", "C:/agents/probe.md", "./agents/../agents/probe.md"):
            with self.subTest(bad=bad):
                self.manifest(agents=["./agents/probe.md", bad])
                self.assertFailsWith("absolute, climbs out")

    def test_a_backslash_in_a_path_is_an_error_on_every_os(self) -> None:
        """r4-backslash-pass: POSIX reads a backslash as a file name character, so a path that works on Windows only fails."""
        for bad in (".\\agents\\probe.md", "agents\\probe.md", "./agents\\probe.md"):
            with self.subTest(bad=bad):
                self.manifest(agents=[bad])
                self.assertFailsWith("holds a backslash")
        self.manifest(skills=".\\skills\\")
        self.assertFailsWith("'skills' is")

    def test_the_skills_folder_is_matched_case_sensitively(self) -> None:
        for bad in ("./Skills/", "./SKILLS", "./skills/Alpha/..", "./skills2/"):
            with self.subTest(bad=bad):
                self.manifest(skills=bad)
                self.assertFailsWith("'skills' is")
        for good in ("./skills/", "./skills", "skills/"):
            with self.subTest(good=good):
                self.manifest(skills=good)
                self.assertEqual(self.repo.errors(), [])

    def test_the_case_of_a_path_is_not_folded(self) -> None:
        self.manifest(agents=["./agents/Probe.md"])
        self.assertFailsWith("'agents' is missing ./agents/probe.md")

    def test_the_directory_form_ships_every_agent_so_it_fails_when_one_is_unshipped(self) -> None:
        self.manifest(agents="./agents/")
        self.assertEqual(self.repo.errors(), [])
        self.manifest(agents=["./agents/"])
        self.assertEqual(self.repo.errors(), [])
        self.unship()
        self.assertFailsWith("is the directory ./agents/, which ships every agent, but risky has ship false")

    def test_agents_in_the_marketplace_entry_fail(self) -> None:
        entry = {"name": "kit", "source": "./plugins/kit", "agents": ["./agents/probe.md"]}
        self.put(".cursor-plugin/marketplace.json", {**self.MARKET, "plugins": [entry]})
        self.assertFailsWith("marketplace entry 'kit' has an 'agents' field")

    def test_the_marketplace_needs_a_kit_entry_with_the_plugin_source(self) -> None:
        for label, data in (
            ("empty plugins", {**self.MARKET, "plugins": []}),
            ("a JSON array", [self.MARKET]),
            ("name Kit", {**self.MARKET, "plugins": [{"name": "Kit", "source": "./plugins/kit"}]}),
            ("another plugin", {**self.MARKET, "plugins": [{"name": "other", "source": "./plugins/kit"}]}),
        ):
            with self.subTest(label=label):
                self.put(".cursor-plugin/marketplace.json", data)
                errors = self.repo.errors()
                self.assertTrue(any("marketplace.json" in e and ("no 'plugins' entry named 'kit'" in e or "not a JSON object" in e) for e in errors), errors)
        self.put(".cursor-plugin/marketplace.json", {**self.MARKET, "plugins": [{"name": "kit", "source": "./other"}]})
        self.assertFailsWith("'source' is './other'; it must be \"./plugins/kit\"")

    def test_the_marketplace_entry_equals_the_claude_entry_except_fields_only_grok_has(self) -> None:
        claude = {**self.MARKET, "plugins": [{"name": "kit", "source": "./plugins/kit", "description": "Plugin."}]}
        self.put(".claude-plugin/marketplace.json", claude)
        self.assertFailsWith("entry 'kit': 'description' is None but the Claude marketplace has 'Plugin.'")
        self.put(".cursor-plugin/marketplace.json", {**self.MARKET, "plugins": [{"name": "kit", "source": "./plugins/kit", "description": "Other."}]})
        self.assertFailsWith("'description' is 'Other.' but the Claude marketplace has 'Plugin.'")
        self.put(".cursor-plugin/marketplace.json", {**self.MARKET, "plugins": [{"name": "kit", "source": "./plugins/kit", "description": "Plugin.", "category": "dev"}]})
        self.assertEqual(self.repo.errors(), [])

    def test_a_pointer_sentence_outside_the_body_does_not_count(self) -> None:
        """r4-unenforced-branches: the sentence in the frontmatter (a value or a comment) is not read by the session."""
        for frontmatter in (f"description: {POINTER}", f"# {POINTER}"):
            with self.subTest(frontmatter=frontmatter):
                self.repo.write("plugins/kit/agents/probe.md", f"---\nname: probe\n{frontmatter}\ntools: Read\n---\n\nBody.\n")
                self.assertFailsWith("plugins/kit/agents/probe.md: lacks the Grok Build pointer sentence")

    def test_an_agent_without_the_pointer_sentence_fails(self) -> None:
        self.repo.write("plugins/kit/agents/probe.md", "---\nname: probe\ndescription: An agent.\ntools: Read, Grep\n---\n\nBody.\n")
        self.assertFailsWith("plugins/kit/agents/probe.md: lacks the Grok Build pointer sentence")

    def test_a_skill_naming_an_unshipped_agent_without_a_fallback_fails(self) -> None:
        self.unship(entry={"ship": False, "reason": "no write limit in Grok", "fallback": ""})
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "Hand off to kit:risky.\n")
        self.assertFailsWith("names kit:risky, which is not shipped to Grok Build")
        self.assertFailsWith("ship false needs a non-empty \"fallback\"")

    def test_a_shipped_agent_naming_an_unshipped_agent_without_a_fallback_fails(self) -> None:
        self.unship(entry={"ship": False, "reason": "no write limit in Grok", "fallback": " "})
        self.repo.write("plugins/kit/agents/probe.md", GOOD_AGENT.format(name="probe") + "Ask kit:risky.\n")
        self.assertFailsWith("plugins/kit/agents/probe.md: names kit:risky")

    def test_a_file_that_is_not_markdown_is_scanned_too(self) -> None:
        self.unship(entry={"ship": False, "reason": "r", "fallback": ""})
        self.repo.write("plugins/kit/skills/alpha/helper.py", "# send work to kit:risky\n")
        self.repo.write("plugins/kit/skills/alpha/templates/hooks/guard.txt", "kit:risky\n")
        errors = [e for e in self.repo.errors() if "names kit:risky" in e]
        self.assertEqual(len(errors), 2, errors)
        (self.repo.root / "plugins/kit/skills/alpha/blob.bin").write_bytes(b"\xff\xfe kit:risky \x00")  # not UTF-8: skipped, no crash
        self.assertEqual(len([e for e in self.repo.errors() if "names kit:risky" in e]), 2)

    def test_a_backticked_name_or_subagent_type_of_an_unshipped_agent_fails_but_a_plain_word_passes(self) -> None:
        """r4-bare-names: Grok Build text names an agent as `risky` or subagent_type "risky"; plain English words are not looked for."""
        self.unship(entry={"ship": False, "reason": "r", "fallback": ""})
        for text in ("Ask `risky` to look.\n", 'Call Task with subagent_type: "risky".\n', "spawn_subagent(subagent_type='risky')\n"):
            with self.subTest(text=text):
                self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + text)
                errors = [e for e in self.repo.errors() if "names `risky`" in e]
                self.assertEqual(len(errors), 1, self.repo.errors())
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "A risky change needs care.\n")
        self.assertEqual([e for e in self.repo.errors() if "names" in e], [])

    def test_a_utf16_file_with_a_bom_is_scanned_for_unshipped_agents(self) -> None:
        self.unship(entry={"ship": False, "reason": "r", "fallback": ""})
        (self.repo.root / "plugins/kit/skills/alpha/note.txt").write_bytes("Hand off to kit:risky.\n".encode("utf-16"))
        self.assertFailsWith("note.txt: names kit:risky")

    def test_the_fallback_must_sit_in_one_row_with_the_agent_name(self) -> None:
        """r4-unenforced-branches: the name in one row and the fallback text in another does not show a reader what to do."""
        self.unship()
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "Hand off to kit:risky.\n")
        self.repo.write(self.REFERENCE, f"| `risky` | other |\n| `x` | {self.OFF['fallback']} |\n")
        self.assertFailsWith("in one Markdown table row")
        self.repo.write(self.REFERENCE, f"| `risky` | {self.OFF['fallback']} |\n")
        self.assertEqual(self.repo.errors(), [])

    def test_a_fallback_outside_a_table_row_does_not_count(self) -> None:
        """r4-unenforced-branches, fix-failed twice: a line holding both words passed in an HTML comment or a sentence (round 3)."""
        self.unship()
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "Hand off to kit:risky.\n")
        fallback = self.OFF["fallback"]
        row = f"| `risky` | {fallback} |"
        for label, text in {
            "an HTML comment on one line": f"<!-- {row} -->\n",
            "a row inside a multi-line HTML comment": f"<!--\n{row}\n-->\n",
            "a prose line": f"Do not hand off to risky ever; {fallback}\n",
            "a bullet": f"- risky: {fallback}\n",
            "a fenced code block": f"```\n{row}\n```\n",
            "a row indented as code": f"    {row}\n",
            "a row with the name only": "| `risky` | other |\n",
            "the name and the text in two rows": f"| `risky` | other |\n| `x` | {fallback} |\n",
        }.items():
            with self.subTest(label=label):
                self.repo.write(self.REFERENCE, text)
                self.assertFailsWith("in one Markdown table row")
        for label, text in {"a plain row": f"{row}\n", "a table with a header": f"| Agent | Instead |\n|---|---|\n{row}\n",
                            "a row after a comment": f"<!-- note -->\n{row}\n", "an indented row": f"  {row}\n",
                            "the name and text in separate cells of one row": f"| x | `risky` | y | {fallback} | z |\n"}.items():
            with self.subTest(label=label):
                self.repo.write(self.REFERENCE, text)
                self.assertEqual(self.repo.errors(), [], label)

    def test_an_unshipped_agent_naming_itself_or_another_unshipped_one_passes(self) -> None:
        self.repo.write("plugins/kit/agents/risky.md", GOOD_AGENT.format(name="risky") + "Same as kit:risky.\n")
        self.put(self.TABLE_PATH, {**self.TABLE, "risky": {"ship": False, "reason": "r", "fallback": "f"}})
        self.repo.write(self.REFERENCE, "| `risky` | f |\n")
        self.assertEqual(self.repo.errors(), [])

    def test_a_reference_to_an_unshipped_agent_with_a_fallback_passes_when_the_grok_reference_lists_it(self) -> None:
        self.unship()
        self.repo.write("plugins/kit/skills/alpha/SKILL.md", GOOD_SKILL.format(name="alpha") + "Hand off to kit:risky.\n")
        self.assertFailsWith("does not list the unshipped agent 'risky' with its fallback")
        self.repo.write(self.REFERENCE, f"| `kit:risky` | {self.OFF['fallback']} |\n")
        self.assertEqual(self.repo.errors(), [])
        self.repo.write(self.REFERENCE, "| `kit:risky` | something else |\n")
        self.assertFailsWith("does not list the unshipped agent 'risky' with its fallback")


class GrokUnshipRealRepoTest(unittest.TestCase):
    """Unshipping an agent of this repo: the coordinator's allowlist and R4(e) must not contradict each other (r4-roster-conflict)."""

    COPIED = ("plugins", "docs", ".cursor-plugin", ".claude-plugin", "README.md", "README.vi.md", "CLAUDE.md", "NOTICE", "upstream.json", "UPSTREAM.md", "LICENSES")

    def unshipped_copy(self, fallback: str | None) -> list[str]:
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "repo"
            copy.mkdir()
            for name in self.COPIED:
                source = root / name
                if source.is_dir():
                    shutil.copytree(source, copy / name, ignore=shutil.ignore_patterns("__pycache__", ".git"))
                elif source.exists():
                    shutil.copy(source, copy / name)
            table = copy / "docs/platforms/grok-agents.json"
            data = json.loads(table.read_text(encoding="utf-8"))
            data["critic"] = {"ship": False, "reason": "test: unshipped"}
            if fallback is not None:
                data["critic"]["fallback"] = fallback
            table.write_text(json.dumps(data), encoding="utf-8")
            manifest = copy / "plugins/kit/.cursor-plugin/plugin.json"
            body = json.loads(manifest.read_text(encoding="utf-8"))
            body["agents"].remove("./agents/critic.md")
            manifest.write_text(json.dumps(body), encoding="utf-8")
            if fallback is not None:
                reference = copy / "plugins/kit/skills/platforms/references/grok-build.md"
                reference.write_text(reference.read_text(encoding="utf-8") + f"\n| `critic` | {fallback} |\n", encoding="utf-8")
            # The leak check reads `.leaked-terms` or $KIT_LEAKED_TERMS, which differ between this machine, CI and a fork pull
            # request, and the copy is not a git repository; a leak error here would be about the environment, not about unshipping.
            return [str(f) for f in check_kit.check(copy) if f.level == "ERROR" and "leak" not in f.message.lower()]

    def test_unshipping_critic_with_a_fallback_passes_every_check(self) -> None:
        self.assertEqual(self.unshipped_copy("review the plan yourself against the critic checklist"), [])

    def test_unshipping_critic_without_a_fallback_fails_naming_fallback(self) -> None:
        errors = self.unshipped_copy(None)
        self.assertTrue(any('non-empty "fallback"' in e for e in errors), errors)


class BodyReaderTest(unittest.TestCase):
    def test_body_goes_through_the_one_reader_of_the_frontmatter_bounds(self) -> None:
        """frontmatter-second-reader: `_body` searched for the closing `---` itself, a second reader of the bounds that the
        comment at `frontmatter_lines` says does not exist. An AST check: `_body` calls `frontmatter_lines` and does not look for
        a `---` of its own."""
        tree = ast.parse((Path(__file__).resolve().parents[1] / "scripts" / "check_kit.py").read_text(encoding="utf-8"))
        (body,) = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "_body"]
        called = {call.func.id for call in ast.walk(body) if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)}
        self.assertIn("frontmatter_lines", called)
        self.assertNotIn('"---"', ast.unparse(body).replace("'", '"'))

    def test_body_is_what_follows_the_closing_line(self) -> None:
        cases = {"---\na: 1\n---\nBody.\nMore.\n": "Body.\nMore.\n", "---\na: 1\n---": "", "---\r\na: 1\r\n---\r\nBody.": "Body.",
                 "no frontmatter\n": "no frontmatter\n", "---\nunclosed\n": "---\nunclosed\n", "----\na: 1\n---\nB": "----\na: 1\n---\nB"}
        for text, body in cases.items():
            with self.subTest(text=text):
                self.assertEqual(check_kit._body(text), body)


class KitCheckPathCopyTest(unittest.TestCase):
    def test_the_documented_command_works_with_a_copy_outside_scripts(self) -> None:
        """kit-check-path-import: `KIT_CHECK_PATH=<copy of check_kit.py> python -m unittest tests.test_frontmatter_yaml` (CLAUDE.md,
        Commands) failed with ModuleNotFoundError for git_env when the copy sat in another folder. One test of that module is
        run, in a process started at the repository root as the command is; the copy comes from a throwaway folder."""
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / "check_kit.py"
            shutil.copy(root / "scripts" / "check_kit.py", copy)
            env = {name: value for name, value in os.environ.items() if name != "PYTHONPATH"}
            env["KIT_CHECK_PATH"] = str(copy)
            done = subprocess.run([sys.executable, "-m", "unittest", "tests.test_frontmatter_yaml.FrontmatterAgreesWithYaml.test_bounds_have_one_reader"],
                                  cwd=root, env=env, capture_output=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace")[-1500:])


class RealRepoTest(unittest.TestCase):
    def test_this_repo_passes(self) -> None:
        root = Path(__file__).resolve().parents[1]
        errors = [str(f) for f in check_kit.check(root) if f.level == "ERROR"]
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
