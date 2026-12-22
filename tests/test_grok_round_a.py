"""docs/platforms/grok-round-a.md: every probe states two different outcomes, and every parity row marked for round A names a probe that exists.

Why: round A runs on a real Grok Build and is pinned on one commit, so a probe whose two outcomes look the same cannot
tell the answers apart (found in review rounds 1 and 2). A probe is a line `<ID>. <title>` (R1, A4, H2, P7, R9.3) and
runs to the next one or the next heading; it needs an `Action:` or `Record:` line (R9 steps carry their text in the title)
and exactly one line `Outcomes: If <condition>: you see <X>. If not: you see <Y>.` with X and Y different after
lower-casing and collapsing white space. A fenced toml block in the document must parse (round A once told the tester to
write `[subagents]` twice).
"""
from __future__ import annotations

import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROUND_A = ROOT / "docs/platforms/grok-round-a.md"
PARITY = ROOT / "docs/platforms/grok-parity.md"

HEADING_RE = re.compile(r"^([A-Z]\d+(?:\.\d+)?)\. \S")
OUTCOMES_RE = re.compile(r"^Outcomes: If (?!not\b)(?P<cond>.+?): you see (?P<yes>.+?)\. If not: you see (?P<no>.+?)\.?$")


def probes(text: str) -> dict[str, list[str]]:
    """probe id -> its lines."""
    found: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in text.splitlines():
        match = HEADING_RE.match(line)
        if match:
            current = found.setdefault(match.group(1), [])
            current.append(line)
        elif line.startswith("#"):
            current = None
        elif current is not None:
            current.append(line)
    return found


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip(" .")


def problems(text: str) -> list[str]:
    out: list[str] = []
    found = probes(text)
    if not found:
        return ["no probe found"]
    for pid, lines in found.items():
        outcome_lines = [l for l in lines if l.startswith("Outcomes:")]
        if len(outcome_lines) != 1:
            out.append(f"{pid}: {len(outcome_lines)} Outcomes lines, need exactly one")
            continue
        match = OUTCOMES_RE.match(outcome_lines[0])
        if not match:
            out.append(f"{pid}: the Outcomes line is not 'Outcomes: If <condition>: you see <X>. If not: you see <Y>.'")
        elif normalise(match["yes"]) == normalise(match["no"]) or not normalise(match["yes"]) or not normalise(match["no"]):
            out.append(f"{pid}: the two outcomes are identical or empty")
        if "." not in pid and not any(l.startswith(("Action:", "Record:")) for l in lines):
            out.append(f"{pid}: no Action: or Record: line")
    for block in re.findall(r"```toml\n(.*?)```", text, re.S):
        try:
            tomllib.loads(block)
        except tomllib.TOMLDecodeError as error:
            out.append(f"a toml block does not parse: {error}")
    return out


class RoundATest(unittest.TestCase):
    def test_every_probe_has_two_different_outcomes(self) -> None:
        self.assertEqual(problems(ROUND_A.read_text(encoding="utf-8")), [])

    def test_the_check_names_a_probe_without_outcomes_and_one_with_identical_outcomes(self) -> None:
        good = "R1. A.\nAction: a.\nRecord: r.\nOutcomes: If it holds: you see a thing. If not: you see another thing.\n"
        self.assertEqual(problems(good), [])
        none = "R1. A.\nAction: a.\nRecord: r.\n"
        self.assertTrue(any("0 Outcomes lines" in p for p in problems(none)))
        same = "R1. A.\nAction: a.\nOutcomes: If it holds: you see a thing. If not: you see a  Thing.\n"
        self.assertTrue(any("identical" in p for p in problems(same)))
        half = "R1. A.\nAction: a.\nOutcomes: If it holds: you see a thing.\n"
        self.assertTrue(any("not 'Outcomes" in p for p in problems(half)))
        bad_toml = "R1. A.\nAction: a.\nOutcomes: If x: you see a. If not: you see b.\n```toml\n[subagents]\n[subagents]\n```\n"
        self.assertTrue(any("toml" in p for p in problems(bad_toml)))

    def test_every_parity_row_marked_for_round_a_names_a_probe_that_exists(self) -> None:
        ids = set(probes(ROUND_A.read_text(encoding="utf-8")))
        missing = []
        for line in PARITY.read_text(encoding="utf-8").splitlines():
            if line.startswith("|") and re.search(r"(?:probe|verify) in round A", line):
                cited = re.findall(r"(?<![\w`])([A-Z]\d+(?:\.\d+)?)(?![\w])", line.split("round A", 1)[1])
                if not cited or not set(cited) <= ids:
                    missing.append(line[:60])
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
