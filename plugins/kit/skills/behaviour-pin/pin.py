"""Record what a command prints and writes, then compare a later run with it: the check behind a behaviour-preserving change.

    python pin.py record <name> [--file PATH]... [--ignore REGEX]... [--timeout SECONDS] [--replace] -- <command> [args...]
    python pin.py compare <name> [--timeout SECONDS] -- <command> [args...]
    python pin.py selftest <name>

Exit codes, the same for every subcommand:
    0  record: stored; compare: same as the pin; selftest: a planted one-byte change was reported as different
    1  compare: differs from the pin (a short diff is printed); selftest: the planted change was NOT reported, so
       compare would be blind (every byte of the pinned output is covered by an --ignore pattern)
    2  could not run: no pin, command not found, unreadable pin, bad arguments, not in a git repository, the command
       timed out (--timeout, default 600 s), compare with a command that differs from the pinned one, record over an
       existing pin without --replace (--replace is the owner's approval to re-record), a --file outside the project
       root or a directory, or, for record, the two runs of the command differ (the output is unstable, so nothing is
       stored). Report 2 as "not compared", never as same.

What is pinned: exit code, stdout and stderr, plus each file named with --file (paths relative to the project root, the
top of the git work tree the script is started in; the path must resolve inside it, symlinks and `..` followed, and
be a file or absent). The script never deletes or writes anything in the project. A file is read before and after each
run: its content after the run is pinned (a missing file as missing) together with whether the command wrote it, so a
stale file the command did not write is pinned as "not written by the command", and a command that stops writing it
differs. The command runs twice at record time; if the two runs differ the pin would prove nothing, so nothing is
stored. All output of the script is UTF-8 whatever the console encoding, undecodable bytes shown as \\x escapes.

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
import subprocess
import sys
from pathlib import Path

REPOSITORY_LOCATING = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
)
NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9_-])?$")  # no trailing dot (collides on Windows)
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
WRITTEN, NOT_WRITTEN = b"written by the command\n", b"not written by the command\n"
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
    if not NAME_RE.match(name) or name.split(".")[0].upper() in WINDOWS_RESERVED:
        raise CouldNotRun(f"bad pin name {name!r}: letters, digits, . _ - only, starting with a letter or digit, "
                          "not ending in a dot, not a Windows device name (CON, NUL, COM1 ...)")
    return store / name


def resolve_files(root: Path, files: list[str]) -> dict[str, Path]:
    """Each --file path resolved (symlinks and `..` followed); it must lie inside the project root and not be a directory."""
    real_root = Path(os.path.realpath(root))
    targets = {}
    for path in files:
        target = Path(os.path.realpath(root / path))
        if target == real_root or not target.is_relative_to(real_root):
            raise CouldNotRun(f"--file {path!r} is not inside the project root {str(real_root)!r}")
        if target.is_dir():
            raise CouldNotRun(f"--file {path!r} is not a file (it is a directory)")
        targets[path] = target
    return targets


def snapshot(target: Path) -> tuple[bytes | None, int | None]:
    """(content, modification time) of a file, (None, None) when absent."""
    try:
        return target.read_bytes(), target.stat().st_mtime_ns
    except FileNotFoundError:
        return None, None
    except OSError as error:
        raise CouldNotRun(f"cannot read {str(target)!r}: {error}")


def run_once(argv: list[str], root: Path, files: list[str], timeout: float) -> dict:
    """{'exit', 'stdout', 'stderr', 'files': {path: bytes or None}, 'written': {path: bool}}; no shell, nothing deleted or written."""
    targets = resolve_files(root, files)
    before = {path: snapshot(target) for path, target in targets.items()}
    try:
        done = subprocess.run(argv, cwd=str(root), capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise CouldNotRun(f"timed out after {timeout:g} s")
    except OSError as error:
        raise CouldNotRun(f"cannot run {argv[0]!r}: {error}")
    after = {path: snapshot(target) for path, target in targets.items()}
    return {"exit": done.returncode, "stdout": done.stdout, "stderr": done.stderr,
            "files": {path: after[path][0] for path in files}, "written": {path: after[path] != before[path] for path in files}}


def parts(result: dict) -> dict[str, bytes | None]:
    """The comparable parts by name: exit, stdout, stderr, file:<path>."""
    items: dict[str, bytes | None] = {
        "exit code": str(result["exit"]).encode(), "stdout": result["stdout"], "stderr": result["stderr"]}
    for path, data in result["files"].items():
        items[f"file {path}"] = data
        items[f"file {path} written"] = WRITTEN if result["written"][path] else NOT_WRITTEN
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
    meta = {"argv": argv, "exit": result["exit"], "files": files, "present": present, "ignores": ignores,
            "written": [result["written"][path] for path in files]}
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
                  "stderr": (folder / "stderr.bin").read_bytes(), "files": files,
                  "written": {path: bool(meta["written"][i]) for i, path in enumerate(meta["files"])}}
        if not all(isinstance(p, str) for p in meta["ignores"]):
            raise ValueError("ignores")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise CouldNotRun(f"unreadable pin {folder.name!r}: {error!r}")
    return meta, result


# --- subcommands -------------------------------------------------------------------------------------------------


def cmd_record(args: argparse.Namespace) -> int:
    root, store = locate()
    folder = pin_dir(store, args.name)
    if (folder / "pin.json").exists() and not args.replace:
        raise CouldNotRun(f"a pin named {args.name!r} exists: re-recording replaces what the change is checked against; "
                          "pass --replace only with the owner's approval of a behaviour change")
    for pattern in args.ignore:
        try:
            re.compile(pattern.encode("utf-8"))
        except re.error as error:
            raise CouldNotRun(f"bad --ignore regex {pattern!r}: {error}")
    first = run_once(args.command, root, args.file, args.timeout)
    second = run_once(args.command, root, args.file, args.timeout)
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
    if meta["argv"] != args.command:
        raise CouldNotRun(f"the command differs from the pinned one: pinned {meta['argv']!r}, now {args.command!r}")
    now = run_once(args.command, root, meta["files"], args.timeout)
    blocks = differences(pinned, now, meta["ignores"])
    if blocks:
        print(f"differs from pin {args.name!r}:")
        print("\n".join(blocks))
        return 1
    print(f"same as pin {args.name!r}")
    return 0


def surviving_positions(data: bytes, ignores: list[str]) -> list[int]:
    """Indexes of data not removed by the ignore patterns, applied in order like normalise."""
    kept = list(range(len(data)))
    current = data
    for pattern in ignores:
        spans = [m.span() for m in re.finditer(pattern.encode("utf-8"), current)]
        if not spans:
            continue
        drop = bytearray(len(current))
        for start, end in spans:
            drop[start:end] = b"\x01" * (end - start)
        kept = [k for k, d in zip(kept, drop) if not d]
        current = bytes(b for b, d in zip(current, drop) if not d)
    return kept


def cmd_selftest(args: argparse.Namespace) -> int:
    _, store = locate()
    meta, pinned = load_pin(pin_dir(store, args.name))
    streams = [("stdout", pinned["stdout"]), ("stderr", pinned["stderr"])] + [
        (f"file {path}", pinned["files"][path]) for path in meta["files"] if pinned["files"][path] is not None]
    for name, data in streams:  # in memory, the stored pin is never touched; only bytes no pattern removes can show a change
        kept = surviving_positions(data, meta["ignores"])
        for position in sorted({kept[i * (len(kept) - 1) // 15] for i in range(16)} if kept else ()):
            mutated = bytearray(data)
            mutated[position] ^= 0x01
            if normalise(bytes(mutated), meta["ignores"]) != normalise(data, meta["ignores"]):
                print(f"selftest ok: changing byte {position} of {name} is reported as different")
                return 0
    # nothing to flip (all streams empty or ignored): a changed exit code is the planted change
    if differences(pinned, {**pinned, "exit": pinned["exit"] + 1}, meta["ignores"]):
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
    record.add_argument("--replace", action="store_true", help="overwrite an existing pin (the owner's approval)")
    record.add_argument("--timeout", type=float, default=600, metavar="SECONDS")
    compare = sub.add_parser("compare")
    compare.add_argument("name")
    compare.add_argument("--timeout", type=float, default=600, metavar="SECONDS")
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
    for stream in (sys.stdout, sys.stderr):  # a cp1252 pipe must not turn a diff of other text into a crash
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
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
