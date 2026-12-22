"""Record what a command prints, then compare a later run with it: the check behind a behaviour-preserving change.

    python pin.py record <name> [--ignore REGEX]... [--timeout SECONDS] [--replace] -- <command> [args...]
    python pin.py compare <name> [--timeout SECONDS] -- <command> [args...]
    python pin.py selftest <name>

Exit codes, the same for every subcommand:
    0  record: stored; compare: same as the pin; selftest: a planted one-byte change was reported as different
    1  compare: differs from the pin (a short diff is printed); selftest: the planted change was NOT reported, so
       compare would be blind to the output (every byte of it is covered by an --ignore pattern)
    2  could not run: no pin, command not found, unreadable pin, bad arguments, not in a git repository, the command
       timed out (--timeout, default 600 s), compare with a command that differs from the pinned one, record over an
       existing pin without --replace (--replace is the owner's approval to re-record), a store or pin folder that is a
       symlink or junction (or resolves outside the git directory: checked before and after the run, see Known limits), or, for record, the two runs
       of the command differ (the output is unstable, so nothing is stored), --timeout that is not a finite number above 0
       and at most 86400, a pin with a key this version does not write (record it again with --replace), or any
       unexpected error ("not compared: internal error: <type>: <message>"; 1 is only ever "differs"). Report 2 as
       "not compared", never as same.

What is pinned: exit code, stdout and stderr. To pin a file the command writes, have the command print it (a small
script that runs the generator and prints the file). The command runs twice at record time; if the two runs differ the
pin would prove nothing, so nothing is stored. A differing part prints the line of the first difference, how many lines
differ (line by line, by position, in linear time) and at most 30 lines of a diff over a window of 100 lines around the
first difference, each printed line cut at 200 characters with "... (N more characters)", so the time and the printed
bytes do not grow with the size of the output. When the parts differ only in CRLF versus LF, one line says so ("only line
endings differ: CRLF in the pin, LF now") instead of a diff that would look the same.

What the script writes: nothing in the project work tree, ever. Only the pin, under <git common dir>/kit-pins/<name>/,
and a temporary folder made by tempfile.mkdtemp() outside the project, which holds the command's stdout and stderr as
two files (not pipes, so a child that inherits them cannot block the script) and is removed when the run is done; if
it cannot be removed (on Windows a process still holding a file in it) the script says so on stderr and goes on. A
command that outlives --timeout gets a best-effort stop (POSIX: its own session, SIGKILL to the group; Windows:
`taskkill /T`, then a kill of the process) and exit 2 within 5 s of the deadline; processes it started may still be
running, the script does not claim otherwise. All output of the script is UTF-8 whatever the console encoding,
undecodable bytes shown as \\x escapes.

What "same" means: the same exit code (an integer, compared always, never touched by --ignore) and exact bytes of stdout
and stderr, CRLF and trailing whitespace included. Nothing is ignored unless a --ignore regex (Python `re`, applied to
the bytes of stdout and stderr only, so use (?s) for newlines) was given at record time; it is stored with the pin and
removed from both sides of those two streams before compare, so a timestamp has to be declared, never stripped silently.
Selftest plants a changed exit code and requires it to be reported whatever the patterns are.

Where it is stored: <git common dir>/kit-pins/<name>/, outside the working tree, so it is never committed and every
worktree of the repository sees it. Before writing, record refuses (exit 2) when `kit-pins`, the pin folder or one of
its files is a symlink or a Windows junction or resolves outside the git directory; --replace removes only the pin's own
three files (pin.json, stdout.bin, stderr.bin), never through a link and never anything else in the folder. Commands run without a shell (an argv list) with the project root as the working
directory; git starts without the variables that point it at another repository.

Known limits: the link checks run before the command and again after it, so a background process the command started can
swap the pin folder for a link in between (the command already runs with the user's rights). Two lines that differ only
after the 200th character print the same; the exit code still says differs. Bare CR against LF line endings are reported
as differing but the printed lines look the same.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPOSITORY_LOCATING = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR", "GIT_NAMESPACE", "GIT_CEILING_DIRECTORIES",
)
NAME_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9_-])?$")  # no trailing dot (collides on Windows)
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
DIFF_LINES = 30  # lines of unified diff printed per differing part
DIFF_WINDOW = 50  # lines each side of the first difference that difflib may see
LINE_CHARS = 200  # characters of one printed diff line; the rest is counted, not printed
REPARSE_POINT = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT: a Windows junction or symlink
PIN_FILES = ("pin.json", "stdout.bin", "stderr.bin")  # the only files a pin folder holds
MAX_TIMEOUT = 86400


class CouldNotRun(Exception):
    """Exit 2: the message says why."""


class StalePin(CouldNotRun):
    """A pin whose keys are not the ones this version writes."""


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


def kill_tree(proc: subprocess.Popen, budget: float) -> None:
    """Best-effort stop, at most `budget` seconds in all; says nothing about whether the tree is gone."""
    end = time.monotonic() + budget
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True,
                           timeout=max(0.1, end - time.monotonic()))
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
        proc.wait(timeout=max(0.1, end - time.monotonic()))
    except (OSError, subprocess.SubprocessError):
        pass


def run_once(argv: list[str], root: Path, timeout: float) -> dict:
    """{'exit', 'stdout', 'stderr'}; no shell. The command's stdout and stderr go to files in a temporary folder outside
    the project, so a child that inherits them cannot block the wait. Nothing is written in the project."""
    base = Path(os.path.realpath(tempfile.gettempdir()))
    if base == root or root in base.parents:
        raise CouldNotRun(f"the temporary folder {str(base)!r} is inside the project; set TMPDIR (TEMP on Windows) elsewhere")
    scratch = Path(tempfile.mkdtemp(prefix="kit-pin-"))
    try:
        with open(scratch / "stdout", "wb") as out, open(scratch / "stderr", "wb") as err:
            flags = {} if os.name == "nt" else {"start_new_session": True}
            try:
                proc = subprocess.Popen(argv, cwd=str(root), stdout=out, stderr=err, **flags)
            except OSError as error:
                raise CouldNotRun(f"cannot run {argv[0]!r}: {error}")
            try:
                code = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                kill_tree(proc, 5)
                raise CouldNotRun(f"timed out after {timeout:g} s; processes the command started may still be running")
        return {"exit": code, "stdout": (scratch / "stdout").read_bytes(), "stderr": (scratch / "stderr").read_bytes()}
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
        if scratch.exists():
            print(f"pin.py: could not remove the temporary folder {str(scratch)!r} (a process may still hold a file in it)",
                  file=sys.stderr)


def parts(result: dict) -> dict[str, bytes]:
    """The byte parts by name: stdout, stderr. The exit code is not one: it is compared as an integer, never normalised."""
    return {"stdout": result["stdout"], "stderr": result["stderr"]}


def normalise(data: bytes, ignores: list[str]) -> bytes:
    for pattern in ignores:
        data = re.sub(pattern.encode("utf-8"), b"", data)
    return data


def clip(line: str) -> str:
    """A printed diff line is at most LINE_CHARS characters; the rest is counted."""
    return line if len(line) <= LINE_CHARS else f"{line[:LINE_CHARS]}... ({len(line) - LINE_CHARS} more characters)"


def describe_difference(old: list[str], new: list[str], old_bytes: int, new_bytes: int) -> str:
    """Bounded text for two differing line lists: time linear in their size, at most DIFF_LINES diff lines printed.
    difflib never sees more than a window of 2 * DIFF_WINDOW lines around the first differing line."""
    shared = min(len(old), len(new))
    first = next((i for i in range(shared) if old[i] != new[i]), shared)
    if first == len(old) == len(new):  # same text once decoded (a CR, an invalid byte): say so
        return f"bytes differ: {old_bytes} in the pin, {new_bytes} now (line endings or invalid UTF-8)"
    count = sum(1 for i in range(first, shared) if old[i] != new[i]) + abs(len(old) - len(new))
    lo = max(0, first - DIFF_WINDOW)
    diff = [clip(line.rstrip("\r\n")) for line in difflib.unified_diff(old[lo:first + DIFF_WINDOW], new[lo:first + DIFF_WINDOW],
                                                                 "pin", "now", n=1)]
    more = len(diff) - DIFF_LINES
    return (f"first difference at line {first + 1}; {count} lines differ (compared line by line, by position; the pin "
            f"has {len(old)} lines, now {len(new)}); diff of lines {lo + 1}-{first + DIFF_WINDOW} (@@ numbers count from "
            f"line {lo + 1}):\n" + "\n".join(diff[:DIFF_LINES]) + (f"\n... {more} more lines" if more > 0 else ""))


def differences(a: dict, b: dict, ignores: list[str]) -> list[str]:
    """One text block per part whose normalised bytes differ; empty when the results are the same."""
    left, right = parts(a), parts(b)
    blocks = []
    if a["exit"] != b["exit"]:  # an integer, before and apart from the ignore patterns, which see stdout and stderr only
        blocks.append(f"exit code differs:\n{a['exit']} in the pin, {b['exit']} now")
    for key in left:
        x, y = normalise(left[key], ignores), normalise(right[key], ignores)
        if x == y:
            continue
        if x.replace(b"\r\n", b"\n") == y.replace(b"\r\n", b"\n"):  # the lines would print alike: say what differs
            was, now = x.count(b"\r\n"), y.count(b"\r\n")
            how = ("CRLF in the pin, LF now" if not now else "LF in the pin, CRLF now" if not was
                   else f"{was} CRLF line endings in the pin, {now} now")
            blocks.append(f"{key} differs:\nonly line endings differ: {how}")
            continue
        old = x.decode("utf-8", "replace").splitlines(keepends=True)
        new = y.decode("utf-8", "replace").splitlines(keepends=True)
        blocks.append(f"{key} differs:\n" + describe_difference(old, new, len(x), len(y)))
    return blocks


# --- pin storage -------------------------------------------------------------------------------------------------


def is_link(path: Path) -> bool:
    """A symlink, or on Windows a junction or any other reparse point; False when the path does not exist."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return path.is_symlink() or bool(getattr(info, "st_file_attributes", 0) & REPARSE_POINT)


