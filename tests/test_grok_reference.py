"""plugins/kit/skills/platforms/references/grok-build.md: a row of "Both surfaces" does not claim both from one surface's source.

Why: round 3 found rows under "Both surfaces" that cited only a TUI page (`doc: tui-plugins`), after round 2 had fixed the same
shape in other rows (ref-citation-scope, fix-failed). The reader of a row under that heading takes it for both surfaces.

Source labels of the file (its own text defines them): `doc: <key>, "<section>"` where a key starting `d-` is a desktop page
and one starting `tui-` a TUI page; `repo: <file>:<lines>`, the open-source TUI; `run: <url>`, this project's recording on the CLI; `untested mapping`; `probe`.

Rule, per row of the table under `## Both surfaces`:
  * a row that cites a desktop source (a `d-` key) and a TUI source (a `tui-` key, `repo:` or `run:`) passes;
  * a row that cites neither (only `untested mapping` or `probe`) claims nothing and passes;
  * a row that cites one side marks the other as `desktop: probe`, `desktop: untested mapping`, `TUI: probe` or
    `TUI: untested mapping` in its source cell;
  * a row whose first cell names its own surface (", desktop", ", TUI", "on the desktop", "on the TUI") needs only that side,
    and passes when it cites nothing of the other.
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from git_env import run_git  # noqa: E402
REFERENCE = ROOT / "plugins/kit/skills/platforms/references/grok-build.md"

DESKTOP_RE = re.compile(r"\bdoc: d-")
TUI_RE = re.compile(r"\bdoc: tui-|\brepo: |\brun: ")
OWN_SURFACE_RE = re.compile(r"(?:,|\bon the) (desktop|TUI)\b")
MARK_RE = re.compile(r"\b(desktop|TUI): (?:probe|untested mapping)\b")


def both_surfaces_rows(text: str) -> list[list[str]]:
    section = text.split("\n## Both surfaces\n", 1)[1].split("\n## ", 1)[0]
    rows = [[cell.strip() for cell in line.strip().strip("|").split(" | ")] for line in section.splitlines() if line.startswith("| ")]
    return [row for row in rows if len(row) == 3 and row[0] != "Claude Code" and not set(row[0]) <= {"-"}]


def problems(text: str) -> list[str]:
    out = []
    for first, _what, source in both_surfaces_rows(text):
        desktop, tui = bool(DESKTOP_RE.search(source)), bool(TUI_RE.search(source))
        marked = {side for side in MARK_RE.findall(source)}
        own = OWN_SURFACE_RE.search(first)
        if own:
            side = own.group(1)
            cites_other = tui if side == "desktop" else desktop
            if cites_other and ((side == "desktop" and not desktop and "desktop" not in marked) or (side == "TUI" and not tui and "TUI" not in marked)):
                out.append(f"{first}: names {side} but cites no {side} source")
        elif desktop != tui and not ({"desktop"} if tui else {"TUI"}) <= marked:
            out.append(f"{first}: cites only the {'desktop' if desktop else 'TUI'}; mark the other side `desktop: probe` or `TUI: probe` (or `untested mapping`)")
    return out


class ReferenceTest(unittest.TestCase):
    def test_every_row_under_both_surfaces_cites_both_sides_or_marks_the_missing_one(self) -> None:
        self.assertEqual(problems(REFERENCE.read_text(encoding="utf-8")), [])

    def test_the_rule_fails_on_the_file_of_10c320b(self) -> None:
        old = run_git("show", "10c320b:plugins/kit/skills/platforms/references/grok-build.md", cwd=ROOT, capture_output=True)
        if old.returncode != 0:  # a shallow clone has no such commit: the synthetic rows of the next test prove the rule
            return
        found = problems(old.stdout.decode("utf-8"))
        self.assertGreaterEqual(len(found), 8, found)

    def test_the_rule_on_synthetic_rows(self) -> None:
        head = "# R\n\n## Both surfaces\n\n| Claude Code | Grok Build | Source |\n|---|---|---|\n"
        cases = {
            'tui only': ('| A | x | doc: tui-plugins, "Skills" |', 1),
            'desktop only': ('| A | x | doc: d-subagents, "FAQ" |', 1),
            'a recording only': ('| A | x | run: https://example.invalid/1 |', 1),
            'both': ('| A | x | doc: d-subagents, "FAQ"; repo: a.md:1 |', 0),
            'one side marked': ('| A | x | doc: tui-plugins, "Skills"; desktop: probe |', 0),
            'wrong side marked': ('| A | x | doc: tui-plugins, "Skills"; TUI: probe |', 1),
            'only a probe': ("| A | x | probe |", 0),
            'own surface named': ('| A, TUI | x | repo: a.md:1 |', 0),
            'own surface named without its source': ('| A, desktop | x | repo: a.md:1 |', 1),
            'own surface named, nothing cited': ('| A, desktop | x | untested mapping; probe |', 0),
            'own surface, source marked': ('| A on the desktop | x | desktop: probe |', 0),
        }
        for label, (row, count) in cases.items():
            with self.subTest(label=label):
                self.assertEqual(len(problems(head + row + "\n")), count, problems(head + row + "\n"))


if __name__ == "__main__":
    unittest.main()
