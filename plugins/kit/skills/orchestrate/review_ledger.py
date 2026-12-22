#!/usr/bin/env python3
r"""Read the finding ledger of the review records and say whether a review loop may go on.

Usage: review_ledger.py [--loop NAME] [--dir KIT_REVIEWS_DIR] [--cap N] [RECORD ...]
Without RECORD it reads every *.md in the folder `kit-reviews` inside git's common directory (`--dir` names another
folder). With RECORDs it reads only those files. The folder holds the records of every branch and every loop, so a
loop is named: a ledger record carries a line `loop: <name>` (a short name the coordinator picks per review loop, such
as the branch name) and `--loop NAME` reads only the records whose loop line is NAME. Without `--loop` it prints each
loop name found with its round count and exits 0 (2 when there is none).
With `--loop` a record is selected by its `loop:` lines alone, and only the selected records are parsed: a record of
another loop that is valid UTF-8 but malformed never changes the exit code (stderr says `skipped N records of other
loops`). A record with ledger lines but no loop line is exit 2 naming it, with or without `--loop`: it could be a
round of the named loop. Without `--loop` every record is read.

Fails closed (owner decision, 2026-12-21). The script does not try to read every way a ledger line may be dressed; it
reads the plain forms and stops on anything it cannot be sure of:
- Encoding. Every record is read as bytes, whatever its loop and whether or not `--loop` is given, and must be valid
  UTF-8 (a UTF-8 BOM is accepted and stripped). A file that starts with a UTF-16 or UTF-32 byte order mark, holds a NUL
  byte (UTF-16 or UTF-32 without a mark, a binary file) or is not valid UTF-8 (Latin-1 with an accent) is exit 2 naming
  the file. Nothing is skipped for its encoding. PowerShell 5.1 `>` writes UTF-16: write records as UTF-8.
- Lines are split at `\n` only (a trailing `\r` is stripped), so no other line separator can cut a keyword from its colon;
  any other character `str.splitlines` breaks at (a bare CR, VT, FF, FS, GS, RS, NEL, U+2028, U+2029), which an editor
  may show as a line end, is exit 2 naming the file, never one long line of another loop.
- Plain ledger lines. A line is normalised the same way for every kind: leading Unicode whitespace (`str.isspace`, NBSP
  and the em space included), blockquote `>` marks, list markers (`-`, `*`, `+`, `1.`, `1)`, each followed by a space of
  any kind) and task boxes (`[ ]`, `[x]`, `[X]`) are stripped, in any order and repeated, and the keyword is compared in
  ASCII letters of any case. It is a ledger line when it starts with `loop`, `round` or `not-run`, any Unicode space,
  and `:`, or with `finding` or `status`, a Unicode space and a rest that holds a `|`. It is then parsed or the run exits
  2 naming the line. A finding line has the exact pipe form (three or more `|`), a status line two or more; both must be
  well formed (missing field, key with a space, unknown severity or status are errors). A round value is ASCII digits
  not starting with 0.
- Ambiguous lines are exit 2 ("ambiguous ledger line, write it in the plain form"), naming the line: a line that is not
  a plain ledger line but matches `\b(round|loop|not-run)\s*[:\uff1a]` or `\b(finding|status)\b[^|\n]*[|\uff5c]` (ASCII
  keyword, any case; `\s` is every Unicode space) such as `\u2022 round: 2`, `## Round: 2`, `**round:** 2`, `-round: 2`
  or `the round: was long`; a line that is only a keyword (`round`, `finding`: its colon or key may have been cut off);
  and any ledger or ambiguous line between a pair of code fences (a line starting with three backticks or tildes; a fence
  never closed runs to the end). This holds in every record, of the named loop or another. Prose that names the words
  without a `:` or a `|` (`Round up the usual suspects`, `finding the cause took two runs`) stays free text.
Exit 2 (could not read) also for: any unexpected exception ("internal error"; 1 is only ever the cap), a record with a
round line but no `loop:` line (the file is named), two different `loop:` lines in one record, a round number used
twice in a loop, round numbers that are not 1..N without a gap (the missing number is named), a malformed ledger line,
a pipe-form ledger line or a `not-run:` line before the first round line, a status line for a key never raised, a file
that cannot be read, no round in the selected records.

A record may hold several rounds. A line `round: <n>` starts a round; the lines after it up to the next round line
belong to it (free text and lines before the first round line are ignored, apart from the cases above):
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
# \s is every Unicode space (the same set as str.isspace); keywords are ASCII letters of any case, whatever the locale
# (re.IGNORECASE alone would let U+017F read as an s)
PREFIX_RE = re.compile(r"(?:>|(?:[-*+]|[0-9]+[.)])(?=\s)|\[[ xX]\](?=\s))\s*")
KEYED_RE = re.compile(r"(?ai:(loop|round|not-run))\s*:(.*)", re.DOTALL)
PIPED_RE = re.compile(r"(?ai:(finding|status))\s+(.*)", re.DOTALL)
ALONE_RE = re.compile(r"(?ai:loop|round|not-run|finding|status)")
AMBIGUOUS_RE = re.compile(r"(?ai:\b(?:round|loop|not-run)\s*[:\uff1a]|\b(?:finding|status)\b[^|\n]*[|\uff5c])")
FENCE_RE = re.compile(r"```|~~~")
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
    """(kind, rest) for a plain ledger line, None for free text, LedgerError for a line that may be a ledger line in a
    form this script does not read (see the module docstring). The caller parses a ledger line or fails on it."""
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
    if AMBIGUOUS_RE.search(line) or ALONE_RE.fullmatch(text):
        raise LedgerError(f"ambiguous ledger line, write it in the plain form (`round: 2`, `finding <key> | ...`): {line.strip()!r}")
    return None


def scan(path: Path, text: str) -> list[tuple[str, str, str]]:
    """(kind, rest, stripped line) of every ledger line of a record. Lines are split at \n only. A ledger or ambiguous
    line between code fences is an error."""
    found: list[tuple[str, str, str]] = []
    fenced = False
    for line in text.split("\n"):
        try:
            ledger = ledger_line(line)
        except LedgerError as error:
            raise LedgerError(f"{path}: {error}")
        if ledger and fenced:
            raise LedgerError(f"{path}: ledger line inside a code fence, write it outside: {line.strip()!r}")
        if ledger:
            found.append((ledger[0], ledger[1], line.strip()))
        stripped = line.strip()
        while (match := PREFIX_RE.match(stripped)):
            stripped = stripped[match.end():]
        if FENCE_RE.match(stripped):
            fenced = not fenced
    return found


def check_encoding(path: Path, data: bytes) -> str:
    """The text of a record, or LedgerError: only UTF-8 (a BOM is stripped) is read, nothing is skipped for its encoding."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        reason = "starts with a UTF-16 or UTF-32 byte order mark"
    elif b"\x00" in data:
        reason = "holds a NUL byte (UTF-16 or UTF-32 without a mark, or a binary file)"
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            reason = f"is not valid UTF-8 ({error})"
        else:
            breaks = sorted({f"U+{ord(c):04X}" for line in text.replace("\r\n", "\n").split("\n") for c in line
                             if c.splitlines() == [""]})
            if not breaks:
                return text
            raise LedgerError(f"{path}: holds a line break other than \\n or \\r\\n ({', '.join(breaks)}; lines are split at "
                              "\\n only): end ledger lines with \\n or \\r\\n")
    raise LedgerError(f"{path}: {reason}: write ledger records as UTF-8")


