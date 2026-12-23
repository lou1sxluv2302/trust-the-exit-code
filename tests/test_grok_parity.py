"""docs/platforms/grok-parity.md: a row for every mechanism the plan names, numbered rows, an honest status for the hook keys.

Why: round 2 and round 3 of the review found the table short of a row the plan asked for (plan line 13 lists the mechanisms
that need a parity row; the review gate was missing, a fix that failed once already), and rows 22 and 23 said `compensate`
while nothing in the kit works around the TUI's camelCase hook keys (the Stop prose gate is frozen, owner 2026-12-20). Since
2026-12-23 row 23 is no longer one of them: tool events carry `tool_input` too (docs/platforms/grok-research.md, G-23, G-55),
and a recording on 2.0.25 showed the hook entry of kit 0.9.4 blocking on Linux and Windows (G-54).

`MECHANISMS` is the plan's list, in English, each with a pattern its row's "Claude Code mechanism" cell must match. Adding a
mechanism to the plan means adding it here: the test is the list. Rows are numbered 1..N without a gap and the intro says N.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from git_env import run_git  # noqa: E402
PARITY = ROOT / "docs/platforms/grok-parity.md"

MECHANISMS: dict[str, list[str]] = {
    "agents and their fields": [r"`tools:`", r"`disallowedTools:`", r"`model: inherit`", r"`skills:`"],
    "own worktree": [r"`isolation: worktree`"],
    "agent as main session": [r"Agent as the main session"],
    "typed (user-only) skills": [r"`disable-model-invocation: true`"],
    "blocking hooks": [r"PreToolUse blocks with exit 2"],
    "review gate": [r"Review gate"],
    "memory": [r"`memory: project`"],
    "background runs": [r"[Bb]ackground"],
    "asking the user": [r"AskUserQuestion"],
}


def rows(text: str) -> list[list[str]]:
    out = []
    for line in text.splitlines():
        if re.match(r"\| \d+ \|", line):
            out.append([cell.strip() for cell in line.strip().strip("|").split(" | ")])
    return out


def missing_mechanisms(text: str) -> list[str]:
    cells = [row[1] for row in rows(text)]
    return [f"{name}: {pattern}" for name, patterns in MECHANISMS.items() for pattern in patterns
            if not any(re.search(pattern, cell) for cell in cells)]


class ParityTest(unittest.TestCase):
    def setUp(self) -> None:
        self.text = PARITY.read_text(encoding="utf-8")

    def test_every_mechanism_of_the_plan_has_a_row(self) -> None:
        self.assertEqual(missing_mechanisms(self.text), [])

    def test_the_check_fails_on_the_table_of_10c320b_which_had_no_review_gate_row(self) -> None:
        old = run_git("show", "10c320b:docs/platforms/grok-parity.md", cwd=ROOT, capture_output=True)
        if old.returncode != 0:  # a shallow clone has no such commit: the same table without its review gate row proves the rule
            old_text = "\n".join(line for line in self.text.splitlines() if "Review gate" not in line)
        else:
            old_text = old.stdout.decode("utf-8")
        self.assertEqual(missing_mechanisms(old_text), ["review gate: Review gate"])

    def test_rows_are_numbered_without_a_gap_and_the_intro_counts_them(self) -> None:
        numbers = [int(row[0]) for row in rows(self.text)]
        self.assertEqual(numbers, list(range(1, len(numbers) + 1)))
        self.assertIn(f"lists the {len(numbers)} Claude Code mechanisms", self.text)
        self.assertTrue(all(len(row) == 6 for row in rows(self.text)), "a row does not have six cells")

    def test_the_camelcase_hook_key_rows_say_none_until_phase_3(self) -> None:
        by_number = {int(row[0]): row for row in rows(self.text)}
        for number in (22, 34):  # the Stop keys are camelCase only
            with self.subTest(row=number):
                status = by_number[number][4]
                self.assertTrue(status.startswith("none until phase 3"), status)
                self.assertNotIn("compensate", status)

    def test_the_tool_event_row_claims_no_more_than_was_seen(self) -> None:
        row = next(row for row in rows(self.text) if row[0] == "23")
        self.assertIn("`tool_input` and `toolInput`", row[3])
        self.assertIn("since kit 0.9.4", row[4])  # recorded on 2.0.25: the command line before it started nothing on Windows
        self.assertIn("`Write` edit", row[4])  # no other tool was tried

    def test_every_research_id_the_table_cites_exists(self) -> None:
        research = (ROOT / "docs/platforms/grok-research.md").read_text(encoding="utf-8")
        have = set(re.findall(r"^\| (G-\d\d) \|", research, re.M))
        cited = set(re.findall(r"G-\d\d", self.text)) - {"G-NN"}
        self.assertTrue(cited)
        self.assertEqual(sorted(cited - have), [])


if __name__ == "__main__":
    unittest.main()
