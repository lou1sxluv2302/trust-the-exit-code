#!/usr/bin/env python3
"""Read the finding ledger of the review records and say whether a review loop may go on.

Usage: review_ledger.py [--dir KIT_REVIEWS_DIR] [--cap N] [RECORD ...]
Without RECORD it reads every *.md in the folder `kit-reviews` inside git's common directory (`--dir` names another
folder). With RECORDs it reads only those files.

A record is a round when it has a line `round: <n>`. Lines it may carry (the rest of the file is free text):
    round: 2
    finding <key> | <severity> | <status> | <evidence>
    not-run: <reviewer>
<key> is a short stable key for the scope and the issue; <severity> is blocker, major, minor or nit; <status> is
open, fixed, settled-accepted or settled-contested. A record with finding or not-run lines but no round line, a
round number twice, a malformed finding line, an unknown severity or status, or a folder with no round: exit 2.

Per key it prints the history, one `round N: <severity> <status>` entry per round that raised it, and flags:
    reopened-settled  a key settled in an earlier round is raised again: tell the reviewer it is settled, do not reopen it
    fix-failed        a key marked fixed in an earlier round is raised again: the fix failed or a later edit undid it
A round is clean when it has no open blocker or major finding and no `not-run` line (a reviewer that did not run makes
the round not clean). Two consecutive clean rounds at the end print `converged`.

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
    """{'round': n, 'findings': [(key, severity, status)], 'not_run': [names]}, or None when it has no ledger lines."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise LedgerError(f"{path}: cannot read: {error}")
    number, findings, not_run = None, [], []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("round:"):
            value = stripped[len("round:"):].strip()
            if not value.isdigit() or number is not None:
                raise LedgerError(f"{path}: bad or repeated round line: {stripped!r}")
            number = int(value)
        elif stripped.startswith("finding "):
            parts = [p.strip() for p in stripped[len("finding "):].split("|", 3)]
            if len(parts) != 4 or not parts[0] or " " in parts[0]:
                raise LedgerError(f"{path}: finding line needs `<key> | <severity> | <status> | <evidence>`: {stripped!r}")
            key, severity, status = parts[0], parts[1].lower(), parts[2].lower()
            if severity not in SEVERITIES or status not in STATUSES:
                raise LedgerError(f"{path}: unknown severity or status in {stripped!r}")
            findings.append((key, severity, status))
        elif stripped.startswith("not-run:"):
            not_run.append(stripped[len("not-run:"):].strip() or "?")
    if number is None:
        if findings or not_run:
            raise LedgerError(f"{path}: finding or not-run lines but no `round: <n>` line")
        return None
    return {"round": number, "findings": findings, "not_run": not_run, "path": str(path)}


def load(paths: list[Path]) -> list[dict]:
    rounds = [r for r in (parse_record(p) for p in paths) if r]
    numbers = [r["round"] for r in rounds]
    if len(set(numbers)) != len(numbers):
        raise LedgerError(f"a round number is used by two records: {sorted(numbers)}")
    if not rounds:
        raise LedgerError("no record with a `round: <n>` line")
    return sorted(rounds, key=lambda r: r["round"])


def analyse(rounds: list[dict]) -> dict:
    history: dict[str, list[tuple[int, str, str]]] = {}
    flags: list[tuple[str, str, int]] = []
    state: dict[str, str] = {}  # key -> "settled" or "fixed", the last word of an earlier round
    clean: list[bool] = []
    for r in rounds:
        for key, severity, status in r["findings"]:
            history.setdefault(key, []).append((r["round"], severity, status))
            if state.get(key) == "settled":
                flags.append(("reopened-settled", key, r["round"]))
            elif state.get(key) == "fixed":
                flags.append(("fix-failed", key, r["round"]))
        for key, severity, status in r["findings"]:
            state[key] = "settled" if status.startswith("settled") else "fixed" if status == "fixed" else "open"
        clean.append(not r["not_run"] and not any(
            s in BLOCKING and st == "open" and not any(f[0] == "reopened-settled" and f[1] == k and f[2] == r["round"] for f in flags)
            for k, s, st in r["findings"]))
    return {"history": history, "flags": flags, "clean": clean, "converged": len(clean) >= 2 and clean[-1] and clean[-2]}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Read the finding ledger of the review records.")
    parser.add_argument("records", nargs="*")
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
        rounds = load(paths)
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