def parse_record(path: Path, entries: list[tuple[str, str, str]]) -> dict | None:
    """{'loop': name, 'rounds': [{'round': n, 'findings': [...], 'not_run': [...], 'path': p}]}, or None with no round line."""
    loops: set[str] = set()
    rounds: list[dict] = []
    for kind, rest, stripped in entries:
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
    With `only` a record is selected by its `loop:` lines alone: the others are not parsed (but every record is checked
    for encoding and ambiguous lines first). Each loop read is sorted and checked to be 1..N."""
    loops: dict[str, list[dict]] = {}
    other: list[Path] = []
    unnamed: list[Path] = []
    for path in paths:
        try:
            data = path.read_bytes()
        except OSError as error:
            raise LedgerError(f"{path}: cannot read: {error}")
        entries = scan(path, check_encoding(path, data))  # every record, of any loop: encoding and ambiguity fail closed
        if only is not None:
            names = {rest for kind, rest, _ in entries if kind == "loop"}
            if only not in names:
                if names - {""}:
                    other.append(path)
                    continue
                if any(kind != "loop" for kind, _, _ in entries):
                    raise LedgerError(f"{path}: has ledger lines but no `loop: <name>` line (it could be a round of the "
                                      "named loop, so it is never skipped): add the loop line")
                continue
        record = parse_record(path, entries)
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
    if sys.stderr is None:  # a closed descriptor, pythonw: print(file=sys.stderr) would fall back to stdout
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    for stream in (s for s in (sys.stdout, sys.stderr) if s is not None):  # None: a closed descriptor, pythonw
        # a record line of other text must not crash the report on a cp1252 pipe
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