def refuse_links(store: Path, folder: Path) -> None:
    """Nothing is written or removed through a link: the store, the pin folder and the pin's files must not be links, and
    what exists must resolve inside the git common dir (the store's parent)."""
    inside = Path(os.path.realpath(store.parent))
    for path in (store, folder, *(folder / name for name in PIN_FILES)):
        if is_link(path):
            raise CouldNotRun(f"{str(path)!r} is a link (symlink or junction); pin.py will not write or remove through one")
        real = Path(os.path.realpath(path))
        if os.path.lexists(path) and inside != real and inside not in real.parents:
            raise CouldNotRun(f"{str(path)!r} resolves to {str(real)!r}, outside the git directory {str(inside)!r}")


def store_pin(store: Path, folder: Path, result: dict, argv: list[str], ignores: list[str]) -> None:
    refuse_links(store, folder)
    folder.mkdir(parents=True, exist_ok=True)
    refuse_links(store, folder)
    for name in PIN_FILES:  # only the pin's own files, never anything else in the folder
        old = folder / name
        if old.exists():
            if not old.is_file():
                raise CouldNotRun(f"{str(old)!r} is not a regular file")
            old.unlink()
    (folder / "stdout.bin").write_bytes(result["stdout"])
    (folder / "stderr.bin").write_bytes(result["stderr"])
    meta = {"argv": argv, "exit": result["exit"], "ignores": ignores}
    (folder / "pin.json").write_text(json.dumps(meta, indent=1), encoding="utf-8", newline="\n")


