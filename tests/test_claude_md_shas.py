"""Every commit sha CLAUDE.md cites as proof resolves to a commit that is an ancestor of HEAD or of origin/main.

Why: two rows cited commits that no branch contained after a trailer rewrite, so a reader could not rerun the proof.

Token rule (decided from what CLAUDE.md holds: 19 shas and no other hex-looking word): a token of 7 to 40 characters
from [0-9a-f], bounded by non-word characters, with at least one digit and at least one letter. A word made only of
letters a to f (facade, accede) and a plain number are not commits and are skipped; a sha of only digits or only letters
would be missed, a risk of about 1 in 600 for a 7-character sha. Git runs through `run_git`. CI clones with
`fetch-depth: 0`; in a shallow clone an old sha may not resolve and the test fails naming it.
"""
from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from git_env import run_git  # noqa: E402

SHA_RE = re.compile(r"(?<![\w-])[0-9a-f]{7,40}(?![\w-])")


def cited_shas(text: str) -> list[str]:
    return sorted({t for t in SHA_RE.findall(text) if re.search(r"\d", t) and re.search(r"[a-f]", t)})


def git_ok(repo: Path, *args: str) -> bool:
    return run_git("-C", str(repo), *args, capture_output=True).returncode == 0


def unreachable(text: str, repo: Path) -> list[str]:
    """The cited shas that are no commit, or a commit that neither HEAD nor origin/main contains."""
    has_main = git_ok(repo, "rev-parse", "-q", "--verify", "origin/main")
    out = []
    for sha in cited_shas(text):
        if not git_ok(repo, "cat-file", "-e", f"{sha}^{{commit}}"):
            out.append(sha)
        elif not (git_ok(repo, "merge-base", "--is-ancestor", sha, "HEAD")
                  or (has_main and git_ok(repo, "merge-base", "--is-ancestor", sha, "origin/main"))):
            out.append(sha)
    return out


class ClaudeMdShasTest(unittest.TestCase):
    def test_every_sha_cited_in_claude_md_is_reachable(self) -> None:
        text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertGreater(len(cited_shas(text)), 10)  # the rule finds the shas this file really cites
        self.assertEqual(unreachable(text, ROOT), [], "a cited commit is not an ancestor of HEAD or origin/main: cite the rewritten sha")

    def test_a_commit_dropped_by_an_amend_is_found_and_look_alike_words_are_not(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            run_git("init", "-q", cwd=repo, check=True)
            run_git("-c", "user.name=t", "-c", "user.email=nobody", "commit", "-q", "--allow-empty", "-m", "a", cwd=repo, check=True)
            old = run_git("rev-parse", "--short=10", "HEAD", cwd=repo, capture_output=True, text=True).stdout.strip()
            run_git("-c", "user.name=t", "-c", "user.email=nobody", "commit", "-q", "--amend", "--allow-empty", "-m", "b", cwd=repo, check=True)
            new = run_git("rev-parse", "--short=10", "HEAD", cwd=repo, capture_output=True, text=True).stdout.strip()
            text = f"proof at {old} and {new}; facade accede 1234567 and 0.10.0 are not commits"
            self.assertEqual(cited_shas(text), sorted({old, new}))
            self.assertEqual(unreachable(text, repo), [old])

    def test_a_sha_that_is_no_commit_at_all_is_unreachable(self) -> None:
        self.assertEqual(unreachable("see deadbee1 here", ROOT), ["deadbee1"])


if __name__ == "__main__":
    unittest.main()
