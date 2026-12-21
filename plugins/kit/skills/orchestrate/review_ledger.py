#!/usr/bin/env python3
"""Read the finding ledger of the review records and say whether a review loop may go on.

Usage: review_ledger.py [--loop NAME] [--dir KIT_REVIEWS_DIR] [--cap N] [RECORD ...]
Without RECORD it reads every *.md in the folder `kit-reviews` inside git's common directory (`--dir` names another
folder). With RECORDs it reads only those files. The folder holds the records of every branch and every loop, so a
loop is named: a ledger record carries a line `loop: <name>` (a short name the coordinator picks per review loop, such
as the branch name) and `--loop NAME` reads only the records whose loop line is NAME. Without `--loop` it prints each
loop name found with its round count and exits 0 (2 when there is none).

A record may hold several rounds. A line `round: <n>` starts a round; the lines after it up to the next round line
belong to it (free text and lines before the first round line are ignored, apart from the two cases below):
    loop: my-branch
    round: 2
    finding <key> | <severity> | <status> | <evidence>
    not-run: <reviewer>
<key> is a short stable key for the scope and the issue; <severity> is blocker, major, minor or nit; <status> is
open, fixed, settled-accepted or settled-contested. A line starting `finding ` is a ledger line only when it has the
exact pipe form (three or more `|`); one without any `|` is free text ("finding the cause took two runs") and is
ignored, one with pipes but malformed (missing field, key with a space, unknown severity or status) is an error. A pipe-form
finding line or a `not-run:` line before the first round line is an error too.
Exit 2 (could not read) for: a record with a round line but no `loop:` line (the file is named), two different `loop:`
lines in one record, a round number used twice in a loop, round numbers that are not 1..N without a gap (the missing
number is named), a malformed ledger line, a file that cannot be read, no round in the selected records. A UTF-8 BOM is
accepted.

Per key it prints the history, one `round N: <severity> <status>` entry per round that raised it, and flags:
    reopened-settled  a key settled in an earlier round is raised again: tell the reviewer it is settled, do not reopen it
    fix-failed        a key marked fixed in an earlier round is raised again: the fix failed or a later edit undid it
Once settled, a key stays settled for the loop: every later raise is flagged reopened-settled and cannot make a round
not clean, whatever its status line says, unless a later line for that key has status fixed or settled-* (the
coordinator's explicit change: fixed makes it a fixed key, settled-* keeps it settled).
A finding line inside a `round: <n>` block means the finding was raised in round n; its status is the coordinator's
current state for it, updated in place in the record of the round that raised it (`open` to `fixed` after the fix
lands). A status update is never a new line in a later round: a line in a later round is a new raise.
A round is clean when no blocker or major finding was raised in it and no `not-run` line is in it (a reviewer that did
not run makes the round not clean). A blocker or major raised in the round counts against it whatever its status now
(open, fixed, even settled-accepted or settled-contested in the same round: the reviewer still raised it, and it
settles only for later rounds). The one exception is a raise of a key already settled before the round (flagged
reopened-settled, ignored). Two consecutive clean rounds at the end print `converged`.

Exit 0 continue (also when converged), 1 the cap is reached (default 5 rounds; the number is an unmeasured choice)
without convergence, 2 could not read. Churn (a new finding at the scope of an applied fix that reverting the fix
would resolve) is a judgment the coordinator makes; this script does not see it.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

REPOSITORY_LOCATING = (  # git is started without these: they would point it at another repository
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
)
SEVERITIES = ("blocker", "major", "minor", "nit")
STATUSES = ("open", "fixed", "settled-accepted", "settled-contested")
BLOCKING = ("blocker", "major")
DEFAULT_CAP = 5


class LedgerError(Exception):
    pass


def git_out(*args: str) -> str | None:
    env = {k: v for k, v in os.environ.items() if k not in REPOSITORY_LOCATING}
    try:
        done = subprocess.run(["git", *args], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def parse_record(path: Path) -> dict | None:
    """{'loop': name, 'rounds': [{'round': n, 'findings': [...], 'not_run': [...], 'path': p}]}, or None with no round line."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as error:
        raise LedgerError(f"{path}: cannot read: {error}")
    loops: set[str] = set()
    rounds: list[dict] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("loop:"):
            loops.add(stripped[len("loop:"):].strip())
        elif stripped.startswith("round:"):
            value = stripped[len("round:"):].strip()
            if not value.isdigit():
                raise LedgerError(f"{path}: bad round line: {stripped!r}")
            rounds.append({"round": int(value), "findings": [], "not_run": [], "path": str(path)})
        elif stripped.startswith("finding "):
            if "|" not in stripped:
                continue  # free text such as "finding the cause took two runs"
            if not rounds:
                raise LedgerError(f"{path}: finding line before any `round: <n>` line: {stripped!r}")
            parts = [p.strip() for p in stripped[len("finding "):].split("|", 3)]
            if len(parts) != 4 or not parts[0] or " " in parts[0]:
                raise LedgerError(f"{path}: finding line needs `<key> | <severity> | <status> | <evidence>`: {stripped!r}")
            key, severity, status = parts[0], parts[1].lower(), parts[2].lower()
            if severity not in SEVERITIES or status not in STATUSES:
                raise LedgerError(f"{path}: unknown severity or status in {stripped!r}")
            rounds[-1]["findings"].append((key, severity, status))
        elif stripped.startswith("not-run:"):
            if not rounds:
                raise LedgerError(f"{path}: not-run line before any `round: <n>` line")
            rounds[-1]["not_run"].append(stripped[len("not-run:"):].strip() or "?")
    if not rounds:
        return None
    if not loops or "" in loops:
        raise LedgerError(f"{path}: has round lines but no `loop: <name>` line")
    if len(loops) > 1:
        raise LedgerError(f"{path}: two different loop lines: {sorted(loops)}")
    return {"loop": loops.pop(), "rounds": rounds}


