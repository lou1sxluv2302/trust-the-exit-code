"""The security rules of .github/workflows/grok-smoke.yml, which runs a third-party binary: each is checked on the file
and on a copy that breaks it. Text only (no PyYAML); what the firewall and the namespaces do is only shown by a run.
A search for words misses sibling forms (two reviews found some: `toJSON(secrets)`, `|| true` after the checksum, `exit 0`), so
the whole file, comments included, is also pinned by a hash of its bytes. Until fb95ed1 the hash left comments out and split
lines the way Python does, so `# ; exit 0` after a U+2028 on a line of a script kept it. After a change on purpose, read the
header's rules against the new text, then put the hash the failure prints in PINNED."""
from __future__ import annotations

import hashlib
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from input_variants import LINE_BREAKS  # noqa: E402

WORKFLOW = Path(os.environ.get("GROK_WORKFLOW_PATH") or ROOT / ".github" / "workflows" / "grok-smoke.yml")
# in this order in the job, each before the one line that runs the binary
BEFORE_THE_RUN = {
    "linux": ("sha256sum -c", "mount -t tmpfs tmpfs /run", "network is open", "names still resolve", "exit 2"),
    # Windows cannot block name lookups (the workflow's header says why), so there they are probed and printed
    "windows": ("Get-FileHash -Algorithm SHA256", "Disable-NetFirewallRule", "-DefaultOutboundAction Block",
                "network is open", "name lookups $names"),
}
PINNED = "295e728d8ac07236c5202670daecea291bba83788e4e53e29b545678bd845e31"
RUNS_THE_BINARY = {"linux": "sudo unshare --net", "windows": "scripts\\grok_smoke.py"}


def without_comments(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def problems(text: str) -> list[str]:
    code = without_comments(text)
    found = [f"has {bad}" for bad in ("pull_request_target", "secrets.", "secrets:", "secrets[", "github.token", "id-token")
             if bad in code]
    if any(char in text for char in ("\r", *LINE_BREAKS.values())):
        found.append("has a line break other than LF")
    if re.findall(r"(?m)^( *)permissions:(.*)\n((?:\1 +.*\n)*)", code + "\n") != [("", "", "  contents: read\n")]:
        found.append("permissions are not exactly `contents: read`")
    uses = re.findall(r"uses: *(\S+)", code)
    found += [f"{action} is not pinned to a commit" for action in uses if not re.search(r"@[0-9a-f]{40}$", action)]
    if sum(a.startswith("actions/checkout@") for a in uses) != code.count("persist-credentials: false"):
        found.append("a checkout keeps its credentials")
    jobs = dict(zip(*[iter(re.split(r"(?m)^  (\w+):\n", code.split("\njobs:\n")[-1])[1:])] * 2))
    if sorted(jobs) != sorted(BEFORE_THE_RUN):
        return found + [f"the jobs are {', '.join(sorted(jobs))}"]
    for job, steps in BEFORE_THE_RUN.items():
        run = jobs[job].find(RUNS_THE_BINARY[job])
        at = 0
        for step in steps:
            at = jobs[job].find(step, at, run)
            if at < 0 or run < 0:
                found.append(f"{job}: no `{step}` in its place before the binary runs")
                break
    if "NAME LOOKUPS STAY OPEN" not in text and "names still resolve" not in jobs["windows"]:
        found.append("windows: neither blocks name lookups nor says that it does not")
    if "-DefaultOutboundAction Allow" in code or "Remove-NetFirewallRule" in code:
        found.append("windows: the block is lifted")
    return found


class WorkflowTest(unittest.TestCase):
    TEXT = WORKFLOW.read_bytes().decode("utf-8")  # read_text would turn a bare CR into LF

    def test_the_workflow_keeps_its_rules(self) -> None:
        self.assertEqual([], problems(self.TEXT))

    def test_the_lines_are_the_ones_that_were_reviewed(self) -> None:
        self.assertEqual(PINNED, digest(self.TEXT), "grok-smoke.yml changed: check the rules of its header against the new text "
                                                    "(no secret, block before the binary, exit code kept), then update PINNED")

    def test_a_form_the_rules_do_not_know_changes_the_hash(self) -> None:
        for old, new in (("exit $code", "exit 0"), ("sha256sum -c - || exit 2", "sha256sum -c - || true"),
                         ("LANG=C.UTF-8", "LANG=C.UTF-8 ALL='${{ toJSON(secrets) }}'"),
                         ("    timeout-minutes: 20\n", "    timeout-minutes: 20\n    continue-on-error: true\n")):
            with self.subTest(new=new):
                self.assertTrue(old in self.TEXT, old)
                self.assertNotEqual(PINNED, digest(self.TEXT.replace(old, new, 1)))

    def test_code_hidden_behind_another_line_break_or_a_comment_is_seen(self) -> None:
        line = "example.com does not resolve\"\n"
        self.assertTrue(line in self.TEXT, line)
        for label, char in {**LINE_BREAKS, "CR": "\r"}.items():
            with self.subTest(label=label):
                hidden = self.TEXT.replace(line, line[:-1] + char + "          # ; exit 0\n", 1)
                self.assertNotEqual(PINNED, digest(hidden))
                self.assertIn("has a line break other than LF", problems(hidden))
        cut = self.TEXT.replace("--no-new-privs \\\n", "--no-new-privs \\\n            # note\n", 1)
        self.assertTrue(cut != self.TEXT, "no continued line to cut")
        self.assertNotEqual(PINNED, digest(cut))

    def test_each_broken_copy_is_reported(self) -> None:
        for old, new in (
            ("  pull_request:\n", "  pull_request_target:\n"),
            ("persist-credentials: false", "persist-credentials: true"),
            ("contents: read", "contents: write"),
            ("  contents: read\n", "  contents: read\n  issues: write\n"),
            ("    timeout-minutes: 20\n", "    timeout-minutes: 20\n    permissions:\n      contents: write\n"),
            ("LANG=C.UTF-8", "LANG=C.UTF-8 TOKEN=${{ secrets.X }}"),
            ("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1", "actions/checkout@v7"),
            ("| sha256sum -c -", "| cat"),
            ("Get-FileHash -Algorithm SHA256", "Get-Item"),
            ("Disable-NetFirewallRule", "Get-Unique"),
            ("-DefaultOutboundAction Block", "-DefaultOutboundAction NotConfigured"),
            ("network is open", "fine"),
            ("names still resolve", "fine"),
            ("mount -t tmpfs tmpfs /run", "true"),
            ("name lookups $names", "no network"),
            ("NAME LOOKUPS STAY OPEN", "no network"),
            ("exit $code", "Set-NetFirewallProfile -All -DefaultOutboundAction Allow\n          exit $code"),
        ):
            with self.subTest(old=old, new=new):
                self.assertTrue(old in self.TEXT, old)
                self.assertNotEqual([], problems(self.TEXT.replace(old, new, 1)))

    def test_a_rule_that_is_only_commented_out_does_not_count(self) -> None:
        commented = re.sub(r"(?m)^( *)(.*Disable-NetFirewallRule.*)$", r"\1# \2", self.TEXT)
        self.assertTrue(self.TEXT != commented, "no line to comment out")
        self.assertNotEqual([], problems(commented))


if __name__ == "__main__":
    unittest.main()
