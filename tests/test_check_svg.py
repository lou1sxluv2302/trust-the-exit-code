"""Each layout rule in check_svg has a fixture that must fail and one that must pass.

Browser-dependent tests are skipped (not failed) when no Chrome/Edge is found, so this
file still collects cleanly in an environment without one. CI always has google-chrome
(see check_svg.py: no browser + CI env var => non-zero exit, enforced in check_svg itself,
not here).

Run: python -m unittest discover -s tests
"""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_svg  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[1]
BROWSER = check_svg.find_browser()

SVG_HEAD = '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200" viewBox="0 0 400 200">\n<rect width="400" height="200" fill="#fff"/>\n'
SVG_TAIL = "\n</svg>"

# Rule (a): a container rect too small for the bold text it holds, like the real
# "Repeated mistake / 2nd correction" box in docs/workflow.svg before it was widened.
FIXTURE_OVERFLOW_RECT = (
    SVG_HEAD
    + '<rect x="24" y="24" width="250" height="40" fill="none" stroke="#111"/>'
    + '<text x="36" y="48" font-size="18" font-weight="800">Repeated mistake / 2nd correction</text>'
    + SVG_TAIL
)

# Rule (b): a stroked line drawn straight through a text's bbox, like the red path
# that used to cross the coordinator sentence in docs/workflow.svg.
FIXTURE_LINE_CROSSES_TEXT = (
    SVG_HEAD
    + '<text x="40" y="100" font-size="20" font-weight="800">CROSSED LABEL</text>'
    + '<line x1="40" y1="95" x2="300" y2="95" stroke="#111" stroke-width="3"/>'
    + SVG_TAIL
)

# Rule (c): two text elements positioned on top of each other.
FIXTURE_TEXT_OVERLAP = (
    SVG_HEAD
    + '<text x="40" y="100" font-size="20">Overlap A</text>'
    + '<text x="45" y="102" font-size="20">Overlap B</text>'
    + SVG_TAIL
)

# One fixture clean on all three rules: roomy container, a line that runs beside the
# text without touching it, and no overlapping text.
FIXTURE_CLEAN = (
    SVG_HEAD
    + '<rect x="24" y="24" width="300" height="40" fill="none" stroke="#111"/>'
    + '<text x="36" y="48" font-size="14">OK label</text>'
    + '<line x1="24" y1="80" x2="324" y2="80" stroke="#111" stroke-width="2"/>'
    + '<text x="36" y="110" font-size="14">Another label</text>'
    + SVG_TAIL
)


def git_show(ref_path: str) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "show", ref_path], cwd=REPO_ROOT, capture_output=True, timeout=15, check=True,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.decode("utf-8", errors="replace")


@unittest.skipUnless(BROWSER, "no Chrome/Edge found; set CHROME_BIN to run SVG layout tests")
class CheckSvgTest(unittest.TestCase):
    def messages(self, svg_text: str) -> list[str]:
        findings = check_svg.analyze(svg_text, "fixture.svg", BROWSER)
        return [f.message for f in findings]

    def test_clean_fixture_passes(self) -> None:
        self.assertEqual(self.messages(FIXTURE_CLEAN), [])

    def test_text_overflowing_container_rect_fails(self) -> None:
        messages = self.messages(FIXTURE_OVERFLOW_RECT)
        self.assertTrue(
            any("overflows" in m and "Repeated mistake" in m for m in messages), messages,
        )

    def test_line_crossing_text_fails(self) -> None:
        messages = self.messages(FIXTURE_LINE_CROSSES_TEXT)
        self.assertTrue(
            any("crossed by a stroked line" in m for m in messages), messages,
        )

    def test_overlapping_texts_fail(self) -> None:
        messages = self.messages(FIXTURE_TEXT_OVERLAP)
        self.assertTrue(
            any("overlaps text" in m for m in messages), messages,
        )

    def test_real_regression_e0d2b7f_fails(self) -> None:
        content = git_show("e0d2b7f:docs/workflow.svg")
        if content is None:
            self.skipTest("commit e0d2b7f or git history not available")
        messages = self.messages(content)
        self.assertTrue(any("overflows" in m for m in messages), messages)
        self.assertTrue(any("crossed by a stroked" in m for m in messages), messages)
        self.assertGreaterEqual(len(messages), 3, messages)

    def test_current_docs_svgs_pass(self) -> None:
        findings, browser_found = check_svg.check(REPO_ROOT)
        self.assertTrue(browser_found)
        errors = [f for f in findings if f.level == "ERROR"]
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