def load(paths: list[Path]) -> dict[str, list[dict]]:
    """Rounds per loop name, each loop sorted and checked to be 1..N."""
    loops: dict[str, list[dict]] = {}
    for path in paths:
        record = parse_record(path)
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
    return loops


def analyse(rounds: list[dict]) -> dict:
    history: dict[str, list[tuple[int, str, str]]] = {}
    flags: list[tuple[str, str, int]] = []
    state: dict[str, str] = {}  # key -> "settled", "fixed" or "open"; settled stays until an explicit fixed or settled-*
    clean: list[bool] = []
    for r in rounds:
        before = dict(state)  # a round is judged against what earlier rounds left
        for key, severity, status in r["findings"]:
            history.setdefault(key, []).append((r["round"], severity, status))
            if before.get(key) == "settled":
                flags.append(("reopened-settled", key, r["round"]))
            elif before.get(key) == "fixed":
                flags.append(("fix-failed", key, r["round"]))
        for key, severity, status in r["findings"]:
            if status.startswith("settled"):
                state[key] = "settled"
            elif status == "fixed":
                state[key] = "fixed"
            elif state.get(key) != "settled":
                state[key] = "open"
        clean.append(not r["not_run"] and not any(
            s in BLOCKING and before.get(k) != "settled" for k, s, st in r["findings"]))
    return {"history": history, "flags": flags, "clean": clean, "converged": len(clean) >= 2 and clean[-1] and clean[-2]}


def main(argv: list[str]) -> int:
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
        loops = load(paths)
        if not loops:
            raise LedgerError("no record with a `round: <n>` line")
        if args.loop is None:
            for name, found in sorted(loops.items()):
                print(f"loop {name}: {len(found)} rounds")
            print("name a loop with --loop <name>")
            return 0
        if args.loop not in loops:
            raise LedgerError(f"no record of loop {args.loop!r} (loops found: {', '.join(sorted(loops))})")
        rounds = loops[args.loop]
    except LedgerError as error:
        print(f"could not read: {error}", file=sys.stderr)
        return 2
    result = analyse(rounds)
    for key, entries in sorted(result["history"].items()):
        print(f"{key}: " + "; ".join(f"round {n}: {s} {st}" for n, s, st in entries))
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


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
