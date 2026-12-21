"""Record what a command prints and writes, then compare a later run with it: the check behind a behaviour-preserving change.

    python pin.py record <name> [--file PATH]... [--ignore REGEX]... -- <command> [args...]
    python pin.py compare <name> -- <command> [args...]
    python pin.py selftest <name>

Exit codes, the same for every subcommand:
    0  record: stored; compare: same as the pin; selftest: a planted one-byte change was reported as different
    1  compare: differs from the pin (a short diff is printed); selftest: the planted change was NOT reported, so
       compare would be blind (every byte of the pinned output is covered by an --ignore pattern)
    2  could not run: no pin, command not found, unreadable pin, bad arguments, not in a git repository, or, for
       record, the two runs of the command differ (the output is unstable, so nothing is stored). Report 2 as "not
       compared", never as same.

What is pinned: exit code, stdout and stderr, plus each file named with --file (paths relative to the project root, the
top of the git work tree the script is started in; a missing file is pinned as missing). The command runs twice at
record time; if the two runs differ the pin would prove nothing, so nothing is stored.

What "same" means: exact bytes, CRLF and trailing whitespace included. Nothing is ignored unless a --ignore regex (Python
`re`, applied to bytes, so use (?s) for newlines) was given at record time; it is stored with the pin and removed from
both sides before compare, so a timestamp has to be declared, never stripped silently.

Where it is stored: <git common dir>/kit-pins/<name>/, outside the working tree, so it is never committed and every
worktree of the repository sees it. Commands run without a shell (an argv list) with the project root as the working
directory; git starts without the variables that point it at another repository.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPOSITORY_LOCATING = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
)
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
DIFF_LINES = 30  # lines of unified diff printed per differing part


class CouldNotRun(Exception):
    """Exit 2: the message says why."""


def git_out(cwd: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if k not in REPOSITORY_LOCATING}
    try:
        done = subprocess.run(["git", "-C", str(cwd), *args], env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    except OSError as error:
        raise CouldNotRun(f"cannot start git: {error}")
    if done.returncode != 0:
        raise CouldNotRun("not inside a git repository (the pin is stored in its git directory)")
    return done.stdout.strip()


def locate() -> tuple[Path, Path]:
    """(project root, kit-pins folder)."""
    here = Path.cwd()
    root = Path(git_out(here, "rev-parse", "--show-toplevel"))
    common = Path(git_out(here, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    return root, common / "kit-pins"


def pin_dir(store: Path, name: str) -> Path:
    if not NAME_RE.match(name):
        raise CouldNotRun(f"bad pin name {name!r}: letters, digits, . _ - only, starting with a letter or digit")
    return store / name


def run_once(argv: list[str], root: Path, files: list[str]) -> dict:
    """{'exit': int, 'stdout': bytes, 'stderr': bytes, 'files': {path: bytes or None}}; no shell."""
    for path in files:
        target = root / path
        if target.is_file():  # a stale file from an earlier run must not pass for this run's output
            target.unlink()
    try:
        done = subprocess.run(argv, cwd=str(root), capture_output=True)
    except OSError as error:
        raise CouldNotRun(f"cannot run {argv[0]!r}: {error}")
    out = {}
    for path in files:
        target = root / path
        out[path] = target.read_bytes() if target.is_file() else None
    return {"exit": done.returncode, "stdout": done.stdout, "stderr": done.stderr, "files": out}


def parts(result: dict) -> dict[str, bytes | None]:
    """The comparable parts by name: exit, stdout, stderr, file:<path>."""
    items: dict[str, bytes | None] = {
        "exit code": str(result["exit"]).encode(), "stdout": result["stdout"], "stderr": result["stderr"]}
    for path, data in result["files"].items():
        items[f"file {path}"] = data
    return items


def normalise(data: bytes | None, ignores: list[str]) -> bytes | None:
    if data is None:
        return None
    for pattern in ignores:
        data = re.sub(pattern.encode("utf-8"), b"", data)
    return data


def differences(a: dict, b: dict, ignores: list[str]) -> list[str]:
    """One text block per part whose normalised bytes differ; empty when the results are the same."""
    left, right = parts(a), parts(b)
    blocks = []
    for key in list(left) + [k for k in right if k not in left]:
        x, y = normalise(left.get(key), ignores), normalise(right.get(key), ignores)
        if x == y:
            continue
        if x is None or y is None:
            blocks.append(f"{key}: {'missing' if x is None else 'present'} in the pin, "
                          f"{'missing' if y is None else 'present'} now")
            continue
        old = x.decode("utf-8", "replace").splitlines(keepends=True)
        new = y.decode("utf-8", "replace").splitlines(keepends=True)
        diff = [line.rstrip("\r\n") for line in difflib.unified_diff(old, new, "pin", "now", n=1)]
        if not diff:  # same text once decoded (a CR, an invalid byte): say so
            diff = [f"bytes differ: {len(x)} in the pin, {len(y)} now (line endings or invalid UTF-8)"]
        more = len(diff) - DIFF_LINES
        blocks.append(f"{key} differs:\n" + "\n".join(diff[:DIFF_LINES]) + (f"\n... {more} more lines" if more > 0 else ""))
    return blocks


# --- pin storage -------------------------------------------------------------------------------------------------


def store_pin(folder: Path, result: dict, argv: list[str], files: list[str], ignores: list[str]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.iterdir():
        old.unlink()
    (folder / "stdout.bin").write_bytes(result["stdout"])
    (folder / "stderr.bin").write_bytes(result["stderr"])
    present = []
    for index, path in enumerate(files):
        if result["files"][path] is not None:
            (folder / f"file{index}.bin").write_bytes(result["files"][path])
            present.append(index)
    meta = {"argv": argv, "exit": result["exit"], "files": files, "present": present, "ignores": ignores}
    (folder / "pin.json").write_text(json.dumps(meta, indent=1), encoding="utf-8", newline="\n")


def load_pin(folder: Path) -> tuple[dict, dict]:
    """(meta, result) of a stored pin; CouldNotRun when it is absent or unreadable."""
    if not (folder / "pin.json").is_file():
        raise CouldNotRun(f"no pin named {folder.name!r}: run `record` first")
    try:
        meta = json.loads((folder / "pin.json").read_text(encoding="utf-8"))
        files = {path: ((folder / f"file{i}.bin").read_bytes() if i in meta["present"] else None)
                 for i, path in enumerate(meta["files"])}
        result = {"exit": int(meta["exit"]), "stdout": (folder / "stdout.bin").read_bytes(),
                  "stderr": (folder / "stderr.bin").read_bytes(), "files": files}
        if not all(isinstance(p, str) for p in meta["ignores"]):
            raise ValueError("ignores")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise CouldNotRun(f"unreadable pin {folder.name!r}: {error!r}")
    return meta, result


# --- subcommands -------------------------------------------------------------------------------------------------


def cmd_record(args: argparse.Namespace) -> int:
    root, store = locate()
    folder = pin_dir(store, args.name)
    for pattern in args.ignore:
        try:
            re.compile(pattern.encode("utf-8"))
        except re.error as error:
            raise CouldNotRun(f"bad --ignore regex {pattern!r}: {error}")
    first = run_once(args.command, root, args.file)
    second = run_once(args.command, root, args.file)
    unstable = differences(first, second, args.ignore)
    if unstable:
        print("not recorded: two runs of the command differ, so the output is unstable (declare what varies with --ignore):")
        print("\n".join(unstable))
        return 2
    store_pin(folder, first, args.command, args.file, args.ignore)
    print(f"recorded {args.name!r}: exit {first['exit']}, {len(first['stdout'])} bytes stdout, "
          f"{len(first['stderr'])} bytes stderr, {len(args.file)} file(s), {len(args.ignore)} ignore pattern(s)")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    root, store = locate()
    meta, pinned = load_pin(pin_dir(store, args.name))
    now = run_once(args.command, root, meta["files"])
    blocks = differences(pinned, now, meta["ignores"])
    if blocks:
        print(f"differs from pin {args.name!r}:")
        print("\n".join(blocks))
        return 1
    print(f"same as pin {args.name!r}")
    return 0


def cmd_selftest(args: argparse.Namespace) -> int:
    _, store = locate()
    source = pin_dir(store, args.name)
    meta, pinned = load_pin(source)
    with tempfile.TemporaryDirectory(prefix="kit-pin-selftest-") as tmp:
        copy = Path(tmp) / "pin"
        shutil.copytree(source, copy)  # the stored pin is never touched
        order = ["stdout.bin", "stderr.bin"] + [f"file{i}.bin" for i in meta["present"]]
        for name in order:
            target = copy / name
            data = bytearray(target.read_bytes())
            for position in range(len(data)):
                mutated = bytearray(data)
                mutated[position] ^= 0x01
                target.write_bytes(bytes(mutated))
                _, changed = load_pin(copy)
                if differences(pinned, changed, meta["ignores"]):
                    print(f"selftest ok: changing byte {position} of {name} is reported as different")
                    return 0
            target.write_bytes(bytes(data))
        # nothing to flip (all streams empty): a changed exit code is the planted change
        _, changed = load_pin(copy)
        changed["exit"] += 1
        if differences(pinned, changed, meta["ignores"]):
            print("selftest ok: changing the exit code is reported as different")
            return 0
    print("selftest FAILED: no one-byte change to the pinned output is reported as different, so compare would be blind "
          "(an --ignore pattern covers all of it)")
    return 1


def parse(argv: list[str]) -> argparse.Namespace:
    if "--" in argv:
        split = argv.index("--")
        argv, command = argv[:split], argv[split + 1:]
    else:
        command = []
    parser = argparse.ArgumentParser(prog="pin.py", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="action", required=True)
    record = sub.add_parser("record")
    record.add_argument("name")
    record.add_argument("--file", action="append", default=[], metavar="PATH")
    record.add_argument("--ignore", action="append", default=[], metavar="REGEX")
    compare = sub.add_parser("compare")
    compare.add_argument("name")
    selftest = sub.add_parser("selftest")
    selftest.add_argument("name")
    args = parser.parse_args(argv)
    args.command = command
    if args.action in ("record", "compare") and not command:
        parser.error("give the command after --, for example: pin.py record NAME -- python tool.py")
    if args.action == "selftest" and command:
        parser.error("selftest takes no command")
    return args


def main(argv: list[str]) -> int:
    try:
        args = parse(argv)
    except SystemExit as exit_:  # argparse exits 2 on bad usage: the same "could not run"
        return 2 if exit_.code not in (0, None) else 0
    try:
        return {"record": cmd_record, "compare": cmd_compare, "selftest": cmd_selftest}[args.action](args)
    except CouldNotRun as error:
        print(f"not compared: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