def load_pin(folder: Path) -> tuple[dict, dict]:
    """(meta, result) of a stored pin; CouldNotRun when it is absent or unreadable."""
    if not (folder / "pin.json").is_file():
        raise CouldNotRun(f"no pin named {folder.name!r}: run `record` first")
    try:
        meta = json.loads((folder / "pin.json").read_text(encoding="utf-8"))
        result = {"exit": int(meta["exit"]), "stdout": (folder / "stdout.bin").read_bytes(),
                  "stderr": (folder / "stderr.bin").read_bytes()}
        if set(meta) != {"argv", "exit", "ignores"}:
            raise StalePin(f"pin {folder.name!r} was written by another version; record it again with --replace")
        if not all(isinstance(p, str) for p in meta["ignores"]):
            raise ValueError("ignores")
    except StalePin:
        raise
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise CouldNotRun(f"unreadable pin {folder.name!r}: {error!r}")
    return meta, result


# --- subcommands -------------------------------------------------------------------------------------------------


def cmd_record(args: argparse.Namespace) -> int:
    root, store = locate()
    folder = pin_dir(store, args.name)
    refuse_links(store, folder)
    if (folder / "pin.json").exists() and not args.replace:
        raise CouldNotRun(f"a pin named {args.name!r} exists: re-recording replaces what the change is checked against; "
                          "pass --replace only with the owner's approval of a behaviour change")
    for pattern in args.ignore:
        try:
            re.compile(pattern.encode("utf-8"))
        except re.error as error:
            raise CouldNotRun(f"bad --ignore regex {pattern!r}: {error}")
    first = run_once(args.command, root, args.timeout)
    second = run_once(args.command, root, args.timeout)
    unstable = differences(first, second, args.ignore)
    if unstable:
        print("not recorded: two runs of the command differ, so the output is unstable (declare what varies with --ignore):")
        print("\n".join(unstable))
        return 2
    store_pin(store, folder, first, args.command, args.ignore)
    print(f"recorded {args.name!r}: exit {first['exit']}, {len(first['stdout'])} bytes stdout, "
          f"{len(first['stderr'])} bytes stderr, {len(args.ignore)} ignore pattern(s)")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    root, store = locate()
    meta, pinned = load_pin(pin_dir(store, args.name))
    if meta["argv"] != args.command:
        raise CouldNotRun(f"the command differs from the pinned one: pinned {meta['argv']!r}, now {args.command!r}")
    now = run_once(args.command, root, args.timeout)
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
    # the exit code is compared as an integer whatever the patterns say: a planted change of it must be reported
    if not differences(pinned, {**pinned, "exit": pinned["exit"] + 1}, meta["ignores"]):
        print("selftest FAILED: a changed exit code is not reported as different")
        return 1
    streams = [("stdout", pinned["stdout"]), ("stderr", pinned["stderr"])]
    for name, data in streams:  # in memory, the stored pin is never touched; only bytes no pattern removes can show a change
        kept = surviving_positions(data, meta["ignores"])
        for position in sorted({kept[i * (len(kept) - 1) // 15] for i in range(16)} if kept else ()):
            mutated = bytearray(data)
            mutated[position] ^= 0x01
            if normalise(bytes(mutated), meta["ignores"]) != normalise(data, meta["ignores"]):
                print(f"selftest ok: changing byte {position} of {name} and changing the exit code are reported as different")
                return 0
    if not pinned["stdout"] and not pinned["stderr"]:  # nothing to flip: the exit code is the whole pin
        print("selftest ok: changing the exit code is reported as different (the pin has no output)")
        return 0
    print("selftest FAILED: no one-byte change to the pinned output is reported as different, so compare would be blind "
          "to it (an --ignore pattern covers all of it); only the exit code is compared")
    return 1


def timeout_seconds(text: str) -> float:
    value = float(text)  # ValueError becomes argparse's "invalid timeout_seconds value"
    if not 0 < value <= MAX_TIMEOUT:  # also false for nan
        raise argparse.ArgumentTypeError(f"--timeout must be finite, above 0 and at most {MAX_TIMEOUT} seconds, not {text}")
    return value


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
    record.add_argument("--ignore", action="append", default=[], metavar="REGEX")
    record.add_argument("--replace", action="store_true", help="overwrite an existing pin (the owner's approval)")
    record.add_argument("--timeout", type=timeout_seconds, default=600, metavar="SECONDS")
    compare = sub.add_parser("compare")
    compare.add_argument("name")
    compare.add_argument("--timeout", type=timeout_seconds, default=600, metavar="SECONDS")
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
    if sys.stderr is None:  # a closed descriptor, pythonw: print(file=sys.stderr) would fall back to stdout
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    for stream in (s for s in (sys.stdout, sys.stderr) if s is not None):  # None: a closed descriptor, pythonw
        # a cp1252 pipe must not turn a diff of other text into a crash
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
    except Exception as error:  # 1 means "differs": an unexpected failure must never look like that
        print(f"not compared: internal error: {type(error).__name__}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
