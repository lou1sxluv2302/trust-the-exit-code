"""docs/platforms/grok-round-a.md: a colleague can run every probe as written on the surface it names and tell its outcomes apart.

Why: round A runs on a real Grok Build and is pinned on one commit, so a probe that cannot be run as written, or whose two
outcomes look the same, wastes the round. Review rounds 1 to 3 kept finding the same families by hand (outcomes that looked
the same; a probe on a surface where its precondition did not hold; a probe that left a file of `~/` edited; an observation
that was only the session's word about itself; notes that carried the home folder). So the document is held to a structure.

A probe is a line `<ID>. <title>` (R1, A4, H2, P7, R9.3) and runs to the next one or the next heading. The lines before the
first probe of a `##` section are its preamble: an id with a dot (R9.3) takes its declarations from the preamble of its
section. Rules, each reported as `[rule] <id>: ...` (the rule name is what the counts in CLAUDE.md are by):

  outcomes       exactly one line `Outcomes: If <condition>: you see <X>. If not: you see <Y>.` with X and Y different after
                 lower-casing and collapsing white space; an undotted probe needs an `Action:` or `Record:` line
  self-report    the Outcomes line does not rest on the session's word about itself ("says", "claims", "reports that",
                 "states", "tells you", "answers that"): only a tool-log line, a file, a task card or a log line counts
  surface        one line `Surface: desktop`, `TUI` or `both`
  folder         one line `Folder:` that says `git repository with a commit` (or `repositories`) or `plain folder`
  preconditions  one line `Preconditions: trust: ...; kit: ...; config edits: ...`; when it says the kit is installed it also
                 says `listed` (installed, enabled and listed, the Install check)
  restore        one line `Restore:`; it is not `none` when the Preconditions or the Action name a file under `~/`
  redact         a Record (any line from `Record` to the Outcomes line) that asks for output, a path, a folder, printed text,
                 an error, a message or a log line says `(redact before sending)`
  toml           every fenced toml block parses (round A once told the tester to write `[subagents]` twice, and a Windows path
                 in a double-quoted TOML string is an error); one block holds a Windows sample path in a literal string

Other checks: the commands of the section "Before you send anything" are run on a sample (PowerShell on Windows, `sh` elsewhere:
a command that does not work is what the colleague would copy), and no TUI step starts `grok --plugin-dir` (it is the flag of
`grok agent ... stdio`, ignored in leader mode: 09-plugins.md lines 422 and 427 at 2bdd1d6).
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROUND_A = ROOT / "docs/platforms/grok-round-a.md"
PARITY = ROOT / "docs/platforms/grok-parity.md"

HEADING_RE = re.compile(r"^([A-Z]\d+(?:\.\d+)?)\. \S")
OUTCOMES_RE = re.compile(r"^Outcomes: If (?!not\b)(?P<cond>.+?): you see (?P<yes>.+?)\. If not: you see (?P<no>.+?)\.?$")
SURFACE_RE = re.compile(r"^Surface: (desktop|TUI|both)\b")
FOLDER_RE = re.compile(r"git repositor(?:y|ies) with a commit|plain folder")
PRECONDITIONS_RE = re.compile(r"^Preconditions: trust: .+?; kit: .+?; config edits: .+")
SELF_REPORT_RE = re.compile(
    r"\b(says?|said|claims?|claimed|states? that|reports? that|reports? it|tells? you|answers? that|replies that|describes? itself|self-report)\b", re.I)
RISKY_RE = re.compile(r"\b(outputs?|paths?|folders?|directory|directories|printed|prints?|text|errors?|messages?|log lines?|tool log|top level|worktree)\b", re.I)
REDACT = "(redact before sending)"
LABEL_RE = re.compile(r"^(Surface|Folder|Preconditions|Action|Record|Restore|Outcomes)\b")


def probes(text: str) -> dict[str, list[str]]:
    """probe id -> its lines."""
    return {pid: lines for pid, (lines, _preamble) in parse(text).items()}


def parse(text: str) -> dict[str, tuple[list[str], list[str]]]:
    """probe id -> (its lines, the preamble of its section)."""
    found: dict[str, tuple[list[str], list[str]]] = {}
    preamble: list[str] = []
    current: list[str] | None = None
    seen_probe = False
    for line in text.splitlines():
        match = HEADING_RE.match(line)
        if match:
            seen_probe = True
            current = []
            found[match.group(1)] = (current, preamble)
            current.append(line)
        elif line.startswith("#"):
            current, preamble, seen_probe = None, [], False
        elif current is not None:
            current.append(line)
        elif not seen_probe:
            preamble.append(line)
    return found


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower()).strip(" .")


def line_of(lines: list[str], label: str) -> list[str]:
    return [l for l in lines if re.match(rf"^{label}\b[^\n]*?:", l)]


def record_text(lines: list[str]) -> str:
    """From the first line starting `Record` to the Outcomes line (the lines of a fenced block or a list inside count)."""
    out: list[str] = []
    active = False
    for line in lines:
        if line.startswith("Record"):
            active = True
        elif line.startswith(("Outcomes:", "Restore:")) or (active and LABEL_RE.match(line) and not line.startswith("Record")):
            active = False
        if active:
            out.append(line)
    return "\n".join(out)


def problems(text: str) -> list[str]:
    out: list[str] = []
    found = parse(text)
    if not found:
        return ["[outcomes] no probe found"]
    for pid, (lines, preamble) in found.items():
        declared = lines if "." not in pid else preamble  # R9.3 takes the declarations of its section
        outcome_lines = [l for l in lines if l.startswith("Outcomes:")]
        if len(outcome_lines) != 1:
            out.append(f"[outcomes] {pid}: {len(outcome_lines)} Outcomes lines, need exactly one")
        else:
            match = OUTCOMES_RE.match(outcome_lines[0])
            if not match:
                out.append(f"[outcomes] {pid}: the Outcomes line is not 'Outcomes: If <condition>: you see <X>. If not: you see <Y>.'")
            else:
                if normalise(match["yes"]) == normalise(match["no"]) or not normalise(match["yes"]) or not normalise(match["no"]):
                    out.append(f"[outcomes] {pid}: the two outcomes are identical or empty")
                hit = SELF_REPORT_RE.search(outcome_lines[0])
                if hit:
                    out.append(f"[self-report] {pid}: the Outcomes line rests on the session's own word ({hit.group(0)!r}); name the tool-log line, file, task card or log line that shows it")
        if "." not in pid and not any(l.startswith(("Action:", "Record:")) for l in lines):
            out.append(f"[outcomes] {pid}: no Action: or Record: line")
        surface = [l for l in declared if l.startswith("Surface:")]
        if len(surface) != 1 or not SURFACE_RE.match(surface[0]):
            out.append(f"[surface] {pid}: needs one line 'Surface: desktop', 'Surface: TUI' or 'Surface: both'")
        folder = [l for l in declared if l.startswith("Folder:")]
        if len(folder) != 1 or not FOLDER_RE.search(folder[0]):
            out.append(f"[folder] {pid}: needs one 'Folder:' line naming a git repository with a commit or a plain folder")
        pre = [l for l in declared if l.startswith("Preconditions:")]
        if len(pre) != 1 or not PRECONDITIONS_RE.match(pre[0]):
            out.append(f"[preconditions] {pid}: needs one line 'Preconditions: trust: ...; kit: ...; config edits: ...'")
        elif "installed" in pre[0] and "listed" not in pre[0]:
            out.append(f"[preconditions] {pid}: the kit is installed but not 'enabled and listed' (the Install check)")
        restore = [l for l in declared if l.startswith("Restore:")]
        if len(restore) != 1 or not restore[0][len("Restore:"):].strip():
            out.append(f"[restore] {pid}: needs one 'Restore:' line (how each ~/ file it edits is restored, or none)")
        elif "~/" in "\n".join(pre + line_of(lines, "Action")) and normalise(restore[0][len("Restore:"):]) == "none":
            out.append(f"[restore] {pid}: names a file under ~/ but its Restore line is 'none'")
    preambles = {id(p): (f"the preamble before {pid}", p) for pid, (_l, p) in found.items()}  # one per section
    for where, lines in [(pid, lines) for pid, (lines, _p) in found.items()] + list(preambles.values()):
        record = record_text(lines)
        if record and RISKY_RE.search(record) and REDACT not in record:
            out.append(f"[redact] {where}: its Record asks for output, a path, a folder, printed text, an error or a log line without '{REDACT}'")
    toml_blocks = re.findall(r"```toml\n(.*?)```", text, re.S)
    for block in toml_blocks:
        try:
            tomllib.loads(block)
        except tomllib.TOMLDecodeError as error:
            out.append(f"[toml] a toml block does not parse: {error}")
    if not any(re.search(r"=\s*'[A-Za-z]:\\", block) for block in toml_blocks):
        out.append("[toml] no toml block holds a Windows sample path in a literal string ('C:\\...')")
    if re.search(r"\bgrok\s+--plugin-dir\b", text):
        out.append("[install] a step starts `grok --plugin-dir`: that is the flag of `grok agent ... stdio`, ignored in leader mode; install and enable the plugin")
    return out


def rule_counts(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for problem in problems(text):
        rule = problem[1:problem.index("]")]
        counts[rule] = counts.get(rule, 0) + 1
    return counts


def fenced(text: str, language: str) -> list[str]:
    return re.findall(rf"```{language}\n(.*?)```", text, re.S)


GOOD = (
    "R1. A.\nSurface: both.\nFolder: `<project>`, a git repository with a commit.\n"
    "Preconditions: trust: trust step; kit: installed, enabled and listed; config edits: none.\n"
    "Action: a.\nRecord: r.\nRestore: none.\n"
    "Outcomes: If it holds: you see a thing. If not: you see another thing.\n"
    "```toml\nx = 'C:\\Users\\a'\n```\n"
)


class RoundATest(unittest.TestCase):
    def test_the_document_has_no_problem(self) -> None:
        self.assertEqual(problems(ROUND_A.read_text(encoding="utf-8")), [])

    def test_the_check_names_each_defect(self) -> None:
        self.assertEqual(problems(GOOD), [])
        cases = {
            "outcomes": GOOD.replace("Outcomes: If it holds: you see a thing. If not: you see another thing.\n", ""),
            "outcomes ": GOOD.replace("you see another thing", "you see a  Thing"),
            "outcomes  ": GOOD.replace(" If not: you see another thing.", ""),
            "self-report": GOOD.replace("you see a thing", "you see the session say it is the coordinator").replace("say it is", "says it is"),
            "surface": GOOD.replace("Surface: both.\n", ""),
            "surface ": GOOD.replace("Surface: both.", "Surface: everywhere."),
            "folder": GOOD.replace("Folder: `<project>`, a git repository with a commit.", "Folder: `<project>`."),
            "preconditions": GOOD.replace("; config edits: none", ""),
            "preconditions ": GOOD.replace("installed, enabled and listed", "installed"),
            "restore": GOOD.replace("Restore: none.\n", ""),
            "restore ": GOOD.replace("Action: a.", "Action: edit `~/.grok/config.toml`."),
            "redact": GOOD.replace("Record: r.", "Record: the output of the command."),
            "toml": GOOD + "```toml\n[subagents]\n[subagents]\n```\n",
            "toml ": GOOD.replace("x = 'C:\\Users\\a'", "x = \"C:\\Users\\a\""),
            "install": GOOD.replace("Action: a.", "Action: start `grok --plugin-dir /x`."),
        }
        for label, text in cases.items():
            with self.subTest(rule=label.strip()):
                self.assertTrue(any(p.startswith(f"[{label.strip()}]") for p in problems(text)), (label, problems(text)))
        marked = GOOD.replace("Record: r.", f"Record: the output of the command {REDACT}.")
        self.assertEqual(problems(marked), [])
        covered = GOOD.replace("Action: a.", "Action: edit `~/.grok/config.toml`.").replace("Restore: none.", "Restore: copy the backup of `~/.grok/config.toml` back.")
        self.assertEqual(problems(covered), [])

    def test_a_dotted_step_takes_the_declarations_of_its_section(self) -> None:
        section = ("## Scenario (R9)\n\nSurface: both.\nFolder: `<r9>`, a git repository with a commit.\n"
                   "Preconditions: trust: trust step; kit: installed, enabled and listed; config edits: none.\nRestore: none.\n\n"
                   "R9.1. First.\nOutcomes: If it does: you see a. If not: you see b.\n\nR9.2. Second.\nOutcomes: If it does: you see c. If not: you see d.\n"
                   "```toml\nx = 'C:\\a'\n```\n")
        self.assertEqual(problems(section), [])
        self.assertTrue(any(p.startswith("[surface] R9.1") for p in problems(section.replace("Surface: both.\n", ""))))

    def test_every_probe_declares_its_surface_folder_preconditions_and_restore_in_the_real_document(self) -> None:
        ids = set(probes(ROUND_A.read_text(encoding="utf-8")))
        self.assertTrue({"R1", "R2", "A2", "R5", "R6", "A3", "A4", "A5", "A6", "A7", "H1", "H2", "A8", "R9.1", "R9.9", "P1", "P20"} <= ids, sorted(ids))

    def test_every_parity_row_marked_for_round_a_names_a_probe_that_exists(self) -> None:
        ids = set(probes(ROUND_A.read_text(encoding="utf-8")))
        missing = []
        for line in PARITY.read_text(encoding="utf-8").splitlines():
            if line.startswith("|") and re.search(r"(?:probe|verify) in round A", line):
                cited = re.findall(r"(?<![\w`])([A-Z]\d+(?:\.\d+)?)(?![\w])", line.split("round A", 1)[1])
                if not cited or not set(cited) <= ids:
                    missing.append(line[:60])
        self.assertEqual(missing, [])

    def test_the_redaction_commands_work_on_a_sample(self) -> None:
        """The section "Before you send anything": the command a colleague copies replaces the home folder and the user name."""
        text = ROUND_A.read_text(encoding="utf-8")
        section = text.split("## Before you send anything", 1)[1].split("\n## ", 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            notes = Path(tmp) / "notes.md"
            if sys.platform == "win32":
                (block,) = fenced(section, "powershell")
                home, user = "C:\\Users\\Zed Quux", "zedq"
                sample = f"a {home}\\proj b {home.replace(chr(92), '/')}/proj c /c/Users/Zed Quux/proj d {user} e caf\u00e9\n"
                notes.write_text(sample, encoding="utf-8", newline="\n")
                script = re.sub(r'^\$f = .*$', lambda _m: f'$f = "{notes}"', block, count=1, flags=re.M)
                env = dict(os.environ, USERPROFILE=home, USERNAME=user)
                done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], env=env, capture_output=True, timeout=120)
                self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
                after = notes.read_bytes().decode("utf-8-sig")
                expect = "a <home>\\proj b <home>/proj c <home>/proj d <user> e caf\u00e9\n"
            else:
                (block,) = fenced(section, "sh")
                home = "/home/zed quux"
                me = subprocess.run(["id", "-un"], capture_output=True, text=True, check=True).stdout.strip()
                notes.write_text(f"a {home}/proj b {me} c\n", encoding="utf-8", newline="\n")
                script = re.sub(r'^f=\S+', lambda _m: f"f={notes}", block, count=1, flags=re.M)
                done = subprocess.run(["sh", "-c", script], env=dict(os.environ, HOME=home), capture_output=True, timeout=120)
                self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
                after = notes.read_text(encoding="utf-8")
                expect = "a <home>/proj b <user> c\n"
            self.assertEqual(after.replace("\r\n", "\n"), expect)
            self.assertFalse(list(Path(tmp).glob("*.bak")))


if __name__ == "__main__":
    unittest.main()
