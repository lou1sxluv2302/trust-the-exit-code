#!/usr/bin/env python3
"""Read the finding ledger of the review records and say whether a review loop may go on.

Usage: review_ledger.py [--loop NAME] [--dir KIT_REVIEWS_DIR] [--cap N] [RECORD ...]
Without RECORD it reads every *.md in the folder `kit-reviews` inside git's common directory (`--dir` names another
folder). With RECORDs it reads only those files. The folder holds the records of every branch and every loop, so a
loop is named: a ledger record carries a line `loop: <name>` (a short name the coordinator picks per review loop, such
as the branch name) and `--loop NAME` reads only the records whose loop line is NAME. Without `--loop` it prints each
loop name found with its round count and exits 0 (2 when there is none).
With `--loop` a record is selected by its `loop:` lines alone, found in the file's bytes decoded lossily (for selection
only), and only the selected records are checked: a broken record of another loop never changes the exit code, and
neither does one that is not valid UTF-8 (stderr says `skipped N records of other loops`), and a record with ledger
lines but no loop line, or one that is not valid UTF-8 and has none, is skipped with a stderr note naming it. A record
of the named loop that is not valid UTF-8 is exit 2. Without `--loop` every record is read: one with ledger lines and no
loop line, or one that is not valid UTF-8, is exit 2.

A record may hold several rounds. A line `round: <n>` starts a round; the lines after it up to the next round line
belong to it (free text and lines before the first round line are ignored, apart from the cases below):
    loop: my-branch
    round: 2
    finding <key> | <severity> | <status> | <evidence>
    status <key> | <status> | <evidence>
    not-run: <reviewer>
<key> is a short stable key for the scope and the issue; <severity> is blocker, major, minor or nit.
`finding` means the key was RAISED in round n; its status is the status when raised: normally open, or settled-accepted
or settled-contested when it was settled in that same round (fixed is not allowed there). The line is never edited
afterwards: ledger lines are append-only.
`status` records a change of state that took effect after round n's review: fixed (the fix landed), settled-accepted
(the owner accepted it without a fix), settled-contested (the author contested it with evidence) or open (the
coordinator re-opens it). A status line for a key that was not raised in round n or an earlier round is an error.
Every line kind is normalised the same way before it is read: leading whitespace, blockquote `>` marks, list markers
(`-`, `*`, `+`, `1.`, `1)`) and task boxes (`[ ]`, `[x]`, `[X]`) are stripped, in any order and repeated, and the keyword
is compared in any case: `- [x] Finding k | blocker | open | e`, `> * ROUND: 2` and `1) Not-run: x` read like the plain
forms. The result is a ledger line when it starts with `loop`, `round` or `not-run` followed by `:`, or with `finding ` or
`status ` and holds a `|`; it is then parsed or the run exits 2 naming the line, never skipped. A finding line has the
exact pipe form (three or more `|`), a status line two or more, and both must be well formed (missing field, key with a
space, unknown severity or status are errors). Anything else ("finding the cause took two runs") is free text and is
ignored. A round value is ASCII digits not starting with 0 (`round: ²`, `round: 0` and
`round: ٠١` are errors). A pipe-form ledger line
or a `not-run:` line before the first round line is an error too.
Exit 2 (could not read) for: any unexpected exception ("internal error"; 1 is only ever the cap), a record with a round line but no `loop:` line (the file is named), two different `loop:`
lines in one record, a round number used twice in a loop, round numbers that are not 1..N without a gap (the missing
number is named), a malformed ledger line, a status line for a key never raised, a file that cannot be read, no round
in the selected records. A UTF-8 BOM is accepted.

State of a key before round n = the result of applying, in round order, every finding and status line of the rounds
before n (within a round: finding lines first, then status lines). A raise sets the state to the status it carries,
except that a settled key stays settled when raised again; a status line sets the state to its status.
Per key it prints the history, one `round N: <severity> <status>` entry per round that raised it (and
`round N: status <status>` per status line), and flags:
    reopened-settled  a key whose state before round n is settled is raised in round n: tell the reviewer it is settled,
                      do not reopen it
    fix-failed        a key whose state before round n is fixed is raised in round n: the fix failed or a later edit
                      undid it
A round is clean when no blocker or major finding was raised in it and no `not-run` line is in it (a reviewer that did
not run makes the round not clean). A blocker or major raised in the round counts against it whatever happens to the key
after it (fixed, accepted or contested, even in the same round: the reviewer still raised it, and the change settles it
for later rounds only). The one exception is a raise of a key already settled before the round (flagged
reopened-settled, ignored). Two consecutive clean rounds at the end print `converged`.

Exit 0 continue (also when converged), 1 the cap is reached (default 5 rounds; the number is an unmeasured choice)
without convergence, 2 could not read. Churn (a new finding at the scope of an applied fix that reverting the fix
would resolve) is a judgment the coordinator makes; this script does not see it.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

REPOSITORY_LOCATING = (  # git is started without these: they would point it at another repository
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
)
SEVERITIES = ("blocker", "major", "minor", "nit")
STATUSES = ("open", "fixed", "settled-accepted", "settled-contested")
RAISE_STATUSES = ("open", "settled-accepted", "settled-contested")
BLOCKING = ("blocker", "major")
DEFAULT_CAP = 5
# what may stand before a ledger line: blockquote marks, one list marker, a task box, in any order and repeated
PREFIX_RE = re.compile(r"^(?:>|(?:[-*+]|[0-9]+[.)])(?=\s)|\[[ xX]\](?=\s))\s*", re.ASCII)
KEYED_RE = re.compile(r"^(loop|round|not-run)\s*:(.*)$", re.ASCII | re.IGNORECASE | re.DOTALL)
PIPED_RE = re.compile(r"^(finding|status)\s+(.*)$", re.ASCII | re.IGNORECASE | re.DOTALL)
ROUND_RE = re.compile(r"[1-9][0-9]*", re.ASCII)


class LedgerError(Exception):
    pass


def git_out(*args: str) -> str | None:
    env = {k: v for k, v in os.environ.items() if k not in REPOSITORY_LOCATING}
    try:
        done = subprocess.run(["git", *args], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def ledger_line(line: str) -> tuple[str, str] | None:
    """(kind, rest) for a ledger line, else None (free text). One normalisation for every kind: leading whitespace,
    blockquote marks, list markers and task boxes are stripped, then the keyword is read in any case. `loop`, `round` and
    `not-run` are ledger lines when a `:` follows the keyword; `finding` and `status` when a space follows it and the
    rest holds a `|`. The caller parses a ledger line or fails on it, it never skips one."""
    text = line.strip()
    while True:
        found = PREFIX_RE.match(text)
        if not found:
            break
        text = text[found.end():]
    keyed = KEYED_RE.match(text)
    if keyed:
        return keyed.group(1).lower(), keyed.group(2).strip()
    piped = PIPED_RE.match(text)
    if piped and "|" in piped.group(2):
        return piped.group(1).lower(), piped.group(2)
    return None


def loop_names(text: str) -> set[str]:
    return {line[1] for line in map(ledger_line, text.splitlines()) if line and line[0] == "loop"}


def has_ledger_lines(text: str) -> bool:
    return any(line and line[0] != "loop" for line in map(ledger_line, text.splitlines()))


def decodable(data: bytes) -> bool:
    try:
        data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return False
    return True


def decode(path: Path, data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise LedgerError(f"{path}: cannot read: {error}")


def parse_record(path: Path, text: str) -> dict | None:
    """{'loop': name, 'rounds': [{'round': n, 'findings': [...], 'not_run': [...], 'path': p}]}, or None with no round line."""
    loops: set[str] = set()
    rounds: list[dict] = []
    for line in text.splitlines():
        stripped = line.strip()
        ledger = ledger_line(stripped)
        if not ledger:
            continue
        kind, rest = ledger
        if kind == "loop":
            loops.add(rest)
        elif kind == "round":
            if not ROUND_RE.fullmatch(rest):
                raise LedgerError(f"{path}: bad round line (ASCII digits, 1 or more): {stripped!r}")
            rounds.append({"round": int(rest), "findings": [], "statuses": [], "not_run": [], "path": str(path)})
        elif kind == "finding":
            if not rounds:
                raise LedgerError(f"{path}: finding line before any `round: <n>` line: {stripped!r}")
            parts = [p.strip() for p in rest.split("|", 3)]
            if len(parts) != 4 or not parts[0] or re.search(r"\s", parts[0]):
                raise LedgerError(f"{path}: finding line needs `<key> | <severity> | <status> | <evidence>`: {stripped!r}")
            key, severity, status = parts[0], parts[1].lower(), parts[2].lower()
            if severity not in SEVERITIES or status not in RAISE_STATUSES:
                raise LedgerError(f"{path}: unknown severity or status (a raise is open or settled-*) in {stripped!r}")
            rounds[-1]["findings"].append((key, severity, status))
        elif kind == "status":
            if not rounds:
                raise LedgerError(f"{path}: status line before any `round: <n>` line: {stripped!r}")
            parts = [p.strip() for p in rest.split("|", 2)]
            if len(parts) != 3 or not parts[0] or re.search(r"\s", parts[0]):
                raise LedgerError(f"{path}: status line needs `<key> | <status> | <evidence>`: {stripped!r}")
            if parts[1].lower() not in STATUSES:
                raise LedgerError(f"{path}: unknown status in {stripped!r}")
            rounds[-1]["statuses"].append((parts[0], parts[1].lower()))
        else:  # not-run
            if not rounds:
                raise LedgerError(f"{path}: not-run line before any `round: <n>` line: {stripped!r}")
            rounds[-1]["not_run"].append(rest or "?")
    if not rounds:
        return None
    if not loops or "" in loops:
        raise LedgerError(f"{path}: has round lines but no `loop: <name>` line")
    if len(loops) > 1:
        raise LedgerError(f"{path}: two different loop lines: {sorted(loops)}")
    return {"loop": loops.pop(), "rounds": rounds}


def load(paths: list[Path], only: str | None = None) -> tuple[dict[str, list[dict]], list[Path], list[Path]]:
    """(rounds per loop name, records of other loops skipped, records with ledger lines but no loop line skipped).
    With `only` a record is selected by its `loop:` lines alone: the others are not parsed, so a defect in them cannot
    matter. Each loop read is sorted and checked to be 1..N."""
    loops: dict[str, list[dict]] = {}
    other: list[Path] = []
    unnamed: list[Path] = []
    for path in paths:
        try:
            data = path.read_bytes()
        except OSError as error:
            raise LedgerError(f"{path}: cannot read: {error}")
        if only is not None:  # selection reads a lossy decoding, so bytes that are not UTF-8 never decide it
            glance = data.decode("utf-8-sig", "replace")
            names = loop_names(glance)
            if only not in names:
                if names - {""}:
                    other.append(path)
                elif has_ledger_lines(glance) or not decodable(data):
                    unnamed.append(path)
                continue
        record = parse_record(path, decode(path, data))
        if record:
            loops.setdefault(record["loop"], []).extend(record["rounds"])
    for name, rounds in loops.items():
        numbers = sorted(r["round"] for r in rounds)
        if len(set(numbers)) != len(numbers):
            raise LedgerError(f"loop {name}: a round number is used twice: {numbers}")
        missing = [n for n in range(1, numbers[-1] + 1) if n not in numbers]
        if missing:
            raise LedgerError(f"loop {name}: round {missing[0]} is missing (rounds found: {numbers})")
        rounds.sort(key=lambda r: r["round"])
    return loops, other, unnamed


def analyse(rounds: list[dict]) -> dict:
    history: dict[str, list[tuple[int, str]]] = {}
    flags: list[tuple[str, str, int]] = []
    state: dict[str, str] = {}  # key -> "settled", "fixed" or "open", as the lines so far leave it
    clean: list[bool] = []

    def kind(status: str) -> str:
        return "settled" if status.startswith("settled") else status

    for r in rounds:
        before = dict(state)  # a round is judged against what earlier rounds left
        for key, severity, status in r["findings"]:
            history.setdefault(key, []).append((r["round"], f"{severity} {status}"))
            if before.get(key) == "settled":
                flags.append(("reopened-settled", key, r["round"]))
            elif before.get(key) == "fixed":
                flags.append(("fix-failed", key, r["round"]))
            if state.get(key) != "settled" or status.startswith("settled"):
                state[key] = kind(status)
        for key, status in r["statuses"]:
            if key not in state:
                raise LedgerError(f"round {r['round']}: status line for {key!r}, which was not raised in this or an earlier round")
            history[key].append((r["round"], f"status {status}"))
            state[key] = kind(status)
        clean.append(not r["not_run"] and not any(
            s in BLOCKING and before.get(k) != "settled" for k, s, st in r["findings"]))
    return {"history": history, "flags": flags, "clean": clean, "converged": len(clean) >= 2 and clean[-1] and clean[-2]}


def run(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Read the finding ledger of the review records.")
    parser.add_argument("records", nargs="*")
    parser.add_argument("--loop")
    parser.add_argument("--dir")
    parser.add_argument("--cap", type=int, default=DEFAULT_CAP)
    args = parser.parse_args(argv)
    try:
        if args.records:
            paths = [Path(p) for p in args.records]
        else:
            folder = Path(args.dir) if args.dir else None
            if folder is None:
                common = git_out("rev-parse", "--path-format=absolute", "--git-common-dir")
                if not common:
                    raise LedgerError("not in a git repository and no --dir given")
                folder = Path(common) / "kit-reviews"
            if not folder.is_dir():
                raise LedgerError(f"{folder} is not a folder")
            paths = sorted(folder.glob("*.md"))
        loops, other, unnamed = load(paths, args.loop)
        if other:
            print(f"note: skipped {len(other)} record{'s' if len(other) != 1 else ''} of other loops", file=sys.stderr)
        if unnamed:
            print(f"note: skipped {len(unnamed)} record{'s' if len(unnamed) != 1 else ''} with ledger lines and no loop line: "
                  + ", ".join(p.name for p in unnamed), file=sys.stderr)
        if not loops and args.loop is None:
            raise LedgerError("no record with a `round: <n>` line")
        if args.loop is None:
            for name, found in sorted(loops.items()):
                print(f"loop {name}: {len(found)} rounds")
            print("name a loop with --loop <name>")
            return 0
        if args.loop not in loops:
            raise LedgerError(f"no record of loop {args.loop!r}")
        rounds = loops[args.loop]
        result = analyse(rounds)
    except LedgerError as error:
        print(f"could not read: {error}", file=sys.stderr)
        return 2
    for key, entries in sorted(result["history"].items()):
        print(f"{key}: " + "; ".join(f"round {n}: {what}" for n, what in entries))
    for flag, key, number in result["flags"]:
        note = ("settled earlier: tell the reviewer, do not reopen it" if flag == "reopened-settled"
                else "marked fixed earlier: the fix failed or a later edit undid it")
        print(f"{flag}: {key} raised again in round {number} ({note})")
    for r, ok in zip(rounds, result["clean"]):
        print(f"round {r['round']}: {'clean' if ok else 'not clean'}" + (f" (not run: {', '.join(r['not_run'])})" if r["not_run"] else ""))
    count = len(rounds)
    if result["converged"]:
        print(f"converged: two consecutive clean rounds ({count} rounds)")
        return 0
    if count >= args.cap:
        print(f"cap reached: {count} rounds, cap {args.cap}: list the open findings and ask the owner")
        return 1
    print(f"continue: {count} rounds, cap {args.cap}")
    return 0


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):  # a record line of other text must not crash the report on a cp1252 pipe
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        return run(argv)
    except SystemExit:  # argparse: usage errors exit 2 already
        raise
    except Exception as error:  # 1 means "cap reached": an unexpected failure must never look like that
        print(f"could not read: internal error: {type(error).__name__}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
