---
name: behaviour-pin
description: "Prove a behaviour-preserving change (refactor, cleanup, move) left a command's output unchanged: record its exit code, stdout and stderr before the change, compare after, with an exit code as the verdict (0 same, 1 differs, 2 not compared). Use before refactoring code that produces results, reports or generated files."
---

# Behaviour pin

The verdict is an exit code, not a reading of two outputs. [pin.py](pin.py) needs only Python and git; run it from inside the project.

```
python <skill folder>/pin.py record <name> [--ignore REGEX]... [--timeout SECONDS] [--replace] -- <command> [args...]
python <skill folder>/pin.py compare <name> [--timeout SECONDS] -- <command> [args...]
python <skill folder>/pin.py selftest <name>
```

The command runs without a shell (an argv list) from the project root. What is pinned is its exit code, stdout and stderr. To pin a file it writes, make the command print the file: a small script that runs the generator and prints the result, for example `python print_report.py`, which calls `build_report.py` and then `print(Path("report.csv").read_text())`; pin that script.

pin.py writes nothing in the project work tree. Its only writes are the pin, in `<git common dir>/kit-pins/<name>/` (outside the working tree, so it is never committed and survives branch switches), and a temporary folder outside the project that holds the command's stdout and stderr and is removed when the run ends (if it cannot be, pin.py says so on stderr). A run that outlives `--timeout` seconds (default 600) gets a best-effort stop and exit 2; processes the command started may still be running, so check for leftovers.

## Steps

1. **Before the change**: `record` the command that produces the result (one pin per command). It runs the command twice. If the two runs differ, nothing is stored and the exit code is 2: the output is unstable. Fix the cause (seed, clock) or declare what varies with `--ignore`.
2. **Prove the compare can fail**: `selftest <name>` changes one byte of a copy of the pin and requires the comparison to report a difference. It also plants a changed exit code, which must always be reported. Exit 1 means compare would be blind to the output (the `--ignore` patterns cover everything): do not rely on that pin.
3. **After the change**: `compare` with the same command. A different command than the pinned one is exit 2.

## Reading the result

- **Exit 0**: same. Exact bytes: line endings and trailing whitespace count. Only what `--ignore` declared at record time is removed from both sides, and only from stdout and stderr: the exit code is compared as a number, whatever the patterns are; nothing is ignored by default, so a timestamp or an absolute path in the output must be declared, never stripped by hand.
- **Exit 1**: differs; a short diff per differing part (exit code, stdout, stderr) is printed, each line cut at 200 characters; a difference of only CRLF versus LF is named as such. Stop and report it. Do not widen `--ignore` or re-record to make it pass; recording over an existing pin is refused unless `--replace` is given, and `--replace` is only for a change the owner approved as behaviour-changing.
- **Exit 2**: could not run (no pin, command not found, unreadable pin, a different command than the pinned one, a timeout, a bad `--timeout`, a pin written by another version (record it again with `--replace`), an internal error, a pin that exists without `--replace`, not a git repository, a `kit-pins` or pin folder that is a symlink or junction, or an unstable record). Say "not compared" and the reason; never report it as same or as passed.

Not covered: output the command does not print (files it writes and does not print, databases, network calls). Say so in the report when the change touches them.

## Known limitations

- A background process the pinned command starts can swap the pin folder for a link between pin.py's last check and its writes. The command already runs with your rights; pin.py checks the folder before the run and again after it, not during.
- Two lines that differ only after their 200th character print the same: the exit code still says differs; run the command again to see the full output.
- Bare CR line endings against LF are reported as differing, but the printed lines look the same.
